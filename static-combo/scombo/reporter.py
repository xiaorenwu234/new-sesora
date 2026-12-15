"""scombo/reporter.py：生成原生 static_report.json + 可读 report.md。

**不含任何 CNAA 契约术语**：checks 是通用 rule_id 的 FAIL/PASS 判定。
CNAA 侧适配器（evaluation/baselines/static_combo_adapter.py）负责读取本报告再解释成契约。
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .aggregator import AggregationResult
from .models import STATUS_FAIL, STATUS_PASS, StaticReport, ToolResult


def build_report(
    run_id: str,
    system_id: str,
    tools_enabled: list[str],
    tool_results: list[ToolResult],
    agg: AggregationResult,
    elapsed_s: float,
) -> StaticReport:
    """把 aggregator 结果与原始工具输出装配成最终 StaticReport 对象。"""
    tools_available = {tr.tool: tr.ok for tr in tool_results}

    # tool_summaries：polaris_score + 每工具 finding 数
    per_tool_findings = {tr.tool: len(tr.findings) for tr in tool_results if tr.ok}
    polaris_score = None
    for tr in tool_results:
        if tr.tool == "polaris" and tr.ok:
            polaris_score = tr.polaris_score
            break

    tool_summaries = {
        "polaris_score": polaris_score,
        "per_tool_findings": per_tool_findings,
        "per_tool_mapped_checks": agg.per_tool_map_counts,
        "status_counts": dict(Counter(c.status for c in agg.checks)),
        "domain_counts": dict(Counter(c.domain for c in agg.failed)),
    }

    # raw：每工具原生 JSON
    raw: dict = {}
    for tr in tool_results:
        if not tr.ok:
            raw[tr.tool] = {"error": tr.error}
        else:
            raw[tr.tool] = tr.raw_json

    return StaticReport(
        run_id=run_id,
        system_id=system_id,
        tools_enabled=tools_enabled,
        tools_available=tools_available,
        elapsed_s=round(elapsed_s, 3),
        tool_summaries=tool_summaries,
        checks=[c.to_dict() for c in agg.checks],
        raw=raw,
        raw_counts=agg.raw_counts,
    )


def write_report(report: StaticReport, out_dir: Path) -> tuple[Path, Path]:
    """写入 static_report.json 与 report.md，返回两文件路径。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "static_report.json"
    md_path = out_dir / "report.md"
    json_path.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(_render_md(report), encoding="utf-8")
    return json_path, md_path


def _render_md(report: StaticReport) -> str:
    """人类可读报告：含 Polaris 总分、各工具命中数、FAIL / PASS 明细表。"""
    ts = report.tool_summaries
    fails = [c for c in report.checks if c["status"] == STATUS_FAIL]
    passes = [c for c in report.checks if c["status"] == STATUS_PASS]
    lines: list[str] = []
    lines.append(f"# Static-Combo Report — {report.system_id} / {report.run_id}")
    lines.append("")
    lines.append("- **method**: static_combo")
    lines.append(f"- **tools_enabled**: {', '.join(report.tools_enabled)}")
    lines.append(f"- **elapsed**: {report.elapsed_s}s")
    lines.append(f"- **polaris_score**: {ts.get('polaris_score')}")
    lines.append("")
    lines.append("## Per-tool checks")
    lines.append("")
    lines.append("| tool | total raw | mapped to rule_id | available |")
    lines.append("|---|---:|---:|:---:|")
    for tool in report.tools_enabled:
        raw_n = (ts.get("per_tool_findings") or {}).get(tool, 0)
        map_n = (ts.get("per_tool_mapped_checks") or {}).get(tool, 0)
        avail = "✅" if report.tools_available.get(tool) else "❌"
        lines.append(f"| {tool} | {raw_n} | {map_n} | {avail} |")
    lines.append("")

    lines.append(f"## FAIL ({len(fails)})")
    lines.append("")
    if fails:
        lines.append("| rule_id | domain | target | severity | sources | message |")
        lines.append("|---|---|---|---|---|---|")
        for c in sorted(fails, key=lambda x: (x["rule_id"], x["target"])):
            msg = (c.get("message") or "").replace("|", "\\|").replace("\n", " ")[:120]
            lines.append(
                f"| {c['rule_id']} | {c.get('domain', '')} | {c['target']} | {c['severity']} | "
                f"{','.join(c['sources'])} | {msg} |"
            )
    else:
        lines.append("_no FAIL checks_")
    lines.append("")

    lines.append(f"## PASS ({len(passes)})")
    lines.append("")
    if passes:
        lines.append("| rule_id | domain | target | sources | message |")
        lines.append("|---|---|---|---|---|")
        for c in sorted(passes, key=lambda x: (x["rule_id"], x["target"])):
            msg = (c.get("message") or "").replace("|", "\\|").replace("\n", " ")[:120]
            lines.append(
                f"| {c['rule_id']} | {c.get('domain', '')} | {c['target']} | "
                f"{','.join(c['sources'])} | {msg} |"
            )
    else:
        lines.append("_no PASS checks (only Polaris natively emits PASS signals)_")
    lines.append("")
    return "\n".join(lines)
