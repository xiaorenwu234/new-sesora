"""tests/test_detection_metrics.py：detection_metrics 的 NOT_APPLICABLE 排除语义。

锁定 v4 扩标引入的口径：
- GT 中 expected_state=NOT_APPLICABLE 的对（infra/叶子服务依赖契约）属评估范围外，
  其上的 VIOLATED/COMPLIANT 声称不计 TP/FP，仅以 na_claims 审计计数保留可见性；
- NOT_APPLICABLE 不进 coverage_of_gt 分母；
- pending_review 条目仍被 load_ground_truth 排除（v3 既有语义不回归）。
"""
import unittest

from evaluation.metrics.detection_metrics import evaluate


GT = [
    {"contract_id": "SCA-001", "target": "frontend", "expected_state": "VIOLATED"},
    {"contract_id": "RES-004", "target": "frontend", "expected_state": "COMPLIANT"},
    {"contract_id": "RES-001", "target": "emailservice", "expected_state": "NOT_APPLICABLE"},
    {"contract_id": "DEP-001", "target": "loadgenerator", "expected_state": "NOT_APPLICABLE"},
]


def _report(violated=(), compliant=()):
    return {
        "compliance_findings": [
            {"contract_id": c, "target": t, "state": "VIOLATED"} for c, t in violated],
        "compliant": [
            {"contract_id": c, "target": t, "state": "COMPLIANT"} for c, t in compliant],
    }


class DetectionMetricsNATest(unittest.TestCase):
    def test_na_claims_not_counted_as_fp(self):
        r = evaluate(_report(violated=[("SCA-001", "frontend"),
                                       ("RES-001", "emailservice"),
                                       ("DEP-001", "loadgenerator")]), GT)
        self.assertEqual(r["tp"], 1)
        self.assertEqual(r["fp"], 0)
        self.assertEqual(r["na_claims"], 2)
        self.assertEqual(r["precision"], 1.0)

    def test_na_compliant_claim_not_counted(self):
        r = evaluate(_report(violated=[("SCA-001", "frontend")],
                             compliant=[("RES-004", "frontend"),
                                        ("RES-001", "emailservice")]), GT)
        self.assertEqual(r["false_compliant"], 0)
        self.assertEqual(r["na_claims"], 1)
        # coverage 分母只含 VIOLATED/COMPLIANT 的 GT 对（2 条）
        self.assertEqual(r["coverage_of_gt"], 1.0)

    def test_no_na_claims_zero(self):
        r = evaluate(_report(violated=[("SCA-001", "frontend")]), GT)
        self.assertEqual(r["na_claims"], 0)
        self.assertEqual(r["recall"], 1.0)


if __name__ == "__main__":
    unittest.main()