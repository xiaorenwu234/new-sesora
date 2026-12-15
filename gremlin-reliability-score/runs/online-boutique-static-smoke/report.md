# Reliability Score 报告 — online-boutique

- Run: `static-smoke`  命名空间: `online-boutique`
- 计分模型: Gremlin Reliability Score (0-100, Extra Credit 可超 100)
- 系统平均分: **12.22** / 服务数: 3
- 状态计分: {'PASSED': 100, 'EXPIRED': 75, 'FAILED': 50, 'NOT_RUN': 0, 'ATTEMPTED/NOT_APPLICABLE': '不计入'}

## 服务评分总览

| 服务 | Base | Extra | 总分 | 类别分 |
|---|---|---|---|---|
| frontend | 10.0 | 0 | **10.0** | Detected Risks=40(w25) / Redundancy=0(w25) / Scalability=0(w25) / Dependencies=0(w25) |
| cartservice | 13.3 | 0 | **13.3** | Detected Risks=40(w33) / Redundancy=0(w33) / Dependencies=0(w33) |
| productcatalogservice | 13.3 | 0 | **13.3** | Detected Risks=40(w33) / Redundancy=0(w33) / Scalability=0(w33) |

## 服务：frontend — 总分 10.0

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 25.0 | 10.00 |
| Redundancy | 0.0 | 25.0 | 0.00 |
| Scalability | 0.0 | 25.0 | 0.00 |
| Dependencies | 0.0 | 25.0 | 0.00 |

**测试明细**（CLEAR:2, NOT_APPLICABLE:1, NOT_RUN:8, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Host Failure | Redundancy | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Zone Failure | Redundancy | NOT_RUN | 0 | 静态模式未执行动态测试 |
| CPU Pressure Resilience | Scalability | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Memory Pressure Resilience | Scalability | NOT_RUN | 0 | 静态模式未执行动态测试 |
| CPU Autoscaling | Scalability | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Dependency Latency | Dependencies | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Dependency Failure | Dependencies | NOT_RUN | 0 | 静态模式未执行动态测试 |

## 服务：cartservice — 总分 13.3

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 33.3 | 13.33 |
| Redundancy | 0.0 | 33.3 | 0.00 |
| Dependencies | 0.0 | 33.3 | 0.00 |

**测试明细**（CLEAR:2, NOT_APPLICABLE:1, NOT_RUN:5, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Host Failure | Redundancy | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Zone Failure | Redundancy | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Dependency Latency | Dependencies | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Dependency Failure | Dependencies | NOT_RUN | 0 | 静态模式未执行动态测试 |

## 服务：productcatalogservice — 总分 13.3

**分类贡献**

| 类别 | 类别分 | 权重 | 贡献 |
|---|---|---|---|
| Detected Risks | 40.0 | 33.3 | 13.33 |
| Redundancy | 0.0 | 33.3 | 0.00 |
| Scalability | 0.0 | 33.3 | 0.00 |

**测试明细**（CLEAR:2, NOT_APPLICABLE:1, NOT_RUN:6, VULNERABLE:3）

| 测试 | 类别 | 状态 | 分数 | 说明 |
|---|---|---|---|---|
| Detected Risk: replica_redundancy | Detected Risks | VULNERABLE | 0 | 单副本 replicas=1，副本删除即中断 |
| Detected Risk: resource_limits | Detected Risks | CLEAR | 100 | 所有容器设置了资源 limits |
| Detected Risk: health_probes | Detected Risks | CLEAR | 100 | 配置了 liveness + readiness 探针 |
| Detected Risk: pod_disruption_budget | Detected Risks | VULNERABLE | 0 | 无 PDB，自愿中断(节点维护)可能全部摘除副本 |
| Detected Risk: autoscaling | Detected Risks | VULNERABLE | 0 | 无 HPA，负载升高无法自动扩容 |
| Detected Risk: node_spread | Detected Risks | NOT_APPLICABLE | - | 集群仅单可调度节点，跨节点冗余不适用 |
| Pod Failure | Redundancy | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Host Failure | Redundancy | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Zone Failure | Redundancy | NOT_RUN | 0 | 静态模式未执行动态测试 |
| CPU Pressure Resilience | Scalability | NOT_RUN | 0 | 静态模式未执行动态测试 |
| Memory Pressure Resilience | Scalability | NOT_RUN | 0 | 静态模式未执行动态测试 |
| CPU Autoscaling | Scalability | NOT_RUN | 0 | 静态模式未执行动态测试 |
