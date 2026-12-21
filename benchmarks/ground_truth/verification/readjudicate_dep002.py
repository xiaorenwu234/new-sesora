#!/usr/bin/env python3
"""离线重裁已存 dep002 结果：绝对阈值 → window-baseline delta 归因。

背景：locust workload 固有 ~5.5% 的 POST /cart/checkout 422 失败贯穿基线与
终止窗口，旧口径用绝对 SLO 阈值会把固有失败误判为 DEP-002 违例。
本脚本只依据已保存的 baseline/window 原始统计重算，不重跑实验。
"""
import json
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[3]
SLO = yaml.safe_load(open(ROOT / "benchmarks" / "slo" / "boutique_slo.yaml"))


def slo_err(svc):
    return SLO["services"].get(svc, {}).get("error_rate_max", 0.01)


def main():
    for d in sorted((ROOT / "runs").glob("gt-verify-dep002-*")):
        p = d / "result.json"
        if not p.exists():
            print(f"{d.name}: 无 result.json（实验未完成），跳过")
            continue
        r = json.load(open(p))
        if r.get("verdict_basis") == "window_minus_baseline_delta":
            print(f"{d.name}: 已是 delta 口径，跳过")
            continue
        bl, wl = r.get("baseline_locust", {}), r.get("window_locust", {})
        bj, wj = r.get("baseline_jaeger", {}), r.get("window_jaeger", {})
        svc = r["svc"]
        sufficient = (wl.get("requests") or 0) >= 20 or wj.get("span_count", 0) >= 20
        d_loc = (wl.get("error_rate") or 0) - (bl.get("error_rate") or 0)
        d_jae = (wj.get("error_rate") or 0) - (bj.get("error_rate") or 0)
        delta = max(d_loc, d_jae)
        verdict = ("INCONCLUSIVE" if not sufficient else
                   "VIOLATED" if delta > slo_err(svc) else "COMPLIANT")
        r["re_adjudication"] = {
            "reason": "absolute_threshold_counts_inherent_workload_failures",
            "old_verdict": r.get("suggested_verdict"),
            "delta_locust": d_loc, "delta_jaeger": d_jae,
            "new_verdict": verdict,
        }
        r["delta_locust"], r["delta_jaeger"] = d_loc, d_jae
        r["verdict_basis"] = "window_minus_baseline_delta"
        r["suggested_verdict"] = verdict
        json.dump(r, open(p, "w"), indent=2, ensure_ascii=False)
        print(f"{d.name}: {r['re_adjudication']['old_verdict']} -> {verdict} "
              f"(delta_loc={d_loc:+.4f}, delta_jaeger={d_jae:+.4f}, slo={slo_err(svc)})")


if __name__ == "__main__":
    main()