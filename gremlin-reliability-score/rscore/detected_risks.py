"""Detected Risks 静态扫描：基于 K8s 配置事实生成二值风险项（Gremlin: 0 或 100）。

每项映射为一个 TestResult：
- category = "Detected Risks"
- 无风险 -> status=CLEAR, explicit_score=100
- 有风险 -> status=VULNERABLE, explicit_score=0
不适用某检查的服务（如 stateful 不要求多副本、无依赖不要求依赖冗余）标记 applicable=False 剔除。
"""
from __future__ import annotations

from .models import Category, TestResult

# 检查实现注册表：check_key -> fn(facts, service, cluster) -> (vulnerable: bool, detail: str)
# vulnerable=True 表示存在风险(0 分)，False 表示无风险(100 分)


def _replica_redundancy(facts, service, cluster):
    if service.get("role") == "stateful":
        return None, "stateful 服务不要求多副本冗余"
    if facts.replicas >= 2:
        return False, f"replicas={facts.replicas} (>=2)"
    return True, f"单副本 replicas={facts.replicas}，副本删除即中断"


def _resource_limits(facts, service, cluster):
    if facts.has_resource_limits:
        return False, "所有容器设置了资源 limits"
    return True, "缺少 cpu/memory limits，节点资源争用无保障"


def _health_probes(facts, service, cluster):
    if facts.has_liveness_probe and facts.has_readiness_probe:
        return False, "配置了 liveness + readiness 探针"
    if facts.has_readiness_probe:
        return True, "缺少 livenessProbe"
    return True, "缺少 liveness/readiness 探针，故障无法被自动摘除/重启"


def _pdb(facts, service, cluster):
    if service.get("role") == "infra":
        return None, "基础设施服务不要求 PDB"
    if facts.has_pdb:
        return False, "存在 PodDisruptionBudget"
    return True, "无 PDB，自愿中断(节点维护)可能全部摘除副本"


def _autoscaling(facts, service, cluster):
    if service.get("role") == "stateful":
        return None, "有状态服务不做 HPA 检查"
    if facts.has_hpa:
        return False, f"存在 HPA (min={facts.hpa_min})"
    return True, "无 HPA，负载升高无法自动扩容"


def _node_spread(facts, service, cluster):
    # 裸集群单 worker：无法跨节点，作为环境约束记为不适用（交给 Redundancy 动态测试判定）
    if len(cluster.get("worker_nodes", [])) < 2:
        return None, "集群仅单可调度节点，跨节点冗余不适用"
    if len(facts.nodes) >= 2:
        return False, f"副本分布于 {len(facts.nodes)} 个节点"
    return True, f"全部副本集中在 {facts.nodes}，存在节点级单点"


def _dependency_spof(facts, service, cluster):
    deps = service.get("dependencies", [])
    if not deps:
        return None, "无依赖服务，依赖冗余检查不适用"
    # 依赖侧多副本情况由 orchestrator 注入 dep_facts；此处基于 service 声明的 dep 副本判定
    dep_facts = service.get("_dep_facts", {})
    weak = [d for d in deps if dep_facts.get(d, {}).get("replicas", 1) < 2]
    if weak:
        return True, f"依赖存在单点(副本<2): {weak}"
    return False, f"依赖 {deps} 均多副本"


CHECKS = {
    "replica_redundancy": _replica_redundancy,
    "resource_limits": _resource_limits,
    "health_probes": _health_probes,
    "pod_disruption_budget": _pdb,
    "autoscaling": _autoscaling,
    "node_spread": _node_spread,
    "dependency_spof": _dependency_spof,
}

# Gremlin 默认 Detected Risks 检查集（suite 可覆盖）
DEFAULT_CHECKS = ["replica_redundancy", "resource_limits", "health_probes",
                  "pod_disruption_budget", "autoscaling", "node_spread"]


def scan_service(facts, service: dict, cluster: dict,
                 enabled_checks: list[str] | None = None) -> list[TestResult]:
    """对一个服务跑 Detected Risk 检查，返回 TestResult 列表。"""
    checks = enabled_checks or DEFAULT_CHECKS
    results = []
    for key in checks:
        fn = CHECKS.get(key)
        if fn is None:
            continue
        verdict = fn(facts, service, cluster)
        if verdict is None:      # 不应出现，保险
            continue
        vulnerable, detail = verdict
        if vulnerable is None:   # 检查对该服务不适用 -> 剔除
            results.append(TestResult(
                test_id=f"{service['name']}:risk:{key}",
                name=f"Detected Risk: {key}",
                category=Category.DETECTED_RISKS.value,
                service=service["name"],
                status="NOT_APPLICABLE",
                detail=detail, counted=False, applicable=False))
            continue
        results.append(TestResult(
            test_id=f"{service['name']}:risk:{key}",
            name=f"Detected Risk: {key}",
            category=Category.DETECTED_RISKS.value,
            service=service["name"],
            status="VULNERABLE" if vulnerable else "CLEAR",
            detail=detail,
            explicit_score=0 if vulnerable else 100,
            applicable=True, counted=True))
    return results
