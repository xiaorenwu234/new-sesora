#!/usr/bin/env python3
"""static-combo 命令行入口。

Commands:
    scan            跑一次完整或部分工具组合的静态扫描并输出原生 static_report.json
    compare-tools   针对同一系统批量跑各单工具与完整组合，输出覆盖度对比
    doctor          检查 polaris/kube-linter/conftest/semgrep 是否就绪
    validate        用本地 fixture 跑一遍解析逻辑（无外部依赖）

示例：
    python cli.py scan --system online-boutique --tools all --run-id combo-01
    python cli.py scan --system online-boutique --tools polaris --run-id polaris-01
    python cli.py compare-tools --system online-boutique
    python cli.py doctor
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

# 允许直接 python cli.py 运行（非包模式）
sys.path.insert(0, str(Path(__file__).parent))

from scombo.adapters.conftest import run_conftest          # noqa: E402
from scombo.adapters.kubelinter import run_kubelinter      # noqa: E402
from scombo.adapters.polaris import run_polaris            # noqa: E402
from scombo.adapters.semgrep import run_semgrep            # noqa: E402
from scombo.aggregator import aggregate                    # noqa: E402
from scombo.manifest_index import dump_combine, load_manifest_dir  # noqa: E402
from scombo.models import ToolResult, ensure_run_dir       # noqa: E402
from scombo.reporter import build_report, write_report     # noqa: E402


ALL_TOOLS = ["polaris", "kubelinter", "conftest", "semgrep"]
CONFIG_PATH = Path(__file__).parent / "config.yaml"


# ──────────────────────────────────────────────
# 配置加载
# ──────────────────────────────────────────────

def load_config(path: Path = CONFIG_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_suite(suite_path: str | Path) -> dict:
    """加载 static-combo 自包含扫描清单（suites/*.yaml）。

    相对路径先按 static-combo 目录解析，保证与 config.yaml 中的相对 suite 字段一致。
    """
    p = Path(suite_path)
    if not p.is_absolute():
        p = Path(__file__).parent / p
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def resolve_tools_arg(raw: str) -> list[str]:
    """把 --tools 参数解析成工具列表；'all' 展开为全部，逗号分隔保留顺序。"""
    raw = raw.strip().lower()
    if raw in ("all", "*"):
        return list(ALL_TOOLS)
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    unknown = [p for p in parts if p not in ALL_TOOLS]
    if unknown:
        raise SystemExit(f"unknown tools: {unknown}; allowed: {ALL_TOOLS}")
    return parts


# ──────────────────────────────────────────────
# 单系统 scan
# ──────────────────────────────────────────────

def run_scan(cfg: dict, system: str, tools: list[str], run_id: str) -> Path:
    sys_cfg = (cfg.get("systems") or {}).get(system)
    if not sys_cfg:
        raise SystemExit(f"system '{system}' not found in config.yaml systems[]")
    suite = load_suite(sys_cfg["suite"])
    manifest_dir = sys_cfg["manifest_dir"]
    repo_path = sys_cfg["repo_path"]
    services = suite.get("services") or {}
    tools_cfg = cfg.get("tools") or {}
    out_base = cfg.get("output", {}).get("run_dir", "runs")
    out_dir = ensure_run_dir(out_base, system, run_id)

    print(f"[scan] system={system} tools={tools} out={out_dir}")
    t0 = time.time()

    # 预备：manifest index（conftest 需要 combine JSON）
    idx = None
    combine_path = None
    if "conftest" in tools:
        idx = load_manifest_dir(manifest_dir)
        combine_path = dump_combine(idx, out_dir / "combine.json")
        print(f"[manifest] workloads={len(idx.workloads)} hpas={len(idx.hpas)} pdbs={len(idx.pdbs)}")

    results: list[ToolResult] = []
    for tool in tools:
        tc = tools_cfg.get(tool) or {}
        if tool == "polaris":
            r = run_polaris(
                manifest_dir,
                executable=tc.get("executable", "polaris"),
                timeout_s=tc.get("timeout_s", 120),
            )
        elif tool == "kubelinter":
            r = run_kubelinter(
                manifest_dir,
                executable=tc.get("executable", "kube-linter"),
                timeout_s=tc.get("timeout_s", 120),
            )
        elif tool == "conftest":
            r = run_conftest(
                combine_path,
                policy_path=_resolve_policy_path(tc.get("policy_dir", "policies/combo.rego")),
                executable=tc.get("executable", "conftest"),
                timeout_s=tc.get("timeout_s", 60),
                combine=tc.get("combine", True),
            )
        elif tool == "semgrep":
            r = run_semgrep(
                repo_path,
                rules_dir=_resolve_rules_dir(tc.get("rules_dir", "rules/")),
                services=services,
                executable=tc.get("executable", "semgrep"),
                timeout_s=tc.get("timeout_s", 300),
                max_memory_mb=tc.get("max_memory_mb", 2048),
            )
        else:
            r = ToolResult(tool=tool, ok=False, error=f"unsupported tool {tool}")
        status = "OK" if r.ok else f"FAIL({r.error})"
        print(f"  [{tool}] {status} findings={len(r.findings)}")
        results.append(r)

    agg = aggregate(results)
    elapsed = time.time() - t0
    report = build_report(
        run_id=run_id,
        system_id=suite.get("system_id", system),
        tools_enabled=tools,
        tool_results=results,
        agg=agg,
        elapsed_s=elapsed,
    )
    json_path, md_path = write_report(report, out_dir)
    n_fail = sum(1 for c in report.checks if c["status"] == "FAIL")
    n_pass = sum(1 for c in report.checks if c["status"] == "PASS")
    print(f"[done] fail={n_fail} pass={n_pass} elapsed={report.elapsed_s}s")
    print(f"  → {json_path}")
    print(f"  → {md_path}")
    return out_dir


def _resolve_policy_path(rel: str) -> Path:
    p = Path(rel)
    if not p.is_absolute():
        p = Path(__file__).parent / p
    return p


def _resolve_rules_dir(rel: str) -> Path:
    return _resolve_policy_path(rel)


# ──────────────────────────────────────────────
# compare-tools
# ──────────────────────────────────────────────

def run_compare_tools(cfg: dict, system: str) -> None:
    """分别跑各单工具 + 完整组合，输出覆盖度对比表。"""
    import json as _j

    print(f"[compare-tools] system={system}")
    subsets = [[t] for t in ALL_TOOLS] + [list(ALL_TOOLS)]
    rows = []
    for sub in subsets:
        run_id = "cmp-" + "-".join(sub)
        out = run_scan(cfg, system, sub, run_id)
        rp = out / "static_report.json"
        rep = _j.loads(rp.read_text()) if rp.exists() else {}
        checks = rep.get("checks", [])
        n_fail = sum(1 for c in checks if c.get("status") == "FAIL")
        n_pass = sum(1 for c in checks if c.get("status") == "PASS")
        rows.append((
            "+".join(sub),
            n_fail,
            n_pass,
            rep.get("tool_summaries", {}).get("polaris_score"),
        ))
    print()
    print(f"{'tools':<40}{'FAIL':>10}{'PASS':>12}{'polaris_score':>16}")
    print("-" * 78)
    for r in rows:
        print(f"{r[0]:<40}{r[1]:>10}{r[2]:>12}{str(r[3]):>16}")


# ──────────────────────────────────────────────
# doctor
# ──────────────────────────────────────────────

def run_doctor(cfg: dict) -> int:
    print("[doctor] 检查外部工具就绪情况")
    ok_all = True
    for tool in ALL_TOOLS:
        exe = (cfg.get("tools", {}).get(tool) or {}).get("executable", tool)
        path = shutil.which(exe)
        if tool == "kubelinter" and not path:
            path = shutil.which("kube-linter")
            exe = exe if path else "kube-linter"
            if path:
                exe = "kube-linter" if exe == "kubelinter" else exe
        if not path:
            print(f"  ❌ {tool:<12} not found (tried: {exe})")
            ok_all = False
            continue
        try:
            vcmd = _version_cmd(tool, path)
            proc = subprocess.run(vcmd, capture_output=True, text=True, timeout=10)
            ver = (proc.stdout or proc.stderr).strip().splitlines()
            ver_str = ver[0] if ver else "?"
            print(f"  ✅ {tool:<12} {path}  →  {ver_str[:80]}")
        except Exception as e:
            print(f"  ⚠️ {tool:<12} found but version check failed: {e}")
    return 0 if ok_all else 1


def _version_cmd(tool: str, exe: str) -> list[str]:
    if tool == "polaris":
        return [exe, "version"]
    if tool == "kubelinter":
        return [exe, "version"]
    if tool == "conftest":
        return [exe, "--version"]
    if tool == "semgrep":
        return [exe, "--version"]
    return [exe, "--version"]


# ──────────────────────────────────────────────
# validate：只跑离线 fixture 解析（不依赖外部工具）
# ──────────────────────────────────────────────

def run_validate() -> int:
    """用 tests/fixtures/*.json 校验适配器解析逻辑（无需外部工具）。"""
    import json as _j
    from scombo.adapters import polaris as _polaris
    from scombo.adapters import kubelinter as _kubelinter
    from scombo.adapters import conftest as _conftest
    from scombo.adapters import semgrep as _semgrep

    fixture_dir = Path(__file__).parent / "tests" / "fixtures"
    if not fixture_dir.exists():
        print(f"[validate] fixture dir not found: {fixture_dir}")
        return 1
    results = {}
    fp = fixture_dir / "polaris_sample.json"
    if fp.exists():
        results["polaris"] = len(_polaris._parse_results(_j.loads(fp.read_text())))
    fp = fixture_dir / "kubelinter_sample.json"
    if fp.exists():
        results["kubelinter"] = len(_kubelinter._parse_reports(_j.loads(fp.read_text())))
    fp = fixture_dir / "conftest_sample.json"
    if fp.exists():
        results["conftest"] = len(_conftest._parse_conftest(_j.loads(fp.read_text())))
    print(f"[validate] parsed fixture findings: {results}")
    return 0


# ──────────────────────────────────────────────
# 主入口
# ──────────────────────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser("static-combo")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="run static combo scan")
    p_scan.add_argument("--system", required=True, help="system id in config.yaml systems[]")
    p_scan.add_argument("--tools", default="all", help="comma list or 'all'")
    p_scan.add_argument("--run-id", required=True)
    p_scan.add_argument("--config", default=str(CONFIG_PATH))

    p_cmp = sub.add_parser("compare-tools", help="per-subset coverage comparison")
    p_cmp.add_argument("--system", required=True)
    p_cmp.add_argument("--config", default=str(CONFIG_PATH))

    p_doc = sub.add_parser("doctor", help="check external tools availability")
    p_doc.add_argument("--config", default=str(CONFIG_PATH))

    sub.add_parser("validate", help="parse fixtures without external deps")

    args = ap.parse_args()
    if args.cmd == "scan":
        cfg = load_config(Path(args.config))
        run_scan(cfg, args.system, resolve_tools_arg(args.tools), args.run_id)
    elif args.cmd == "compare-tools":
        cfg = load_config(Path(args.config))
        run_compare_tools(cfg, args.system)
    elif args.cmd == "doctor":
        cfg = load_config(Path(args.config))
        sys.exit(run_doctor(cfg))
    elif args.cmd == "validate":
        sys.exit(run_validate())


if __name__ == "__main__":
    main()
