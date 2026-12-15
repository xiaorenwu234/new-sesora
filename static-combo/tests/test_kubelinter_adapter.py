"""tests/test_kubelinter_adapter.py：KubeLinter 0.8.3 真实格式解析 + 旧版兜底。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scombo.adapters.kubelinter import KUBELINTER_MAP, _parse_reports


FIXTURE = Path(__file__).parent / "fixtures" / "kubelinter_sample.json"


@pytest.fixture
def kl_data() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_map_keys_are_kebab_case():
    """0.8.3 的 Check 名是 kebab-case，全部映射为通用 rule_id。"""
    for k in ["no-readiness-probe", "latest-tag", "minimum-three-replicas", "host-mounts"]:
        assert k in KUBELINTER_MAP
    for rid in KUBELINTER_MAP.values():
        assert rid.islower() and "-" not in rid


def test_parse_reports_v083(kl_data):
    """回归：0.8.3 每条 Report 直接是 {Check, Diagnostic.Message, Object.K8sObject.Name}，无 Results[]。"""
    findings = _parse_reports(kl_data)
    assert len(findings) == 4
    by_check = {f["check_id"]: f for f in findings}

    # target 取自 Object.K8sObject.Name
    assert by_check["minimum-three-replicas"]["target"] == "frontend"
    assert by_check["minimum-three-replicas"]["rule_id"] == "single_replica_no_hpa"
    assert by_check["latest-tag"]["rule_id"] == "unpinned_image_tag"
    assert by_check["latest-tag"]["severity"] == "high"

    # 未在词表内的 check（dnsconfig-options）rule_id=None，仅进 raw
    assert by_check["dnsconfig-options"]["rule_id"] is None
    # 全部状态为 FAIL（KubeLinter 无原生 PASS）
    assert all(f["status"] == "FAIL" for f in findings)


def test_parse_reports_legacy_diagnostic_type_fallback():
    """旧版 Reports[].Results[].Diagnostic.Type (PascalCase) 兜底仍能解析。"""
    legacy = {
        "Reports": [{
            "Object": {"K8sObject": {"metadata": {"name": "cartservice"}}},
            "Results": [
                {"Diagnostic": {"Type": "ReadinessProbeMissing", "Message": "no readiness"}},
                {"Diagnostic": {"Type": "UntaggedImage", "Message": "latest tag"}},
            ],
        }]
    }
    findings = _parse_reports(legacy)
    assert len(findings) == 2
    assert findings[0]["rule_id"] == "missing_readiness_probe"
    assert findings[0]["target"] == "cartservice"
    assert findings[1]["rule_id"] == "unpinned_image_tag"
