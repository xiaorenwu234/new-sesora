"""evaluation/baselines/pipeline_a_adapter.py
============================================================
CNAA 侧**显式映射适配器**（冻结、可审计）：把 pipeline-a-baseline
（CNAA 外独立中立项目：kubescape 官方框架静态 + Chaos Mesh 官方目录
固定全量动态 + MicroRes 指数）的中立测量解释成 CNAA 质量契约判定，
输出与 detection_metrics.py 直接同构的 pipeline_a_baseline_report.json。
模式对齐 gremlin_adapter.py / static_combo_adapter.py。

解耦边界：
- pipeline-a-baseline 本体完全不知道 CNAA 契约/画像的存在；
- 本适配器是**唯一**解释层，读取：
    1) dynamic_report.json     —— 动态固定全量实验测量（只读消费）
    2) kubescape_report.json   —— 静态官方控制项（可选，同目录自动发现）
    3) pipeline_a_mapping.yaml —— 控制项/故障类型 → contract_id（冻结映射表）
    4) benchmarks/systems/<sys>.yaml —— CNAA 画像（过滤 infra/stateful）
- 绝不反向修改 pipeline-a-baseline。

判定语义（详见映射表头部注释）：
- 静态控制 FAIL → VIOLATED；COMPLIANT 须 compliant_requires 全 PASS 且
  pass_implies_compliant=true（部分证据不判合规，不猜测）；
- pod-kill 恢复时长=RES-004 oracle 原口径 → breach VIOLATED /
  无 breach COMPLIANT（测量等价，披露）；
- network-delay/loss 只观测入口对单一依赖 → breach RES-005 VIOLATED，
  无 breach 不判 COMPLIANT（单依赖测试弱于全依赖隔离断言）；
- INEFFECTIVE/注入失败/未测量 → 无信号不定罪，但计入 baseline_supported；
- MicroRes r 仅 profiling（上游代码方向与论文 prose 相反，原值报告），
  永不参与 pass/fail。

用法（独立运行）:
    python evaluation/baselines/pipeline_a_adapter.py \
        --pipeline-a-report <pipeline-a-baseline/runs/xxx> \
        [--profile <benchmarks/systems/online_boutique.yaml>] \
        [--mapping evaluation/baselines/pipeline_a_mapping.yaml] \
        [--out <run_dir>]
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import yaml

CNAAS_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MAPPING = Path(__file__).resolve().parent / "pipeline_a_mapping.yaml"
SYSTEMS_DIR = CNAAS_ROOT / "benchmarks" / "systems"

STATEFUL_EXCLUDED_CONTRACTS = {"SCA-001", "SCA-003"}


def load_mapping(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_profile(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_reports(path: str | Path) -> tuple[dict, dict | None]:
    """接受 run 目录或 dynamic_report.json 路径；同目录自动发现静态报告。"""
    p = Path(path)
    if p.is_dir():
        dyn = json.loads((p / "dynamic_report.json").read_text(encoding="utf-8"))
        ks = p / "kubescape_report.json"
        static = json.loads(ks.read_text(encoding="utf-8")) if ks.exists() else None
        return dyn, static
    dyn = json.loads(p.read_text(encoding="utf-8"))
    ks = p.parent / "kubescape_report.json"
    static = json.loads(ks.read_text(encoding="utf-8")) if ks.exists() else None
    return dyn, static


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


def adapt(dynamic_report: dict, static_report: dict | None,
          mapping: dict, profile: dict) -> dict:
    controls_meta: dict = mapping.get("static_controls", {}) or {}
    contracts_meta: dict = mapping.get("contracts", {}) or {}
    faults_meta: dict = mapping.get("dynamic_faults", {}) or {}
    infra = set(profile.get("infra_services", []) or [])
    stateful = set(profile.get("stateful_services", []) or [])

    # ── 静态：(control_name, target) → 信号（FAIL 优先）──
    idx: dict[tuple[str, str], str] = {}
    unmapped_controls: dict[str, int] = defaultdict(int)
    static_pairs: set[tuple[str, str]] = set()
    for chk in (static_report or {}).get("checks", []) or []:
        name, target = chk.get("control_name"), chk.get("target")
        status = chk.get("status")
        if not name or not target or target in infra:
            continue
        if name not in controls_meta:
            unmapped_controls[name] += 1
            continue
        if status not in ("FAIL", "PASS"):
            continue        # unknown/irrelevant 等无信号
        cid = controls_meta[name]["contract_id"]
        if cid in STATEFUL_EXCLUDED_CONTRACTS and target in stateful:
            continue
        static_pairs.add((cid, target))
        prev = idx.get((name, target))
        if prev is None or (status == "FAIL" and prev != "FAIL"):
            idx[(name, target)] = status

    # ── 动态：逐实验解释 ──
    # verdicts[(cid, target)] = {"state","kind","trigger","summary"}
    verdicts: dict[tuple[str, str], dict] = {}
    dynamic_pairs: set[tuple[str, str]] = set()
    dyn_counts: dict[str, int] = defaultdict(int)
    microres_values: list[float] = []
    for rec in dynamic_report.get("experiments", []) or []:
        ft = rec.get("fault_type")
        meta = faults_meta.get(ft)
        if not meta:
            dyn_counts[f"unmapped_fault:{ft}"] += 1
            continue
        cid = meta["contract_id"]
        target = rec.get("service") if ft == "pod-kill" else rec.get("observe")
        if not target or target in infra:
            continue
        if cid in STATEFUL_EXCLUDED_CONTRACTS and target in stateful:
            continue
        dynamic_pairs.add((cid, target))
        state = rec.get("state")
        dyn_counts[state or "UNKNOWN"] += 1
        if isinstance(rec.get("microres_r"), (int, float)):
            microres_values.append(rec["microres_r"])
        if state != "MEASURED" or not rec.get("effect_verified"):
            continue        # 缺测/未生效不定罪（supported 已计入）
        key = (cid, target)
        if ft == "pod-kill":
            breach = bool(rec.get("recovery_time_breach")
                          or rec.get("recovery_timeout"))
            if breach:
                verdicts[key] = {
                    "state": "VIOLATED", "kind": "dynamic", "trigger": ft,
                    "summary": (f"pod-kill recovery breached on {target} "
                                f"(recovery_s={rec.get('recovery_s')}, "
                                f"timeout={rec.get('recovery_timeout')})")}
            elif meta.get("compliant_on_measured_no_breach"):
                verdicts[key] = {
                    "state": "COMPLIANT", "kind": "dynamic", "trigger": ft,
                    "summary": (f"pod-kill recovery within SLO on {target} "
                                f"(recovery_s={rec.get('recovery_s')})")}
        else:
            ob = rec.get("slo_breach_observe") or {}
            if ob.get("error_rate_breach") or ob.get("p99_breach"):
                verdicts[key] = {
                    "state": "VIOLATED", "kind": "dynamic", "trigger": ft,
                    "summary": (f"{ft} on {rec.get('service')} breached entry "
                                f"{target} SLO (err={ob.get('error_rate_breach')}, "
                                f"p99={ob.get('p99_breach')})")}
            # 无 breach 不判 COMPLIANT（单依赖测试，映射表披露）

    # ── 静态判定（动态判定优先；静态仅补位无动态测量的对；同对只出一条）──
    # 映射表语义：pod-kill 恢复时长=RES-004 oracle 原口径测量，其判定
    # （V/C）是权威证据；探针 FAIL 只是部分静态证据，不得推翻已测得的
    # 动态 COMPLIANT（与下方静态 COMPLIANT 分支“不覆盖动态判定”对称）。
    by_contract: dict[str, list[str]] = defaultdict(list)
    for name, meta in controls_meta.items():
        by_contract[meta["contract_id"]].append(name)
    for cid, target in sorted(static_pairs):
        key = (cid, target)
        if key in verdicts:
            continue        # 运行期测量优先（无论 V/C），静态只补位
        names = by_contract.get(cid, [])
        fails = [n for n in names if idx.get((n, target)) == "FAIL"]
        if fails:
            verdicts[key] = {
                "state": "VIOLATED", "kind": "static", "trigger": ",".join(sorted(fails)),
                "summary": f"{cid} static control failed on {target}: {', '.join(sorted(fails))}"}
            continue
        cmeta = contracts_meta.get(cid, {}) or {}
        requires = cmeta.get("compliant_requires") or []
        if requires and all(
                idx.get((n, target)) == "PASS"
                and controls_meta.get(n, {}).get("pass_implies_compliant")
                for n in requires):
            if key not in verdicts:     # 不覆盖动态判定
                verdicts[key] = {
                    "state": "COMPLIANT", "kind": "static",
                    "trigger": ",".join(sorted(requires)),
                    "summary": f"{cid} verified on {target} (static gate)"}

    compliance_findings, runtime_findings, compliant = [], [], []
    for (cid, target), v in sorted(verdicts.items()):
        cmeta = contracts_meta.get(cid, {}) or {}
        finding = {
            "contract_id": cid, "target": target, "state": v["state"],
            "category": "baseline_mapped",
            "severity": cmeta.get("severity", "medium") if v["state"] == "VIOLATED" else "info",
            "trigger_tests": [v["trigger"]], "source": "pipeline-a",
            "summary": v["summary"], "evidence_ids": [],
        }
        if v["state"] == "COMPLIANT":
            compliant.append(finding)
        elif v["kind"] == "dynamic":
            runtime_findings.append(finding)
        else:
            compliance_findings.append(finding)

    supported = sorted(static_pairs | dynamic_pairs)
    return {
        "run_id": dynamic_report.get("run_id"),
        "method": "pipeline-a",
        "system_id": dynamic_report.get("system_id"),
        "mapping_version": mapping.get("version"),
        "compliance_findings": compliance_findings,
        "validated_runtime_findings": runtime_findings,
        "compliant": compliant,
        "unconfirmed_risks": [],
        "baseline_supported": [list(p) for p in supported],
        "audit": {
            "infra_filtered": sorted(infra),
            "stateful_services": sorted(stateful),
            "unmapped_static_controls": dict(sorted(unmapped_controls.items())),
            "dynamic_state_counts": dict(sorted(dyn_counts.items())),
            "static_checks_indexed": len(idx),
            "microres_profiling": {
                "n": len(microres_values),
                "mean_r": (sum(microres_values) / len(microres_values))
                          if microres_values else None,
                "note": "profiling-only; upstream code direction differs from "
                        "paper prose; raw values reported, never used for verdicts",
            },
            "violated": len(compliance_findings) + len(runtime_findings),
            "compliant": len(compliant),
            "supported_pairs": len(supported),
        },
    }


def write_report(report: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "pipeline_a_baseline_report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def run(pipeline_a_report_path: str | Path,
        profile_path: str | Path | None = None,
        mapping_path: str | Path | None = None,
        out_dir: str | Path | None = None) -> dict:
    dyn, static = load_reports(pipeline_a_report_path)
    mapping = load_mapping(mapping_path or DEFAULT_MAPPING)
    if profile_path:
        profile = load_profile(profile_path)
    else:
        pf = find_profile(dyn.get("system_id", ""))
        if pf is None:
            raise FileNotFoundError(
                f"未找到 system_id={dyn.get('system_id')!r} 对应的画像，"
                f"请用 --profile 显式指定")
        profile = load_profile(pf)
    report = adapt(dyn, static, mapping, profile)
    if out_dir is None:
        src = Path(pipeline_a_report_path)
        out_dir = src if src.is_dir() else src.parent
    path = write_report(report, Path(out_dir))
    report["_path"] = str(path)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="pipeline-a → CNAA 契约映射适配器")
    ap.add_argument("--pipeline-a-report", required=True,
                    help="pipeline-a-baseline 的 run 目录或 dynamic_report.json")
    ap.add_argument("--profile", default=None)
    ap.add_argument("--mapping", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    r = run(args.pipeline_a_report, args.profile, args.mapping, args.out)
    a = r["audit"]
    print(f"pipeline-a → CNAA 映射完成: VIOLATED={a['violated']} "
          f"COMPLIANT={a['compliant']} supported_pairs={a['supported_pairs']} "
          f"unmapped_controls={list(a['unmapped_static_controls'])}")
    print(f"-> {r['_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())