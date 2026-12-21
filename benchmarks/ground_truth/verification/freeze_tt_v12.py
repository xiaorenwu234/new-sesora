#!/usr/bin/env python3
"""train-ticket GT v1.2 冻结：ARCH-006 跨系统语义对齐修正。

输入（全部独立证据，不 import CNAA 模块、不读 CNAA run 产物）：
  - runs/gt-tt-arch006-audit.json（audit_tt_arch006.py 全量重判提议）
修正语义：契约 hypothesis "critical or dominating dependencies" 的
critical（P0）子句——boutique/otel GT 对业务关键单副本判 V，v1 审计
仅实现份额子句致 tt P0 单副本误判 C；与 ARCH-011 v1.1 对齐同类。
全量重判（11 条 C→V，含 CNAA 未声称的 admin-order/wait-order），
非选择性修正；其余条目逐字保留。
用法：python freeze_tt_v12.py          # 只打印复核摘要
      python freeze_tt_v12.py --confirm # 复核通过后写入 GT
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GT = ROOT / "benchmarks/ground_truth/train_ticket_ground_truth.yaml"
AUDIT = ROOT / "runs/gt-tt-arch006-audit.json"
DATE = "2026-12-19"

HEADER = """# train-ticket 冻结 Ground Truth v1.2
# 冻结日期：2026-12-19（v1.1 468 条，其中 ARCH-006 语义修正 11 条 C→V）
#
# v1.2 变更（audit_tt_arch006.py 独立审计，runs/gt-tt-arch006-audit.json）：
#   ARCH-006 critical（P0）子句对齐 ×11：契约 hypothesis 为 "critical or
#   dominating dependencies"，boutique/otel GT 对业务关键单副本服务判 V，
#   v1 审计仅实现 dominator 份额子句，致 tt P0 单副本误判 C。按同一语义
#   全量重判（kubectl deploy replicas + 画像 critical_services 独立采集），
#   含 CNAA 未声称的 ts-admin-order-service/ts-wait-order-service，非选择性
#   修正。既有份额子句 V（5 条）与其余全部裁决一律不改。
#   下方 v1.1/v1 头部与全部条目原样保留（历史记录，被修正条目以 v1.2 为准）。
#
"""


def esc(s):
    return s.replace('"', "'")


def main():
    confirm = "--confirm" in sys.argv
    text = GT.read_text()
    entries = yaml.safe_load(text)
    audit = json.loads(AUDIT.read_text())
    corrections = {(p["contract_id"], p["target"]): p for p in audit["proposals"]}
    lines = text.splitlines()
    changed = []
    for i, ln in enumerate(lines):
        m = re.match(r"- \{contract_id: (\S+), target: (\S+), expected_state: (\S+),", ln)
        if not m:
            continue
        key = (m.group(1), m.group(2).rstrip(","))
        p = corrections.get(key)
        if not p or m.group(3).rstrip(",") == p["suggested_state"]:
            continue
        verif = (f"独立语义对齐审计 audit_tt_arch006.py（kubectl replicas/画像 P0），"
                 f"runs/gt-tt-arch006-audit.json, {DATE}")
        lines[i] = (f'- {{contract_id: {p["contract_id"]}, target: {p["target"]}, '
                    f'expected_state: {p["suggested_state"]}, status: confirmed, '
                    f'rationale: "{esc(p["rationale"])}", verification: "{esc(verif)}"}}')
        changed.append((key, m.group(3), p["suggested_state"]))
    print(f"entries: {len(entries)}, corrections applied: {len(changed)}")
    for key, old, new in changed:
        print(f"  {key[1]}: {old} -> {new}")
    states = Counter(e["expected_state"] for e in entries)
    for _, old, new in changed:
        states[old.rstrip(",")] -= 1
        states[new] += 1
    print(f"total: {len(entries)} states: {dict(states)}")
    if not confirm:
        print("dry-run（--confirm 写入）")
        return
    GT.write_text(HEADER + "\n".join(lines) + "\n")
    check = yaml.safe_load(GT.read_text())
    assert len(check) == len(entries), (len(check), len(entries))
    got = {(e["contract_id"], e["target"]): e["expected_state"] for e in check}
    for (cid, tgt), p in corrections.items():
        assert got[(cid, tgt)] == p["suggested_state"], (cid, tgt, got[(cid, tgt)])
    print(f"written {GT} ({len(check)} entries, parse OK, corrections verified)")


if __name__ == "__main__":
    main()