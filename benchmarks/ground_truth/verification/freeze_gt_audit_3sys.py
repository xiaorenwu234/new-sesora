#!/usr/bin/env python3
"""三系统 GT 审计冻结（静态网格 + 动态战役独立裁决合并）。

输入（全部独立证据，不 import CNAA 评估/实验模块、不读 CNAA run 产物）：
  - runs/gt-static-grid-3sys.json：独立静态审计网格（manifest + live kubectl
    + Prometheus RED + Jaeger 调用图），diff.NEW 为 GT 未覆盖的合规/违约候选。
  - runs/gt-fp-gap-proposals.json：20 个 FP 缺口独立 harness 裁决
   （verify_tt/verify_otel result.json + attribution.json，冻结契约 oracle + SLO）。
  - 各系统现行 GT（原样逐字保留，只追加不修改既有条目）。

冻结规则：
  - 仅追加 suggested_state ∈ {VIOLATED, COMPLIANT} 的独立确证条目；
    PENDING / PENDING_EVIDENCE / INCONCLUSIVE / EXCLUDE / DO_NOT_ADD 一律不入 GT
    （缺测不定罪、证据不足不定罪、CNAA 系统 bug 不定制答案册）。
  - 按 (contract_id, target) 去重：既有条目一律不改（含 REVIEW 边界保留原判）。
  - 既有条目原文保留于新版头部之下（历史记录），新增条目附独立证据 rationale
    + verification。

用法：python freeze_gt_audit_3sys.py            # dry-run 打印复核摘要
      python freeze_gt_audit_3sys.py --confirm  # 复核通过后写入三系统 GT
"""
import json
import sys
import time
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GRID = ROOT / "runs/gt-static-grid-3sys.json"
PROPOSALS = ROOT / "runs/gt-fp-gap-proposals.json"
DATE = "2026-12-20"
ADD_STATES = {"VIOLATED", "COMPLIANT"}

SYSTEMS = {
    "boutique": {
        "gt": ROOT / "benchmarks/ground_truth/boutique_ground_truth.yaml",
        "version": "v11", "prev": "v10",
    },
    "otel": {
        "gt": ROOT / "benchmarks/ground_truth/otel_demo_ground_truth.yaml",
        "version": "v3", "prev": "v2",
    },
    "tt": {
        "gt": ROOT / "benchmarks/ground_truth/train_ticket_ground_truth.yaml",
        "version": "v1.3", "prev": "v1.2",
    },
}

STATIC_VERIF = ("独立静态审计网格 audit_static_grid_3sys.py（manifest + live kubectl "
                "+ Prometheus RED + Jaeger 调用图）, runs/gt-static-grid-3sys.json, " + DATE)


def dyn_verif(ev):
    rd = ev.get("result_dir", "")
    return (f"独立 harness verify_tt/verify_otel + 冻结契约 oracle 裁决 "
            f"gt_fp_gap_adjudicate.py, runs/{rd}/result.json, {DATE}")


def esc(s):
    return str(s).replace('"', "'").replace("\n", " ")


def entry_line(cid, target, state, rationale, verification):
    return (f'- {{contract_id: {cid}, target: {target}, expected_state: {state}, '
            f'status: confirmed, rationale: "{esc(rationale)}", '
            f'verification: "{esc(verification)}"}}')


def collect_additions(sys_):
    """返回 [(cid, target, state, rationale, verification)]，已按来源去重。"""
    grid = json.loads(GRID.read_text())["systems"][sys_]
    adds, seen = [], set()
    for e in grid["diff"].get("NEW", []):
        st = e.get("suggested_state")
        if st not in ADD_STATES:
            continue
        key = (e["contract_id"], e["target"])
        if key in seen:
            continue
        seen.add(key)
        adds.append((e["contract_id"], e["target"], st,
                     e.get("rationale", ""), STATIC_VERIF))
    if PROPOSALS.exists():
        props = json.loads(PROPOSALS.read_text()).get("proposals", [])
        for p in props:
            if p.get("system") != sys_:
                continue
            st = p.get("suggested_state")
            if st not in ADD_STATES:
                continue
            key = (p["contract_id"], p["target"])
            if key in seen:
                continue
            seen.add(key)
            adds.append((p["contract_id"], p["target"], st,
                         p.get("rationale", ""), dyn_verif(p.get("evidence", {}))))
    return adds


def main():
    confirm = "--confirm" in sys.argv
    grand = {}
    for sys_, cfg in SYSTEMS.items():
        gt_path = cfg["gt"]
        old_text = gt_path.read_text()
        old = yaml.safe_load(old_text)
        existing = {(e["contract_id"], e["target"]) for e in old}
        adds = collect_additions(sys_)
        # 去掉 GT 已覆盖的对（既有条目一律不改）
        adds = [a for a in adds if (a[0], a[1]) not in existing]
        states = Counter(e["expected_state"] for e in old)
        for a in adds:
            states[a[2]] += 1
        total = len(old) + len(adds)
        print(f"=== {sys_} {cfg['prev']}->{cfg['version']}: "
              f"{len(old)} + {len(adds)} = {total}  states={dict(states)}")
        ac = Counter((a[0], a[2]) for a in adds)
        for (cid, st), n in sorted(ac.items()):
            print(f"    + {cid} {st} x{n}")
        grand[sys_] = (cfg, old_text, adds, total)

    if not confirm:
        print("\ndry-run（--confirm 写入三系统 GT）")
        return

    for sys_, (cfg, old_text, adds, total) in grand.items():
        if not adds:
            print(f"{sys_}: 无新增，跳过写入")
            continue
        header = (f"# {sys_} 冻结 Ground Truth {cfg['version']}\n"
                  f"# 冻结日期：{DATE}（{cfg['prev']} {total - len(adds)} 条原样保留 "
                  f"+ 独立审计扩覆盖 {len(adds)} 条 = {total}）\n"
                  f"# 扩覆盖来源：独立静态审计网格 audit_static_grid_3sys.py "
                  f"+ 动态 FP 缺口独立 harness 裁决 gt_fp_gap_adjudicate.py。\n"
                  f"# 仅追加独立确证 V/C；缺测/证据不足/CNAA 系统 bug 一律不入 GT。\n"
                  f"# 下方 {cfg['prev']} 头部与全部条目原样保留（历史记录）。\n#\n")
        lines = [entry_line(*a) for a in adds]
        cfg["gt"].write_text(header + old_text.rstrip() + "\n" + "\n".join(lines) + "\n")
        check = yaml.safe_load(cfg["gt"].read_text())
        assert len(check) == total, (sys_, len(check), total)
        keys = Counter((e["contract_id"], e["target"]) for e in check)
        assert all(c == 1 for c in keys.values()), (sys_, "duplicate pairs")
        valid = {"contract_id", "expected_state", "rationale", "status", "target", "verification"}
        assert all(set(e) <= valid for e in check), (sys_, "malformed keys")
        print(f"written {cfg['gt'].name} ({total} entries, parse OK, no dup)")


if __name__ == "__main__":
    main()