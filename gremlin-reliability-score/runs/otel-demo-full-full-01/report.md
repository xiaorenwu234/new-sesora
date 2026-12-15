# Reliability Score 报告 — otel-demo-full

- Run: `full-01`  命名空间: `otel-demo-full`
- 计分模型: Gremlin Reliability Score (0-100, Extra Credit 可超 100)
- 系统平均分: **34.58** / 服务数: 18
- 状态计分: {'PASSED': 100, 'EXPIRED': 75, 'FAILED': 50, 'NOT_RUN': 0, 'ATTEMPTED/NOT_APPLICABLE': '不计入'}

## 服务评分总览

| 服务 | Base | Extra | 总分 | 类别分 |
|---|---|---|---|---|
| frontend-proxy | 56.7 | 0 | **56.7** | Detected Risks=20(w33) / Redundancy=50(w33) / Dependencies=100(w33) |
| frontend | 67.5 | 0 | **67.5** | Detected Risks=20(w25) / Redundancy=50(w25) / Scalability=100(w25) / Dependencies=100(w25) |
| product-catalog | 48.3 | 0 | **48.3** | Detected Risks=20(w33) / Redundancy=50(w33) / Scalability=75(w33) |
| checkout | 56.7 | 0 | **56.7** | Detected Risks=20(w33) / Redundancy=50(w33) / Dependencies=100(w33) |
| recommendation | 60.0 | 0 | **60.0** | Detected Risks=20(w50) / Dependencies=100(w50) |
| quote | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| cart | 56.7 | 0 | **56.7** | Detected Risks=20(w33) / Redundancy=50(w33) / Dependencies=100(w33) |
| currency | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| payment | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| shipping | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| email | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| ad | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| accounting | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| fraud-detection | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| valkey-cart | 33.3 | 0 | **33.3** | Detected Risks=33(w100) |
| kafka | 33.3 | 0 | **33.3** | Detected Risks=33(w100) |
| flagd | 25.0 | 0 | **25.0** | Detected Risks=25(w100) |
| load-generator | 25.0 | 0 | **25.0** | Detected Risks=25(w100) |

## 服务：frontend-proxy — 总分 56.7

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 33.3 | 6.67 |
| Redundancy | 50.0 | 33.3 | 16.67 |
| Dependencies | 100.0 | 33.3 | 33.33 |

**测试明细**（CLEAR:1, FAILED:1, NOT_APPLICABLE:3, PASSED:2, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod frontend-proxy-f4f8ff8cd-6wpgv: 1/14 采样不健康(Endpoints 为空(svc=frontend-proxy)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| Dependency Latency | Dependencies | PASSED | 100 | 对依赖 frontend 注入延迟: 0/14 采样不健康(ready=1/1, endpoints=1) |
| Dependency Failure | Dependencies | PASSED | 100 | 对依赖 frontend 注入不可达: 0/14 采样不健康(ready=1/1, endpoints=1) |

## 服务：frontend — 总分 67.5

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 25.0 | 5.00 |
| Redundancy | 50.0 | 25.0 | 12.50 |
| Scalability | 100.0 | 25.0 | 25.00 |
| Dependencies | 100.0 | 25.0 | 25.00 |

**测试明细**（CLEAR:1, FAILED:1, NOT_APPLICABLE:4, PASSED:4, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod frontend-698d96f94f-w9zgc: 1/14 采样不健康(Endpoints 为空(svc=frontend)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| CPU Pressure Resilience | Scalability | PASSED | 100 | 0/14 采样不健康(ready=1/1, endpoints=1) |
| Memory Pressure Resilience | Scalability | PASSED | 100 | 0/14 采样不健康(ready=1/1, endpoints=1) |
| CPU Autoscaling | Scalability | NOT_APPLICABLE | - | 无 HPA，自动扩缩测试不适用（由 Detected Risk autoscaling 承载信号） |
| Dependency Latency | Dependencies | PASSED | 100 | 对依赖 product-catalog 注入延迟: 0/14 采样不健康(ready=1/1, endpoints=1) |
| Dependency Failure | Dependencies | PASSED | 100 | 对依赖 product-catalog 注入不可达: 0/14 采样不健康(ready=1/1, endpoints=1) |

## 服务：product-catalog — 总分 48.3

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 33.3 | 6.67 |
| Redundancy | 50.0 | 33.3 | 16.67 |
| Scalability | 75.0 | 33.3 | 25.00 |

**测试明细**（CLEAR:1, FAILED:2, NOT_APPLICABLE:4, PASSED:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod product-catalog-6485647d8b-hclf5: 1/14 采样不健康(Endpoints 为空(svc=product-catalog)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| CPU Pressure Resilience | Scalability | PASSED | 100 | 0/14 采样不健康(ready=1/1, endpoints=1) |
| Memory Pressure Resilience | Scalability | FAILED | 50 | 7/14 采样不健康(readyReplicas=0/1) |
| CPU Autoscaling | Scalability | NOT_APPLICABLE | - | 无 HPA，自动扩缩测试不适用（由 Detected Risk autoscaling 承载信号） |

## 服务：checkout — 总分 56.7

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 33.3 | 6.67 |
| Redundancy | 50.0 | 33.3 | 16.67 |
| Dependencies | 100.0 | 33.3 | 33.33 |

**测试明细**（CLEAR:1, FAILED:1, NOT_APPLICABLE:3, PASSED:2, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod checkout-68c85cd94d-6f4l2: 1/14 采样不健康(Endpoints 为空(svc=checkout)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| Dependency Latency | Dependencies | PASSED | 100 | 对依赖 payment 注入延迟: 0/14 采样不健康(ready=1/1, endpoints=1) |
| Dependency Failure | Dependencies | PASSED | 100 | 对依赖 payment 注入不可达: 0/14 采样不健康(ready=1/1, endpoints=1) |

## 服务：recommendation — 总分 60.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 50.0 | 10.00 |
| Dependencies | 100.0 | 50.0 | 50.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, PASSED:2, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Dependency Latency | Dependencies | PASSED | 100 | 对依赖 product-catalog 注入延迟: 0/14 采样不健康(ready=1/1, endpoints=1) |
| Dependency Failure | Dependencies | PASSED | 100 | 对依赖 product-catalog 注入不可达: 0/14 采样不健康(ready=1/1, endpoints=1) |

## 服务：quote — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：cart — 总分 56.7

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 33.3 | 6.67 |
| Redundancy | 50.0 | 33.3 | 16.67 |
| Dependencies | 100.0 | 33.3 | 33.33 |

**测试明细**（CLEAR:1, FAILED:1, NOT_APPLICABLE:3, PASSED:2, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | FAILED | 50 | 删除 pod cart-b5bcf5fdb-77csc: 1/14 采样不健康(Endpoints 为空(svc=cart)) |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| Dependency Latency | Dependencies | PASSED | 100 | 对依赖 valkey-cart 注入延迟: 0/14 采样不健康(ready=1/1, endpoints=1) |
| Dependency Failure | Dependencies | PASSED | 100 | 对依赖 valkey-cart 注入不可达: 0/14 采样不健康(ready=1/1, endpoints=1) |

## 服务：currency — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：payment — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：shipping — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：email — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：ad — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：accounting — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：fraud-detection — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：valkey-cart — 总分 33.3

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 33.3 | 100.0 | 33.33 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:3, VULNERABLE:2）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | NOT_APPLICABLE | - | stateful 服务不要求多副本冗余 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | NOT_APPLICABLE | - | 有状态服务不做 HPA 检查 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：kafka — 总分 33.3

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 33.3 | 100.0 | 33.33 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:3, VULNERABLE:2）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | NOT_APPLICABLE | - | stateful 服务不要求多副本冗余 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | NOT_APPLICABLE | - | 有状态服务不做 HPA 检查 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：flagd — 总分 25.0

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

## 服务：load-generator — 总分 25.0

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
