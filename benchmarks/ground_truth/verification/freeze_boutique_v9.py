#!/usr/bin/env python3
"""online-boutique GT v9 冻结：ARCH-002 全网格扩覆盖。

输入（全部独立证据，不 import CNAA 模块、不读 CNAA run 产物）：
  - benchmarks/ground_truth/boutique_ground_truth.yaml（v8，103 条，原样保留）
  - runs/gt-boutique-arch002-audit.json（audit_boutique_arch002.py 提议）
动机：v8 的 ARCH-002 仅 namespace 级裁决（覆盖缺口）；tt/otel GT 均有
ARCH-002 全工作负载网格。按同一契约语义（探针/资源遍历全部容器含 init、
securityContext 仅显式不安全值定罪、hostPath）独立补齐 boutique 网格。
与 boutique v6/v8 扩覆盖先例同口径；既有 103 条裁决一律不改。
用法：python freeze_boutique_v9.py          # 只打印复核摘要
      python freeze_boutique_v9.py --confirm # 复核通过后写入 GT
"""
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GT = ROOT / "benchmarks/ground_truth/boutique_ground_truth.yaml"
AUDIT = ROOT / "runs/gt-boutique-arch002-audit.json"
DATE = "2026-12-20"

HEADER = """# online-boutique 冻结 Ground Truth v9
# 冻结日期：2026-12-20（v8 103 条原样保留 + ARCH-002 独立全网格扩覆盖 12 条 = 115）
#
# v9 变更（audit_boutique_arch002.py 独立审计，runs/gt-boutique-arch002-audit.json）：
#   ARCH-002 扩覆盖 ×12（loadgenerator V，其余 11 C）：v8 的 ARCH-002 仅
#   namespace 级裁决属覆盖缺口，tt/otel GT 均有全工作负载网格；审计语义与
#   audit_tt_static.py arch002 完全一致（探针/资源遍历全部容器含 init/sidecar、
#   securityContext 仅显式不安全值定罪、hostPath）。证据独立采集（kubectl
#   deploy/sts 全容器配置）。loadgenerator 6 项问题：main/frontend-check 缺
#   readiness/liveness 探针、frontend-check 缺 requests/limits。
#   与 v6/v8 扩覆盖先例同口径；既有 103 条裁决一律不改。
#   下方 v8 头部与全部条目原样保留（历史记录）。
#
"""


def esc(s):
    return s.replace('"', "'")


def entry_line(cid, target, state, rationale, verification):
    return (f'- {{contract_id: {cid}, target: {target}, expected_state: {state}, '
            f'status: confirmed, rationale: "{esc(rationale)}", '
            f'verification: "{esc(verification)}"}}')


def main():
    confirm = "--confirm" in sys.argv
    v8_text = GT.read_text()
    v8 = yaml.safe_load(v8_text)
    existing = {(e["contract_id"], e["target"]) for e in v8}
    audit = json.loads(AUDIT.read_text())
    added, skipped = [], []
    for p in audit["proposals"]:
        key = (p["contract_id"], p["target"])
        if p["suggested_state"] not in ("VIOLATED", "COMPLIANT"):
            skipped.append((key, p["suggested_state"]))
            continue
        if key in existing:
            skipped.append((key, "already-in-v8"))
            continue
        verif = (f"独立全网格审计 audit_boutique_arch002.py（kubectl 全容器配置），"
                 f"runs/gt-boutique-arch002-audit.json, {DATE}")
        added.append(entry_line(p["contract_id"], p["target"],
                                p["suggested_state"], p["rationale"], verif))
        existing.add(key)
    print(f"v8 entries: {len(v8)}")
    print(f"to add: {len(added)}", Counter(
        (a.split('contract_id: ')[1].split(',')[0],
         a.split('expected_state: ')[1].split(',')[0]) for a in added))
    print("skipped:", skipped)
    total = len(v8) + len(added)
    states = Counter(e["expected_state"] for e in v8)
    for a in added:
        states[a.split("expected_state: ")[1].split(",")[0]] += 1
    print(f"total: {total} states: {dict(states)}")
    if not confirm:
        print("dry-run（--confirm 写入）")
        return
    GT.write_text(HEADER + v8_text.rstrip() + "\n" + "\n".join(added) + "\n")
    check = yaml.safe_load(GT.read_text())
    assert len(check) == total, (len(check), total)
    print(f"written {GT} ({total} entries, parse OK)")


if __name__ == "__main__":
    main()