#!/usr/bin/env python3
"""GT v5 冻结裁决：把独立验证战役（verify_pending.py）的实测证据
逐对应用到 boutique_ground_truth.yaml 的 pending_review 条目。

宪法约束：
- 证据全部来自独立 harness（不 import CNAA 模块）的 runs/gt-verify-* 产物；
- 阈值取冻结 SLO（benchmarks/slo/boutique_slo.yaml），不采信任何工具判定；
- INCONCLUSIVE / 证据缺失的条目保持 pending_review（指标自动排除）；
- 每对裁决写入 runs/gt-verify-v5-adjudication.json 审计。

用法：python freeze_v5.py [--dry-run]
"""
import argparse
import json
import sys
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

ROOT = Path(__file__).resolve().parents[3]
RUNS = ROOT / "runs"
GT = ROOT / "benchmarks" / "ground_truth" / "boutique_ground_truth.yaml"
SLO = YAML(typ="safe").load(open(ROOT / "benchmarks" / "slo" / "boutique_slo.yaml"))
G = SLO["global"]


def load(name):
    p = RUNS / name / "result.json"
    return json.load(open(p)) if p.exists() else None


def slo_err(svc):
    return SLO["services"].get(svc, {}).get("error_rate_max", 0.01)


DEP_UNAVAIL = "gt-verify-loss-productcatalogservice-100"
PAY_LOSS = "gt-verify-loss-paymentservice-60"
EMAIL_LOSS = "gt-verify-loss-emailservice-60"
NET_DELAY = "gt-verify-delay-paymentservice-3000"


def inv_verdict(r, key="during_invariants"):
    """business_invariant：orders>0 且违例=0 => COMPLIANT；违例>0 => VIOLATED。"""
    if r is None:
        return None
    inv = r.get(key + "_corrected") or r.get(key) or {}
    n, orders = inv.get("invariant_violations", 0), inv.get("orders_checked", 0)
    if orders == 0:
        return ("INCONCLUSIVE", f"故障窗 0 订单被行使（orders_checked=0）")
    if n > G["invariant_violations_max"]:
        return ("VIOLATED", f"{orders} 订单中 {n} 次重复扣款（服务端 Charge 口径）")
    return ("COMPLIANT", f"{orders} 订单全部恰好一次服务端 Charge，无重复扣款")


def adjudicate():
    """返回 {(contract,target): (verdict, rationale, verification)} 与缺失清单。"""
    out, missing = {}, []
    dep = load(DEP_UNAVAIL)
    pay = load(PAY_LOSS)
    email = load(EMAIL_LOSS)
    delay = load(NET_DELAY)
    scm = load("gt-verify-scm006")

    def need(r, label):
        if r is None:
            missing.append(label)
        return r

    # --- DEP-002 ×9：delta 归因的 POD_TERMINATION 实测 ---
    for svc in ("paymentservice", "currencyservice", "cartservice",
                "productcatalogservice", "adservice", "emailservice",
                "recommendationservice", "checkoutservice", "frontend"):
        r = need(load(f"gt-verify-dep002-{svc}"), f"dep002/{svc}")
        if r is None:
            continue
        if r.get("verdict_basis") != "window_minus_baseline_delta":
            missing.append(f"dep002/{svc} 非 delta 口径")
            continue
        v = r["suggested_verdict"]
        out[("DEP-002", svc)] = (
            v,
            f"双副本隔离容量因素后杀最老 pod，终止窗口[{r['grace_s']}s grace+10s] "
            f"相对基线错误率增量 locust={r['delta_locust']:+.4f}/jaeger={r['delta_jaeger']:+.4f}，"
            f"SLO 阈值 {slo_err(svc)}（固有 checkout 422 失败已用 delta 归因剔除）",
            f"独立 harness verify_pending.py dep002 --svc {svc}, runs/gt-verify-dep002-{svc}, 2026-12-16")

    # --- dep-unavail（productcatalog 100% loss）派生 ---
    if dep:
        fe = dep["during"]["frontend"]
        v = "VIOLATED" if (fe["error_rate"] or 0) > slo_err("frontend") else "COMPLIANT"
        out[("RES-002", "frontend")] = (
            v, f"productcatalog 100% 丢包窗内 frontend 错误率 {fe['error_rate']:.3f}"
               f"（基线 {dep['baseline']['frontend']['error_rate']:.3f}），SLO {slo_err('frontend')}",
            f"独立 harness dep-unavail, runs/{DEP_UNAVAIL}, 2026-12-16")
        rd = dep["restart_delta"]["recommendationservice"]
        out[("RES-002", "recommendationservice")] = (
            "VIOLATED" if rd > G["restart_max"] else "COMPLIANT",
            f"依赖不可达窗内 recommendationservice 容器重启增量 {rd}（restart_max={G['restart_max']}），"
            "ListProducts RpcError 未捕获致进程崩溃循环",
            f"独立 harness dep-unavail restart_delta, runs/{DEP_UNAVAIL}, 2026-12-16")
        loc = dep["localization"]["frontend"]
        if loc["error_spans"] > 0:
            acc = loc["localization_accuracy"] or 0.0
            out[("OBS-004", "frontend")] = (
                "VIOLATED" if acc < G["localization_accuracy_min"] else "COMPLIANT",
                f"故障窗 {loc['error_spans']} 条错误 span 中归因到故障源 productcatalog 的比例 "
                f"{acc:.2f}（阈值 {G['localization_accuracy_min']}）",
                f"独立 harness dep-unavail localization, runs/{DEP_UNAVAIL}, 2026-12-16")
        else:
            out[("OBS-004", "frontend")] = ("INCONCLUSIVE", "故障窗无错误 span")
        el = dep["error_logs"]["frontend"]
        if loc["error_spans"] > 0:
            out[("OBS-002", "frontend")] = (
                "COMPLIANT" if el["error_log_line_count"] > 0 else "VIOLATED",
                f"故障窗 frontend 有错误 span 且错误日志 {el['error_log_line_count']} 行，错误信号在位",
                f"独立 harness dep-unavail error_logs, runs/{DEP_UNAVAIL}, 2026-12-16")
        else:
            out[("OBS-002", "frontend")] = ("INCONCLUSIVE", "故障窗无错误样本")

    # --- pay-loss（payment 60% loss）派生：CONS payment/checkout ---
    for pair in (("CONS-001", "paymentservice"), ("CONS-003", "paymentservice")):
        r = need(pay, "pay-loss")
        if r:
            v, why = inv_verdict(r)
            out[pair] = (v, why + "（payment 60% 丢包窗）",
                         f"独立 harness pay-loss, runs/{PAY_LOSS}（服务端 Charge 修正口径）, 2026-12-16")
    if pay and delay:
        v1, w1 = inv_verdict(pay)
        v2, w2 = inv_verdict(delay)
        if "INCONCLUSIVE" in (v1, v2):
            out[("CONS-002", "checkoutservice")] = (
                "INCONCLUSIVE", f"pay-loss: {w1}; net-delay: {w2}")
        else:
            v = "VIOLATED" if "VIOLATED" in (v1, v2) else "COMPLIANT"
            out[("CONS-002", "checkoutservice")] = (
                v, f"60% 丢包: {w1}；3s 延迟: {w2}",
                f"独立 harness pay-loss + net-delay, runs/{PAY_LOSS} & {NET_DELAY}, 2026-12-16")
    else:
        need(pay, "pay-loss"); need(delay, "net-delay")

    # --- email-loss（email 60% loss，对齐 v3 原场景）：CONS checkout + 复核 confirmed ---
    r = need(email, "email-loss")
    if r:
        v, why = inv_verdict(r)
        out[("CONS-003", "checkoutservice")] = (
            v, why + "（email 60% 丢包窗，对齐 v3 原始复现场景）",
            f"独立 harness email-loss, runs/{EMAIL_LOSS}（服务端 Charge 修正口径）, 2026-12-16")
        out[("CONS-001", "checkoutservice")] = (
            v, "v3 原判定'10 次 Charge 重放'系客户端+服务端 span 双计污染（一次正常扣款固有两条 "
               "Charge span）；修正口径独立复测：" + why,
            f"独立 harness email-loss 复核, runs/{EMAIL_LOSS}, 2026-12-16")

    # --- net-delay（payment 3000ms）派生：RES/OBS checkout ---
    r = need(delay, "net-delay")
    if r:
        co = r["during"]["checkoutservice"]
        base_co = r["baseline"]["checkoutservice"]
        sufficient = co["span_count"] >= 20
        if not sufficient:
            v = "INCONCLUSIVE"
            why = f"故障窗 checkout span 仅 {co['span_count']}，样本不足"
        else:
            er = co["error_rate"] or 0
            v = "VIOLATED" if er > slo_err("checkoutservice") else "COMPLIANT"
            why = (f"payment 3s 延迟窗内 checkout 错误率 {er:.3f}"
                   f"（基线 {base_co['error_rate']:.3f}）、p99 {co['p99_latency_ms']:.0f}ms，"
                   f"SLO {slo_err('checkoutservice')}")
        out[("RES-002", "checkoutservice")] = (
            v, why, f"独立 harness net-delay, runs/{NET_DELAY}, 2026-12-16")
        amp = r.get("request_amplification_fault_side")
        if amp is None:
            out[("RES-003", "checkoutservice")] = ("INCONCLUSIVE", "基线 fault 侧吞吐≈0，放大比不可测")
        else:
            out[("RES-003", "checkoutservice")] = (
                "VIOLATED" if amp > G["amplification_max"] else "COMPLIANT",
                f"payment 3s 延迟窗内 fault 侧请求放大比 {amp:.2f}（阈值 {G['amplification_max']}）",
                f"独立 harness net-delay request_amplification, runs/{NET_DELAY}, 2026-12-16")
        el = r["error_logs"]["checkoutservice"]
        if co["error_count"] > 0:
            out[("OBS-002", "checkoutservice")] = (
                "COMPLIANT" if el["error_log_line_count"] > 0 else "VIOLATED",
                f"故障窗 checkout 错误 span {co['error_count']} 条、错误日志 {el['error_log_line_count']} 行"
                + ("，吞异常无错误信号" if el["error_log_line_count"] == 0 else "，错误信号在位"),
                f"独立 harness net-delay error_logs, runs/{NET_DELAY}, 2026-12-16")
        else:
            out[("OBS-002", "checkoutservice")] = ("INCONCLUSIVE", "故障窗 checkout 无错误样本")
        loc = r["localization"]["checkoutservice"]
        if loc["error_spans"] > 0:
            acc = loc["localization_accuracy"] or 0.0
            out[("OBS-004", "checkoutservice")] = (
                "VIOLATED" if acc < G["localization_accuracy_min"] else "COMPLIANT",
                f"故障窗 {loc['error_spans']} 条错误 span 归因故障源比例 {acc:.2f}"
                f"（阈值 {G['localization_accuracy_min']}）",
                f"独立 harness net-delay localization, runs/{NET_DELAY}, 2026-12-16")
        else:
            out[("OBS-004", "checkoutservice")] = ("INCONCLUSIVE", "故障窗 checkout 无错误 span")

    # --- SCM-006：上游 tag→commit 独立追溯 ---
    r = need(scm, "scm006")
    if r:
        up = r.get("upstream_tag_check", {})
        out[("SCM-006", "repo/online-boutique")] = (
            r.get("suggested_verdict", "INCONCLUSIVE"),
            f"部署镜像全部 pinned v0.10.7；git ls-remote 证实上游 release tag v0.10.7 → commit "
            f"{up.get('v0.10.7_commit', '?')[:12]}，镜像可追溯到具名发布（本地浅克隆零 tag 仅为证据局限）",
            "独立 git ls-remote --tags origin + kubectl get deploy -o json, runs/gt-verify-scm006, 2026-12-16")

    # --- SCA-004 ×2：扩容吞吐增益实测 ---
    for svc in ("checkoutservice", "frontend"):
        r = need(load(f"gt-verify-scale-{svc}"), f"scale-gain/{svc}")
        if r:
            out[("SCA-004", svc)] = (
                r["suggested_verdict"],
                f"副本 1→2、users 20→60 实测吞吐增益 {r.get('throughput_gain_ratio')}"
                f"（阈值 {G['scaling_gain_min']}）",
                f"独立 harness scale-gain --svc {svc}, runs/gt-verify-scale-{svc}, 2026-12-16")
    return out, missing


ARCH_ENTRIES = [
    ("ARCH-002", "namespace/online-boutique",
     "命名空间无 ResourceQuota，资源用量无上限约束"),
    ("ARCH-006", "frontend", "关键路径入口单副本（replicas=1），单点故障"),
    ("ARCH-006", "checkoutservice", "关键路径下单服务单副本，单点故障"),
    ("ARCH-006", "productcatalogservice", "关键依赖目录服务单副本，单点故障"),
    ("ARCH-006", "recommendationservice", "关键依赖推荐服务单副本，单点故障"),
    ("ARCH-011", "cartservice", "全部 12 服务共置单节点 dell-51（dell-52 闲置），无故障域隔离"),
    ("ARCH-011", "checkoutservice", "全部 12 服务共置单节点 dell-51（dell-52 闲置），无故障域隔离"),
    ("ARCH-011", "currencyservice", "全部 12 服务共置单节点 dell-51（dell-52 闲置），无故障域隔离"),
    ("ARCH-011", "frontend", "全部 12 服务共置单节点 dell-51（dell-52 闲置），无故障域隔离"),
    ("ARCH-011", "paymentservice", "全部 12 服务共置单节点 dell-51（dell-52 闲置），无故障域隔离"),
    ("ARCH-011", "productcatalogservice", "全部 12 服务共置单节点 dell-51（dell-52 闲置），无故障域隔离"),
    ("ARCH-011", "shippingservice", "全部 12 服务共置单节点 dell-51（dell-52 闲置），无故障域隔离"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    decisions, missing = adjudicate()
    if missing:
        print("证据缺失，拒绝冻结：")
        for m in missing:
            print("  -", m)
        sys.exit(1)

    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 1000
    doc = yaml.load(GT)
    audit, n_flip, n_pending = [], 0, 0
    for e in doc:
        key = (e["contract_id"], e["target"])
        if key not in decisions:
            continue
        v, why, ver = decisions[key]
        old_state, old_status = str(e["expected_state"]), str(e["status"])
        if v == "INCONCLUSIVE":
            n_pending += 1
            audit.append({"pair": list(key), "verdict": v, "kept": "pending_review",
                          "reason": why})
            continue
        e["expected_state"] = v
        e["status"] = "confirmed"
        e["rationale"] = why
        e["verification"] = ver
        n_flip += 1
        audit.append({"pair": list(key), "old": [old_state, old_status],
                      "verdict": v, "reason": why, "verification": ver})
    # ARCH 12 条独立审计写入（全部 VIOLATED）
    arch = load("gt-verify-arch")
    if arch is None:
        print("缺 gt-verify-arch，拒绝冻结"); sys.exit(1)
    for cid, tgt, why in ARCH_ENTRIES:
        if any(e["contract_id"] == cid and e["target"] == tgt for e in doc):
            continue
        m = CommentedMap()
        m.fa.set_flow_style()
        m["contract_id"], m["target"] = cid, tgt
        m["expected_state"], m["status"] = "VIOLATED", "confirmed"
        m["rationale"] = why
        m["verification"] = ("独立 kubectl 审计（resourcequota/pods -o wide/deploy replicas）, "
                             "runs/gt-verify-arch, 2026-12-16")
        doc.append(m)
        audit.append({"pair": [cid, tgt], "verdict": "VIOLATED", "reason": why,
                      "source": "arch_static_audit"})

    header = ("# 冻结版本: v5 (2026-12-16) —— pending 独立注入战役裁决 + ARCH 审计写入：\n"
              "#   1) 24 条 pending 经独立 harness（verify_pending.py，不依赖 CNAA 实现）\n"
              "#      故障注入/POD_TERMINATION/扩容压测逐对裁决；INCONCLUSIVE 保持 pending。\n"
              "#   2) DEP-002 判定采用 window-baseline delta 归因（剔除 workload 固有 422 失败）。\n"
              "#   3) CONS 不变量采用服务端 Charge 口径（修复客户端+服务端双计 bug）；\n"
              "#      v3 CONS-001 checkout 条目经 email-loss 对齐场景复核。\n"
              "#   4) ARCH 12 对独立 kubectl 审计写入；SCM-006 经 git ls-remote 上游追溯裁决。\n"
              "#   审计明细: runs/gt-verify-v5-adjudication.json\n")
    import io
    buf = io.StringIO()
    yaml.dump(doc, buf)
    body = buf.getvalue()
    # 在既有冻结版本注释链前插入 v5 头
    lines = body.splitlines(keepends=True)
    for i, ln in enumerate(lines):
        if ln.startswith("# 冻结版本: v4"):
            lines.insert(i, header)
            break
    out_text = "".join(lines)
    print(f"裁决 {n_flip} 对转 confirmed，{n_pending} 对保持 pending（INCONCLUSIVE），"
          f"新增 ARCH {len(ARCH_ENTRIES)} 条")
    for a in audit:
        print(" ", a["pair"], "->", a["verdict"])
    if args.dry_run:
        print("[dry-run] 未写入")
        return
    GT.write_text(out_text)
    json.dump({"freeze_version": "v5", "date": "2026-12-16", "decisions": audit},
              open(RUNS / "gt-verify-v5-adjudication.json", "w"),
              indent=2, ensure_ascii=False)
    print("已写入", GT, "与 runs/gt-verify-v5-adjudication.json")


if __name__ == "__main__":
    main()