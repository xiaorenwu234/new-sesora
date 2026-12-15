"""evaluation/baselines/static_combo_adapter.py
============================================================
CNAA 侧**显式映射适配器**（冻结、可审计）：把 static-combo 原生
`static_report.json`（通用 rule_id + FAIL/PASS）解释成 CNAA 质量契约判定，
输出与 detection_metrics.py 直接同构的 `cnaa_baseline_report.json`。

解耦边界：
- static-combo 本体完全不知道 CNAA 契约/画像的存在，只产出中立静态检查；
- 本适配器是**唯一**解释层，读取三份输入：
    1) static_report.json     —— static-combo 原生输出（只读消费）
    2) static_combo_mapping.yaml —— rule_id → contract_id + COMPLIANT 门控（冻结映射表）
    3) benchmarks/systems/<sys>.yaml —— CNAA 画像（过滤 infra/stateful）
- 绝不反向修改 static-combo。

判定语义（每个 (contract_id, target)）：
- 任一映射 rule 在本 target 上为 FAIL            → VIOLATED（compliance_finding）
- 无任何映射 rule FAIL，且契约 compliant_requires 内每条 rule
  均被显式报 PASS（且该 rule pass_implies_compliant=true）→ COMPLIANT
- 其余                                          → 未判定（不猜测、不误判合规）

过滤：
- infra_services 全部剔除（不参与业务契约评估）；
- SCA-001 / SCA-003 对 stateful_services 剔除（有状态服务不强求 HPA / 允许本地卷）。

用法（独立运行）:
    python evaluation/baselines/static_combo_adapter.py \
        --static-report <static-combo/runs/xxx 或 .../static_report.json> \
        [--profile <benchmarks/systems/online_boutique.yaml>] \
        [--mapping evaluation/baselines/static_combo_mapping.yaml] \
        [--out <run_dir>]
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import yaml

# 本文件位于 cloud-native-active-assessment/evaluation/baselines/
CNAAS_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MAPPING = Path(__file__).resolve().parent / "static_combo_mapping.yaml"
SYSTEMS_DIR = CNAAS_ROOT / "benchmarks" / "systems"

# 有状态服务不适用（不要求水平扩缩容冗余 / 允许本地持久卷）
STATEFUL_EXCLUDED_CONTRACTS = {"SCA-001", "SCA-003"}


# ──────────────────────────────────────────────
# 载入辅助
# ──────────────────────────────────────────────

def load_mapping(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_profile(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_static_report(path: str | Path) -> dict:
    """接受 run 目录或直接的 .json 路径。"""
    p = Path(path)
    if p.is_dir():
        for cand in ("static_report.json", "report.json"):
            f = p / cand
            if f.exists():
                return json.loads(f.read_text(encoding="utf-8"))
        raise FileNotFoundError(f"目录中未找到 static_report.json：{p}")
    return json.loads(p.read_text(encoding="utf-8"))


def find_profile(system_id: str, systems_dir: Path = SYSTEMS_DIR) -> Path | None:
    """按 system_id 定位画像文件：优先匹配文件内 system_id 字段，其次文件名。"""
    if not systems_dir.exists():
        return None
    for f in sorted(systems_dir.glob("*.yaml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except Exception:
            continue
        if data.get("system_id") == system_id:
            return f
    # 兜底：把 dash 换成 underscore 找同名文件
    for name in (system_id, system_id.replace("-", "_")):
        f = systems_dir / f"{name}.yaml"
        if f.exists():
            return f
    return None


# ──────────────────────────────────────────────
# 核心转换
# ──────────────────────────────────────────────

def _severity_rank(sev: str) -> int:
    return {"critical": 4, "high": 3, "medium": 2, "low": 1}.get((sev or "").lower(), 0)


def adapt(static_report: dict, mapping: dict, profile: dict) -> dict:
    """把 static-combo 原生报告解释成 CNAA 基线报告（detection_metrics 同构）。"""
    rules: dict = mapping.get("rules", {}) or {}
    contracts_meta: dict = mapping.get("contracts", {}) or {}
    enabled_tools = set(static_report.get("tools_enabled", []) or [])

    # 按契约分组映射规则
    by_contract: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for rid, meta in rules.items():
        cid = meta.get("contract_id")
        if cid:
            by_contract[cid].append((rid, meta))

    # 索引：(rule_id, target) -> 原始 check（含 status/severity/message/sources）
    check_idx: dict[tuple[str, str], dict] = {}
    for c in static_report.get("checks", []) or []:
        rid = c.get("rule_id")
        tgt = c.get("target")
        if not rid or not tgt:
            continue
        prev = check_idx.get((rid, tgt))
        # FAIL 优先保留（保险起见，aggregator 已保证唯一，但重复时取 FAIL）
        if prev is None or (c.get("status") == "FAIL" and prev.get("status") != "FAIL"):
            check_idx[(rid, tgt)] = c

    infra = set(profile.get("infra_services", []) or [])
    stateful = set(profile.get("stateful_services", []) or [])

    compliance_findings: list[dict] = []
    compliant: list[dict] = []
    baseline_supported: list[list[str]] = []
    unmapped_rules: set[str] = set()

    mapped_rule_ids = set(rules.keys())
    for (rid, _tgt), c in check_idx.items():
        if rid not in mapped_rule_ids:
            unmapped_rules.add(rid)

    targets = sorted({tgt for (_rid, tgt) in check_idx})

    for target in targets:
        if target in infra:
            continue
        for contract, rlist in by_contract.items():
            # 只保留有启用工具产出的映射规则
            relevant = [(rid, meta) for rid, meta in rlist
                        if set(meta.get("tools", []) or []) & enabled_tools]
            if not relevant:
                continue
            if contract in STATEFUL_EXCLUDED_CONTRACTS and target in stateful:
                continue
            # 本 target 是否至少有 1 条相关规则被扫到（有信号即视为已尝试）
            present = [(rid, meta) for rid, meta in relevant
                       if (rid, target) in check_idx]
            if not present:
                continue
            baseline_supported.append([contract, target])

            fails = [(rid, meta) for rid, meta in relevant
                     if check_idx.get((rid, target), {}).get("status") == "FAIL"]
            if fails:
                rep_rid, _ = max(
                    fails,
                    key=lambda rm: _severity_rank(check_idx[(rm[0], target)].get("severity")),
                )
                rep = check_idx[(rep_rid, target)]
                src_tools = sorted({t for rid, _ in fails
                                    for t in (check_idx[(rid, target)].get("sources") or [])})
                compliance_findings.append({
                    "contract_id": contract,
                    "target": target,
                    "state": "VIOLATED",
                    "category": "baseline_mapped",
                    "severity": rep.get("severity", "medium"),
                    "trigger_rules": sorted(rid for rid, _ in fails),
                    "source_tools": src_tools,
                    "summary": rep.get("message", f"{contract} violated on {target}"),
                    "evidence_ids": [],
                })
                continue

            requires = contracts_meta.get(contract, {}).get("compliant_requires")
            if requires:
                gate_ok = all(
                    check_idx.get((rid, target), {}).get("status") == "PASS"
                    and rules.get(rid, {}).get("pass_implies_compliant")
                    for rid in requires
                )
                if gate_ok:
                    src_tools = sorted({t for rid in requires
                                        for t in (check_idx[(rid, target)].get("sources") or [])})
                    compliant.append({
                        "contract_id": contract,
                        "target": target,
                        "state": "COMPLIANT",
                        "category": "baseline_mapped",
                        "severity": "info",
                        "trigger_rules": list(requires),
                        "source_tools": src_tools,
                        "summary": f"{contract} statically verified on {target}",
                        "evidence_ids": [],
                    })
                # gate 不满足且无 FAIL → 未判定，不猜测合规

    return {
        "run_id": static_report.get("run_id"),
        "method": "static_combo",
        "system_id": static_report.get("system_id"),
        "tools_enabled": sorted(enabled_tools),
        "mapping_version": mapping.get("version"),
        "compliance_findings": compliance_findings,
        "validated_runtime_findings": [],   # 纯静态基线无运行时验证
        "compliant": compliant,
        "unconfirmed_risks": [],
        "baseline_supported": baseline_supported,
        "audit": {
            "infra_filtered": sorted(infra),
            "stateful_services": sorted(stateful),
            "stateful_excluded_contracts": sorted(STATEFUL_EXCLUDED_CONTRACTS),
            "unmapped_rule_ids": sorted(unmapped_rules),
            "total_checks": len(check_idx),
            "violated": len(compliance_findings),
            "compliant": len(compliant),
            "supported_pairs": len(baseline_supported),
        },
    }


def write_report(report: dict, out_dir: Path) -> Path:
    """写出 static_baseline_report.json（CNAA cli.py _load_report 的回退名）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "static_baseline_report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────

def run(static_report_path: str | Path,
        profile_path: str | Path | None = None,
        mapping_path: str | Path | None = None,
        out_dir: str | Path | None = None) -> dict:
    static_report = load_static_report(static_report_path)
    mapping = load_mapping(mapping_path or DEFAULT_MAPPING)
    if profile_path:
        profile = load_profile(profile_path)
    else:
        pf = find_profile(static_report.get("system_id", ""))
        if pf is None:
            raise FileNotFoundError(
                f"未找到 system_id={static_report.get('system_id')!r} 对应的画像，"
                f"请用 --profile 显式指定")
        profile = load_profile(pf)
    report = adapt(static_report, mapping, profile)

    if out_dir is None:
        src = Path(static_report_path)
        out_dir = src if src.is_dir() else src.parent
    path = write_report(report, Path(out_dir))
    report["_path"] = str(path)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="static-combo → CNAA 契约映射适配器")
    ap.add_argument("--static-report", required=True,
                    help="static-combo 的 run 目录或 static_report.json")
    ap.add_argument("--profile", default=None, help="CNAA benchmarks/systems/<sys>.yaml")
    ap.add_argument("--mapping", default=None, help="映射表 YAML（默认同目录）")
    ap.add_argument("--out", default=None, help="输出目录（默认与 static-report 同目录）")
    args = ap.parse_args()
    r = run(args.static_report, args.profile, args.mapping, args.out)
    a = r["audit"]
    print(f"static_combo → CNAA 映射完成: VIOLATED={a['violated']} "
          f"COMPLIANT={a['compliant']} supported_pairs={a['supported_pairs']} "
          f"unmapped_rules={a['unmapped_rule_ids']}")
    print(f"-> {r['_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
