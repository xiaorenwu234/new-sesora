"""scombo/aggregator.py：**纯静态工具结果融合**（不做任何 CNAA 契约解释）。

职责边界：本模块只把 4 款工具产出的通用 `rule_id` 检查按 `(rule_id, target)` 聚合成
最终 `FAIL` / `PASS` 状态，保留 provenance、最高 severity、代表性 message。

核心不变量（与评估框架无关）：
1. --tools 子集消融：只处理传入的 ToolResult 列表，天然支持任意子集组合；
2. Union + Provenance：同 (rule_id, target) 合并，保留最高 severity 与全部 sources；
3. FAIL 优先：同 (rule_id, target) 只要任一工具报 FAIL，最终 status = FAIL；
   全部命中工具均 PASS 才输出 PASS。
   注意：本模块**不判断** PASS 是否足以推出某契约 COMPLIANT，那是 CNAA 映射层的职责。

rule_id=None 的条目（超出规则词表）不进 checks，只保留在 raw。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import (
    CheckFinding,
    SEVERITY_ORDER,
    STATUS_FAIL,
    STATUS_PASS,
    ToolResult,
    domain_of,
)


@dataclass
class AggregationResult:
    failed: list[CheckFinding] = field(default_factory=list)
    passed: list[CheckFinding] = field(default_factory=list)
    checks: list[CheckFinding] = field(default_factory=list)          # failed + passed 全集
    raw_counts: dict[str, int] = field(default_factory=dict)          # 每工具原始 finding 数
    per_tool_map_counts: dict[str, int] = field(default_factory=dict)  # 每工具映射到 rule_id 的数量


def aggregate(tool_results: list[ToolResult]) -> AggregationResult:
    """融合多工具结果为通用 rule_id 检查集合。

    Args:
        tool_results: 已运行的适配器结果（ok=False 的项会被跳过）
    """
    # ── Step 1：按 (rule_id, target) 分桶 ──
    bucket: dict[tuple[str, str], dict] = {}
    raw_counts: dict[str, int] = {}
    per_tool_map_counts: dict[str, int] = {}

    for tr in tool_results:
        if not tr.ok:
            continue
        raw_counts[tr.tool] = len(tr.findings)
        mapped = 0
        for f in tr.findings:
            rid = f.get("rule_id")
            if not rid:
                continue  # 超规则范围，仅保留在 raw
            tgt = f.get("target", "unknown")
            mapped += 1
            key = (rid, tgt)
            entry = bucket.setdefault(key, {
                "domain": f.get("domain") or domain_of(rid),
                "severities": [],
                "sources": set(),
                "fail_msgs": [],
                "pass_msgs": [],
            })
            entry["severities"].append(f.get("severity", "medium"))
            entry["sources"].add(tr.tool)
            if f.get("status", STATUS_FAIL) == STATUS_FAIL:
                entry["fail_msgs"].append(f.get("message", ""))
            else:
                entry["pass_msgs"].append(f.get("message", ""))
        per_tool_map_counts[tr.tool] = mapped

    # ── Step 2：判定 FAIL / PASS（FAIL 优先） ──
    failed: list[CheckFinding] = []
    passed: list[CheckFinding] = []

    for (rid, tgt), entry in bucket.items():
        max_sev = _max_severity(entry["severities"])
        sources = sorted(entry["sources"])
        domain = entry["domain"]
        if entry["fail_msgs"]:
            failed.append(CheckFinding(
                rule_id=rid, target=tgt, status=STATUS_FAIL, domain=domain,
                severity=max_sev, sources=sources,
                message=_pick_message(entry["fail_msgs"]),
            ))
        else:
            passed.append(CheckFinding(
                rule_id=rid, target=tgt, status=STATUS_PASS, domain=domain,
                severity=max_sev, sources=sources,
                message=_pick_message(entry["pass_msgs"]),
            ))

    return AggregationResult(
        failed=failed,
        passed=passed,
        checks=failed + passed,
        raw_counts=raw_counts,
        per_tool_map_counts=per_tool_map_counts,
    )


# ──────────────────────────────────────────────
# 内部工具
# ──────────────────────────────────────────────

def _max_severity(sevs: list[str]) -> str:
    if not sevs:
        return "medium"
    return max(sevs, key=lambda s: SEVERITY_ORDER.get(s, 0))


def _pick_message(msgs: list[str]) -> str:
    """多条同源消息时取最长（通常包含更多细节）。"""
    msgs = [m for m in msgs if m]
    if not msgs:
        return ""
    return max(msgs, key=len)
