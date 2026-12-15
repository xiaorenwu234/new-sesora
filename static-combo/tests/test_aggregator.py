"""tests/test_aggregator.py：**纯工具融合**逻辑（Union/Provenance/FAIL 优先/容错）。

注意：本套件不再有 COMPLIANT 准入 / infra 过滤 / baseline_supported，那些是 CNAA 侧映射层职责。
"""
from __future__ import annotations

import pytest

from scombo.aggregator import aggregate
from scombo.models import ToolResult


def _mk(tool: str, findings: list[dict]) -> ToolResult:
    return ToolResult(tool=tool, ok=True, findings=findings, raw_json={})


def _f(rule_id, target, status, severity="medium", message=""):
    return {"rule_id": rule_id, "target": target, "status": status,
            "severity": severity, "message": message}


# ──────────────────────────────────────────────
# Union + Provenance
# ──────────────────────────────────────────────

def test_union_dedup_and_provenance():
    """同 (rule_id, target) 多工具命中 → 合并为一条，保留全部 sources 与最高 severity。"""
    results = [
        _mk("polaris", [_f("missing_readiness_probe", "frontend", "FAIL", "medium", "polaris: no readiness")]),
        _mk("kubelinter", [_f("missing_readiness_probe", "frontend", "FAIL", "high", "kubelinter: no-readiness-probe")]),
        _mk("conftest", [_f("missing_readiness_probe", "frontend", "FAIL", "high", "conftest: readinessProbe absent from pod template")]),
    ]
    agg = aggregate(results)
    assert len(agg.failed) == 1
    c = agg.failed[0]
    assert c.sources == ["conftest", "kubelinter", "polaris"]
    assert c.severity == "high"          # 保留最高
    assert c.domain == "resilience"      # 由 models.RULE_DOMAIN 统一解析
    assert "pod template" in c.message   # message 取最长


# ──────────────────────────────────────────────
# FAIL 优先 + PASS 聚合
# ──────────────────────────────────────────────

def test_fail_wins_over_pass():
    """同一 (rule_id, target) 有任一工具 FAIL，则最终 FAIL。"""
    results = [
        _mk("polaris", [_f("missing_resource_requests", "frontend", "PASS", "medium", "cpu requests ok")]),
        _mk("conftest", [_f("missing_resource_requests", "frontend", "FAIL", "medium", "memory request missing")]),
    ]
    agg = aggregate(results)
    assert agg.passed == []
    assert len(agg.failed) == 1
    assert agg.failed[0].sources == ["conftest", "polaris"]


def test_all_pass_yields_pass():
    """全部命中工具 PASS 才输出 PASS。"""
    results = [_mk("polaris", [_f("missing_liveness_probe", "frontend", "PASS", "high", "liveness configured")])]
    agg = aggregate(results)
    assert len(agg.passed) == 1
    assert agg.passed[0].rule_id == "missing_liveness_probe"
    assert agg.failed == []


def test_out_of_scope_rule_id_filtered():
    """rule_id=None 的检查不进 checks，只保留在 raw。"""
    results = [_mk("polaris", [_f(None, "frontend", "FAIL", "critical", "hostPIDSet")])]
    agg = aggregate(results)
    assert agg.checks == []
    assert agg.raw_counts["polaris"] == 1
    assert agg.per_tool_map_counts["polaris"] == 0


# ──────────────────────────────────────────────
# 工具失败容错
# ──────────────────────────────────────────────

def test_unavailable_tool_skipped():
    tr_bad = ToolResult(tool="polaris", ok=False, error="not installed")
    tr_ok = _mk("kubelinter", [_f("missing_readiness_probe", "frontend", "FAIL", "high", "missing")])
    agg = aggregate([tr_bad, tr_ok])
    assert len(agg.failed) == 1
    assert agg.failed[0].sources == ["kubelinter"]
