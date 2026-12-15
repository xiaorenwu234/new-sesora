"""Gremlin Reliability Score 数据模型。

严格对齐 Gremlin.com 官方文档语义：
- 单个可靠性测试有四档分数（Passed/Expired/Failed/Not yet run），另有 Attempted 不计入。
- Detected Risks 每项只 0/100。
- 测试按类别分组，类别分 = 类内测试算术平均；服务总分 = 各适用类别等权聚合。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any


def now() -> float:
    return time.time()


class TestStatus(str, Enum):
    """官方四档 + Attempted（不计入分母）。"""
    PASSED = "PASSED"          # 通过且近期跑过 -> 100
    EXPIRED = "EXPIRED"        # 曾通过但 >30 天未跑 -> 75
    FAILED = "FAILED"          # 跑了但失败（Health Check 变红）-> 50
    NOT_RUN = "NOT_RUN"        # 从未跑过 -> 0
    ATTEMPTED = "ATTEMPTED"    # 异常未跑完 -> 不计入分母


# 官方计分表（docs: reliability-management-reliability-score）
STATUS_SCORE: dict[str, int] = {
    TestStatus.PASSED.value: 100,
    TestStatus.EXPIRED.value: 75,
    TestStatus.FAILED.value: 50,
    TestStatus.NOT_RUN.value: 0,
}

# 计入分母的状态（ATTEMPTED 不在其中）
COUNTED_STATUSES = set(STATUS_SCORE.keys())


class Category(str, Enum):
    """Gremlin 预定义类别（Custom Test Suite 可增删）。"""
    DETECTED_RISKS = "Detected Risks"
    REDUNDANCY = "Redundancy"
    SCALABILITY = "Scalability"
    DEPENDENCIES = "Dependencies"
    OTHER = "Other"


@dataclass
class Service:
    """被评估服务（对应 Gremlin 的 service：一组功能，可跨多个部署）。"""
    name: str
    namespace: str
    kind: str = "Deployment"        # Deployment | StatefulSet
    role: str = "application"       # application | stateful | infra
    is_critical: bool = False
    # 依赖的服务名列表（用于判定 Dependencies 类别是否适用及 SPOF 风险）
    dependencies: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TestResult:
    """一个可靠性测试在一次 run 中的结果。"""
    test_id: str
    name: str
    category: str                   # Category 值
    service: str                    # 观测/被测服务
    status: str                     # TestStatus 值（Detected Risks 用 VULNERABLE/CLEAR）
    last_run_at: float = 0.0        # 上次真正跑完的时间（判定 EXPIRED 用）
    detail: str = ""                # 判定说明（注入信号、健康检查结果等）
    counted: bool = True            # 是否计入分母（ATTEMPTED/不适用=False）
    applicable: bool = True         # 该测试是否适用当前服务
    explicit_score: int | None = None  # 覆盖分数：Detected Risks 二值 0/100 用

    def score(self) -> int:
        if self.explicit_score is not None:
            return self.explicit_score
        return STATUS_SCORE.get(self.status, 0)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CategoryScore:
    category: str
    score: float                    # 类别分（0-100）
    weight: float                   # 该类别对总分的权重 = 100 / 适用类别数
    contribution: float             # 对服务总分的贡献 = weight * score / 100
    tests: list[str] = field(default_factory=list)   # 计入的 test_id

    def to_dict(self) -> dict:
        d = asdict(self)
        d["score"] = round(self.score, 2)
        d["contribution"] = round(self.contribution, 3)
        return d


@dataclass
class ServiceScore:
    service: str
    namespace: str
    categories: list[CategoryScore] = field(default_factory=list)
    base_score: float = 0.0         # 三类别聚合分（0-100）
    extra_credit: int = 0           # 0-10
    total_score: float = 0.0        # base + extra_credit（可 > 100）
    tests: list[TestResult] = field(default_factory=list)
    run_id: str = ""
    computed_at: float = field(default_factory=now)

    def to_dict(self) -> dict:
        return {
            "service": self.service,
            "namespace": self.namespace,
            "base_score": round(self.base_score, 2),
            "extra_credit": self.extra_credit,
            "total_score": round(self.total_score, 2),
            "categories": [c.to_dict() for c in self.categories],
            "tests": [t.to_dict() for t in self.tests],
            "run_id": self.run_id,
            "computed_at": self.computed_at,
        }
