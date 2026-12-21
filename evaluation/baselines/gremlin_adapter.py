"""evaluation/baselines/gremlin_adapter.py
============================================================
CNAA 侧**显式映射适配器**（冻结、可审计）：把 gremlin-reliability-score
原生 `report.json`（服务×类别×测试状态 + 0-100 评分）解释成 CNAA 质量契约
判定，输出与 detection_metrics.py 直接同构的 `gremlin_baseline_report.json`。
模式对齐 static_combo_adapter.py（static-combo 分支）。

解耦边界：
- gremlin 复现本体完全不知道 CNAA 契约/画像的存在，只产出官方口径评分；
- 本适配器是**唯一**解释层，读取三份输入：
    1) report.json            —— gremlin 原生输出（只读消费，分数不参与判定）
    2) gremlin_mapping.yaml   —— 测试键 → contract_id + COMPLIANT 门控（冻结映射表）
    3) benchmarks/systems/<sys>.yaml —— CNAA 画像（过滤 infra/stateful）
- 绝不反向修改 gremlin-reliability-score。

判定语义（每个 (contract_id, target)）：
- 状态归一：VULNERABLE/FAILED → FAIL 信号；CLEAR/PASSED → PASS 信号；
  EXPIRED/NOT_RUN/ATTEMPTED → 无信号（过期证据不可定罪亦不可证合规，
  未跑/未跑完属证据缺失，绝不判 VIOLATED）；NOT_APPLICABLE → 不在适用范围。
- 任一映射测试 FAIL → VIOLATED；带 violated_requires_all 的复合契约
  （SCA-001：单副本 **且** 无 HPA）须全部必需测试 FAIL 才定罪。
- 无 FAIL 且门控满足 → COMPLIANT：
    compliant_requires     AND 门控：每条均须 PASS 且 pass_implies_compliant=true
    compliant_requires_any OR  门控：任一条 PASS 且 pass_implies_compliant=true
  动态测试 PASSED 一律不进门控（readiness 采样弱于 SLO/业务不变量 Oracle，
  且依赖类测试只覆盖单一依赖）——详见映射表头部"三道闸"。
- 其余 → 未判定（不猜测、不误判合规）。

finding 分区：触发测试含 dynamic → validated_runtime_findings（运行期证据），
否则 → compliance_findings（静态配置证据）。同 (contract, target) 只出一条。

过滤：
- infra_services 全部剔除（不参与业务契约评估）；
- SCA-001 / SCA-003 对 stateful_services 剔除（与 static_combo_adapter 同口径）。

用法（独立运行）:
    python evaluation/baselines/gremlin_adapter.py \
        --gremlin-report <gremlin-reliability-score/runs/xxx 或 .../report.json> \
        [--profile <benchmarks/systems/online_boutique.yaml>] \
        [--mapping evaluation/baselines/gremlin_mapping.yaml] \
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
DEFAULT_MAPPING = Path(__file__).resolve().parent / "gremlin_mapping.yaml"
SYSTEMS_DIR = CNAAS_ROOT / "benchmarks" / "systems"

# 有状态服务不适用（不要求水平扩缩容冗余 / 允许本地持久卷）
STATEFUL_EXCLUDED_CONTRACTS = {"SCA-001", "SCA-003"}

FAIL_STATUSES = {"VULNERABLE", "FAILED"}
PASS_STATUSES = {"CLEAR", "PASSED"}
# EXPIRED/NOT_RUN/ATTEMPTED：无信号但仍在适用范围（applicable=True）
NO_SIGNAL_STATUSES = {"EXPIRED", "NOT_RUN", "ATTEMPTED"}


# ──────────────────────────────────────────────
# 载入辅助
# ──────────────────────────────────────────────

def load_mapping(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_profile(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_gremlin_report(path: str | Path) -> dict:
    """接受 run 目录或直接的 .json 路径。"""
    p = Path(path)
    if p.is_dir():
        f = p / "report.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
        raise FileNotFoundError(f"目录中未找到 report.json：{p}")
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
    for name in (system_id, system_id.replace("-", "_")):
        f = systems_dir / f"{name}.yaml"
        if f.exists():
            return f
    return None


# ──────────────────────────────────────────────
# 核心转换
# ──────────────────────────────────────────────

def _test_key(test: dict) -> str:
    """test_id → 映射键：svc:risk:<check> → risk:<check>；svc:<test> → <test>；
    svc:other:<scenario> → other:<scenario>（底层类型不可恢复，仅入 audit）。"""
    tid = test.get("test_id", "")
    parts = tid.split(":")
    if len(parts) >= 3 and parts[1] in ("risk", "other"):
        return parts[1] + ":" + ":".join(parts[2:])
    if len(parts) == 2:
        return parts[1]
    return tid


def _signal(status: str) -> str | None:
    if status in FAIL_STATUSES:
        return "FAIL"
    if status in PASS_STATUSES:
        return "PASS"
    return None


def adapt(gremlin_report: dict, mapping: dict, profile: dict) -> dict:
    """把 gremlin 原生报告解释成 CNAA 基线报告（detection_metrics 同构）。"""
    tests_meta: dict = mapping.get("tests", {}) or {}
    contracts_meta: dict = mapping.get("contracts", {}) or {}

    # 按契约分组映射测试键
    by_contract: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for key, meta in tests_meta.items():
        cid = meta.get("contract_id")
        if cid:
            by_contract[cid].append((key, meta))

    # 索引：(test_key, service) -> 聚合信号。NOT_APPLICABLE 剔除；
    # 重复键（如 extra scenario 与主测试同名）FAIL 优先，其次 PASS。
    idx: dict[tuple[str, str], dict] = {}
    status_counts: dict[str, int] = defaultdict(int)
    unmapped_keys: set[str] = set()
    for svc in gremlin_report.get("services", []) or []:
        for t in svc.get("tests", []) or []:
            status = t.get("status", "")
            status_counts[status] += 1
            if status == "NOT_APPLICABLE" or not t.get("applicable", True):
                continue
            key = _test_key(t)
            target = t.get("service") or svc.get("service", "")
            if not key or not target:
                continue
            if key not in tests_meta:
                unmapped_keys.add(key)
                continue
            sig = _signal(status)
            prev = idx.get((key, target))
            if prev is None or (sig == "FAIL" and prev["signal"] != "FAIL") \
                    or (sig == "PASS" and prev["signal"] is None):
                idx[(key, target)] = {"signal": sig, "status": status,
                                      "detail": t.get("detail", "")}

    infra = set(profile.get("infra_services", []) or [])
    stateful = set(profile.get("stateful_services", []) or [])

    compliance_findings: list[dict] = []
    validated_runtime_findings: list[dict] = []
    compliant: list[dict] = []
    baseline_supported: list[list[str]] = []

    targets = sorted({tgt for (_key, tgt) in idx})
    for target in targets:
        if target in infra:
            continue
        for contract, tlist in sorted(by_contract.items()):
            if contract in STATEFUL_EXCLUDED_CONTRACTS and target in stateful:
                continue
            # 本 target 至少有一条映射测试在适用范围内（含 NOT_RUN：属基线声明
            # 的适用范围但未跑成，计 supported 让漏检显式计入 Recall 分母）
            present = [(key, meta) for key, meta in tlist if (key, target) in idx]
            if not present:
                continue
            baseline_supported.append([contract, target])
            cmeta = contracts_meta.get(contract, {}) or {}

            fails = [key for key, _ in present
                     if idx[(key, target)]["signal"] == "FAIL"]
            requires_all = cmeta.get("violated_requires_all")
            if requires_all:
                # 复合契约：全部必需测试 FAIL 才定罪；缺信号不猜测
                if not all(k in fails for k in requires_all):
                    fails = []
                else:
                    fails = list(requires_all)
            if fails:
                dynamic = any(tests_meta[k].get("kind") == "dynamic" for k in fails)
                rep = idx[(fails[0], target)]
                finding = {
                    "contract_id": contract,
                    "target": target,
                    "state": "VIOLATED",
                    "category": "baseline_mapped",
                    "severity": cmeta.get("severity", "medium"),
                    "trigger_tests": sorted(fails),
                    "source": "gremlin",
                    "summary": rep["detail"] or f"{contract} violated on {target}",
                    "evidence_ids": [],
                }
                if dynamic:
                    validated_runtime_findings.append(finding)
                else:
                    compliance_findings.append(finding)
                continue

            # COMPLIANT 门控：无 FAIL 且（AND 全 PASS / OR 任一 PASS），
            # 且每条门控测试 pass_implies_compliant=true（动态 PASSED 不进门控）
            def gate_ok(key: str) -> bool:
                return idx.get((key, target), {}).get("signal") == "PASS" \
                    and bool(tests_meta.get(key, {}).get("pass_implies_compliant"))

            requires = cmeta.get("compliant_requires")
            requires_any = cmeta.get("compliant_requires_any")
            gate_tests: list[str] = []
            if requires:
                if all(gate_ok(k) for k in requires):
                    gate_tests = list(requires)
            elif requires_any:
                gate_tests = [k for k in requires_any if gate_ok(k)]
            if gate_tests:
                compliant.append({
                    "contract_id": contract,
                    "target": target,
                    "state": "COMPLIANT",
                    "category": "baseline_mapped",
                    "severity": "info",
                    "trigger_tests": sorted(gate_tests),
                    "source": "gremlin",
                    "summary": f"{contract} verified on {target} "
                               f"(gate: {', '.join(sorted(gate_tests))})",
                    "evidence_ids": [],
                })
            # gate 不满足且无 FAIL → 未判定，不猜测合规

    return {
        "run_id": gremlin_report.get("run_id"),
        "method": "gremlin",
        "system_id": gremlin_report.get("system_id"),
        "mapping_version": mapping.get("version"),
        "compliance_findings": compliance_findings,
        "validated_runtime_findings": validated_runtime_findings,
        "compliant": compliant,
        "unconfirmed_risks": [],
        "baseline_supported": baseline_supported,
        "audit": {
            "infra_filtered": sorted(infra),
            "stateful_services": sorted(stateful),
            "stateful_excluded_contracts": sorted(STATEFUL_EXCLUDED_CONTRACTS),
            "unmapped_test_keys": sorted(unmapped_keys),
            "status_counts": dict(sorted(status_counts.items())),
            "ignored_no_signal": {s: status_counts.get(s, 0)
                                  for s in sorted(NO_SIGNAL_STATUSES)},
            "total_tests_indexed": len(idx),
            "violated": len(compliance_findings) + len(validated_runtime_findings),
            "compliant": len(compliant),
            "supported_pairs": len(baseline_supported),
        },
    }


def write_report(report: dict, out_dir: Path) -> Path:
    """写出 gremlin_baseline_report.json（CNAA cli.py _load_report 的回退名）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "gremlin_baseline_report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────

def run(gremlin_report_path: str | Path,
        profile_path: str | Path | None = None,
        mapping_path: str | Path | None = None,
        out_dir: str | Path | None = None) -> dict:
    gremlin_report = load_gremlin_report(gremlin_report_path)
    mapping = load_mapping(mapping_path or DEFAULT_MAPPING)
    if profile_path:
        profile = load_profile(profile_path)
    else:
        pf = find_profile(gremlin_report.get("system_id", ""))
        if pf is None:
            raise FileNotFoundError(
                f"未找到 system_id={gremlin_report.get('system_id')!r} 对应的画像，"
                f"请用 --profile 显式指定")
        profile = load_profile(pf)
    report = adapt(gremlin_report, mapping, profile)

    if out_dir is None:
        src = Path(gremlin_report_path)
        out_dir = src if src.is_dir() else src.parent
    path = write_report(report, Path(out_dir))
    report["_path"] = str(path)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="gremlin → CNAA 契约映射适配器")
    ap.add_argument("--gremlin-report", required=True,
                    help="gremlin-reliability-score 的 run 目录或 report.json")
    ap.add_argument("--profile", default=None, help="CNAA benchmarks/systems/<sys>.yaml")
    ap.add_argument("--mapping", default=None, help="映射表 YAML（默认同目录）")
    ap.add_argument("--out", default=None, help="输出目录（默认与 gremlin-report 同目录）")
    args = ap.parse_args()
    r = run(args.gremlin_report, args.profile, args.mapping, args.out)
    a = r["audit"]
    print(f"gremlin → CNAA 映射完成: VIOLATED={a['violated']} "
          f"COMPLIANT={a['compliant']} supported_pairs={a['supported_pairs']} "
          f"unmapped_tests={a['unmapped_test_keys']}")
    print(f"-> {r['_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())