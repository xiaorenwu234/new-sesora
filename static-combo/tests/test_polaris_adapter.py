"""tests/test_polaris_adapter.py：Polaris v10 真实结构解析验证（含 PodResult 回归）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scombo.adapters.polaris import POLARIS_MAP, _parse_results


FIXTURE = Path(__file__).parent / "fixtures" / "polaris_sample.json"


@pytest.fixture
def polaris_data() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_polaris_map_covers_key_check_ids():
    """常量表覆盖关键 check_id，且值均为通用 rule_id（非 CNAA 契约）。"""
    for k in [
        "readinessProbeMissing", "livenessProbeMissing",
        "cpuRequestsMissing", "cpuLimitsMissing",
        "memoryRequestsMissing", "memoryLimitsMissing",
        "tagNotSpecified", "pullPolicyNotAlways",
        "deploymentMissingReplicas", "missingPodDisruptionBudget",
    ]:
        assert k in POLARIS_MAP, f"POLARIS_MAP missing key: {k}"
    # 全部映射值都不得出现 CNAA 契约式命名（大写-数字）
    for rid in POLARIS_MAP.values():
        assert rid.islower() and "-" not in rid


def test_parse_results_dual_state(polaris_data):
    """Success=true → PASS；Success=false → FAIL。"""
    findings = _parse_results(polaris_data)
    by_key = {(f["rule_id"], f["target"], f["check_id"]): f for f in findings if f["rule_id"]}

    # readinessProbeMissing (frontend) Success=false → FAIL
    f = by_key[("missing_readiness_probe", "frontend", "readinessProbeMissing")]
    assert f["status"] == "FAIL"
    assert f["severity"] == "high"  # warn → high

    # livenessProbeMissing (frontend) Success=true → PASS
    assert by_key[("missing_liveness_probe", "frontend", "livenessProbeMissing")]["status"] == "PASS"


def test_podresult_container_checks_are_parsed(polaris_data):
    """回归：v10 容器级检查位于 PodResult.ContainerResults，必须被解析到。"""
    findings = _parse_results(polaris_data)
    ids = {f["check_id"] for f in findings}
    for probe in ["readinessProbeMissing", "tagNotSpecified", "cpuRequestsMissing", "memoryRequestsMissing"]:
        assert probe in ids, f"PodResult.ContainerResults 漏解析: {probe}"

    by_key = {(f["rule_id"], f["target"], f["check_id"]): f for f in findings if f["rule_id"]}
    # tagNotSpecified (frontend) Success=false → unpinned_image_tag / critical (danger)
    f = by_key[("unpinned_image_tag", "frontend", "tagNotSpecified")]
    assert f["status"] == "FAIL"
    assert f["severity"] == "critical"
    # pullPolicyNotAlways Success=true → pull_policy_not_always / PASS
    assert by_key[("pull_policy_not_always", "frontend", "pullPolicyNotAlways")]["status"] == "PASS"


def test_top_level_and_podresult_pod_checks(polaris_data):
    """顶层 ctrl.Results 与 PodResult.Results 都要扫。"""
    by_key = {}
    for f in _parse_results(polaris_data):
        if f["rule_id"]:
            by_key[(f["rule_id"], f["target"], f["check_id"])] = f
    # 顶层 pod 级：deploymentMissingReplicas / missingPodDisruptionBudget
    assert ("single_replica_no_hpa", "frontend", "deploymentMissingReplicas") in by_key
    assert ("missing_pdb", "frontend", "missingPodDisruptionBudget") in by_key


def test_parse_results_out_of_scope_to_raw_only(polaris_data):
    """hostPIDSet 不在 POLARIS_MAP，rule_id 应为 None，由 aggregator 过滤。"""
    findings = _parse_results(polaris_data)
    hp = [f for f in findings if f["check_id"] == "hostPIDSet"]
    assert len(hp) == 1
    assert hp[0]["rule_id"] is None


def test_polaris_score_present(polaris_data):
    assert polaris_data["Score"] == 62
