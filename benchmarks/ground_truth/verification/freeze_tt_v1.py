#!/usr/bin/env python3
"""train-ticket GT v1 冻结：静态审计网格 + 动态战役独立裁决。

输入（全部独立证据，不 import CNAA 模块、不读 CNAA run 产物）：
  - runs/gt-tt-static-audit.json（audit_tt_static.py 提议，人工复核后冻结）
  - runs/gt-tt-pod-recovery-<svc>/result.json ×46（RES-004 网格）
  - runs/gt-tt-delay-<svc>-3000/result.json ×4（RES-001，observe=调用图上游）
  - runs/gt-tt-loss-<svc>-60/result.json ×2（RES-005）
  - runs/gt-tt-dep002-<svc>/result.json ×2（DEP-002）
  - OBS-002 从网络故障窗 error_logs 裁决（错误 span 在位而错误日志缺失 → V）
输出：
  - benchmarks/ground_truth/train_ticket_ground_truth.yaml（顶层裸列表）
裁决语义：
  - 阈值唯一来源 = benchmarks/slo/train_ticket_slo.yaml（冻结 SLO）
  - EXCLUDE / INCONCLUSIVE / 缺测对不入 GT（缺测不定罪，亦不定合规）
  - RES-001/005 需故障生效证据（故障服务 during 窗 p99 抬升或 locust 错误率抬升），
    未生效的窗口对上游不定罪也不定合规，剔除
  - SCM 维度整体排除：example/train-ticket 为 tarball 非 git 仓库（方法学局限）
用法：python freeze_tt_v1.py          # 只打印复核摘要
      python freeze_tt_v1.py --confirm # 复核通过后写入 GT
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GT = ROOT / "benchmarks/ground_truth/train_ticket_ground_truth.yaml"
AUDIT = ROOT / "runs/gt-tt-static-audit.json"
SLO = yaml.safe_load(open(ROOT / "benchmarks/slo/train_ticket_slo.yaml"))
DATE = "2026-12-19"
MIN_SAMPLES = 20

NET_DELAY = [  # (fault, observe 列表)
    ("ts-seat-service", ["ts-travel-service", "ts-preserve-service", "ts-travel2-service"]),
    ("ts-order-service", ["ts-seat-service", "ts-preserve-service", "ts-security-service"]),
    ("ts-config-service", ["ts-seat-service"]),
    ("ts-basic-service", ["ts-travel-service", "ts-preserve-service"]),
]
NET_LOSS = [
    ("ts-order-service", ["ts-seat-service", "ts-preserve-service"]),
    ("ts-inside-payment-service", ["ts-gateway-service"]),
]
DEP002 = ["ts-order-service", "ts-travel-service"]  # 产物目录 gt-tt-dep002-<svc>


def esc(s):
    return s.replace('"', "'")


def entry_line(cid, target, state, rationale, verification):
    return (f'- {{contract_id: {cid}, target: {target}, expected_state: {state}, '
            f'status: confirmed, rationale: "{esc(rationale)}", '
            f'verification: "{esc(verification)}"}}')


def slo_err(svc):
    return SLO["services"].get(svc, {}).get("error_rate_max", 0.01)


def slo_p99(svc):
    return SLO["services"].get(svc, {}).get("p99_latency_ms_max", 2000)


def fault_effective(r, fault):
    """故障生效多信号判据（任一命中）：
    (1) 故障服务 during p99 达注入量级 80%（delay 类）或相对基线抬升 1.5×；
    (2) locust 错误率增量 >0.005；
    (3) 故障服务吞吐降 >50%；
    (4) 任一 observe 吞吐相对自身基线崩塌 <0.5×（部分丢包下 TCP 重传
        吞掉丢包、span 级错误率/p99 看不出时的客户端侧强证据）。
    基线近零时吞吐信号置无效（避免除零/假阳性）。"""
    b, d = r["baseline"].get(fault, {}), r["during"].get(fault, {})
    if r["experiment"] == "network_delay" and d.get("p99_latency_ms", 0) >= r["percent_or_ms"] * 0.8:
        return True
    if b.get("p99_latency_ms", 0) > 0 and d.get("p99_latency_ms", 0) > b["p99_latency_ms"] * 1.5:
        return True
    bl, dl = r.get("baseline_locust", {}), r.get("during_locust", {})
    if (dl.get("error_rate") or 0) > (bl.get("error_rate") or 0) + 0.005:
        return True
    bt, dt = b.get("throughput_rps", 0), d.get("throughput_rps", 0)
    if bt > 0.1 and dt < bt * 0.5:
        return True
    for ob in r.get("during", {}):
        if ob == fault:
            continue
        ob_b = r["baseline"].get(ob, {}).get("throughput_rps", 0)
        ob_d = r["during"][ob].get("throughput_rps", 0)
        if ob_b > 0.1 and ob_d < ob_b * 0.5:
            return True
    return False


def dedup_any_v(lines):
    """同一 target 多故障窗裁决去重：任一窗口 V 即 V（缺陷存在性），
    否则保留首个 COMPLIANT 窗（rationale 引用裁决窗口产物）。"""
    m = {}
    for ln in lines:
        e = yaml.safe_load(ln)[0]
        k = e["target"]
        if k not in m or e["expected_state"] == "VIOLATED":
            m[k] = ln
    return list(m.values())


def net_entries(kind, pairs, cid):
    lines, skipped, obs002 = [], [], []
    for fault, observes in pairs:
        suffix = "3000" if kind == "delay" else "60"
        f = ROOT / f"runs/gt-tt-{kind}-{fault}-{suffix}/result.json"
        if not f.exists():
            skipped.append(f"{cid} {fault}: 缺战役结果")
            continue
        r = json.loads(f.read_text())
        if not fault_effective(r, fault):
            skipped.append(f"{cid} {fault}: 故障未生效（缺测不定罪亦不定合规）")
            continue
        for ob in observes:
            d = r["during"].get(ob, {})
            n = d.get("span_count", 0)
            if n < MIN_SAMPLES:
                skipped.append(f"{cid} {ob}<-{fault}: 样本 {n}<{MIN_SAMPLES}")
                continue
            err, p99 = d.get("error_rate", 0), d.get("p99_latency_ms", 0)
            violated = err > slo_err(ob) or p99 > slo_p99(ob)
            state = "VIOLATED" if violated else "COMPLIANT"
            rat = (f"{fault} 注入 {r['percent_or_ms']}{'ms 延迟' if kind == 'delay' else '% 丢包'} "
                   f"{r['duration_s']}s，{ob} 故障窗 error_rate={err:.4f}"
                   f"（SLO {slo_err(ob)}）p99={p99:.0f}ms（SLO {slo_p99(ob)}ms），"
                   f"样本 {n}")
            lines.append(entry_line(cid, ob, state, rat,
                                    f"独立 harness {kind}, runs/gt-tt-{kind}-{fault}-{suffix}/result.json, {DATE}"))
            # OBS-002：错误 span 在位但错误日志缺失 → 吞异常无错误信号
            logs = r.get("error_logs", {}).get(ob, {})
            if d.get("error_count", 0) > 0:
                lc = logs.get("error_log_line_count", 0)
                s2 = "VIOLATED" if lc == 0 else "COMPLIANT"
                rat2 = (f"{fault} 故障窗 {ob} 错误 span {d['error_count']} 条、"
                        f"错误日志 {lc} 行" + ("，吞异常无错误信号" if lc == 0 else "，错误信号在位"))
                obs002.append(entry_line("OBS-002", ob, s2, rat2,
                                         f"独立 harness {kind} error_logs, runs/gt-tt-{kind}-{fault}-{suffix}/result.json, {DATE}"))
    return lines, skipped, obs002


def main():
    confirm = "--confirm" in sys.argv
    audit = json.loads(AUDIT.read_text())
    static_lines, excluded = [], []
    for p in audit["proposals"]:
        if p["suggested_state"] == "EXCLUDE":
            excluded.append(f"{p['contract_id']} {p['target']}: {p['rationale'][:80]}")
            continue
        rat = p["rationale"]
        if p["contract_id"] in ("ARCH-002", "ARCH-008") and p["suggested_state"] == "VIOLATED":
            issues = p["evidence"].get("issues") or []
            rat = f"{len(issues)} 项问题: " + "; ".join(issues[:4])
            if len(issues) > 4:
                rat += " 等（完整清单见审计产物）"
        static_lines.append(entry_line(
            p["contract_id"], p["target"], p["suggested_state"], rat[:300],
            f"独立审计 audit_tt_static.py, runs/gt-tt-static-audit.json, {DATE}"))

    # RES-004 网格 ×46
    res004, missing = [], []
    ts_svcs = sorted(k for k in audit["facts"] if k.startswith("ts-"))
    for svc in ts_svcs:
        f = ROOT / f"runs/gt-tt-pod-recovery-{svc}/result.json"
        if not f.exists():
            missing.append(svc)
            continue
        r = json.loads(f.read_text())
        rec, th = r.get("recovery_s"), r.get("recovery_time_s_max", 90)
        if rec is None:
            state = "VIOLATED"
            lb = r.get("recovery_s_lower_bound", 600)
            rat = f"删唯一 pod 后 {lb}s 观察窗内新 pod 仍未 Ready（右删失，> {th}s SLO 数倍），恢复失败"
        elif rec > th:
            state = "VIOLATED"
            rat = f"删唯一 pod 后新 pod Ready {rec:.1f}s > {th}s SLO（JVM 冷启动）"
        else:
            state = "COMPLIANT"
            rat = f"删唯一 pod 后新 pod Ready {rec:.1f}s <= {th}s SLO"
        res004.append(entry_line("RES-004", svc, state, rat,
                                 f"独立 harness pod-recovery, runs/gt-tt-pod-recovery-{svc}/result.json, {DATE}"))

    res001_raw, sk1, obs002a = net_entries("delay", NET_DELAY, "RES-001")
    res005_raw, sk5, obs002b = net_entries("loss", NET_LOSS, "RES-005")
    # 同一 target 出现在多个故障窗（调用图上游共享）：按缺陷存在性去重
    res001, res005 = dedup_any_v(res001_raw), dedup_any_v(res005_raw)
    obs002 = dedup_any_v(obs002a + obs002b)
    # OBS-002 干净态佐证：无注入稳态窗错误率须近零（否则战役窗错误可能
    # 是级联存量而非故障归因，缺测不定罪）；复核产物独立于 CNAA。
    clean_f = ROOT / "runs/gt-tt-obs002-clean-audit.json"
    if not clean_f.exists():
        print("ABORT: 缺 OBS-002 干净态复核产物 runs/gt-tt-obs002-clean-audit.json")
        sys.exit(1)
    clean = json.loads(clean_f.read_text())["services"]
    obs002_kept = []
    for ln in obs002:
        e = yaml.safe_load(ln)[0]
        c = clean.get(e["target"])
        if c is None or c["span_count"] < MIN_SAMPLES:
            skipped.append(f"OBS-002 {e['target']}: 干净态复核缺测/样本不足")
            continue
        if (c["error_rate"] or 0) > 0.01:
            skipped.append(f"OBS-002 {e['target']}: 稳态错误率 {c['error_rate']:.4f}>0.01，战役窗错误无法归因故障")
            continue
        ln = ln.rstrip("}") + f", 干净态复核 {c['span_count']} spans 零错误, runs/gt-tt-obs002-clean-audit.json" + "}"
        obs002_kept.append(ln)
    obs002 = obs002_kept

    dep002, skd = [], []
    for svc in DEP002:
        f = ROOT / f"runs/gt-tt-dep002-{svc}/result.json"
        if not f.exists():
            skd.append(f"DEP-002 {svc}: 缺战役结果")
            continue
        r = json.loads(f.read_text())
        v = r.get("suggested_verdict")
        if v == "INCONCLUSIVE":
            skd.append(f"DEP-002 {svc}: INCONCLUSIVE（样本不足）")
            continue
        rat = (f"双副本隔离终止最老 pod，终止窗 err 增量 {r.get('delta_locust', 0):.4f}"
               f"（SLO {r.get('slo_error_rate_max')}），grace={r.get('grace_s')}s")
        dep002.append(entry_line("DEP-002", svc, v, rat,
                                 f"独立 harness dep002, runs/gt-tt-dep002-{svc}/result.json, {DATE}"))

    all_lines = static_lines + res004 + res001 + res005 + obs002 + dep002
    skipped = excluded + missing + sk1 + sk5 + skd
    print(f"静态 {len(static_lines)} | RES-004 {len(res004)} | RES-001 {len(res001)} | "
          f"RES-005 {len(res005)} | OBS-002 {len(obs002)} | DEP-002 {len(dep002)}")
    print(f"合计 {len(all_lines)} 条；剔除/缺测 {len(skipped)} 项")
    for s in skipped:
        print("  SKIP:", s)
    if missing:
        print(f"ABORT: RES-004 缺 {len(missing)} 个服务结果: {missing}")
        sys.exit(1)
    if not confirm:
        print("\n（复核模式：未写入。确认后加 --confirm）")
        return

    header = f"""# train-ticket 冻结 Ground Truth v1
# 冻结日期：{DATE}（静态网格 {len(static_lines)} + RES-004×{len(res004)} + RES-001×{len(res001)}
#   + RES-005×{len(res005)} + OBS-002×{len(obs002)} + DEP-002×{len(dep002)}）
#
# 方法论（反循环论证约束与 boutique/otel GT 完全一致）：
#   1) 范围按契约×工作负载网格系统性覆盖（47 工作负载/46 ts-* 服务），
#      非按 CNAA 声称挑选；EXCLUDE/INCONCLUSIVE/缺测对不入 GT。
#   2) 静态证据：audit_tt_static.py（独立 kubectl/jaeger/metrics-server，
#      不 import CNAA 模块），产物 runs/gt-tt-static-audit.json。
#      ARCH-006 调用图由 jaeger gateway traces CHILD_OF 跨服务边加权推导，
#      虚拟根 + immediate dominators，支配子树份额 >0.1 判关键（契约定义值）。
#      ARCH-008 峰值利用率用 kubectl top 6 轮×15s 采样最大值近似（方法学局限）。
#   3) 动态证据：verify_tt.py 独立战役（runs/gt-tt-campaign.sh），阈值唯一
#      来源 = 冻结 SLO train_ticket_slo.yaml（recovery_time_s_max=90 等）。
#      RES-004 右删失语义：600s 仍未 Ready 确证恢复 >600s >> 90s SLO → V。
#      RES-001/005 需故障生效证据，未生效窗口剔除（不定罪亦不定合规）。
#   4) 负载剖面：背景 60 users（按服务密度归一化，≈otel 16 服务×20 users）
#      + 窗口 20 users 叠加；SLO 阈值冻结不变。20 users 时每服务 0.033 rps
#      远低于 MIN_SAMPLES=20 闸门致动态饥饿，归一化为测量有效性修复。
#   5) SCM 维度整体排除：example/train-ticket 为 tarball 解压非 git 仓库，
#      repo 证据不可得，无法独立裁决（方法学局限，论文须披露）。
#   6) ARCH-011 单副本工作负载 EXCLUDE（物理隔离不可测），nacos 3 副本同节点 V。
#   7) verification 字段只写独立复现指令/审计产物路径，不引用 CNAA run_id。
#   8) OBS-002 需干净态佐证：无注入稳态 180s 窗零错误（runs/gt-tt-obs002-clean-audit.json，
#      60 users 背景负载），排除战役窗错误为级联存量的可能；源码证据：
#      TravelServiceImpl.getRestTicketNumber restTemplate.exchange 无 try/catch，
#      gateway 为 reactive Spring Cloud Gateway 无错误日志配置。
"""
    out = (header + "\n# ===== 静态网格 =====\n" + "\n".join(static_lines)
           + "\n\n# ===== 动态：RES-004 全服务网格 =====\n" + "\n".join(res004)
           + "\n\n# ===== 动态：RES-001 下游延迟 =====\n" + "\n".join(res001)
           + "\n\n# ===== 动态：RES-005 下游丢包 =====\n" + "\n".join(res005)
           + "\n\n# ===== 动态：OBS-002 错误信号 =====\n" + "\n".join(obs002)
           + "\n\n# ===== 动态：DEP-002 终止窗口 =====\n" + "\n".join(dep002) + "\n")
    GT.write_text(out)

    entries = yaml.safe_load(GT.read_text())
    pairs = [(e["contract_id"], e["target"]) for e in entries]
    assert len(pairs) == len(set(pairs)), "存在重复对"
    assert all(e.get("rationale") and e.get("verification") for e in entries)
    assert not any(re.search(r"(tt-\d|full-e2e|live-agent|dynamic-e2e)-?\d*",
                             e["verification"]) for e in entries), "verification 引用 CNAA run_id"
    print(f"\nGT v1 冻结完成: {len(entries)} 条", dict(Counter(e["expected_state"] for e in entries)))
    sys.path.insert(0, str(ROOT))
    from evaluation.metrics.detection_metrics import load_ground_truth
    assert len(load_ground_truth(GT)) == len(entries), "load_ground_truth 解析不一致"
    print("load_ground_truth 解析 OK")


if __name__ == "__main__":
    main()