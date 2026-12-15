"""Test Suite 加载：YAML 定义被评估服务、依赖、启用的检测项与动态测试目标。

对应 Gremlin 的 Test Suite（一组可靠性测试，按服务应用），决定哪些类别对某服务适用。
"""
from __future__ import annotations

from pathlib import Path

import yaml


class Suite:
    def __init__(self, raw: dict, base_dir: Path):
        self.raw = raw
        self.system_id = raw["system_id"]
        self.namespace = raw["namespace"]
        self.detected_risk_checks = raw.get("detected_risk_checks")  # None -> 用默认集
        self.services = raw.get("services", [])
        self.dynamic = raw.get("dynamic_tests", {})
        self.extra_scenarios = raw.get("extra_scenarios", [])

    def service_names(self) -> list[str]:
        return [s["name"] for s in self.services]

    def svc_by_name(self) -> dict:
        return {s["name"]: s for s in self.services}

    def dynamic_targets(self, category_key: str) -> tuple[list[str], list[str]]:
        """返回 (测试类型列表, 目标服务列表)。category_key: redundancy|scalability|dependencies"""
        block = self.dynamic.get(category_key, {})
        tests = block.get("tests", [])
        targets = block.get("targets")
        if targets is None:                     # 未指定则对所有 application 角色服务
            targets = [s["name"] for s in self.services if s.get("role", "application") != "infra"]
        return tests, targets

    @classmethod
    def load(cls, path: str | Path) -> "Suite":
        p = Path(path)
        raw = yaml.safe_load(p.read_text())
        return cls(raw, p.parent)


# 动态测试目标服务集合：service -> set(test_type)
def plan_dynamic_tests(suite: Suite) -> dict[str, list[str]]:
    plan: dict[str, list[str]] = {}
    cat_map = {
        "redundancy": ["pod_failure", "host_failure", "zone_failure"],
        "scalability": ["autoscaling", "cpu_pressure", "memory_pressure"],
        "dependencies": ["dependency_latency", "dependency_failure"],
    }
    for cat_key, all_tests in cat_map.items():
        tests, targets = suite.dynamic_targets(cat_key)
        tests = tests or all_tests
        for svc in targets:
            plan.setdefault(svc, []).extend(tests)
    return plan
