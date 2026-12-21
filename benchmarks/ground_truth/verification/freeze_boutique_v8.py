#!/usr/bin/env python3
"""online-boutique GT v8 冻结：ARCH-008 全网格扩覆盖。

输入（全部独立证据，不 import CNAA 模块、不读 CNAA run 产物）：
  - benchmarks/ground_truth/boutique_ground_truth.yaml（v7，91 条，原样保留）
  - runs/gt-boutique-arch008-audit.json（audit_boutique_arch008.py 提议）
动机：v7 无 ARCH-008 裁决（覆盖缺口）；tt/otel GT 均有 ARCH-008 网格。
修复 F（container_usage metrics-server 兜底）使 CNAA 首次产出 ARCH-008
判定，按同一契约语义（waste_ratio=0.3/limit_ratio=0.7）独立补齐网格。
证据：kubectl deploy/sts requests/limits + kubectl top --containers
6 轮×15s 峰值（pod→owner 归一，防同名容器跨服务污染），loadgenerator
常驻流量保证非空闲窗。与 boutique v6 扩覆盖先例同口径。
用法：python freeze_boutique_v8.py          # 只打印复核摘要
      python freeze_boutique_v8.py --confirm # 复核通过后写入 GT
"""
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GT = ROOT / "benchmarks/ground_truth/boutique_ground_truth.yaml"
AUDIT = ROOT / "runs/gt-boutique-arch008-audit.json"
DATE = "2026-12-20"

HEADER = """# online-boutique 冻结 Ground Truth v8
# 冻结日期：2026-12-20（v7 91 条原样保留 + ARCH-008 独立全网格扩覆盖 12 条 = 103）
#
# v8 变更（audit_boutique_arch008.py 独立审计，runs/gt-boutique-arch008-audit.json）：
#   ARCH-008 扩覆盖 ×12（全部 VIOLATED）：v7 无 ARCH-008 裁决属覆盖缺口，
#   tt/otel GT 均有该网格；契约 check_params waste_ratio=0.3/limit_ratio=0.7
#   唯一来源。证据独立采集（kubectl requests/limits + kubectl top --containers
#   6 轮×15s 峰值，pod→owner 归一防同名容器跨服务污染），loadgenerator 常驻
#   流量保证非空闲窗。与 v6 扩覆盖先例同口径；既有 91 条裁决一律不改。
#   下方 v7 头部与全部条目原样保留（历史记录）。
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
    v7_text = GT.read_text()
    v7 = yaml.safe_load(v7_text)
    existing = {(e["contract_id"], e["target"]) for e in v7}
    audit = json.loads(AUDIT.read_text())
    added, skipped = [], []
    for p in audit["proposals"]:
        key = (p["contract_id"], p["target"])
        if p["suggested_state"] not in ("VIOLATED", "COMPLIANT"):
            skipped.append((key, p["suggested_state"]))
            continue
        if key in existing:
            skipped.append((key, "already-in-v7"))
            continue
        verif = (f"独立全网格审计 audit_boutique_arch008.py（kubectl requests/top），"
                 f"runs/gt-boutique-arch008-audit.json, {DATE}")
        added.append(entry_line(p["contract_id"], p["target"],
                                p["suggested_state"], p["rationale"], verif))
        existing.add(key)
    print(f"v7 entries: {len(v7)}")
    print(f"to add: {len(added)}", Counter(
        (a.split('contract_id: ')[1].split(',')[0],
         a.split('expected_state: ')[1].split(',')[0]) for a in added))
    print("skipped:", skipped)
    total = len(v7) + len(added)
    states = Counter(e["expected_state"] for e in v7)
    for a in added:
        states[a.split("expected_state: ")[1].split(",")[0]] += 1
    print(f"total: {total} states: {dict(states)}")
    if not confirm:
        print("dry-run（--confirm 写入）")
        return
    GT.write_text(HEADER + v7_text.rstrip() + "\n" + "\n".join(added) + "\n")
    check = yaml.safe_load(GT.read_text())
    assert len(check) == total, (len(check), total)
    print(f"written {GT} ({total} entries, parse OK)")


if __name__ == "__main__":
    main()