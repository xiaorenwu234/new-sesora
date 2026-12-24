"""tests/test_fastfi_adapter.py：FastFI → CNAA 映射适配器离线单测。

全部用内联构造的中立报告/画像 + 真实冻结映射表（fastfi_mapping.yaml），
不依赖集群、不依赖真实 run。锁定关键语义：
- VALID 方案 → RES-005 VIOLATED，target=caller（调用图边推导，与 GT
  RES-005 target 语义一致），落 validated_runtime_findings；
- 同 caller 多方案聚合为一条 finding（trigger_tests 列表）；
- 非 critical caller 跳过（RES-005 applicability）并记审计；
- INEFFECTIVE 尝试不定罪亦不证合规，仅计 baseline_supported；
- infra caller 剔除；无 COMPLIANT 输出；
- 缺 call_graph_edges（旧报告）→ 无 finding，审计标记。
"""
import unittest
from pathlib import Path

from evaluation.baselines.fastfi_adapter import adapt, load_mapping, _svc_of

MAPPING = load_mapping(Path(__file__).resolve().parents[1]
                       / "evaluation" / "baselines" / "fastfi_mapping.yaml")

PROFILE = {
    "system_id": "test-sys",
    "critical_services": ["frontend", "checkoutservice"],
    "infra_services": ["loadgenerator"],
}

EDGES = [
    ["frontend-v1-None", "checkoutservice-v1-/PlaceOrder"],
    ["frontend-v1-None", "recommendationservice-v1-/ListRecommendations"],
    ["checkoutservice-v1-/PlaceOrder", "paymentservice-v1-/Charge"],
    ["checkoutservice-v1-/PlaceOrder", "emailservice-v1-/SendOrderConfirmation"],
    ["recommendationservice-v1-/ListRecommendations", "productcatalogservice-v1-/ListProducts"],
    ["frontend-v1-None", "productcatalogservice-v1-/GetProduct"],
    ["checkoutservice-v1-/PlaceOrder", "productcatalogservice-v1-/GetProduct"],
]


def _sol(service, op, version="v1"):
    return [{"service": service, "version": version, "operation": op}]


def _report(valid, edges=EDGES):
    return {"run_id": "t", "method": "fastfi", "system_id": "test-sys",
            "valid_solutions": valid, "n_valid": len(valid), "n_invalid": 0,
            "attempts": len(valid), "call_graph_edges": edges,
            "algorithm_time_s": 0.1, "end_to_end_s": 10.0}


def _attempt(service, op, state):
    return {"solution": _sol(service, op), "state": state}


class TestFastFIAdapter(unittest.TestCase):
    def test_valid_solution_violated_caller(self):
        rep = adapt(_report([_sol("paymentservice", "/Charge")]), [], MAPPING, PROFILE)
        fs = rep["validated_runtime_findings"]
        self.assertEqual(len(fs), 1)
        self.assertEqual((fs[0]["contract_id"], fs[0]["target"], fs[0]["state"]),
                         ("RES-005", "checkoutservice", "VIOLATED"))
        self.assertEqual(rep["compliance_findings"], [])
        self.assertEqual(rep["compliant"], [])

    def test_multi_caller_and_dedup(self):
        rep = adapt(_report([_sol("productcatalogservice", "/GetProduct"),
                             _sol("paymentservice", "/Charge")]), [], MAPPING, PROFILE)
        targets = sorted(f["target"] for f in rep["validated_runtime_findings"])
        # GetProduct 的 caller=frontend+checkoutservice；Charge 的 caller=checkoutservice
        self.assertEqual(targets, ["checkoutservice", "frontend"])
        co = next(f for f in rep["validated_runtime_findings"]
                  if f["target"] == "checkoutservice")
        self.assertEqual(len(co["trigger_tests"]), 2)   # 两方案聚合一条

    def test_non_critical_caller_skipped(self):
        # ListProducts 唯一 caller=recommendationservice（非 critical）→ 无 finding
        rep = adapt(_report([_sol("productcatalogservice", "/ListProducts")]),
                    [], MAPPING, PROFILE)
        self.assertEqual(rep["validated_runtime_findings"], [])
        self.assertIn("recommendationservice",
                      rep["audit"]["skipped_non_critical_callers"])

    def test_ineffective_supported_no_verdict(self):
        rep = adapt(_report([]),
                    [_attempt("paymentservice", "/Charge", "INEFFECTIVE")],
                    MAPPING, PROFILE)
        self.assertEqual(rep["validated_runtime_findings"], [])
        self.assertIn(["RES-005", "checkoutservice"], rep["baseline_supported"])

    def test_valid_and_invalid_both_supported(self):
        rep = adapt(_report([_sol("paymentservice", "/Charge")]),
                    [_attempt("paymentservice", "/Charge", "VALID"),
                     _attempt("emailservice", "/SendOrderConfirmation", "INEFFECTIVE")],
                    MAPPING, PROFILE)
        self.assertIn(["RES-005", "checkoutservice"], rep["baseline_supported"])
        self.assertEqual(len(rep["validated_runtime_findings"]), 1)

    def test_no_edges_no_findings(self):
        rep = adapt(_report([_sol("paymentservice", "/Charge")], edges=[]),
                    [], MAPPING, PROFILE)
        self.assertEqual(rep["validated_runtime_findings"], [])
        self.assertFalse(rep["audit"]["call_graph_edges_present"])

    def test_svc_of_hyphenated_name(self):
        self.assertEqual(_svc_of("ts-travel-service-v1-/query"), "ts-travel-service")
        self.assertEqual(_svc_of("frontend-v1-None"), "frontend")


if __name__ == "__main__":
    unittest.main()