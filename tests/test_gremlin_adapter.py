"""tests/test_gremlin_adapter.py：gremlin → CNAA 映射适配器离线单测。

全部用内联构造的 gremlin 报告/映射/画像，不依赖集群、不依赖真实 run。
锁定关键语义（模式对齐 test_static_combo_adapter.py）：
- RES-004：health_probes CLEAR 门控 COMPLIANT；pod_failure FAILED 优先判
  VIOLATED（动态证据压过静态门控），且落 validated_runtime_findings；
- 动态 PASSED 一律不判 COMPLIANT（dependency_latency/failure PASSED 无合规输出）；
- SCA-001 复合语义：双 VULNERABLE 才 VIOLATED；replicas>=2 或 HPA 任一 CLEAR
  即 COMPLIANT（OR 门控）；缺任一信号不猜测；
- SCA-002：resource_limits CLEAR 不判 COMPLIANT（只查 limits 不查 requests）；
- EXPIRED/NOT_RUN/ATTEMPTED 无信号但仍计 supported；NOT_APPLICABLE 剔除；
- infra_services 全部剔除；SCA-001 对 stateful_services 剔除但其它契约保留；
- 未映射键（PDB/cpu_pressure/other 场景）仅入 audit，不产生契约判定。
"""
import unittest

from evaluation.baselines.gremlin_adapter import adapt


MAPPING = {
    "version": 1,
    "tests": {
        "risk:replica_redundancy": {"contract_id": "SCA-001", "kind": "static",
                                    "pass_implies_compliant": True},
        "risk:autoscaling": {"contract_id": "SCA-001", "kind": "static",
                             "pass_implies_compliant": True},
        "risk:resource_limits": {"contract_id": "SCA-002", "kind": "static",
                                 "pass_implies_compliant": False},
        "risk:health_probes": {"contract_id": "RES-004", "kind": "static",
                               "pass_implies_compliant": True},
        "pod_failure": {"contract_id": "RES-004", "kind": "dynamic",
                        "pass_implies_compliant": False},
        "autoscaling": {"contract_id": "SCA-001", "kind": "dynamic",
                        "pass_implies_compliant": False},
        "dependency_latency": {"contract_id": "RES-001", "kind": "dynamic",
                               "pass_implies_compliant": False},
        "dependency_failure": {"contract_id": "RES-005", "kind": "dynamic",
                               "pass_implies_compliant": False},
    },
    "contracts": {
        "SCA-001": {"severity": "medium",
                    "violated_requires_all": ["risk:replica_redundancy", "risk:autoscaling"],
                    "compliant_requires_any": ["risk:replica_redundancy", "risk:autoscaling"]},
        "SCA-002": {"severity": "medium"},
        "RES-004": {"severity": "high", "compliant_requires": ["risk:health_probes"]},
        "RES-001": {"severity": "high"},
        "RES-005": {"severity": "critical"},
    },
}

PROFILE = {
    "system_id": "test-sys",
    "infra_services": ["loadgenerator"],
    "stateful_services": ["redis-cart"],
}


def _t(service, key, status, detail=""):
    applicable = status != "NOT_APPLICABLE"
    return {"test_id": f"{service}:{key}", "name": key, "category": "x",
            "service": service, "status": status,
            "detail": detail or f"{key}@{service}:{status}",
            "counted": applicable, "applicable": applicable}


def _report(tests):
    by_svc = {}
    for t in tests:
        by_svc.setdefault(t["service"], []).append(t)
    return {"run_id": "r1", "system_id": "test-sys",
            "services": [{"service": s, "tests": ts} for s, ts in by_svc.items()]}


def _pairs(report, section):
    return {(f["contract_id"], f["target"]) for f in report[section]}


class GremlinAdapterTest(unittest.TestCase):
    def test_res004_dynamic_fail_overrides_static_clear(self):
        # frontend: 探针 CLEAR 但 pod_failure FAILED -> VIOLATED（运行期分区），不得 COMPLIANT
        r = adapt(_report([
            _t("frontend", "risk:health_probes", "CLEAR"),
            _t("frontend", "pod_failure", "FAILED"),
        ]), MAPPING, PROFILE)
        self.assertIn(("RES-004", "frontend"), _pairs(r, "validated_runtime_findings"))
        self.assertNotIn(("RES-004", "frontend"), _pairs(r, "compliant"))
        self.assertNotIn(("RES-004", "frontend"), _pairs(r, "compliance_findings"))

    def test_res004_compliant_needs_probe_gate(self):
        r = adapt(_report([
            _t("currencyservice", "risk:health_probes", "CLEAR"),     # -> COMPLIANT
            _t("emailservice", "risk:health_probes", "VULNERABLE"),   # -> VIOLATED(静态分区)
            _t("paymentservice", "pod_failure", "PASSED"),            # 无探针信号 -> 未判定
        ]), MAPPING, PROFILE)
        self.assertIn(("RES-004", "currencyservice"), _pairs(r, "compliant"))
        self.assertIn(("RES-004", "emailservice"), _pairs(r, "compliance_findings"))
        self.assertNotIn(("RES-004", "paymentservice"), _pairs(r, "compliant"))
        self.assertNotIn(("RES-004", "paymentservice"), _pairs(r, "compliance_findings"))
        self.assertNotIn(("RES-004", "paymentservice"),
                         _pairs(r, "validated_runtime_findings"))
        # 未判定但仍在适用范围内
        self.assertIn(["RES-004", "paymentservice"], r["baseline_supported"])

    def test_dynamic_passed_never_compliant(self):
        # checkout 双依赖测试 PASSED：不得判 RES-001/RES-005 COMPLIANT
        r = adapt(_report([
            _t("checkoutservice", "dependency_latency", "PASSED"),
            _t("checkoutservice", "dependency_failure", "PASSED"),
        ]), MAPPING, PROFILE)
        self.assertEqual(r["compliant"], [])
        sup = {tuple(x) for x in r["baseline_supported"]}
        self.assertIn(("RES-001", "checkoutservice"), sup)
        self.assertIn(("RES-005", "checkoutservice"), sup)

    def test_dynamic_failed_maps_to_res_contract(self):
        r = adapt(_report([
            _t("frontend", "dependency_latency", "FAILED"),
            _t("frontend", "dependency_failure", "FAILED"),
        ]), MAPPING, PROFILE)
        viol = _pairs(r, "validated_runtime_findings")
        self.assertIn(("RES-001", "frontend"), viol)
        self.assertIn(("RES-005", "frontend"), viol)

    def test_sca001_joint_violation_and_or_gate(self):
        r = adapt(_report([
            # 单副本 + 无 HPA -> VIOLATED
            _t("frontend", "risk:replica_redundancy", "VULNERABLE"),
            _t("frontend", "risk:autoscaling", "VULNERABLE"),
            # 多副本 + 无 HPA -> COMPLIANT（OR 门控）
            _t("productcatalogservice", "risk:replica_redundancy", "CLEAR"),
            _t("productcatalogservice", "risk:autoscaling", "VULNERABLE"),
            # 单副本 + 有 HPA -> COMPLIANT（OR 门控）
            _t("adservice", "risk:replica_redundancy", "VULNERABLE"),
            _t("adservice", "risk:autoscaling", "CLEAR"),
            # 只有单副本信号、缺 HPA 信号 -> 未判定（不猜测）
            _t("cartservice", "risk:replica_redundancy", "VULNERABLE"),
        ]), MAPPING, PROFILE)
        self.assertIn(("SCA-001", "frontend"), _pairs(r, "compliance_findings"))
        self.assertIn(("SCA-001", "productcatalogservice"), _pairs(r, "compliant"))
        self.assertIn(("SCA-001", "adservice"), _pairs(r, "compliant"))
        self.assertNotIn(("SCA-001", "cartservice"), _pairs(r, "compliance_findings"))
        self.assertNotIn(("SCA-001", "cartservice"), _pairs(r, "compliant"))

    def test_sca002_clear_not_compliant(self):
        r = adapt(_report([
            _t("frontend", "risk:resource_limits", "CLEAR"),
            _t("checkoutservice", "risk:resource_limits", "VULNERABLE"),
        ]), MAPPING, PROFILE)
        self.assertNotIn(("SCA-002", "frontend"), _pairs(r, "compliant"))
        self.assertIn(("SCA-002", "checkoutservice"), _pairs(r, "compliance_findings"))
        self.assertIn(["SCA-002", "frontend"], r["baseline_supported"])

    def test_no_signal_statuses_undecided_but_supported(self):
        r = adapt(_report([
            _t("frontend", "pod_failure", "NOT_RUN"),
            _t("checkoutservice", "dependency_latency", "EXPIRED"),
            _t("cartservice", "pod_failure", "ATTEMPTED"),
            _t("frontend", "host_failure", "NOT_APPLICABLE"),
        ]), MAPPING, PROFILE)
        self.assertEqual(r["compliance_findings"], [])
        self.assertEqual(r["validated_runtime_findings"], [])
        self.assertEqual(r["compliant"], [])
        sup = {tuple(x) for x in r["baseline_supported"]}
        self.assertIn(("RES-004", "frontend"), sup)
        self.assertIn(("RES-001", "checkoutservice"), sup)
        self.assertIn(("RES-004", "cartservice"), sup)
        # NOT_APPLICABLE 的 host_failure 未映射且不在范围，不产生 supported
        self.assertEqual(r["audit"]["ignored_no_signal"]["NOT_RUN"], 1)
        self.assertEqual(r["audit"]["ignored_no_signal"]["EXPIRED"], 1)
        self.assertEqual(r["audit"]["ignored_no_signal"]["ATTEMPTED"], 1)

    def test_infra_and_stateful_filtering(self):
        r = adapt(_report([
            _t("loadgenerator", "risk:replica_redundancy", "VULNERABLE"),
            _t("loadgenerator", "risk:autoscaling", "VULNERABLE"),
            _t("redis-cart", "risk:replica_redundancy", "VULNERABLE"),
            _t("redis-cart", "risk:autoscaling", "VULNERABLE"),
            _t("redis-cart", "risk:resource_limits", "VULNERABLE"),
        ]), MAPPING, PROFILE)
        sup = {tuple(x) for x in r["baseline_supported"]}
        self.assertFalse(any(t == "loadgenerator" for _, t in sup))
        self.assertNotIn(("SCA-001", "redis-cart"), sup)
        self.assertIn(("SCA-002", "redis-cart"), sup)
        self.assertIn(("SCA-002", "redis-cart"), _pairs(r, "compliance_findings"))

    def test_unmapped_and_other_scenarios_only_in_audit(self):
        r = adapt(_report([
            _t("frontend", "risk:pod_disruption_budget", "VULNERABLE"),
            _t("frontend", "cpu_pressure", "FAILED"),
            _t("frontend", "other:frontend-cascade-resilience", "FAILED"),
            _t("frontend", "risk:health_probes", "CLEAR"),
        ]), MAPPING, PROFILE)
        unmapped = r["audit"]["unmapped_test_keys"]
        self.assertIn("risk:pod_disruption_budget", unmapped)
        self.assertIn("cpu_pressure", unmapped)
        self.assertIn("other:frontend-cascade-resilience", unmapped)
        # 未映射键不产生任何契约判定；RES-004 门控不受影响
        self.assertEqual(_pairs(r, "compliance_findings"), set())
        self.assertEqual(_pairs(r, "validated_runtime_findings"), set())
        self.assertIn(("RES-004", "frontend"), _pairs(r, "compliant"))

    def test_duplicate_test_fail_wins(self):
        # 同键重复（主测试 + 场景复跑）：FAIL 优先保留
        r = adapt(_report([
            _t("frontend", "pod_failure", "PASSED"),
            _t("frontend", "pod_failure", "FAILED"),
        ]), MAPPING, PROFILE)
        self.assertIn(("RES-004", "frontend"), _pairs(r, "validated_runtime_findings"))


if __name__ == "__main__":
    unittest.main()