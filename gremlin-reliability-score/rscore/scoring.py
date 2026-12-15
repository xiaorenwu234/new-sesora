"""Gremlin Reliability Score 计分引擎（纯函数，零外部依赖，可离线单测）。

严格实现官方三步算法：
1) 每个测试按状态映射为 0-100 分（Detected Risks 为 0/100）；
2) 每个类别分 = 类内计入测试分数的算术平均；
3) 服务总分 = 各"适用"类别等权聚合（weight = 100 / 适用类别数），不适用类别剔除不进分母。
Extra Credit 只加不减，封顶 10。
"""
from __future__ import annotations

from typing import Iterable

from .models import (
    Category, TestStatus, TestResult, CategoryScore, ServiceScore,
    STATUS_SCORE, COUNTED_STATUSES,
)

# Gremlin 官方：曾通过但超过一个月未跑 -> Expired
EXPIRY_DAYS = 30
SECONDS_PER_DAY = 86400


def score_of(status: str) -> int:
    """状态 -> 分数；ATTEMPTED / 未知 -> 不计入（调用方需过滤）。"""
    return STATUS_SCORE.get(status, 0)


def effective_status(status: str, last_run_at: float, ref_now: float,
                     expiry_days: int = EXPIRY_DAYS) -> str:
    """把"通过但过期"折叠为 EXPIRED 状态。

    仅当原始判定为 PASSED 且距上次跑完超过 expiry_days 天时转 EXPIRED；
    其余状态原样返回。
    """
    if status == TestStatus.PASSED.value and last_run_at > 0:
        age_days = (ref_now - last_run_at) / SECONDS_PER_DAY
        if age_days > expiry_days:
            return TestStatus.EXPIRED.value
    return status


def _is_counted(t: TestResult) -> bool:
    """计入分母：适用、非 ATTEMPTED、且（有显式分数或状态在计分表内）。"""
    if not (t.applicable and t.counted):
        return False
    return t.explicit_score is not None or t.status in COUNTED_STATUSES


def category_score(tests: Iterable[TestResult]) -> tuple[float, list[str]]:
    """类别分 = 计入测试分数的算术平均。返回 (分数, 计入的 test_id 列表)。

    无计入测试时返回 (0.0, [])（调用方据此判定类别是否适用）。
    """
    counted = [t for t in tests if _is_counted(t)]
    if not counted:
        return 0.0, []
    total = sum(t.score() for t in counted)
    return total / len(counted), [t.test_id for t in counted]


def applicable_categories(tests: Iterable[TestResult]) -> list[str]:
    """一个服务存在"计入测试"的类别才视为适用类别（Gremlin: 不适用类别不进分母）。"""
    seen: dict[str, int] = {}
    for t in tests:
        if _is_counted(t):
            seen[t.category] = seen.get(t.category, 0) + 1
    return list(seen.keys())


def compute_service_score(
    service: str,
    namespace: str,
    tests: list[TestResult],
    extra_credit: int = 0,
    run_id: str = "",
    ref_now: float | None = None,
    expiry_days: int = EXPIRY_DAYS,
) -> ServiceScore:
    """三步聚合出服务 Reliability Score。

    tests 的 status 应已是 effective_status 折叠后的最终状态；本函数不再改写状态，
    只做分类平均与等权聚合。
    """
    if ref_now is not None:
        for t in tests:
            t.status = effective_status(t.status, t.last_run_at, ref_now, expiry_days)

    cats = applicable_categories(tests)
    n = len(cats)
    weight = (100.0 / n) if n else 0.0

    category_scores: list[CategoryScore] = []
    base = 0.0
    for cat in cats:
        cat_tests = [t for t in tests if t.category == cat]
        cs, ids = category_score(cat_tests)
        contribution = weight * cs / 100.0
        category_scores.append(CategoryScore(
            category=cat, score=cs, weight=weight, contribution=contribution, tests=ids))
        base += contribution

    # 类别按 Gremlin 语义稳定排序
    order = [Category.DETECTED_RISKS.value, Category.REDUNDANCY.value,
             Category.SCALABILITY.value, Category.DEPENDENCIES.value, Category.OTHER.value]
    category_scores.sort(key=lambda c: order.index(c.category) if c.category in order else 99)

    ec = max(0, min(int(extra_credit), 10))   # Extra Credit 只加不减，封顶 10
    return ServiceScore(
        service=service, namespace=namespace,
        categories=category_scores,
        base_score=base,
        extra_credit=ec,
        total_score=base + ec,
        tests=tests,
        run_id=run_id,
    )


def recompute_service_score(
    service: str,
    namespace: str,
    tests: list[TestResult],
    ref_now: float,
    extra_credit: int = 0,
    run_id: str = "",
    expiry_days: int = EXPIRY_DAYS,
) -> ServiceScore:
    """从历史快照重算分：不执行新测试，只用历史 tests 列表 + 新 ref_now 重算 effective_status。

    这是让 EXPIRED 在实跑中真正生效的入口。
    """
    # 强制用新 ref_now 重算所有状态
    for t in tests:
        t.status = effective_status(t.status, t.last_run_at, ref_now, expiry_days)

    return compute_service_score(service, namespace, tests, extra_credit, run_id,
                                ref_now=None, expiry_days=expiry_days)


def team_average(service_scores: list[ServiceScore]) -> float:
    """团队/系统层面：各服务 total_score 的算术平均。"""
    if not service_scores:
        return 0.0
    return sum(s.total_score for s in service_scores) / len(service_scores)
