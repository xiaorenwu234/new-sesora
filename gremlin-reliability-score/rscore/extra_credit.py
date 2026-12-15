"""Extra Credit：Gremlin 附加分（只加不减、每服务封顶 10、每周重置、去重）。

官方规则：跑额外 Scenario 且含 Health Check、成功通过（无 Health Check 变红）-> 每次 +1，
每服务最多 10 分，每周重置，只会抬高分数不会扣分。

本实现：一个 extra scenario = {name, service, 通过与否}。按 (service, scenario_name, ISO周) 去重，
统计本周内通过的唯一 scenario 数，封顶 10。scenario 结果由 orchestrator 从历史+本次运行汇总。
"""
from __future__ import annotations

import time

WEEK_SECONDS = 7 * 86400
MAX_POINTS = 10


def week_bucket(ts: float | None = None) -> int:
    """把时间戳归一到自 epoch 起的 ISO 周序号（周重置语义）。"""
    ts = ts if ts is not None else time.time()
    return int(ts // WEEK_SECONDS)


def compute_extra_credit(passed_scenarios: list[dict], current_week: int | None = None,
                         enabled: bool = True) -> int:
    """passed_scenarios: [{service, name, passed_at, passed:bool}]。

    返回去重+周过滤后的加分（0-10）。enabled=False 时恒 0。
    """
    if not enabled:
        return 0
    cw = current_week if current_week is not None else week_bucket()
    uniq = set()
    for s in passed_scenarios:
        if not s.get("passed"):
            continue
        if week_bucket(s.get("passed_at", time.time())) != cw:
            continue
        uniq.add(s["name"])           # 每个唯一 scenario 计 1 分
    return min(len(uniq), MAX_POINTS)
