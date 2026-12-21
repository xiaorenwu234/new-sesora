#!/usr/bin/env python3
"""train-ticket GT v1.1 冻结：v1 全量保留 + 独立扩审计新增条目。

输入（全部独立证据，不 import CNAA 模块、不读 CNAA run 产物）：
  - benchmarks/ground_truth/train_ticket_ground_truth.yaml（v1，448 条，原样保留）
  - runs/gt-tt-v11-audit.json（audit_tt_v11.py 提议，人工复核后冻结）
新增语义（跨系统 GT 一致性修正，boutique v6 扩覆盖先例同口径）：
  - ARCH-011 P0 共置子句 ×14：v1 把单副本整体 EXCLUDE 与 boutique/otel GT
    语义不一致（两系统对单副本 P0 共置判 V）；契约 hypothesis 的 P0 共置
    子句不依赖 min_replicas 前提，按同一语义重判入 GT。
  - ARCH-011 副本集中子句扩覆盖 ×2：nacosdb-mysql/tsdb-mysql 多副本同节点。
  - OBS-003 扩覆盖 ×4：stateful infra 无 RED 且无插桩（原生序列仅 k8s
    资源指标，非 RED，已复核 __name__ 清单）。
去重：(contract_id, target) 已在 v1 的条目不重复添加（nacos ARCH-011）。
用法：python freeze_tt_v11.py          # 只打印复核摘要
      python freeze_tt_v11.py --confirm # 复核通过后写入 GT
"""
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GT = ROOT / "benchmarks/ground_truth/train_ticket_ground_truth.yaml"
AUDIT = ROOT / "runs/gt-tt-v11-audit.json"
DATE = "2026-12-19"

HEADER = """# train-ticket 冻结 Ground Truth v1.1
# 冻结日期：2026-12-19（v1 448 条原样保留 + 独立扩审计新增 20 条 = 468）
#
# v1.1 变更（audit_tt_v11.py 独立审计，runs/gt-tt-v11-audit.json）：
#   1) ARCH-011 P0 共置子句 ×14（单副本 P0 服务与其他 P0 共置 dell-52）：
#      v1 单副本整体 EXCLUDE 与 boutique/otel GT 语义不一致，契约 P0 共置
#      子句不依赖 min_replicas 前提，三系统统一语义后重判入 GT。
#   2) ARCH-011 副本集中扩覆盖 ×2：nacosdb-mysql/tsdb-mysql 多副本同节点。
#   3) OBS-003 扩覆盖 ×4：nacos/nacosdb-mysql/rabbitmq/tsdb-mysql 无 RED
#      序列且无 OTel 插桩（原生序列仅 k8s 资源指标非 RED，__name__ 已复核）。
#   既有 448 条裁决一律不改；新增条目证据全部独立采集（kubectl/Prometheus/
#   画像 critical_services），不 import CNAA 模块、不读 CNAA run 产物。
#   下方 v1 头部与全部条目原样保留（历史记录）。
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
    v1_text = GT.read_text()
    v1 = yaml.safe_load(v1_text)
    existing = {(e["contract_id"], e["target"]) for e in v1}
    audit = json.loads(AUDIT.read_text())
    added, skipped = [], []
    for p in audit["proposals"]:
        key = (p["contract_id"], p["target"])
        if p["suggested_state"] not in ("VIOLATED", "COMPLIANT"):
            skipped.append((key, p["suggested_state"]))
            continue
        if key in existing:
            skipped.append((key, "already-in-v1"))
            continue
        verif = (f"独立扩审计 audit_tt_v11.py（kubectl/Prometheus/画像），"
                 f"runs/gt-tt-v11-audit.json, {DATE}")
        added.append(entry_line(p["contract_id"], p["target"],
                                p["suggested_state"], p["rationale"], verif))
        existing.add(key)
    print(f"v1 entries: {len(v1)}")
    print(f"to add: {len(added)}", Counter(
        (a.split('contract_id: ')[1].split(',')[0],
         a.split('expected_state: ')[1].split(',')[0]) for a in added))
    print("skipped:", skipped)
    total = len(v1) + len(added)
    states = Counter(e["expected_state"] for e in v1)
    for a in added:
        states[a.split("expected_state: ")[1].split(",")[0]] += 1
    print(f"total: {total} states: {dict(states)}")
    if not confirm:
        print("dry-run（--confirm 写入）")
        return
    # v1 全文（含方法论头部注释）原样保留，v1.1 说明前置，新增追加尾部
    GT.write_text(HEADER + v1_text.rstrip() + "\n" + "\n".join(added) + "\n")
    check = yaml.safe_load(GT.read_text())
    assert len(check) == total, (len(check), total)
    print(f"written {GT} ({total} entries, parse OK)")


if __name__ == "__main__":
    main()