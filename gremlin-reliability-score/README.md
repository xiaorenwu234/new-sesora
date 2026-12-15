# Gremlin Reliability Score 复现

对标 [Gremlin.com Reliability Score](https://www.gremlin.com/docs/reliability-management-reliability-score) 的完整复现项目。Gremlin 的 Reliability Score 是闭源 SaaS 功能，其算法在官方文档与博客中完整公开。本项目自包含地实现该算法，并把被评估服务映射到 Kubernetes 微服务，通过静态配置扫描（Detected Risks）与真实故障注入（Reliability Tests）产出 0–100 的可靠性评分。

本项目完全独立，不依赖同工作区的 cloud-native-active-assessment。集群操作全部通过 `kubectl` 与 ChaosBlade CR 子进程完成。

## 计分模型

单个测试按状态计分：

| 状态 | 分数 | 含义 |
|---|---|---|
| PASSED | 100 | 故障注入全程健康检查未变红 |
| EXPIRED | 75 | 曾通过，但超过 30 天未复跑 |
| FAILED | 50 | 已执行但健康检查变红 |
| NOT_RUN | 0 | 从未执行 |
| ATTEMPTED / NOT_APPLICABLE | 不计入分母 | 异常未跑完 / 该测试不适用于此服务 |

三步聚合：

1. 每个测试按上表映射分数；Detected Risks 每项取 0 或 100。
2. 每个类别分 = 类内计入测试分数的算术平均。
3. 服务总分 = 各**适用**类别等权聚合，权重 `= 100 / 适用类别数`；无计入测试的类别直接剔除。

Extra Credit 附加分：额外 Scenario 跑通计 +1，每服务封顶 +10，只加不减，每周重置，总分可超过 100。

## 类别与被测项

| 类别 | 来源 | 项目 |
|---|---|---|
| Detected Risks | 静态 K8s 配置扫描 | 单副本、缺资源 limits、缺探针、无 PDB、无 HPA、节点集中 |
| Redundancy | 动态注入 | Pod Failure、Host Failure、Zone Failure |
| Scalability | 动态注入 | CPU/Memory 压力韧性、CPU Autoscaling（需 HPA） |
| Dependencies | 动态注入 | Dependency Latency、Dependency Failure |
| Other / Extra Credit | 附加 Scenario | 计入附加分 |

Host/Zone 冗余在单可调度节点集群上判为 NOT_APPLICABLE，不进分母。

## 目录结构

```
gremlin-reliability-score/
├── cli.py                 # scan / run / score / trend / recompute / cleanup
├── config.yaml            # kubeconfig、系统、拓扑、健康检查与注入参数
├── rscore/
│   ├── scoring.py         # 三步计分引擎（纯函数）
│   ├── models.py          # TestResult / CategoryScore / ServiceScore
│   ├── k8s.py             # kubectl 采集服务事实
│   ├── detected_risks.py  # Detected Risks 静态扫描（0/100）
│   ├── healthcheck.py     # Health Check（Ready + Endpoints + per-service HTTP/TCP 探针）
│   ├── injection.py       # kubectl pod 删除 + ChaosBlade 网络/CPU/内存
│   ├── tests.py           # 可靠性测试定义与判定（PASSED/FAILED/NOT_RUN/ATTEMPTED/NOT_APPLICABLE）
│   ├── suite.py           # Test Suite 加载与动态目标编排
│   ├── extra_credit.py    # Extra Credit 去重/周重置/封顶
│   ├── history.py         # 跨 run 趋势存储
│   ├── reporter.py        # report.json + report.md
│   └── orchestrator.py    # 端到端编排
├── suites/                # online_boutique / otel_demo_full / train_ticket
├── examples/official_example.json   # 官方算例 fixture
└── tests/test_scoring.py  # 计分引擎校准单测
```

## 快速开始

```bash
source ~/miniconda3/etc/profile.d/conda.sh && conda activate sesora
cd gremlin-reliability-score

# 离线校准：复现官方博客算例（Redundancy=75, base=58.33）
python cli.py score --fixture examples/official_example.json

# 单元测试
python -m pytest tests/ -q

# 仅静态扫描计分（不注入故障）
python cli.py scan --system online-boutique

# 完整矩阵（Detected Risks + 真实故障注入）
python cli.py run --system online-boutique --run-id full-01

# 只测部分服务
python cli.py run --system online-boutique --services frontend checkoutservice

# 查看服务总分历史趋势
python cli.py trend --system online-boutique --service frontend

# 从历史快照重算分（不重跑，让超期 PASSED 衰减为 EXPIRED）
python cli.py recompute --system online-boutique --run-id full-03
python cli.py recompute --system online-boutique --run-id full-03 --ref-now 1800098264

# 兜底清理本项目注入的所有 rs- ChaosBlade CR
python cli.py cleanup
```

## 目标应用

`config.yaml` 的 `systems` 定义三个被评估应用，逐个测试（跑哪个才启动哪个，规避单 worker 节点 CPU 饱和）：

- **online-boutique**（namespace `online-boutique`）：入口 frontend 经 NodePort `192.168.5.51:31216` 提供 HTTP 健康探测。
- **otel-demo-full**（namespace `otel-demo-full`）：完整 OpenTelemetry demo 微服务栈。
- **train-ticket**（namespace `train-ticket`）：FudanSELab TrainTicket Java 微服务。

每个应用产物写入 `runs/<system>-<run_id>/report.{json,md}`，并追加到 `runs/history.jsonl` 供趋势追踪。

## 与官方实现的关系与偏差

### 严格对齐的部分

- 计分三步聚合、四档分值、类内算术平均、适用类别等权、不适用类别剔除、Extra Credit 只加不减/封顶 10/周重置/去重，均对齐官方文档与博客算例（`examples/official_example.json` 离线校准 Redundancy=75、base=58.33 通过）。
- **ATTEMPTED 不计分语义**：官方明确 "Tests that were not run successfully (Attempted runs) don't count towards the score"。注入下发但 `wait_effective` 未命中、执行中途异常、以及多节点 Host/Zone 驱逐能力未启用这三类"测试基础设施未产出有效结果"的情形判 `ATTEMPTED`，不进分母、不惩罚服务；而"服务未运行 / 基线不健康 / 已规划但静态模式未跑"仍判 `NOT_RUN`（0 分计入分母），忠实保留官方对"未测试"的惩罚激励。
- 故障注入用 ChaosBlade CR（网络/CPU/内存）与 `kubectl delete pod`（Pod Failure）。网络类注入匹配容器 `targetPort`（tc 作用于 Pod netns）。
- Host/Zone 冗余在单节点集群判为 NOT_APPLICABLE，与官方"不适用类别不进分母"一致。

### 官方文档自身的歧义（本项目取定口径）

- **Expired 阈值 week 还是 month**：官方 reliability-score 页正文写 "hasn't been run within the past week"，同页分值表与更新段写 "hasn't been run in a month"，二者矛盾。本项目取 `expiry_days=30`（month），可配置。
- **Detected Risks 是否作为一个等权类别进总分**：官方 reliability-score 页只把测试类别列为 Redundancy/Scalability/Dependencies/Other，Detected Risks 单列为打分输入，未公开其是否等价于一个等权类别。本项目将其作为一个类别参与等权聚合，此为经代码约定而非官方算例强制的解释（官方校准算例本身不含 Detected Risks 项）。

### 复现近似与已知限制

- **EXPIRED 的实跑生效**：`run` 每次重新执行全部动态测试并盖 `last_run_at=now`，单次 run 内不会出现 EXPIRED。衰减语义通过 `cli.py recompute --system <sys> --run-id <id> [--ref-now <ts>]` 生效：读历史快照、不重跑、以新 `ref_now` 折叠超期 PASSED→EXPIRED，复现官方"不复跑即随时间降分"的周期性打分。
- **Health Check 信号**：采用 Kubernetes readiness（Ready 副本 + Service Endpoints 非空 + 无异常相位）为主信号，并支持在 suite 内为每个服务定义 `health_check: {type: http, url}` 或 `{type: tcp, host, port}` 的业务级探针，注入窗内与 readiness 叠加判定。该信号反映"服务是否仍在提供后端"，不覆盖依赖级业务错误率；需业务级错误率信号时接入合成负载（Locust 等）。
- **Other 类别接入**：suite 的 `extra_scenarios` 条目带 `as_test: true` 时，其结果归入 `Category.OTHER` 计入分母，对应官方自定义 Test Suite 中的 Other 类别；不带该标记的 scenario 仅作 Extra Credit 加分。

### 实测环境偏差（三应用真实跑出的约束）

- **online-boutique 镜像缓存**：镜像源 `us-central1-docker.pkg.dev` 从节点不可达，仅 `dell-51`（control-plane，业务 pod 已带 toleration）缓存了 v0.10.7 镜像。Pod Failure 删除 pod 后若重调度到无缓存的 `dell-52` 会 `ImagePullBackOff` 打挂服务。实测前把目标 deployment `nodeSelector` 固定到 `dell-51`，使删 pod 测试可自愈（单副本仍按语义记 FAILED=50，服务随后恢复）。
- **ChaosBlade 注入前置**：CR 生效依赖 `chaosblade-operator` 存活且 `chaosblade-webhook-server-cert` secret 存在；缺失时 CR `.status` 恒空、注入判未生效记 ATTEMPTED（不计分，不再误惩罚服务）。实测环境需先确保 operator 副本≥1 且证书齐备以真正跑通注入。
- **Memory 压力（distroless）**：boutique 部分 distroless 镜像缺内存压测工具链，mem 实验 `success=false` → 该测试按注入未生效记 ATTEMPTED（不计入分母）。
- **mem/net CR 回收**：失败实验卡在 `Destroying` 且 `finalizer.chaosblade.io` 不被摘除会令阻塞式 delete 挂起，`injection.revert/cleanup` 采用非阻塞删除 + 必要时清空 finalizer 兜底。
- **train-ticket nacos**：预置 nacos 2.x 的 gRPC/naming 模块在本集群不稳定，ts-* 注册报 `Client not connected:STARTING` 并崩溃，无法稳定进入 Ready → 基线不健康判 NOT_RUN、静态分照常（详见该报告"环境与实测说明"）。

### 三应用实测结果

| 应用 | 系统平均分 | 说明 |
|---|---|---|
| online-boutique | 51.46 | 静态 + 真实动态注入（Redundancy FAILED、Scalability/Dependencies PASSED） |
| otel-demo-full | 34.58 | 全栈拉起，动态注入生效 |
| train-ticket | 21.03 | 静态分为主，nacos 环境约束致动态测试 NOT_RUN |

## 许可证

MIT
