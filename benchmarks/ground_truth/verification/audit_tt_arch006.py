#!/usr/bin/env python3
"""train-ticket ARCH-006 语义对齐独立审计（GT v1.2 提议）。

背景：v1 审计（audit_tt_static.py）的 ARCH-006 只实现了 dominator 份额子句
（share>0.1 判关键），漏掉契约 hypothesis "Check availability guarantees of
critical or dominating dependencies" 的 critical（P0 业务关键）子句。
boutique/otel GT 对业务关键单副本服务判 V（boutique frontend/checkout/
productcatalog/recommendation；otel 7 关键服务+frontend-proxy 入口），
CNAA single_point 实现 critical = P0 OR share>0.1 与之一致。tt v1 把
P0 单副本判 C 属跨系统语义不一致（与 ARCH-011 v1.1 对齐同类）。

本脚本独立采集（不 import CNAA 模块、不读 CNAA run 产物）：
  - 画像 critical_services（P0 清单，benchmarks/systems/train_ticket.yaml）
  - kubectl deploy replicas（实时观测）
规则：serving 服务（ts-*，与 v1 审计同范围）且 P0 且 replicas<2 → V。
对 v1/v1.1 既有 ARCH-006 裁决做全量重判提议（含 C→V 语义修正），
不做选择性修正；既有 V（份额子句）不受影响。
用法：python audit_tt_arch006.py   # 产出 runs/gt-tt-arch006-audit.json
"""
import json
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GT = ROOT / "benchmarks/ground_truth/train_ticket_ground_truth.yaml"
PROFILE = ROOT / "benchmarks/systems/train_ticket.yaml"
OUT = ROOT / "runs/gt-tt-arch006-audit.json"
NS = "train-ticket"
MIN_REPLICAS = 2  # 契约 check_params.min_replicas（唯一来源=冻结契约）


def kc(*args):
    return subprocess.run(["kubectl", *args], capture_output=True, text=True,
                          timeout=60, check=True).stdout


def main():
    profile = yaml.safe_load(PROFILE.read_text())
    p0 = set(profile.get("critical_services") or [])
    reps = {}
    for ln in kc("get", "deploy", "-n", NS, "--no-headers",
                 "-o", "custom-columns=N:.metadata.name,R:.spec.replicas").splitlines():
        name, r = ln.split()
        reps[name] = int(r)
    gt = yaml.safe_load(GT.read_text())
    a6 = {e["target"]: e for e in gt if e["contract_id"] == "ARCH-006"}
    proposals = []
    for name in sorted(a6):
        if not name.startswith("ts-"):
            continue  # serving 范围与 v1 审计一致（infra 豁免）
        is_p0 = name in p0
        r = reps.get(name)
        if r is None:
            continue
        suggested = "VIOLATED" if (is_p0 and r < MIN_REPLICAS) else None
        cur = a6[name]["expected_state"]
        if suggested and cur != suggested:
            proposals.append({
                "contract_id": "ARCH-006", "target": name,
                "current_state": cur, "suggested_state": suggested,
                "rationale": (f"P0 业务关键服务单副本 replicas={r}（critical 子句，"
                              f"与 boutique/otel GT 同口径；v1 审计仅实现份额子句）"),
                "evidence": {"p0": is_p0, "replicas": r,
                             "source": "kubectl deploy replicas + 画像 critical_services"},
            })
    out = {"date": "2026-12-19", "p0_count": len(p0),
           "arch006_entries": len(a6), "proposals": proposals}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(f"ARCH-006 entries: {len(a6)}, P0: {len(p0)}")
    print(f"corrections proposed: {len(proposals)}")
    for p in proposals:
        print(f"  {p['target']}: {p['current_state']} -> {p['suggested_state']}")
    print(f"written {OUT}")


if __name__ == "__main__":
    main()