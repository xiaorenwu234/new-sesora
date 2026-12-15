"""计分引擎校准单测：严格对齐 Gremlin 官方文档算例。

运行：cd gremlin-reliability-score && python -m pytest tests/ -q
  或 python -m unittest tests.test_scoring -v
"""
import sys
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

from rscore import scoring                                    # noqa: E402
from rscore.models import TestResult, Category, TestStatus    # noqa: E402


def tr(test_id, cat, status, **kw):
    return TestResult(test_id=test_id, name=test_id, category=cat,
                      service="s", status=status, **kw)


class TestScoring(unittest.TestCase):
    def test_status_score_table(self):
        self.assertEqual(scoring.score_of("PASSED"), 100)
        self.assertEqual(scoring.score_of("EXPIRED"), 75)
        self.assertEqual(scoring.score_of("FAILED"), 50)
        self.assertEqual(scoring.score_of("NOT_RUN"), 0)

    def test_official_redundancy_example(self):
        """官方博客：Redundancy = (Host passed 100 + Zone failed 50)/2 = 75。"""
        tests = [
            tr("host", Category.REDUNDANCY.value, "PASSED"),
            tr("zone", Category.REDUNDANCY.value, "FAILED"),
        ]
        cs, ids = scoring.category_score(tests)
        self.assertEqual(cs, 75.0)
        self.assertEqual(sorted(ids), ["host", "zone"])

    def test_official_three_category(self):
        """3 适用类别等权(33.33)：Red 75 / Scal 100 / Dep 0 -> base 58.333。"""
        tests = [
            tr("host", Category.REDUNDANCY.value, "PASSED"),
            tr("zone", Category.REDUNDANCY.value, "FAILED"),
            tr("cpu", Category.SCALABILITY.value, "PASSED"),
            tr("mem", Category.SCALABILITY.value, "PASSED"),
            tr("dep", Category.DEPENDENCIES.value, "NOT_RUN"),
        ]
        ss = scoring.compute_service_score("s", "ns", tests, ref_now=None)
        cats = {c.category: c for c in ss.categories}
        self.assertAlmostEqual(cats["Redundancy"].score, 75.0, places=4)
        self.assertAlmostEqual(cats["Scalability"].score, 100.0, places=4)
        self.assertAlmostEqual(cats["Dependencies"].score, 0.0, places=4)
        self.assertAlmostEqual(cats["Redundancy"].weight, 100 / 3, places=4)
        self.assertAlmostEqual(ss.base_score, (75 + 100 + 0) / 3, places=4)
        self.assertAlmostEqual(ss.base_score, 58.333333, places=3)

    def test_attempted_not_counted(self):
        tests = [
            tr("a", Category.REDUNDANCY.value, "PASSED"),
            tr("b", Category.REDUNDANCY.value, "ATTEMPTED"),  # 不计入分母
        ]
        cs, ids = scoring.category_score(tests)
        self.assertEqual(cs, 100.0)
        self.assertEqual(ids, ["a"])

    def test_not_applicable_category_excluded(self):
        """依赖类无计入测试 -> 该类不进分母，不拉低总分。"""
        tests = [
            tr("r1", Category.REDUNDANCY.value, "PASSED"),
            tr("d1", Category.DEPENDENCIES.value, "NOT_RUN", applicable=False, counted=False),
        ]
        ss = scoring.compute_service_score("s", "ns", tests)
        cats = {c.category for c in ss.categories}
        self.assertNotIn("Dependencies", cats)
        self.assertEqual(len(ss.categories), 1)
        self.assertAlmostEqual(ss.base_score, 100.0, places=4)  # 唯一类别 Redundancy=100

    def test_expired_folding(self):
        now = 1_700_000_000
        st = scoring.effective_status("PASSED", now - 31 * 86400, now)  # 31 天前通过
        self.assertEqual(st, "EXPIRED")
        st2 = scoring.effective_status("PASSED", now - 5 * 86400, now)  # 5 天内
        self.assertEqual(st2, "PASSED")
        self.assertEqual(scoring.score_of("EXPIRED"), 75)

    def test_extra_credit_additive_cap(self):
        tests = [tr("r", Category.REDUNDANCY.value, "PASSED")]
        ss = scoring.compute_service_score("s", "ns", tests, extra_credit=99)
        self.assertEqual(ss.extra_credit, 10)
        self.assertAlmostEqual(ss.total_score, 110.0, places=4)  # base 100 + 10

    def test_detected_risk_explicit_score(self):
        tests = [
            tr("dr1", Category.DETECTED_RISKS.value, "VULNERABLE", explicit_score=0),
            tr("dr2", Category.DETECTED_RISKS.value, "CLEAR", explicit_score=100),
        ]
        cs, _ = scoring.category_score(tests)
        self.assertEqual(cs, 50.0)  # (0+100)/2

    def test_all_not_run_single_service(self):
        """服务只有未跑的动态测试 -> 类别仍适用(计 0 分)，总分低。"""
        tests = [
            tr("dr", Category.DETECTED_RISKS.value, "CLEAR", explicit_score=100),
            tr("p", Category.REDUNDANCY.value, "NOT_RUN"),
            tr("c", Category.SCALABILITY.value, "NOT_RUN"),
        ]
        ss = scoring.compute_service_score("s", "ns", tests)
        self.assertAlmostEqual(ss.base_score, (100 + 0 + 0) / 3, places=4)

    def test_injection_ineffective_attempted_not_counted(self):
        """注入未生效/服务未跑成属于 ATTEMPTED，不计分；类内仅剩 PASSED 得 100。"""
        tests = [
            tr("cpu", Category.SCALABILITY.value, "PASSED"),
            tr("mem", Category.SCALABILITY.value, "ATTEMPTED"),  # 基础设施未跑成，不惩罚
        ]
        ss = scoring.compute_service_score("s", "ns", tests, ref_now=None)
        cats = {c.category: c for c in ss.categories}
        self.assertAlmostEqual(cats["Scalability"].score, 100.0, places=4)
        self.assertEqual(cats["Scalability"].tests, ["cpu"])

    def test_only_attempted_category_dropped(self):
        """一个类别全为 ATTEMPTED -> 无计入测试 -> 该类不进分母。"""
        tests = [
            tr("r", Category.REDUNDANCY.value, "PASSED"),
            tr("d1", Category.DEPENDENCIES.value, "ATTEMPTED"),
        ]
        ss = scoring.compute_service_score("s", "ns", tests, ref_now=None)
        cats = {c.category for c in ss.categories}
        self.assertNotIn("Dependencies", cats)
        self.assertAlmostEqual(ss.base_score, 100.0, places=4)

    def test_recompute_expires_old_pass(self):
        """recompute：PASSED 且距 ref_now > 30 天 -> 自动折叠为 EXPIRED(75)。"""
        now = 1_700_000_000
        tests = [
            tr("host", Category.REDUNDANCY.value, "PASSED",
               last_run_at=now - 40 * 86400),   # 40 天前通过
            tr("scal", Category.SCALABILITY.value, "PASSED",
               last_run_at=now - 5 * 86400),     # 5 天前通过，仍新鲜
        ]
        ss = scoring.recompute_service_score("s", "ns", tests, ref_now=now)
        cats = {c.category: c for c in ss.categories}
        self.assertEqual(tests[0].status, "EXPIRED")
        self.assertEqual(tests[1].status, "PASSED")
        self.assertAlmostEqual(cats["Redundancy"].score, 75.0, places=4)
        self.assertAlmostEqual(cats["Scalability"].score, 100.0, places=4)
        self.assertAlmostEqual(ss.base_score, (75 + 100) / 2, places=4)

    def test_other_category_participates(self):
        """Other 类别有计入测试时参与等权聚合。"""
        tests = [
            tr("r", Category.REDUNDANCY.value, "PASSED"),
            tr("o", Category.OTHER.value, "FAILED"),
        ]
        ss = scoring.compute_service_score("s", "ns", tests, ref_now=None)
        cats = {c.category for c in ss.categories}
        self.assertIn("Other", cats)
        self.assertAlmostEqual(ss.base_score, (100 + 50) / 2, places=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
