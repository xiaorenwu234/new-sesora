# Reliability Score 报告 — online-boutique

- Run: `full-03`  命名空间: `online-boutique`
- 计分模型: Gremlin Reliability Score (0-100, Extra Credit 可超 100)
- 系统平均分: **51.46** / 服务数: 12
- 状态计分: {'PASSED': 100, 'EXPIRED': 75, 'FAILED': 50, 'NOT_RUN': 0, 'ATTEMPTED/NOT_APPLICABLE': '不计入'}

## 服务评分总览

| 服务 | Base | Extra | 总分 | 类别分 |
|---|---|---|---|---|
| frontend | 72.5 | 0 | **72.5** | Detected Risks=40(w25) / Redundancy=50(w25) / Scalability=100(w25) / Dependencies=100(w25) |
| checkoutservice | 63.3 | 0 | **63.3** | Detected Risks=40(w33) / Redundancy=50(w33) / Dependencies=100(w33) |
| cartservice | 63.3 | 0 | **63.3** | Detected Risks=40(w33) / Redundancy=50(w33) / Dependencies=100(w33) |
| productcatalogservice | 63.3 | 0 | **63.3** | Detected Risks=40(w33) / Redundancy=50(w33) / Scalability=100(w33) |
| currencyservice | 40.0 | 0 | **40.0** | Detected Risks=40(w100) |
| paymentservice | 40.0 | 0 | **40.0** | Detected Risks=40(w100) |
| shippingservice | 40.0 | 0 | **40.0** | Detected Risks=40(w100) |
| emailservice | 40.0 | 0 | **40.0** | Detected Risks=40(w100) |
| adservice | 40.0 | 0 | **40.0** | Detected Risks=40(w100) |
| recommendationservice | 63.3 | 0 | **63.3** | Detected Risks=40(w33) / Redundancy=50(w33) / Dependencies=100(w33) |
| redis-cart | 66.7 | 0 | **66.7** | Detected Risks=67(w100) |
| loadgenerator | 25.0 | 0 | **25.0** | Detected Risks=25(w100) |

## 服务：frontend — 总分 72.5

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 25.0 | 10.00 |
| Redundancy | 50.0 | 25.0 | 12.50 |
| Scalability | 100.0 | 25.0 | 25.00 |
| Dependencies | 100.0 | 25.0 | 25.00 |

**测试明细**（CLEAR:2, FAILED:1, NOT_APPLICABLE:4, PASSED:4, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod frontend-7f7b9f998-pd5kf: 7/14 采样不健康(Endpoints 为空(svc=frontend)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| CPU Pressure Resilience | Scalability | PASSED | 100 | 0/14 采样不健康(ready=1/1, endpoints=1) |
| Memory Pressure Resilience | Scalability | PASSED | 100 | 0/14 采样不健康(ready=1/1, endpoints=1) |
| CPU Autoscaling | Scalability | NOT_APPLICABLE | - | 无 HPA，自动扩缩测试不适用（由 Detected Risk autoscaling 承载信号） |
| Dependency Latency | Dependencies | PASSED | 100 | 对依赖 adservice 注入延迟: 0/14 采样不健康(ready=1/1, endpoints=1) |
| Dependency Failure | Dependencies | PASSED | 100 | 对依赖 adservice 注入不可达: 0/14 采样不健康(ready=1/1, endpoints=1) |

## 服务：checkoutservice — 总分 63.3

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 33.3 | 13.33 |
| Redundancy | 50.0 | 33.3 | 16.67 |
| Dependencies | 100.0 | 33.3 | 33.33 |

**测试明细**（CLEAR:2, FAILED:1, NOT_APPLICABLE:3, PASSED:2, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod checkoutservice-6879bd8fdb-bpm22: 12/14 采样不健康(Endpoints 为空(svc=checkoutservice)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| Dependency Latency | Dependencies | PASSED | 100 | 对依赖 paymentservice 注入延迟: 0/14 采样不健康(ready=1/1, endpoints=1) |
| Dependency Failure | Dependencies | PASSED | 100 | 对依赖 paymentservice 注入不可达: 0/14 采样不健康(ready=1/1, endpoints=1) |

## 服务：cartservice — 总分 63.3

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 33.3 | 13.33 |
| Redundancy | 50.0 | 33.3 | 16.67 |
| Dependencies | 100.0 | 33.3 | 33.33 |

**测试明细**（CLEAR:2, FAILED:1, NOT_APPLICABLE:3, PASSED:2, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod cartservice-57f5bdc659-hr5p7: 12/14 采样不健康(Endpoints 为空(svc=cartservice)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| Dependency Latency | Dependencies | PASSED | 100 | 对依赖 redis-cart 注入延迟: 0/14 采样不健康(ready=1/1, endpoints=1) |
| Dependency Failure | Dependencies | PASSED | 100 | 对依赖 redis-cart 注入不可达: 0/14 采样不健康(ready=1/1, endpoints=1) |

## 服务：productcatalogservice — 总分 63.3

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 33.3 | 13.33 |
| Redundancy | 50.0 | 33.3 | 16.67 |
| Scalability | 100.0 | 33.3 | 33.33 |

**测试明细**（CLEAR:2, FAILED:1, NOT_APPLICABLE:4, PASSED:2, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod productcatalogservice-5c7b977966-4bzsf: 12/14 采样不健康(Endpoints 为空(svc=productcatalogservice)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| CPU Pressure Resilience | Scalability | PASSED | 100 | 0/14 采样不健康(ready=1/1, endpoints=1) |
| Memory Pressure Resilience | Scalability | PASSED | 100 | 0/14 采样不健康(ready=1/1, endpoints=1) |
| CPU Autoscaling | Scalability | NOT_APPLICABLE | - | 无 HPA，自动扩缩测试不适用（由 Detected Risk autoscaling 承载信号） |

## 服务：currencyservice — 总分 40.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 100.0 | 40.00 |

**测试明细**（CLEAR:2, NOT_APPLICABLE:1, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：paymentservice — 总分 40.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 100.0 | 40.00 |

**测试明细**（CLEAR:2, NOT_APPLICABLE:1, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：shippingservice — 总分 40.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 100.0 | 40.00 |

**测试明细**（CLEAR:2, NOT_APPLICABLE:1, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：emailservice — 总分 40.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 100.0 | 40.00 |

**测试明细**（CLEAR:2, NOT_APPLICABLE:1, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：adservice — 总分 40.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 100.0 | 40.00 |

**测试明细**（CLEAR:2, NOT_APPLICABLE:1, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：recommendationservice — 总分 63.3

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 33.3 | 13.33 |
| Redundancy | 50.0 | 33.3 | 16.67 |
| Dependencies | 100.0 | 33.3 | 33.33 |

**测试明细**（CLEAR:2, FAILED:1, NOT_APPLICABLE:3, PASSED:2, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod recommendationservice-6ddbf84777-qtxzq: 11/14 采样不健康(Endpoints 为空(svc=recommendationservice)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| Dependency Latency | Dependencies | PASSED | 100 | 对依赖 productcatalogservice 注入延迟: 0/14 采样不健康(ready=1/1, endpoints=1) |
| Dependency Failure | Dependencies | PASSED | 100 | 对依赖 productcatalogservice 注入不可达: 0/14 采样不健康(ready=1/1, endpoints=1) |

## 服务：redis-cart — 总分 66.7

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 66.7 | 100.0 | 66.67 |

**测试明细**（CLEAR:2, NOT_APPLICABLE:3, VULNERABLE:1）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | NOT_APPLICABLE | - | stateful 服务不要求多副本冗余 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | NOT_APPLICABLE | - | 有状态服务不做 HPA 检查 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：loadgenerator — 总分 25.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 25.0 | 100.0 | 25.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:2, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | NOT_APPLICABLE | - | 基础设施服务不要求 PDB |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 趋势（历史 run 总分）

- frontend: 10 -> 22
- cartservice: 13 -> 30
- productcatalogservice: 13 -> 30
