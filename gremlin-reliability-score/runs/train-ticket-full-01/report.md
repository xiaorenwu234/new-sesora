# Reliability Score 报告 — train-ticket

- Run: `full-01`  命名空间: `train-ticket`
- 计分模型: Gremlin Reliability Score (0-100, Extra Credit 可超 100)
- 系统平均分: **21.03** / 服务数: 13
- 状态计分: {'PASSED': 100, 'EXPIRED': 75, 'FAILED': 50, 'NOT_RUN': 0, 'ATTEMPTED/NOT_APPLICABLE': '不计入'}

## 服务评分总览

| 服务 | Base | Extra | 总分 | 类别分 |
|---|---|---|---|---|
| ts-ui-dashboard | 10.0 | 0 | **10.0** | Detected Risks=20(w50) / Dependencies=0(w50) |
| ts-gateway-service | 6.7 | 0 | **6.7** | Detected Risks=20(w33) / Redundancy=0(w33) / Dependencies=0(w33) |
| ts-user-service | 6.7 | 0 | **6.7** | Detected Risks=20(w33) / Redundancy=0(w33) / Scalability=0(w33) |
| ts-auth-service | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| ts-order-service | 6.7 | 0 | **6.7** | Detected Risks=20(w33) / Redundancy=0(w33) / Scalability=0(w33) |
| ts-travel-service | 10.0 | 0 | **10.0** | Detected Risks=20(w50) / Redundancy=0(w50) |
| ts-station-service | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| ts-ticket-office-service | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| ts-contacts-service | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| ts-basic-service | 20.0 | 0 | **20.0** | Detected Risks=20(w100) |
| nacos | 33.3 | 0 | **33.3** | Detected Risks=33(w100) |
| tsdb-mysql | 66.7 | 0 | **66.7** | Detected Risks=67(w100) |
| rabbitmq | 33.3 | 0 | **33.3** | Detected Risks=33(w100) |

## 服务：ts-ui-dashboard — 总分 10.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 50.0 | 10.00 |
| Dependencies | 0.0 | 50.0 | 0.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, NOT_RUN:2, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 liveness/readiness 探针，故障无法被自动摘除/重启 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Dependency Latency | Dependencies | NOT_RUN | 0 | 依赖 ['ts-gateway-service'] 当前不可注入(未运行/无labels) |
| Dependency Failure | Dependencies | NOT_RUN | 0 | 依赖 ['ts-gateway-service'] 当前不可注入(未运行/无labels) |

## 服务：ts-gateway-service — 总分 6.7

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 33.3 | 6.67 |
| Redundancy | 0.0 | 33.3 | 0.00 |
| Dependencies | 0.0 | 33.3 | 0.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:3, NOT_RUN:3, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 livenessProbe |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | NOT_RUN | 0 | 基线不健康(readyReplicas=0/1)，跳过注入 |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| Dependency Latency | Dependencies | NOT_RUN | 0 | 依赖 ['ts-user-service'] 当前不可注入(未运行/无labels) |
| Dependency Failure | Dependencies | NOT_RUN | 0 | 依赖 ['ts-user-service'] 当前不可注入(未运行/无labels) |

## 服务：ts-user-service — 总分 6.7

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 33.3 | 6.67 |
| Redundancy | 0.0 | 33.3 | 0.00 |
| Scalability | 0.0 | 33.3 | 0.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:4, NOT_RUN:3, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 livenessProbe |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | NOT_RUN | 0 | 基线不健康(readyReplicas=0/1)，跳过注入 |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| CPU Pressure Resilience | Scalability | NOT_RUN | 0 | 服务未运行 |
| Memory Pressure Resilience | Scalability | NOT_RUN | 0 | 服务未运行 |
| CPU Autoscaling | Scalability | NOT_APPLICABLE | - | 无 HPA，自动扩缩测试不适用（由 Detected Risk autoscaling 承载信号） |

## 服务：ts-auth-service — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 livenessProbe |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：ts-order-service — 总分 6.7

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 33.3 | 6.67 |
| Redundancy | 0.0 | 33.3 | 0.00 |
| Scalability | 0.0 | 33.3 | 0.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:4, NOT_RUN:3, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 livenessProbe |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | NOT_RUN | 0 | 基线不健康(readyReplicas=0/1)，跳过注入 |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |
| CPU Pressure Resilience | Scalability | NOT_RUN | 0 | 服务未运行 |
| Memory Pressure Resilience | Scalability | NOT_RUN | 0 | 服务未运行 |
| CPU Autoscaling | Scalability | NOT_APPLICABLE | - | 无 HPA，自动扩缩测试不适用（由 Detected Risk autoscaling 承载信号） |

## 服务：ts-travel-service — 总分 10.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 50.0 | 10.00 |
| Redundancy | 0.0 | 50.0 | 0.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:3, NOT_RUN:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 livenessProbe |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | NOT_RUN | 0 | 基线不健康(readyReplicas=0/1)，跳过注入 |
| Host Failure | Redundancy | NOT_APPLICABLE | - | 集群仅单可调度节点，主机级冗余不适用 |
| Zone Failure | Redundancy | NOT_APPLICABLE | - | 单 zone 集群，跨可用区冗余不适用 |

## 服务：ts-station-service — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 livenessProbe |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：ts-ticket-office-service — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 livenessProbe |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：ts-contacts-service — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 livenessProbe |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：ts-basic-service — 总分 20.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 20.0 | 100.0 | 20.00 |

**测试明细**（CLEAR:1, NOT_APPLICABLE:1, VULNERABLE:4）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | VULNERABLE | 0 | 缺少 livenessProbe |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |

## 服务：nacos — 总分 33.3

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

## 服务：tsdb-mysql — 总分 66.7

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

## 服务：rabbitmq — 总分 33.3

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

## 环境与实测说明（偏差来源）

- 本集群的 train-ticket 为预置但长期缩容（scale 0）状态。启动后 ts-* 微服务在 nacos 2.x
  服务注册阶段持续报 `NacosException: Client not connected, current status:STARTING` 并 exit 1，
  即使对 nacos 做 3 节点/单节点重启及新建 pod 仍无法稳定进入 1/1 Ready。判定为 nacos 侧 gRPC/
  naming 模块的预置环境问题，非本工具注入残留（全程 rs- ChaosBlade CR 已清空、目标 pod 多次重建）。
- 依 Gremlin 语义：服务基线不健康 → 动态 Redundancy/Scalability/Dependencies 测试记 NOT_RUN（0 分），
  Detected Risks 静态分照常产出。故本报告的类别分为该环境的真实反映。
- 实测结束已把 ts-* 应用副本回缩至 0（回到任务开始前的基线），避免崩溃重启风暴持续占用节点资源。
