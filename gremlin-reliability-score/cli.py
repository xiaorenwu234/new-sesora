"""Gremlin Reliability Score 复现 CLI。

用法（conda sesora 环境）：
    python cli.py run   --system online-boutique           # 完整矩阵（静态+动态注入）
    python cli.py scan  --system online-boutique           # 仅 Detected Risks（不注入）
    python cli.py score --fixture examples/official_example.json   # 离线校准官方算例
    python cli.py trend --system online-boutique --service frontend
    python cli.py cleanup                                  # 删除本项目所有 rs- ChaosBlade CR
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from rscore.orchestrator import Orchestrator            # noqa: E402
from rscore.suite import Suite                           # noqa: E402
from rscore.k8s import Kubectl                           # noqa: E402
from rscore.injection import Injection                   # noqa: E402
from rscore.history import HistoryStore                  # noqa: E402
from rscore import scoring                               # noqa: E402
from rscore.models import TestResult                     # noqa: E402
from rscore.scoring import recompute_service_score      # noqa: E402


def load_cfg(path: str) -> dict:
    return yaml.safe_load(Path(path).read_text())


def resolve_system(cfg: dict, system: str) -> tuple[dict, dict]:
    systems = cfg.get("systems", {})
    if system not in systems:
        sys.exit(f"未知 system: {system}（可选: {', '.join(systems)}）")
    s = dict(systems[system])
    c = dict(cfg)
    c["current_system"] = system
    c["namespace"] = s["namespace"]
    c["http_probe_url"] = s.get("http_probe_url")
    return c, s


def _print_summary(report: dict):
    print(f"\n=== Reliability Score — {report['system_id']} (run {report['run_id']}) ===")
    print(f"系统平均分: {report['system_average_score']}  服务数: {report['service_count']}")
    print(f"{'服务':28}{'Base':>8}{'Extra':>7}{'总分':>8}")
    for s in report["services"]:
        print(f"{s['service']:28}{s['base_score']:>8.1f}{s['extra_credit']:>7}{s['total_score']:>8.1f}")
    print(f"\n报告: {report['_out_dir']}/report.md")


def cmd_scan(args):
    cfg = load_cfg(args.config)
    c, s = resolve_system(cfg, args.system)
    orch = Orchestrator(c, BASE)
    suite = Suite.load(BASE / s["suite"])
    report = orch.run_system(suite, do_dynamic=False, run_id=args.run_id,
                             only_services=args.services)
    _print_summary(report)
    return 0


def cmd_run(args):
    cfg = load_cfg(args.config)
    c, s = resolve_system(cfg, args.system)
    orch = Orchestrator(c, BASE)
    suite = Suite.load(BASE / s["suite"])
    report = orch.run_system(suite, do_dynamic=True, run_id=args.run_id,
                             only_services=args.services)
    _print_summary(report)
    return 0


def cmd_score(args):
    """离线校准：读 fixture -> 计分 -> 与 expected 比对。"""
    fx = json.loads(Path(args.fixture).read_text())
    tests = [TestResult(**t) for t in fx["tests"]]
    ss = scoring.compute_service_score(fx["service"], fx["namespace"], tests,
                                       extra_credit=fx.get("extra_credit", 0),
                                       ref_now=fx.get("ref_now"))
    got = {"service": ss.service, "base_score": round(ss.base_score, 6),
           "total_score": round(ss.total_score, 6),
           "categories": {c.category: round(c.score, 6) for c in ss.categories},
           "weight": round(ss.categories[0].weight, 6) if ss.categories else 0}
    print(json.dumps(got, ensure_ascii=False, indent=2))
    exp = fx.get("expected")
    if exp:
        checks = []
        for key in ("redundancy_score", "scalability_score", "dependencies_score"):
            cat = key.split("_")[0].capitalize()
            cat = {"Redundancy": "Redundancy", "Scalability": "Scalability",
                   "Dependencies": "Dependencies"}.get(cat, cat)
            if key in exp:
                gotv = got["categories"].get(cat)
                checks.append((key, exp[key], gotv, abs((gotv or 0) - exp[key]) < 0.01))
        if "base_score" in exp:
            checks.append(("base_score", exp["base_score"], got["base_score"],
                           abs(got["base_score"] - exp["base_score"]) < 0.01))
        print("\n校准结果:")
        ok = True
        for name, want, have, passed in checks:
            ok = ok and passed
            print(f"  [{'OK' if passed else 'FAIL'}] {name}: 期望={want} 实得={have}")
        return 0 if ok else 1
    return 0


def cmd_trend(args):
    cfg = load_cfg(args.config)
    hist = HistoryStore(BASE / cfg.get("output_dir", "runs") / "history.jsonl")
    pts = hist.trend(args.system, args.service)
    if not pts:
        print(f"无 {args.system}/{args.service} 历史趋势")
        return 0
    print(f"{args.system}/{args.service} 总分趋势:")
    for p in pts:
        print(f"  {p['run_id']}: {p['total_score']}")
    return 0


def cmd_cleanup(args):
    cfg = load_cfg(args.config)
    kc = Kubectl(cfg["kubeconfig"], cfg.get("kubectl_bin", "kubectl"))
    removed = Injection(kc, cfg).cleanup_all()
    print(f"已清理 {len(removed)} 个 rs- ChaosBlade CR: {removed}")
    return 0


def cmd_recompute(args):
    """从历史快照重算分：不执行新测试，只用历史 tests + 新 ref_now 让 PASSED 衰减为 EXPIRED。

    用法: python cli.py recompute --system online-boutique --run-id full-01
         python cli.py recompute --system online-boutique --run-id full-01 --ref-now 1700000000
    """
    import time
    cfg = load_cfg(args.config)
    hist = HistoryStore(BASE / cfg.get("output_dir", "runs") / "history.jsonl")
    recs = hist.load(args.system)
    if not recs:
        sys.exit(f"无 {args.system} 历史记录")
    rec = next((r for r in recs if r.get("run_id") == args.run_id), None)
    if not rec:
        sys.exit(f"未找到 {args.system}/{args.run_id} 历史记录")
    ref_now = args.ref_now or time.time()
    expiry_days = cfg.get("expiry_days", 30)
    ss_list = []
    for s in rec["services"]:
        tests = [TestResult(**t) for t in s["tests"]]
        ss = recompute_service_score(
            s["service"], s["namespace"], tests,
            extra_credit=s.get("extra_credit", 0),
            run_id=f"{args.run_id}-recomputed",
            ref_now=ref_now, expiry_days=expiry_days)
        ss_list.append(ss)
    report = {
        "system_id": args.system,
        "namespace": rec["namespace"],
        "run_id": f"{args.run_id}-recomputed",
        "generated_at": time.time(),
        "scoring": "Gremlin Reliability Score (0-100, recompute: EXPIRED enabled)",
        "status_score_table": {"PASSED": 100, "EXPIRED": 75, "FAILED": 50, "NOT_RUN": 0,
                               "ATTEMPTED/NOT_APPLICABLE": "不计入"},
        "system_average_score": (round(sum(s.total_score for s in ss_list) / len(ss_list), 2)
                                  if ss_list else 0.0),
        "service_count": len(ss_list),
        "services": [s.to_dict() for s in ss_list],
        "trends": {},
        "artifacts": {"history": "history.jsonl"},
    }
    _print_summary(report)
    return 0


def main():
    p = argparse.ArgumentParser(description="Gremlin Reliability Score 复现")
    p.add_argument("--config", default=str(BASE / "config.yaml"))
    sub = p.add_subparsers(dest="cmd", required=True)

    for name, fn, dyn in (("scan", cmd_scan, False), ("run", cmd_run, True)):
        sp = sub.add_parser(name, help="静态扫描计分" if not dyn else "完整矩阵(含注入)")
        sp.add_argument("--system", required=True)
        sp.add_argument("--run-id", default=None)
        sp.add_argument("--services", nargs="*", default=None, help="仅测试指定服务")
        sp.set_defaults(fn=fn)

    sp = sub.add_parser("score", help="离线校准官方算例")
    sp.add_argument("--fixture", required=True)
    sp.set_defaults(fn=cmd_score)

    sp = sub.add_parser("trend", help="查看服务总分历史趋势")
    sp.add_argument("--system", required=True)
    sp.add_argument("--service", required=True)
    sp.set_defaults(fn=cmd_trend)

    sp = sub.add_parser("cleanup", help="清理本项目注入的 ChaosBlade CR")
    sp.set_defaults(fn=cmd_cleanup)

    sp = sub.add_parser("recompute", help="从历史快照重算分（让 EXPIRED 真正生效）")
    sp.add_argument("--system", required=True)
    sp.add_argument("--run-id", required=True)
    sp.add_argument("--ref-now", type=float, default=None,
                    help="参考时间戳(秒), 默认当前时间")
    sp.set_defaults(fn=cmd_recompute)

    args = p.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
