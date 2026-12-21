#!/usr/bin/env python3
"""otel-demo-full GT v2 冻结：v1 102 条逐字保留 + 静态扩覆盖 97 条 + RES-004 网格 16 条。

输入（全部独立证据，不读 CNAA run 产物）：
  - runs/gt-otel-static-audit-v2.json（audit_otel_static_v2.py 提议，人工已复核）
  - runs/gt-otel-pod-recovery-<svc>/result.json（verify_otel.py 独立战役，16 服务）
输出：
  - verification/otel_demo_ground_truth_v1_frozen.yaml（v1 归档副本）
  - benchmarks/ground_truth/otel_demo_ground_truth.yaml（v2，顶层裸列表格式不变）
冻结后自动核验：条数/重复对/rationale+verification 齐全/无 CNAA run_id 引用。
"""
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GT = ROOT / "benchmarks/ground_truth/otel_demo_ground_truth.yaml"
ARCHIVE = ROOT / "benchmarks/ground_truth/verification/otel_demo_ground_truth_v1_frozen.yaml"
AUDIT = ROOT / "runs/gt-otel-static-audit-v2.json"
RES004_SERVICES = ["accounting", "ad", "chatbot", "checkout", "currency", "email",
                   "fraud-detection", "frontend-proxy", "payment", "product-catalog",
                   "quote", "recommendation", "shipping", "valkey-cart", "kafka",
                   "astronomy-db"]
DATE = "2026-12-18"


def esc(s):
    return s.replace('"', "'")


def entry_line(cid, target, state, rationale, verification):
    return (f'- {{contract_id: {cid}, target: {target}, expected_state: {state}, '
            f'status: confirmed, rationale: "{esc(rationale)}", '
            f'verification: "{esc(verification)}"}}')


def main():
    v1_text = GT.read_text()
    v1_entries = yaml.safe_load(v1_text)
    assert len(v1_entries) == 102, f"v1 应为 102 条，实际 {len(v1_entries)}"
    existing = {(e["contract_id"], e["target"]) for e in v1_entries}
    shutil.copy(GT, ARCHIVE)

    audit = json.loads(AUDIT.read_text())
    static_lines, skipped = [], []
    for p in audit["proposals"]:
        key = (p["contract_id"], p["target"])
        if p["suggested_state"] == "EXCLUDE":
            skipped.append(f"{key}: {p['rationale']}")
            continue
        if key in existing:
            continue  # v1 已冻结条目不重复不覆盖
        rat = p["rationale"]
        if p["contract_id"] in ("ARCH-002", "ARCH-008") and p["suggested_state"] == "VIOLATED":
            issues = p["evidence"].get("issues") or []
            rat = f"{len(issues)} 项问题: " + "; ".join(issues[:4])
            if len(issues) > 4:
                rat += f" 等（完整清单见审计产物）"
        static_lines.append(entry_line(
            p["contract_id"], p["target"], p["suggested_state"], rat[:300],
            f"独立审计 audit_otel_static_v2.py, runs/gt-otel-static-audit-v2.json, {DATE}"))

    dyn_lines, missing = [], []
    for svc in RES004_SERVICES:
        f = ROOT / f"runs/gt-otel-pod-recovery-{svc}/result.json"
        if not f.exists():
            missing.append(svc)
            continue
        r = json.loads(f.read_text())
        rec, th = r.get("recovery_s"), r.get("recovery_time_s_max", 60)
        delta = r.get("delta_locust")
        dstr = f"删除窗 locust err 增量 {delta*100:.1f}% 属单副本 SPOF 范畴（ARCH-006）" \
            if delta is not None else "删除窗 locust 增量未测"
        if rec is None:
            state = "VIOLATED"
            rat = f"删唯一 pod 后 240s 观察窗内新 pod 仍未 Ready（> {th}s SLO 数倍），恢复失败；{dstr}"
        elif rec > th:
            state = "VIOLATED"
            rat = f"删唯一 pod 后新 pod Ready {rec:.1f}s > {th}s SLO；{dstr}"
        else:
            state = "COMPLIANT"
            probe_note = "" if svc in ("frontend", "cart") else ""
            rat = f"删唯一 pod 后新 pod Ready {rec:.1f}s < {th}s SLO；{dstr}"
        dyn_lines.append(entry_line(
            "RES-004", svc, state, rat,
            f"独立 harness pod-recovery, runs/gt-otel-pod-recovery-{svc}/result.json, {DATE}"))
    if missing:
        print(f"ABORT: 缺少战役结果: {missing}")
        sys.exit(1)

    header = f"""# otel-demo-full（Astronomy Shop 完整版）冻结 Ground Truth v2
# 冻结日期：{DATE}（v1 102 条逐字保留 + 静态扩覆盖 {len(static_lines)} 条 + RES-004 网格 {len(dyn_lines)} 条）
#
# v2 扩覆盖方法论（反循环论证约束与 v1 完全一致）：
#   1) 范围按契约×工作负载网格系统性补全，非按 CNAA 声称挑选：
#      ARCH-002/ARCH-008（requires=[]）× 全部 30 工作负载 + namespace；
#      DEP-004 × 全部 28 个有 manifest 的 Deployment；
#      DEP-001/OBS-003/SCA-001/SCA-002/ARCH-006 补 v1 缺口目标。
#   2) 静态证据：audit_otel_static_v2.py（独立 kubectl/Prometheus/metrics-server，
#      不 import CNAA 模块），产物 runs/gt-otel-static-audit-v2.json。
#      ARCH-008 峰值利用率用 kubectl top 6 轮×15s 采样最大值近似（Prometheus 无
#      cadvisor 序列；方法学局限已记录，缺测且无其他 issue 的对不定罪）。
#   3) 动态证据：verify_otel.py pod-recovery 独立战役（runs/gt-otel-res004-campaign.sh，
#      16 服务，阈值唯一来源 = 冻结 SLO recovery_time_s_max=60）。
#      stateful 服务（astronomy-db/kafka/valkey-cart）pod 删除属恢复场景：
#      astronomy-db 空数据目录自动重跑 postgresql-init configMap 重建 schema，
#      kafka topic 自动创建，valkey 购物车数据本就易失；业务服务先行、stateful 压轴。
#   4) 口径澄清：chatbot 虽列画像 infra_services，实为无状态 serving 工作负载，
#      按契约适用性语义参与 SCA-001/DEP-001/SCA-002/ARCH-002 等判定；
#      load-generator 维持 v1 NA（流量源非 serving 工作负载，冻结不回改）。
#      OBS-003/chatbot 零流量致 RED 缺失不可归因，缺测不定罪，不入 GT。
#   5) verification 字段只写独立复现指令/审计产物路径，不引用 CNAA run_id。
#
# ===== v1 冻结条目（102 条，逐字保留，含 v1 头部方法论与环境维护记录见归档副本）=====
# 归档：benchmarks/ground_truth/verification/otel_demo_ground_truth_v1_frozen.yaml
"""
    v1_body = "\n".join(ln for ln in v1_text.splitlines() if ln.startswith("- "))
    out = (header + v1_body + "\n\n# ===== v2 静态扩覆盖 =====\n"
           + "\n".join(static_lines)
           + "\n\n# ===== v2 动态：RES-004 全服务网格 =====\n"
           + "\n".join(dyn_lines) + "\n")
    GT.write_text(out)

    # 冻结核验
    entries = yaml.safe_load(GT.read_text())
    pairs = [(e["contract_id"], e["target"]) for e in entries]
    assert len(pairs) == len(set(pairs)), "存在重复对"
    assert all(e.get("rationale") and e.get("verification") for e in entries)
    assert not any(re.search(r"(otel-full|live-agent|full-e2e|dynamic-e2e)-\d+",
                             e["verification"]) for e in entries), "verification 引用 CNAA run_id"
    from collections import Counter
    print(f"GT v2 冻结完成: {len(entries)} 条", dict(Counter(e["expected_state"] for e in entries)))
    print(f"新增: 静态 {len(static_lines)} + 动态 {len(dyn_lines)}")
    print("排除（缺测不定罪）:", skipped)
    sys.path.insert(0, str(ROOT))
    from evaluation.metrics.detection_metrics import load_ground_truth
    assert len(load_ground_truth(GT)) == len(entries), "load_ground_truth 解析不一致"
    print("load_ground_truth 解析 OK；v1 归档:", ARCHIVE.name)


if __name__ == "__main__":
    main()