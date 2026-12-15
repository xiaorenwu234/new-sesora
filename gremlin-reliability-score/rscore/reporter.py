"""报告生成：report.json + report.md（分类贡献分解、风险明细、趋势）。"""
from __future__ import annotations

import time


def generate(result: dict) -> dict:
    services = result["services"]
    scores = [s["total_score"] for s in services]
    system_avg = round(sum(scores) / len(scores), 2) if scores else 0.0
    return {
        "system_id": result["system_id"],
        "namespace": result["namespace"],
        "run_id": result["run_id"],
        "generated_at": time.time(),
        "scoring": "Gremlin Reliability Score (0-100, Extra Credit 可超 100)",
        "status_score_table": {"PASSED": 100, "EXPIRED": 75, "FAILED": 50, "NOT_RUN": 0,
                               "ATTEMPTED/NOT_APPLICABLE": "不计入"},
        "system_average_score": system_avg,
        "service_count": len(services),
        "services": services,
        "trends": result.get("trends", {}),
        "artifacts": {"run_dir": result.get("run_dir"), "history": "history.jsonl"},
    }


def _fmt_status_counts(tests: list[dict]) -> str:
    from collections import Counter
    c = Counter(t["status"] for t in tests)
    return ", ".join(f"{k}:{v}" for k, v in sorted(c.items()))


def to_markdown(report: dict) -> str:
    L = []
    L.append(f"# Reliability Score 报告 — {report['system_id']}")
    L.append(f"\n- Run: `{report['run_id']}`  命名空间: `{report['namespace']}`")
    L.append(f"- 计分模型: {report['scoring']}")
    L.append(f"- 系统平均分: **{report['system_average_score']}** / 服务数: {report['service_count']}")
    L.append(f"- 状态计分: {report['status_score_table']}")

    L.append("\n## 服务评分总览\n")
    L.append("| 服务 | Base | Extra | 总分 | 类别分 |")
    L.append("|---|---|---|---|---|")
    for s in report["services"]:
        cats = " / ".join(f"{c['category']}={c['score']:.0f}(w{c['weight']:.0f})"
                          for c in s["categories"])
        L.append(f"| {s['service']} | {s['base_score']:.1f} | {s['extra_credit']} "
                 f"| **{s['total_score']:.1f}** | {cats or '-'} |")

    for s in report["services"]:
        L.append(f"\n## 服务：{s['service']} — 总分 {s['total_score']:.1f}")
        if s["categories"]:
            L.append("\n**分类贡献**\n")
            L.append("| 类别 | 类别分 | 权重 | 贡献 |")
            L.append("|---|---|---|---|")
            for c in s["categories"]:
                L.append(f"| {c['category']} | {c['score']:.1f} | {c['weight']:.1f} "
                         f"| {c['contribution']:.2f} |")
        L.append(f"\n**测试明细**（{_fmt_status_counts(s['tests'])}）\n")
        L.append("| 测试 | 类别 | 状态 | 分数 | 说明 |")
        L.append("|---|---|---|---|---|")
        for t in s["tests"]:
            if not t.get("applicable", True):
                score = "-"
            elif t.get("explicit_score") is not None:
                score = t["explicit_score"]
            else:
                score = {"PASSED": 100, "EXPIRED": 75, "FAILED": 50,
                         "NOT_RUN": 0}.get(t["status"], "-")
            L.append(f"| {t['name']} | {t['category']} | {t['status']} | {score} | {t['detail']} |")

    if report.get("trends"):
        L.append("\n## 趋势（历史 run 总分）\n")
        for svc, pts in report["trends"].items():
            if len(pts) > 1:
                seq = " -> ".join(f"{p['total_score']:.0f}" for p in pts)
                L.append(f"- {svc}: {seq}")
    return "\n".join(L) + "\n"
