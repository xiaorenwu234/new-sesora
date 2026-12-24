"""evaluation/baselines/fastfi_adapter.py
============================================================
CNAA 侧**显式映射适配器**（冻结、可审计）：把 fastfi-baseline
（CNAA 外独立中立项目，FastFI TOSEM'26 原算法零改动 + 披露式 I/O 适配）
的 LDFI 注入方案解释成 CNAA 质量契约判定，输出与 detection_metrics.py
直接同构的 fastfi_baseline_report.json。模式对齐 gremlin_adapter.py。

解耦边界：
- fastfi-baseline 本体完全不知道 CNAA 契约/画像的存在，只产出中立测量
  （valid/invalid 方案 + 探针状态码 + 调用图边 + 时间）；
- 本适配器是**唯一**解释层，读取：
    1) fastfi_report.json   —— 主报告（valid_solutions/call_graph_edges）
    2) attempts.jsonl       —— 全部尝试（含 INEFFECTIVE，计 supported）
    3) fastfi_mapping.yaml  —— 冻结映射表（RES-005，target=caller）
    4) benchmarks/systems/<sys>.yaml —— CNAA 画像（critical/infra 过滤）
- 绝不反向修改 fastfi-baseline / FastFI 上游仓库。

判定语义（详见映射表头部注释）：
- VALID 方案 → 依赖故障击穿入口业务 → 调用方无隔离 → RES-005 VIOLATED，
  target=caller（原算法调用图边推导，与 GT RES-005 target 语义一致）；
- caller 须在 critical_services 内（RES-005 applicability），infra 剔除；
- INEFFECTIVE 不定罪亦不证合规，仅计 baseline_supported；
- 不产出 COMPLIANT（单点单烈度测试不构成全隔离证明）。

用法（独立运行）:
    python evaluation/baselines/fastfi_adapter.py \
        --fastfi-report <fastfi-baseline/runs/xxx> \
        [--profile <benchmarks/systems/online_boutique.yaml>] \
        [--mapping evaluation/baselines/fastfi_mapping.yaml] \
        [--out <run_dir>]
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import yaml

CNAAS_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MAPPING = Path(__file__).resolve().parent / "fastfi_mapping.yaml"
SYSTEMS_DIR = CNAAS_ROOT / "benchmarks" / "systems"


def load_mapping(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_profile(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_report(path: str | Path) -> tuple[dict, list[dict]]:
    """接受 run 目录或 fastfi_report.json；同目录读 attempts.jsonl（可缺）。"""
    p = Path(path)
    if p.is_dir():
        rep = json.loads((p / "fastfi_report.json").read_text(encoding="utf-8"))
        aj = p / "attempts.jsonl"
    else:
        rep = json.loads(p.read_text(encoding="utf-8"))
        aj = p.parent / "attempts.jsonl"
    attempts = []
    if aj.exists():
        for line in aj.read_text(encoding="utf-8").splitlines():
            if line.strip():
                attempts.append(json.loads(line))
    return rep, attempts


def find_profile(system_id: str, systems_dir: Path = SYSTEMS_DIR) -> Path | None:
    if not systems_dir.exists():
        return None
    for f in sorted(systems_dir.glob("*.yaml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except Exception:
            continue
        if data.get("system_id") == system_id:
            return f
    for name in (system_id, system_id.replace("-", "_")):
        f = systems_dir / f"{name}.yaml"
        if f.exists():
            return f
    return None


def _node_key(entry: dict) -> str:
    return f"{entry['service']}-{entry['version']}-{entry['operation']}"


def _svc_of(node: str) -> str:
    """节点 'svc-v1-/Op' → svc（服务名不含 '-' 时安全；含 '-' 按版本段切）。"""
    parts = node.split("-")
    # 版本段形如 v1/v2：从右找第一个 v\d+ 段
    for i in range(len(parts) - 1, -1, -1):
        if parts[i].startswith("v") and parts[i][1:].isdigit():
            return "-".join(parts[:i])
    return parts[0]


def adapt(report: dict, attempts: list[dict], mapping: dict, profile: dict) -> dict:
    cid = mapping.get("contract_id", "RES-005")
    severity = mapping.get("severity", "critical")
    infra = set(profile.get("infra_services", []) or [])
    critical = set(profile.get("critical_services", []) or [])

    edges = report.get("call_graph_edges") or []
    parents: dict[str, set[str]] = defaultdict(set)
    for u, v in edges:
        parents[v].add(u)

    def callers_of(solution: list[dict]) -> tuple[set[str], list[str]]:
        callers, skipped = set(), []
        for entry in solution:
            for p in parents.get(_node_key(entry), set()):
                svc = _svc_of(p)
                if svc in infra:
                    continue
                if critical and svc not in critical:
                    skipped.append(svc)
                    continue
                callers.add(svc)
        return callers, skipped

    # ── VALID 方案 → VIOLATED（同 (contract,target) 聚合触发点）──
    triggers: dict[str, list[str]] = defaultdict(list)
    for sol in report.get("valid_solutions", []) or []:
        callers, _ = callers_of(sol)
        label = ",".join(_node_key(e) for e in sol)
        for c in callers:
            if label not in triggers[c]:
                triggers[c].append(label)

    # ── supported：全部尝试过的方案（含 INEFFECTIVE）推导的 caller 对 ──
    supported: set[tuple[str, str]] = set()
    skipped_non_critical: set[str] = set()
    no_caller_solutions = 0
    all_solutions = [a.get("solution", []) for a in attempts] \
        if attempts else (report.get("valid_solutions", []) or [])
    for sol in all_solutions:
        callers, skipped = callers_of(sol)
        skipped_non_critical.update(skipped)
        if not callers:
            no_caller_solutions += 1
        for c in callers:
            supported.add((cid, c))
    for c in triggers:
        supported.add((cid, c))

    findings = [{
        "contract_id": cid, "target": target, "state": "VIOLATED",
        "category": "baseline_mapped", "severity": severity,
        "trigger_tests": sorted(tlist), "source": "fastfi",
        "summary": (f"FastFI valid crash solution(s) break entry flow; "
                    f"{target} has no isolation against: {'; '.join(sorted(tlist))}"),
        "evidence_ids": [],
    } for target, tlist in sorted(triggers.items())]

    return {
        "run_id": report.get("run_id"),
        "method": "fastfi",
        "system_id": report.get("system_id"),
        "mapping_version": mapping.get("version"),
        "compliance_findings": [],
        "validated_runtime_findings": findings,
        "compliant": [],
        "unconfirmed_risks": [],
        "baseline_supported": [list(p) for p in sorted(supported)],
        "audit": {
            "infra_filtered": sorted(infra),
            "critical_services": sorted(critical),
            "skipped_non_critical_callers": sorted(skipped_non_critical),
            "solutions_without_caller": no_caller_solutions,
            "n_attempts": len(attempts) or report.get("attempts"),
            "n_valid": report.get("n_valid"),
            "n_invalid": report.get("n_invalid"),
            "algorithm_time_s": report.get("algorithm_time_s"),
            "end_to_end_s": report.get("end_to_end_s"),
            "call_graph_edges_present": bool(edges),
            "violated": len(findings),
            "compliant": 0,
            "supported_pairs": len(supported),
            "note": "INEFFECTIVE solutions give no verdict (not proof of "
                    "isolation); FastFI produces no COMPLIANT claims",
        },
    }


def write_report(report: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "fastfi_baseline_report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def run(fastfi_report_path: str | Path,
        profile_path: str | Path | None = None,
        mapping_path: str | Path | None = None,
        out_dir: str | Path | None = None) -> dict:
    rep, attempts = load_report(fastfi_report_path)
    mapping = load_mapping(mapping_path or DEFAULT_MAPPING)
    if profile_path:
        profile = load_profile(profile_path)
    else:
        pf = find_profile(rep.get("system_id", ""))
        if pf is None:
            raise FileNotFoundError(
                f"未找到 system_id={rep.get('system_id')!r} 对应的画像，"
                f"请用 --profile 显式指定")
        profile = load_profile(pf)
    report = adapt(rep, attempts, mapping, profile)
    if out_dir is None:
        src = Path(fastfi_report_path)
        out_dir = src if src.is_dir() else src.parent
    path = write_report(report, Path(out_dir))
    report["_path"] = str(path)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="FastFI → CNAA 契约映射适配器")
    ap.add_argument("--fastfi-report", required=True,
                    help="fastfi-baseline 的 run 目录或 fastfi_report.json")
    ap.add_argument("--profile", default=None)
    ap.add_argument("--mapping", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    r = run(args.fastfi_report, args.profile, args.mapping, args.out)
    a = r["audit"]
    print(f"fastfi → CNAA 映射完成: VIOLATED={a['violated']} "
          f"supported_pairs={a['supported_pairs']} "
          f"valid={a['n_valid']} invalid={a['n_invalid']}")
    print(f"-> {r['_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())