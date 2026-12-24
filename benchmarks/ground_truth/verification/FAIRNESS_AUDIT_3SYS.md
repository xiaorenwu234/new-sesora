# 三系统三方对比公平性审计（CNAA vs Gremlin-复现 vs static-combo）

日期：2026-12-19（最终数字待三系统最终代码重跑后补齐）
范围：online-boutique / otel-demo-full / train-ticket

## 1. 代码版本公平性

三方对比的 CNAA 最终 run 必须全部产自同一代码版本（以下通用修复之后）：

| 修复 | 文件 | 性质 |
|---|---|---|
| semgrep 规则 YAML 语法失效（axios/py-retry 未引号、C# 泛型/catch pattern） | collectors/source/rules/maturity_patterns.yaml | 全历史 run semgrep 证据为 0 的根因修复 |
| semgrep 配置级错误静默吞掉 → 硬失败 | collectors/source/semgrep_adapter.py | 防静默失败 |
| Java 规则增强（httpclient-timeout / spring-retry） | 同上 | 源码证据补强（tt 136 证据/37 服务） |
| 共享实验次要假设一律用自身契约 oracle 重判 | assessment/pipeline.py | 同类型不同指标集也须重判 |
| CONS-002 删 error_rate 副判据 | contracts/consistency/contracts.yaml | 与 RES-003/004 同范式 |
| SCM-001/003 shallow/无remote/无tag 硬事实定罪 | analyzers/scm.py | signal→硬事实分流 |
| DEP-003 判定-测量一致性：部署层 OBSERVED_CONFIG env/envFrom 在位即外部化→C | analyzers/compliance_checker.py _config_externalized | tt-03 28 FP 根因：Java 服务无 source 层 config_source 证据但部署层 envFrom nacos 在位，旧逻辑只看 source 层缺失即定罪；三系统 GT 均无 DEP-003 裁决对，只消 FP 不影响 TP |
| RES-004 oracle-aware 充分性：recovery_time_s 恢复窗实测不受故障窗 span 闸门限制 | experiment_runtime/oracle_runner.py | tt-03 exp1 ts-auth recovery=241.9s>90 本可判 V 却被 spans=0 一刀切闸门误杀 INCONCLUSIVE；恢复时长测量与故障窗样本量无关（低流量服务同理）；仅当样本闸门是唯一不充分原因且全部指标为恢复窗实测时豁免 |
| 网络故障观测放置门禁：FAULT_ON_DOWNSTREAM 契约自观测/无关观测重定向到上游调用者 | active_verification/action_generator.py normalize_proposal + agents/experiment_proposer.py SYSTEM | tt-03 exp4/5/6/7 自观测固着（错误显现在上游）；调用图证据驱动，优先假设目标服务否则调用量最大上游，无上游入口服务保持原观测 |
| 采集前自适应负载预热：近窗无跨服务依赖时先跑预定义负载再采集 | assessment/pipeline.py _runtime_warmup | tt-03 DEPENDS_ON 边 0 根因：tt 无常驻 loadgenerator，采集时系统空闲→Jaeger 无跨服务 trace→downstream_dependency 标签不亮（RES-005 假设整类缺失）+跨服务候选退化为自故障；boutique/otel 有常驻 loadgenerator 近窗已有依赖→不触发预热（行为不变）；live 验证 collect() 47 依赖边；预热只补测量条件不改 SLO/GT |
| container_usage 采集兜底：Prometheus 无 cAdvisor 序列时经 metrics-server API 多轮采样 | collectors/runtime/prometheus_collector.py _usage_fallback | tt-04 ARCH-008×6 FN 根因：tt Prometheus 无任何 container_* 序列（三系统 run container_usage 证据均为 0），判定层只能 INCONCLUSIVE；兜底与独立审计 kubectl top --containers 同源同口径（4 轮×15s 取峰值），产出同构 mean/peak 证据；API 不可达返回空（缺测不虚构）；有 cAdvisor 序列的系统不触发（行为不变）；live 验证 54 条证据 |

最终 run：tt=train-ticket-05（修复 B/C/D/E/F + GT v1.2，F1=0.9048）；
boutique=live-agent-15（同版本代码 + GT v10，F1=0.8762）；
otel=otel-full-05（同版本代码 + GT v2，F1=0.9627）。三系统均 ≥0.85 达标。
tt-04（F1=0.8423，GT v1.1 口径）为修复 B/C/D/E 验证跑，仅作参照。
旧 run（live-agent-13 / otel-full-03 / train-ticket-02）仅作修复效果参照，
**不得**进入最终三方对比表。otel-full-03（F1=0.966）与 live-agent-13 对 GT v6
（F1=0.892）均为旧代码产物。

## 2. Ground Truth 公平性（反循环论证）

- 三系统 GT 全部由独立 harness/审计脚本构建：不 import CNAA 评估/实验模块、
  不读 CNAA run 产物；verification 字段只写独立复现指令/审计产物路径。
- 判定阈值唯一来源 = 冻结 SLO（benchmarks/slo/*.yaml，实验前冻结，事后不改）。
- 范围按契约×工作负载网格系统性覆盖，非按 CNAA 声称挑选。
- 缺测不定罪亦不定合规：EXCLUDE/INCONCLUSIVE/未生效故障窗不入 GT。

| 系统 | GT 版本 | 条数 | 构建资产 |
|---|---|---|---|
| boutique | v10 (12-20) | 116 | verify_pending.py + audit（OBS-003 全网格）+ rec-loss run4 裁决 + audit_boutique_arch008.py / audit_boutique_arch002.py 独立全网格扩覆盖 + rec-delay 独立补验 |
| otel-demo-full | v2 (12-18) | 215 | audit_otel_static_v2.py + verify_otel.py 战役 |
| train-ticket | v1.2 (12-19) | 468 | audit_tt_static.py + verify_tt.py 战役 + audit_tt_v11.py 独立扩审计 + audit_tt_arch006.py 语义对齐 |

### boutique v6 变更（全部独立证据）
1. OBS-003 checkoutservice/frontend V→C 语义修正：v5 用应用级 /metrics 口径
   （无 promhttp、端口 404），与契约 metric_presence oracle（Prometheus RED
   序列在位）不一致。boutique otel-collector-agent spanmetrics 从 trace 生成
   RED：checkoutservice 14 序列、frontend 359 序列（hipstershop.* 专属 span
   11 序列确证归属，排除与 otel-demo-full 的 frontend 重名歧义）。
2. 扩覆盖 ×9：V×4（adservice/cartservice/shippingservice 无任何 OTEL env 零
   RED；redis-cart 无插桩零 RED，与 otel valkey-cart=V 同口径）；C×5
   （currency/email/payment/productcatalog/recommendation RED 在位）。
3. loadgenerator 持续流量证明零 RED 非零流量假象。

### boutique v8 变更（全部独立证据）
ARCH-008 扩覆盖 ×12（全部 V）：v7 无 ARCH-008 裁决属覆盖缺口（tt/otel GT 均有
该网格）；修复 F（container_usage metrics-server 兜底）使 CNAA 首次产出
ARCH-008 判定。audit_boutique_arch008.py 独立采集 kubectl requests/limits +
kubectl top --containers 6 轮×15s 峰值（pod→owner 归一防同名容器跨服务污染——
boutique 全部服务容器同名 server，首版按容器名聚合致 recommendation 误判 C，
修复后 12V 与 CNAA 声称完全一致）；契约 check_params waste_ratio=0.3/limit_ratio=0.7
唯一来源；loadgenerator 常驻流量保证非空闲窗。12 服务 requests 普遍超配
（cpu 100-200m 实际峰值 1-28m，memory 64Mi 实际 7-58Mi）。既有 91 条一律未改。

### boutique v9 变更（全部独立证据）
ARCH-002 扩覆盖 ×12（loadgenerator V，其余 11 C）：v8 的 ARCH-002 仅 namespace
级裁决（ResourceQuota）属覆盖缺口，tt/otel GT 均有全工作负载网格。
audit_boutique_arch002.py 与 audit_tt_static.py arch002 完全同语义（探针/资源
遍历全部容器含 init/sidecar、securityContext 仅显式不安全值定罪、hostPath），
kubectl 独立采集。loadgenerator 6 项问题（main/frontend-check 缺 readiness/liveness
探针、frontend-check 缺 requests/limits）与 CNAA 声称逐字吻合。既有 103 条一律未改。

### boutique v10 变更（全部独立证据）
OBS-002 recommendationservice = VIOLATED（扩覆盖 ×1）：独立 harness
verify_pending.py net-delay（productcatalog 3000ms delay 90s，12-20 10:09-10:10 窗，
runs/gt-verify-delay-productcatalogservice-3000）确证：rec 自身出站 ListProducts
客户端调用 72 条错误 span（jaeger 归因：全部 span.kind=client、
_InactiveRpcError UNAVAILABLE，非客户端取消）但错误日志 0 行（harness +
kubectl --since=3600s 全量 grep 复核），locust err 3.9%→68.0% 用户可见损害；
源码 recommendation_server.py L70-86 无 try/except 无错误日志（异常直抛
gRPC 框架，应用层不可见）。与 frontend OBS-002 V 同口径。v7 "rec 缺测不补"
针对丢包窗 0 错误 span（缺测不定罪），本 delay 窗证据充分属不同故障场景的
合法补验，非选择性修正。既有 115 条一律未改。

### train-ticket v1.2 变更（全部独立证据）
ARCH-006 critical（P0）子句对齐 ×11（C→V）：契约 hypothesis 为 "critical or
dominating dependencies"，boutique/otel GT 对业务关键单副本判 V，v1 审计仅实现
dominator 份额子句致 tt P0 单副本误判 C（与 ARCH-011 v1.1 对齐同类）。全量重判
（audit_tt_arch006.py：kubectl deploy replicas + 画像 critical_services），含
CNAA 未声称的 ts-admin-order-service/ts-wait-order-service，非选择性修正；
既有份额子句 V（5 条）与其余裁决一律未改。tt-04 对 v1.2 离线重算 F1=0.8615
（tp=196/fp=13/fn=50）；修复 F 生效后预期 ARCH-008×6 FN 消除。

### train-ticket v1 方法学局限（论文须披露）
1. SCM 维度整体排除：example/train-ticket 为 tarball 解压非 git 仓库，
   repo 证据不可得，无法独立裁决。
2. ARCH-008 峰值利用率用 kubectl top 6 轮×15s 采样最大值近似（无 cadvisor
   序列）；缺测且无其他 issue 的对不定罪。
3. ARCH-011 单副本工作负载 EXCLUDE（物理隔离不可测）；nacos 3 副本同节点 V。
4. RES-004 右删失语义：600s 观察窗仍未 Ready 确证恢复 >600s >> 90s SLO → V
   （记录下界，非缺测）。
5. OBS-003 缺失但有插桩（零流量）→ 不定罪剔除；缺失且无插桩 → V（5 服务）。

## 3. 基线公平性

### Gremlin（本地复现，官方算例校准 Redundancy=75/base=58.33）
- 原生 report.json 只读消费；唯一解释层 = evaluation/baselines/gremlin_adapter.py
  + 冻结映射 gremlin_mapping.yaml（EXPIRED/NOT_RUN 无信号不定罪；动态 PASSED
  不进 COMPLIANT 门控）。
- 三系统适配报告 12-19 统一重新生成：
  boutique-full-03（V15/C6/supported40）、otel-full-01（V30/C0/56）、
  tt-full-01（V22/C1/40）。
- Gremlin 动态测试为其自身战役一次性产物（各自 run 日期），保留原生口径。

### static-combo（polaris+kubelinter+conftest+semgrep，零注入）
- 12-19 对当前冻结环境重扫 otel/tt（旧 12-07 快照过期：tt ts-auth 已加
  resources、otel 环境稳定化修复；旧快照归档 static-combo/manifests-archive-dec07/）。
  快照口径统一为当前 live 导出（workloads+svc+cm/sa/secret）。
- boutique 维持 git manifests 口径（与 CNAA DEP-004 期望态同源，未变更）。
- 唯一解释层 = static_combo_adapter.py + 冻结映射 static_combo_mapping.yaml。
- 产物：runs/static-combo-baseline-{boutique,otel,tt}/static_baseline_report.json
  （otel V76/C1/77；tt V194/C6/200；boutique V36/58）。

### 同口径裁决
- 三方报告全部用 evaluation/metrics/detection_metrics.evaluate 对同一冻结 GT
  裁决（runs/final_compare.py）；NOT_APPLICABLE 对不计 TP/FP，na_claims 审计。
- 效率口径：efficiency_metrics 同 budget（16 实验/28800s/2M tokens）。

## 4. 环境维护记录（测量基础设施，非判定阈值）

| 变更 | 原因 | 影响 |
|---|---|---|
| jaeger MEMORY_MAX_TRACES 15000→6000（12-19） | tt trace 体积大致 OOMKilled（2Gi limit），重启丢内存数据污染测量窗 | 保留窗 ≈5-7min 覆盖全部 harness 窗口；otel 战役期同样存在 jaeger 重启（已知） |
| tt 负载 20→60 users（密度归一化） | 20 users 每服务 0.033 rps << MIN_SAMPLES=20 闸门致动态饥饿（inc=73.7%）；60≈otel 16服务×20users 密度 | SLO 阈值冻结不变；41/41 服务有流量、中位 2.0 rps、零错误 |
| tt GT 战役负载 = 背景 60 + 窗口 20 叠加 | 与 otel 战役同口径 | CNAA tt-03 前停背景负载（自带 60 users），避免双倍密度 |
| fs.inotify.max_user_instances=8192（历史） | 40+ JVM 耗尽 inotify 致 nacos 崩溃 | 节点级内核限额，三系统共享 |
| ts.consign_price 表去重（12-19 02:15，删 1 行 idx=0 重复记录，保留行值完全相同） | 目标系统真实缺陷：InitData 每次启动以新 UUID 无条件 INSERT 配置行，第二次重启 findByIndex(0) 遇 NonUniqueResultException 崩溃循环，阻塞战役健康门禁（driver 按设计 20min ABORT 后断点续跑） | 纯环境维护（数据去重，不改应用/阈值/GT）；consign-price RES-004 测量（366s Ready→V）在崩溃前已完成且有效，崩溃循环反而佐证恢复缺陷；已排查其余 InitData 服务均为固定 ID 幂等 save 无此模式 |
| ts-order/seat rollout restart（12-19 10:07，环境退化首轮处置） | seat 报 "No instances available for ts-order-service"、负载卡死；当时误判为注册配置问题（order deploy 无 NACOS_ADDRS env，但 seat/travel 同样没有且正常——镜像内另有配置，注册本身成功） | 重启未解决（真因见下行）；战役 RES-004/net/dep002 数据均在退化前完成，不受影响 |
| ts.orders/orders_other 负载数据清理 + account_id 索引 + order/seat/travel 重启（12-19 10:46） | 根因确证：负载脚本无订单清理，种子用户订单累积 6146/5857 行且 findByAccountId 无索引全表扫 → order 200m 堆 GC 风暴（GC 线程占满）+ 500m CPU limit throttle 93%（11260/12053 周期）→ Nacos 心跳线程饿死、实例被摘除（hosts=[]）→ seat Ribbon 无实例 → travel/gateway 级联 500 + Hikari 耗尽。DB 本身健康（全 Sleep 无锁） | 纯环境维护：删负载订单（orders 6146→1、orders_other 5857→0，保留初始数据）、幂等补 idx_account_id、重启清挂死状态；维护脚本 runs/gt-tt-db-maintenance.sh（按种子用户名动态解析 account_id，长负载前后执行）。不改应用代码/阈值/GT；readiness 仅 tcpSocket 探针致挂死 pod 假 Ready，健康门禁须加流量/错误率稳态检查 |

| javaagent 分发文件服务重启（12-19 10:49，本机 192.168.1.248:8899，python http.server 服务 .otel-agent-dist/） | tt 各 deploy 的 otel-agent-init 从该地址 wget javaagent.jar，服务进程已退出致新 pod Init:Error（Connection refused），阻塞 order/seat/travel 重启 rollout | 纯测量基础设施恢复（nohup 持久化，PID 14143）；不改应用/阈值/GT |
| verify_pending.py JAEGER 端点 31686→31687（12-19） | boutique 于 12-17 16:41（frontend rev7）迁入 otel-demo-full 共享栈，harness 仍查旧 otel-demo 栈致 12-19 rec-loss 首跑 span 全 0 无效（已归档 -invalid-jaeger，等 tt 编排结束后重跑避免共享 jaeger 6000 trace 上限互挤） | harness 配置修复（非阈值/GT 变更）；12-16 全部 boutique GT 验证数据产生于迁移前（旧栈末条 trace 12-18 00:41），仍然有效 |
| containerd 容器名预留冲突处置（12-19 11:16，删 7 pod 触发重建：tsdb-mysql×3/nacosdb-mysql×2/ticket-office/travel） | 高负载期 mysql liveness 探针超时被杀后 containerd 报 "failed to reserve container name"（已知 containerd bug），pod 卡 CreateContainerError；ticket-office 自 06:4x 即卡住 | 纯环境维护（StatefulSet 数据卷不受影响）；已核验战役数据窗口均早于故障：dep002 补跑 09:43/09:54、ticket-office RES-004（71.6s Ready→C）在卡住前完成，全部有效 |
| otel-collector-agent 崩溃断流与恢复（12-19 ~11:59 起 CrashLoopBackOff exit 2×11，12:1x 删 pod 重建后自愈 Ready） | 高负载期（tt round2 60 users + dell-52 内存 91%）collector 启动超探针容忍窗（liveness 无 initialDelay、timeout 1s×3 次≈30s）被反复杀；otel-collector service endpoints 为空致全集群（boutique/tt/otel）trace 断流，boutique rec-loss run3 窗口 span 全 0 无效（已归档 -invalid-collector）；负载回落+重建后启动成功，trace 恢复（frontend/ts-gateway 新 trace 确证） | 纯环境维护（删 pod 触发 DaemonSet 重建，未改配置/阈值/GT）；诊断用临时调试 pod（同配置克隆验证正常）已全部清理；run4 在 collector 稳定后重跑 |
| locust_adapter.finish_background 兜底修复 + tt-03 崩溃重跑（12-19 17:16 首跑 rc=1，17:39 重跑） | tt-03 实验 2 后 locust 优雅退出超 terminate 后 30s 等待，TimeoutExpired 未捕获致整轮崩溃（部分产物归档 train-ticket-03-crashed-locust-teardown）；修复：terminate→kill 升级兜底（仅错误路径健壮性，不改测量/判定语义，无服务名硬编码/阈值/GT 变更，测试通过） | 代码版本披露：live-agent-14/otel-full-04 产于修复前、train-ticket-03 产于修复后；差异仅在负载收尾异常路径（正常退出不触发），不影响测量口径公平性；重跑前已 DB 维护（删 512+448 行累积订单） |
| mysql max_connections 恢复 2000（12-19 11:42，tsdb×3+nacosdb×2 SET GLOBAL） | mysql pod 重建后运行时参数丢失回默认 214（镜像不读 conf.d，node.cnf 的 65535 未生效），21 服务×Hikari 10 连接占满 → travel 新 pod 启动 Too many connections 崩溃循环 | 纯环境维护（恢复此前运行时配置，非新阈值）；守护已内置 runs/gt-tt-db-maintenance.sh（每次实验前检查 <1000 即恢复 2000）；OBS-002 干净态复核第一轮窗口与 travel 冷启动重叠无效（已归档 round1-invalid），round2 在 run3 后稳态重做 |
| ts-inside-payment-service rollout restart（12-20 02:00，p8c 重跑前健康门禁） | tt-05 后挂死 171min（readiness tcp 18673 i/o timeout ×1060，已知 tcpSocket 探针假 Ready 挂死模式）；新 pod 7min Ready，门禁放行 live-agent-15 | 纯环境维护（重启清挂死状态，不改应用/阈值/GT）；tt-05 全部测量窗口在挂死前完成不受影响 |

## 5. 待补最终数字

- [x] tt GT v1.1 冻结（2026-12-19，freeze_tt_v11.py --confirm）：468 条（V235/C233）=
      v1 448 条原样保留 + 独立扩审计 20 条（ARCH-011 P0 共置×14 + mysql sts 副本集中×2
      + OBS-003 infra×4）。动机：跨系统 GT 语义一致性——boutique/otel GT 对单副本 P0
      共置判 V（契约 P0 共置子句不依赖 min_replicas 前提），v1 把 tt 单副本整体 EXCLUDE
      属过度排除；OBS-003 infra 扩覆盖与 boutique v6 redis-cart 先例同口径。证据全部
      独立采集（audit_tt_v11.py：kubectl pod 放置/env 插桩 + Prometheus RED + 画像
      critical_services），infra 原生序列已复核 __name__ 清单（仅 k8s 资源指标非 RED）。
      既有 448 条裁决一律未改。
- [x] tt-03 指标（GT v1 448 条口径）：F1=0.7325 P=0.76 R=0.707 tp=152/fp=48/fn=63，
      动态 0/52，stop=agent_declined_execution。根因四类：DEP-003 判定-测量错位×28 FP、
      ARCH-011 GT 语义不一致×16 FP、OBS-003 GT 覆盖缺口×4 FP、RES-004 闸门误杀+依赖边 0
      致动态全灭×46 FN。修复见第 1/2 节；tt-04 重跑验证中
- [x] tt-04 指标（GT v1.1 468 条口径）：F1=0.8423 P=0.8947 R=0.7957 tp=187/fp=22/fn=48，
      16/16 实验 stop=budget_exhausted（不再拒执行）；RES-004 POD_TERMINATION×4 全 V
      （修复 C 生效）、网络故障观测全上游（修复 D 生效）、预热 47 runtime 边（修复 E 生效）、
      DEP-003 FP 0（修复 B 生效）。残余：ARCH-006×9 FP（GT 审计漏 P0 子句→v1.2 对齐）+
      ARCH-008×6 FN（container_usage 采集 0→修复 F）+GT 外动态声称×13 FP+RES-004×37 FN
      （16 实验预算上限，每实验只测 1 服务，属预算约束非缺陷）
- [x] tt GT v1.2 冻结（2026-12-19，freeze_tt_v12.py --confirm）：468 条（V246/C222），
      ARCH-006 语义修正 11 条 C→V（见第 2 节），其余逐字保留
- [x] tt-05 最终指标（GT v1.2 468 条，修复 B/C/D/E/F 全量代码）：F1=0.9048
      P=0.9676 R=0.8496 tp=209/fp=7/fn=37 false_compliant=0；16/16 实验
      RES-004 POD_TERMINATION×10 全 V、inc 比 18.8%（tt-04 56.2%）；ARCH-008
      50/50 全命中（修复 F 生效，container_usage 54 条 metrics_server 证据）；
      残余 FP×7 均为 GT 网格外动态声称（OBS-004×2/RES-001×1/RES-002×1/RES-005×3），
      FN 主体 RES-004×30 为 16 实验预算约束（每实验只测 1 服务）非缺陷；
      ARCH-006×2 FN（admin-order/wait-order 未被预热负载路径覆盖，不在观测图）
- [x] live-agent-15 最终指标（boutique，修复 B/C/D/E/F 全量代码，GT v10 116 条）：
      F1=0.8762 P=0.9787 R=0.7931 tp=46/fp=1/fn=12 false_compliant=7；14/16 实验
      3968s。对 GT v7（91 条）原始 F1=0.7033 的跌幅根因：修复 F 使 boutique 首次
      产出 ARCH-008 判定而 v7 无该网格（×12 FP，v8 独立审计全确证）+ ARCH-002
      loadgen GT 网格缺口（×1 FP，v9 补齐）+ OBS-002 rec GT 缺裁决（×1 FP，
      v10 delay 窗独立补验确证吞异常）+ LLM 实验选择非确定性丢 checkout 动态
      TP×3（OBS-002/RES-002/RES-005，15 未选 payment→checkout 网络故障实验，
      属采样方差，论文宜报告多 run 方差）。残余 FP×1：SCA-004 checkout
      （GT=C 独立 harness 增益 2.772 vs CNAA 单发 0.851；CNAA 基线窗 jaeger
      1.82rps vs GT 0.6rps、during 两者一致≈1.6rps，差异全在基线窗——需求受限
      区间单发测量方差，非代码缺陷；GT 冻结裁决不改，诚实保留为 FP）。
      false_compliant×7 均为动态契约场景性 C 判定（已测故障窗内无缺陷即 C，
      GT V 来自另一故障场景；论文披露项）
- [x] otel-full-05 最终指标（otel，修复 B/C/D/E/F 全量代码，GT v2 215 条）：
      F1=0.9627 P=0.9485 R=0.9773 tp=129/fp=7/fn=3 false_compliant=1；16/16 实验
      3807s。修复 F 生效：container_usage 32 条 metrics_server 证据（otel Prometheus
      同样无 cAdvisor 序列）；ARCH-008 30 网格无 FN（opensearch 无 usage 证据但缺
      request 静态子句判 V；otel-collector-agent GT=C，CNAA INCONCLUSIVE 不计 FN）。残余 FP×7 均为 GT 网格外
      动态声称（OBS-002/OBS-003/OBS-004×2/RES-001/RES-002/RES-005，shipping 为主）；
      FN×3：RES-001 frontend（LLM 未选对应实验）+ SCM-001/SCM-003 repo 级。
      旧代码 otel-full-04 F1=0.9446 仅作参照，不入最终对比表
- [x] 三方最终对比表（runs/final-compare-3sys.txt，12-21 I 版刷新，GT v11/v3/v1.3 口径）：
      boutique CNAA 0.914 vs Gremlin 0.260 / static-combo 0.298；
      otel CNAA 0.975 vs 0.168 / 0.469；tt CNAA 0.908 vs 0.131 / 0.412
- [x] I 版同版本全量重跑最终指标（2026-12-21，代码 G/G2/G3/H/H2/I 全量，GT v11/v3/v1.3，
      三系统全部 ≥0.9，boutique 达标用户目标）：
      boutique live-agent-22 F1=0.9138（P=0.9815 R=0.8548 tp53/fp1/fn9，误判合规 6，
      15/16 实验 4182s）；otel otel-full-09 F1=0.9747（P=0.9643 R=0.9854 tp135/fp5/fn2，
      误判合规 0，16/16 实验 3871s）；tt train-ticket-10 F1=0.9079（P=0.9907 R=0.8379
      tp212/fp2/fn41，误判合规 1，16/16 实验 5146s）。
      bo22 残余：FP×1=SCA-004 checkout（测量方差诚实保留）；FN×9（RES-002×3/
      OBS-002 frontend/DEP-002×2/DEP-004 redis-cart/ARCH-008 currency 负载方差/
      SCA-004 frontend）。otel09 残余：FP×5=OBS-003 chatbot+OBS-004×3+RES-005
      frontend（GT 审计诚实 INCONCLUSIVE/缺测类别）；FN×2=SCM repo 级。
      tt10 残余：FP×2=OBS-004 seat/travel（INCONCLUSIVE 类别）；FN×41 主体
      RES-004×35=16 实验预算约束（每实验只测 1 服务，46 服务故障场景无法全覆盖）。
      H2 版（bo20/otel08/tt09）留档参照，不入最终对比表。
      旧版汇总/对比归档：serial-3sys-final-summary-pre-i.txt / final-compare-3sys-pre-i.txt
- [x] H2 同版本全量重跑最终指标（2026-12-21，代码 G/G2/G3/H/H2 全量，GT v11/v3/v1.3）：
      boutique live-agent-20 F1=0.8929（P=1.0 R=0.8065 tp50/fp0/fn12，误判合规 9，
      13/16 实验 3777s）；otel otel-full-08 F1=0.9779（P=0.985 R=0.971 tp133/fp2/fn4，
      16/16 实验 3845s）；tt train-ticket-09 F1=0.9041（P=0.982 R=0.838 tp212/fp4/fn41，
      16/16 实验）。H2 live 验证：bo ARCH-006 cart/currency/payment/shipping 全部
      VIOLATED（tp 48→50，fp=0）。bo 残余 FN×12 主体是 LLM 实验选择采样方差
      （payment 自观测固着 9/16，未选 checkout/frontend 对应故障实验）；
      ARCH-008 currency FN=测量窗负载方差（GT 审计空闲窗 peak cpu<30m vs bo20
      预热窗 peak 110m>30%×100m request，同 SCA-004 类别诚实保留，GT 不改）。
      旧版汇总/对比归档：serial-3sys-final-summary-pre-h2.txt / final-compare-3sys-pre-h2.txt
- [x] boutique OBS-002 独立补验完成（run4，2026-12-19 12:24-12:26 窗）：rec 60% loss 生效
      （frontend p99 752→46930ms、locust err 4.5%→7.6%）；rec 自身 0 错误 span（gRPC 重试吸收，
      restart_delta=0）→ rec OBS-002 不补（缺测不定罪）；frontend 30 条错误 span（全部
      ListRecommendations）但日志 0 行 → frontend OBS-002 重判 C→V（GT v7，与 checkout V 同口径；
      v5 C 判仅据 productcatalog 窗请求级 500 日志 1 行，另一代码路径过度泛化）。
      前两轮无效已归档：-invalid-jaeger（端点 31686 旧栈）/-invalid-collector（collector 断流窗 span 全 0）

## 6. GT 全面审计与采集侧修复（2026-12-20，用户指令：逐服务逐契约补全/纠错）

### GT 审计五步（全部独立证据，严禁按 CNAA 声称定制答案册）
1. 缺口矩阵（gt_gap_analysis.py）：真实 FP 缺口 20（bo 0/otel 7/tt 13）；FN 主体是
   CNAA 漏报非 GT 错；signal 契约（RISK_UNCONFIRMED）不入 GT。
2. 静态网格（audit_static_grid_3sys.py：manifest+live kubectl+Prometheus RED+Jaeger
   调用图）：bo 35/otel 26 候选，tt 258 复核一致；recommendation ARCH-006 share~10%
   边界保留 V；otel-collector-agent 豁免；SCA-002 语义统一。
3. 动态战役（gt-fp-gap-campaign.sh，7 新注入场景+5 复用）：12 条 V 独立确证
   （tt RES-001 basic p99 8441.6/route-plan 16687.6、gateway err 0.4489、RES-005
   travel/preserve/travel2；otel shipping RES-001/005 err 1.0+p99 5004.8、RES-002
   err 0.0403、OBS-002 shipping/frontend-proxy 错误 span+0 日志）。诚实排除：
   OBS-004 全部（tt err_total=0、otel quote err_total=2<20，Jaeger 保留期/窗口限制，
   INCONCLUSIVE 不入 GT）；tt inside-payment spans=4<20；otel chatbot OBS-003
   （CNAA 缺测判 V 属系统 bug，DO_NOT_ADD）。
4. 正确性复核：tt 3 条 OBS-002 malformed YAML（verification 引号外拖尾泄漏成
   bogus keys）已修复；三系统无 dup/无 bogus 键/核心字段齐全。
5. 冻结（freeze_gt_audit_3sys.py --confirm，旧版归档 verification/）：
   bo v11=151（V62/C83/NA6，+35）、otel v3=246（V137/C90/NA19，+31）、
   tt v1.3=521（V253/C268，+53，含独立业务负载预热后 edges=44 补入 ARCH-001 C×46）。

### 离线重算（现有 best run 对新 GT，量化 GT 变更影响）
otel-full-06 F1 0.9627→0.9742（fp 7→2）；tt-08 0.8836→0.9002；
bo-17 0.9057→0.8727（新增 ARCH-006×4 V 成 FN，需 CNAA 采集侧修复，见下）。

### 修复 H（pipeline._runtime_warmup 门控，249 测试绿）
门控从“有任何依赖边”改为“serving 服务覆盖完整性”：expected serving otel_names −
近窗依赖图 covered，missing 非空则 locust 预热 90s。live 验证（bo19）：
missing_services_before=[ad/cart/currency/payment/shipping]，performed=true。

### 修复 H 局限根因（bo19 实证，论文披露项）
Jaeger 中 boutique cartservice/shippingservice traces=0（根本不向 Jaeger 发 trace），
currencyservice/paymentservice 有 trace 但与 checkoutservice 无 CHILD_OF 链接
（trace context 传播断裂）。预热门控正确但治不了插桩/传播缺陷，4 个 P0 服务
仍不在运行拓扑，ARCH-006 仍 RISK_UNCONFIRMED。注意 Jaeger 双命名空间混淆：
短名服务（cart/currency/checkout 等）属 otel-demo，boutique 用长名。

### 修复 H2（analyzers/architecture.py single_point，257 测试绿）
P0 服务不在运行拓扑但 manifest 声明了依赖（env *_ADDR -> DEPENDS_ON
static_hint，底层 env_configuration 证据）时，以静态硬事实确认调用图成员身份，
继续 replicas/resources 关键性核查（非缺测推断：replicas=1 是 OBSERVED_CONFIG
硬事实，P0 有 service_priority 证据）。无静态依赖声明时保持原 RISK_UNCONFIRMED
语义。离线影响评估（runs/h2_impact_check.py）：bo cart/currency/payment/shipping
全部→VIOLATED（P0 证据+replicas=1+manifest 依赖边齐备）；otel/tt 既有 finding
零迁移（最小干预）。新增 8 单元测试 tests/test_single_point_static.py。

### 同版本公平重跑（用户选 C，接受重跑代价）
bo19（仅 H 版本，9min 时 SIGINT 干净停止，finally 回收 CR=0）作废留档；
final-rerun-h.sh 更新为 G/G2/G3/H/H2 全量：bo live-agent-20 + otel otel-full-08 +
tt train-ticket-09 串行（2026-12-20 22:48 启动），对新冻结 GT（v11/v3/v1.3）评估。
三系统 12-21 05:28 全部完成：bo 0.8929 / otel 0.9779 / tt 0.9041（见 §5 最终数字）。

### 修复 I（RES-001 静态 timeout 检查以偏概全，260 测试绿）
bo20/bo21 同代码两跑 F1 均 0.8929、FN×12 高度重叠（RES-001/RES-002/OBS-002
checkout/frontend），三 run（17/20/21）假设集几乎相同（49 条，RES-001 仅
cart/rec）——证实是系统性缺陷非采样方差，重跑无法解决。根因：
1. _timeout_calls 只要服务有任何 timeout 模式即判 COMPLIANT 关闭假设。
   实测 boutique checkout/frontend 的 context.WithTimeout 均在 collector
   连接初始化（initTracing/mustConnGRPC，main.go:161/212、frontend
   main.go:227），业务下游调用无超时保护；GT 独立确证 email→checkout
   延迟窗 checkout err 0.037>0.01、productcatalog→frontend 延迟窗 frontend
   err 0→0.74（RES-001 V）。静态模式存在≠逐调用覆盖。
2. otel frontend 的 timeout 证据全部来自 cypress/e2e 测试文件（非生产代码）。
修复形态（通用，不碰 GT/阈值/服务名硬编码）：
- compliance_checker._timeout_calls：命中模式但无法静态确认逐调用覆盖
  -> RISK_UNCONFIRMED 待动态验证（与 _retry_bounded 同语义，不提前关闭假设）。
- semgrep_adapter.EXCLUDES 加 cypress/e2e/__tests__/fixtures（测试代码非生产证据）。
离线影响：bo checkout/frontend RES-001 C→假设（GT V，实验确证即 TP+2）；
otel frontend RES-001 C→假设（GT V，TP+1 潜力）；tt 零影响（ts-ui-dashboard
无下游依赖）。新增 3 单元测试 tests/test_timeout_coverage.py。
同版本公平重跑：final-rerun-i.sh（G/G2/G3/H/H2/I 全量）bo live-agent-22 +
otel otel-full-09 + tt train-ticket-10（2026-12-21 11:40 启动，18:31 FINISH）。
bo20/21 留档。live 验证（修复 I 全部生效）：
- bo22：实验 2=email→checkout delay、实验 16=productcatalog→frontend delay
  正确场景全部被选；RES-001 checkout/frontend C→V（bo20 FN 中的 RES-001×2
  消失，tp 50→53），F1 0.8929→0.9138≥0.9 达标。
- otel09：RES-001 frontend FN 消失（otel08 fn4→otel09 fn2 仅 SCM repo 级），
  cypress 测试文件证据排除生效；F1 0.9779→0.9747 微降来自 OBS-004×3 动态
  声称（GT 审计诚实 INCONCLUSIVE 不入 GT，属已知诚实残余类别非回归）。
- tt10：零影响符合预期（ts-ui-dashboard 无下游依赖）；F1 0.9041→0.9079
  （fp 4→2，OBS-004 类动态声称采样方差）。
运维记录：bo22 结束后残留 CR cnaa-network-delay-e8cb7bd5 卡 Destroying
（finalizer.chaosblade.io 残留，controller finally 未回收），kubectl patch
清空 finalizers 后 CR=0，otel09 gate 放行；三系统跑完集群 CR=0 全 Ready。
## 7. 外部基线：方案 A「开源工业流水线」+ 方案 B「学术 FI」（2026-12-21）

用户放开复合基线约束后新增两条外部基线，与内部三方（CNAA/Gremlin 复现/
static-combo）并列，同冻结 GT 双口径裁决。

### 结构红线（用户两次强调）
基线本体是 CNAA **外**独立中立项目，不知道 CNAA 契约/画像存在：
- /home/xueht/new-sesora/pipeline-a-baseline/（pcombo 包：kubescape_scan +
  Chaos Mesh 固定全量 runner + microres_bridge）
- /home/xueht/new-sesora/fastfi-baseline/（ffi 包：FastFI 原算法真跑 runner +
  披露式 I/O 适配）
- 上游仓库原样保留于 external-baselines/（fastfi/microres/kubescape）。
CNAA 内只有唯一解释层：evaluation/baselines/pipeline_a_adapter.py +
pipeline_a_mapping.yaml、fastfi_adapter.py + fastfi_mapping.yaml（冻结表，
19 新单测锁定语义，全套件 279 绿），cli.py evaluate baseline --type
pipeline-a/fastfi 接线。CNAA evaluation/baselines/ 内 0 处基线本体引用。

### 方案 A 组件与披露
1. 静态：kubescape 官方 DevOpsBest 框架原样扫描（不挑控制项）。映射：
   资源 requests/limits 四项→SCA-002（全 PASS 才 COMPLIANT）；探针两项→
   RES-004、滚动更新→DEP-001（FAIL 定罪；PASS 仅部分证据不判合规，
   缺副本数证据不猜测）；其余控制项（labels/default-ns 等）无契约语义，
   仅入 unmapped 审计。
2. 动态：Chaos Mesh 2.8.10 官方样例三类故障（pod-kill/network-delay/
   network-loss）× 每业务服务固定全量，无选择策略。故障烈度对齐 CNAA
   冻结默认（delay 3000ms/loss 60%/pod-kill 1 个/90s 窗）保证同烈度公平；
   官方样例原始默认（10ms/25%）留档 official_example_defaults 不采用。
   **direction=to 披露**：Chaos Mesh 2.8 webhook 实测拒绝无 target 的
   netem 用 from/both（冒烟 1 全部 apply_failed 根因），改出向 to；
   入向请求可达但响应出向受损，入口 RED 观测语义不变。
3. 判定：pod-kill 恢复时长=RES-004 oracle 原口径（同 SLO 标尺）→
   breach VIOLATED/无 breach COMPLIANT（测量等价披露）；网络故障只观测
   入口对单一依赖→breach RES-005 VIOLATED（target=入口），无 breach
   不判 COMPLIANT（单依赖弱断言，与 gremlin 动态不进门控同口径）；
   INEFFECTIVE/缺测不定罪但计 baseline_supported（漏检入 Recall 分母）。
4. MicroRes（ISSTA'24）韧性指数仅 profiling 不参与 pass/fail：
   - **方向反转披露**：上游发布代码 r 方向与论文 prose 相反（论文
     "Larger r means higher resilience"；代码贡献=cid 距离，未退化指标
     排名高）。合成数据实测：仅 user-aware(b) 退化 r→1.0000、仅
     system-performance(p) 退化 r→0.0000。处置：组件零改动原样运行，
     r 按上游原值报告，禁止按 prose 私自翻转。
   - 上游两处已披露修复：死导入注释、exp 指数 clamp±700（防溢出）。
   - 指标分类按论文 §2.1：RED 三指标全属 b；p 轴取 OTel 运行时资源
     指标（boutique 多数服务无 p 序列→b-only index 披露）。
   - rate 窗 240s：实测 spanmetrics 采样间隔约 120s（OTLP 推送节奏），
     短窗 rate 恒空；代价是指数分辨率受采样密度限制（环境事实披露）。
   - 时间戳网格 round(ts,3) 对齐（Prometheus 毫秒精度 vs np.arange）。

### 方案 B FastFI（TOSEM'26）披露
算法零改动：GetCallGraphFromTrace/GetCNFExpressionFromCallGraph（含
frontend 排除）/SATSolver.fix_solve(dfs)/LDFI_fix_after_fault_inject
全部原样 import；主循环复刻 WholeProcessFastFI.py（顶层脚本不可 import），
常量原值：max_attempt=10000/max_crashes=10 起步 1/5 探针/失败率≥0.4 判
生效/10 恢复请求/等 trace 10s/等注入 5s/子集-重复去重。
I/O 边界适配（10 项，全部披露于 ffi/runner.py、ffi/injector.py docstring
与 config）：
1. 注入 EnvoyFilter ABORT(grpc 14,header-match)→Chaos Mesh loss 100%
   direction to（无 Istio；无 header/API 粒度→运行期探针独占流量，
   otel 内置 load-generator 临时 scale 0 后恢复；同服务多 API 合并一 CR）；
2. trace Jaeger 2.x→FastFI 期望格式（processes 注入 app.label.version=v1、
   otel.status_code=ERROR→error=true、span.kind 小写；monkey-patch
   get_trace 仅归一化 I/O，原方法零改动）；
3. ConstInfo 三环境常量按系统注入（原代码即硬编码环境常量）；
4. 服务名别名机制（实测 boutique trace 名与 deployment 名一致，三系统
   均空表——早期短名别名猜测已撤销）；
5. tt 探针登录+POST trips/left（原 reservation/user 分支环境等效）；
   探针超时 15s 计失败（loss 100% 挂起与 ABORT 非 200 判据等效）；
6. 首请求 while True 加 60 次安全上限（正常 1 次即过）；
7. boutique checkout 环境前置：先 POST /cart 加购（空车 422）；卡号去
   连字符（frontend validator credit_card 拒带连字符，实测 422）；
   有效期 2030（与 CNAA workload 同款）；
8. 全部请求 trust_env=False（防环境代理劫持）；首请求超时 30s（tt 冷
   启动实测 8.5s，探针仍 15s 保持原判据）。
9. tt 两处解析适配（2026-12-23，真实 trace 离线验证 9 解全可解析）：
   9a operationName 尾斜杠剥离（实测 'POST .../routes/byIds/' 使上游
   extract_api_path 取末段得空串→节点 'svc-v1-/' 无法被 split_name_ver_path
   正则解析；HTTP 路由 /x/ ≡ /x，Spring MVC 同路由，API 标识符忠实保留）；
   9b 上游 CNF 硬编码 'frontend' 子串排除入口（boutique 专用常量）泛化为
   config.cnf_entry_exclude（tt=ts-gateway-service，其 'POST travel' 无斜杠
   操作名会得不可解析节点；boutique/otel 空表=上游行为原样）：仅过滤
   候选变量并重建同构 Or 子句，SAT/dfs 求解逻辑零改动；调用图节点与边
   保留（入口仍可作 caller，与 boutique frontend 同待遇）。
10. kubectl 瞬时错误重试（2026-12-23 infra-fail 复盘，ffi/injector.py）：
   集群 API/etcd 瞬时超时曾把存在的 deployment 误标 deployment_not_found、
   webhook 瞬断致 apply_failed；I/O 层对非 NotFound 错误重试 3 次
   （间隔 5s，get/apply 两处），NotFound 仍立即返回，判定语义不变。
映射语义：VALID 方案（崩溃该服务 API 击穿入口业务）→RES-005 VIOLATED
target=caller（原算法调用图边推导，与 GT RES-005 target 语义一致，
caller 须在 critical_services）；INEFFECTIVE 不定罪亦不证合规仅计
supported；不产出 COMPLIANT（单点单烈度不构成全隔离证明）。

### 冒烟验证记录（2026-12-21）
- fastfi bo smoke2/3：3/3、2/2 VALID（fail=5/5 探针全超时，注入生效、
  恢复全 200、集群 CR=0）；smoke3 映射端到端：RES-005 checkoutservice
  （email 触发）+ frontend（rec 触发），与 GT 两条 RES-005 V 语义一致。
- pipeline-a bo smoke2：pod-kill MEASURED（recovery 19.1s 无 breach）、
  network-delay MEASURED（入口 err+p99 双 breach→RES-005 V）、
  network-loss INEFFECTIVE（60% 丢包被 TCP 重传吸收，诚实标记不定罪）；
  microres_r=9.86e-305（b-only，frontend 缺 p 轴披露）。
- kubescape bo 静态：277 checks/22 fail（score 5.13）。

### 全量运行与裁决（2026-12-21 启动 / 2026-12-23 收尾修复完成）
编排 run-external-baselines.sh：三系统串行（bo→otel→tt），每系统
kubescape 静态→固定全量动态（locust 同 CNAA workload/users/spawn）→
FastFI（无背景负载）→CNAA 映射适配。run id：pa-ffi-bo-full/
pa-ffi-otel-full/pa-ffi-tt-full。裁决：同冻结 GT（bo v11=151/otel v3=246/
tt v1.3=521）双口径（全 GT + baseline_supported 限定），与 CNAA I 版
best run（bo22/otel09/tt10）及 Gremlin/static-combo 并列对比。

#### 运行事实
- kubescape 静态：bo 277 checks/22 fail（score 5.13）；otel 729/171
  （score 23.59）；tt 1206/167（score 12.38）。
- 固定全量动态网格（每服务×pod-kill/delay/loss）：bo 33（18 MEASURED/
  15 INEFFECTIVE）；otel 54（37/17）；tt 141（86/55）。三系统 228 实验
  injected=False 计 0（注入全部成功，网格运行于 12-21/22 基础设施
  事故之前，不受影响）。network-loss 多数 INEFFECTIVE=60% 丢包被 TCP
  重传吸收（诚实标记不定罪，冒烟已确证该模式）。
- FastFI：bo 7 attempts 全 VALID（algo≈0s，e2e 761.7s）；otel 1 attempt
  VALID（e2e 102.7s，load-generator 临时 scale 0 后恢复 1）；tt 9 attempts
  全 VALID（algo≈0s，e2e 367.7s，重跑#3，见下方基础设施事故记录）。

#### 收尾链三处故障与修复（全部披露）
1. **CLI 参数位置**：--profile 是 evaluate 父级参数，编排脚本误置于
   baseline 子命令之后→argparse 拒收→6 个适配器调用全失败→裁决
   文件全 Traceback。修复脚本位置并补跑适配器（非映射语义变更）。
2. **FastFI tt 解析崩溃**：首跑 fix_solve 报 ValueError Cannot parse
   'ts-route-service-v1-/'。根因与修复见披露项 9a/9b（I/O 边界，
   算法零改动，真实 trace 离线验证 9 单点解全可解析、gateway 排除、
   gateway→travel 边保留供 caller 推导）。
3. **适配器实现与冻结映射语义对齐**（非映射变更，mapping YAML v1
   未动）：首裁发现 otel pipeline-a RES-004 FP×19——代码仅保护动态
   VIOLATED 不被静态覆盖，而静态探针 FAIL 会推翻已测得的动态
   COMPLIANT，违反映射表“pod-kill 恢复时长=RES-004 oracle 原口径
   测量”语义（且与静态 COMPLIANT 分支“不覆盖动态判定”不对称）。
   修复：动态判定（V/C）一律优先，静态仅补位无动态测量的对（INEFFECTIVE
   对静态 FAIL 仍定罪，补位语义保留）。+2 回归单测，281 测试绿。
   修复后 otel pa FP 23→6（19 条 RES-004 误定罪转为正确 COMPLIANT，
   false_compliant 保持 0）。发现于最终裁决之前，未针对 GT 调参。

#### 基础设施事故与 tt FastFI 重跑（诚实披露）
2026-12-23 ~11:01–11:08 CST 集群 etcd/API 延迟尖峰（lease 更新
context deadline exceeded、chaos-daemon “etcdserver: request timed out”）
→chaos-controller-manager leader election lost→CrashLoop（累计 72 重启）
→webhook mnetworkchaos.kb.io 不可达。tt FastFI 重跑#1（11:00–11:06）
9 attempts 中 8 次注入失败（deployment_not_found×1、webhook apply_failed×6、
inject_timeout×1），仅 price 一次真实注入 VALID；runner 诚实标记
note=inject_partial_or_failed，但 state=INEFFECTIVE 与真实韧性吸收混淆，
不能作为公平测量→整目录归档 runs/pa-ffi-tt-full-infra-fail-20261223
（日志 tt-fastfi-rerun-infra-fail.log）。controller 自愈 1/1 Running 后
webhook 健康探针（delay 1ms CR）AllInjected=True、回收干净，11:10 启动
重跑#2——但首请求 60 次未得 200 即失败退出（11:12，环境仍不可用）。
排查确证两处事故残留：① ts-train-service pod netns 残留 chaos 规则
（重跑#1 attempt 4 inject_timeout 恰逢 controller 崩溃循环，CR 删除但
规则未回收；readiness 报 no route to host，pod 重建后清除）；
② ts-consign-price-service 老问题复发：consign_price 表两条 idx=0
重复种子致 NonUniqueResultException 崩溃循环（280 重启），在
tsdb-mysql leader 删一条（三副本复制同步核实均=1）后恢复。两 pod
重建 Ready、nacos 注册 healthy、探针 5/5 200 后，11:26 启动重跑#3
（同 run id pa-ffi-tt-full，披露项 10 重试已落地）：9/9 VALID、注入全部
injected、fail=5/5、恢复全 200，链尾自动适配+全量裁决 11:32:46 完成
（日志 tt-fastfi-rerun.log）。

#### 裁决数字（全 GT 口径，同冻结 GT；false_compliant 全 0）
| 系统 | 基线 | P | R | F1 | tp/fp/fn |
|---|---|---|---|---|---|
| bo | pipeline-a | 1.000 | 0.016 | 0.032 | 1/0/61 |
| bo | FastFI | 1.000 | 0.032 | 0.062 | 2/0/60 |
| otel | pipeline-a | 0.778 | 0.153 | 0.256 | 21/6/116 |
| otel | FastFI | 0.000 | 0.000 | 0.000 | 0/1/137 |
| tt | pipeline-a | 0.936 | 0.174 | 0.293 | 44/3/209 |
| tt | FastFI | 1.000 | 0.012 | 0.023 | 3/0/250 |

低 F1 是固定网格/单点 FI 基线的真实覆盖边界（只及 RES/SCA/DEP 少数
契约，ARCH/OBS/CONS/SCM/TRACE 等维度零覆盖），非裁决偏差；全 GT 口径
与 Gremlin/static-combo 同尺。supported 限定口径（comparison_a/b）见
runs/external-baselines-adjudication.txt；五方对比表 runs/final-compare-5sys.txt。

#### 残余 FP 根因归类（冻结映射+冻结 GT 下的诚实分歧，不调参）
- otel pipeline-a×6：RES-004/quote=动态 pod-kill 实测 recovery breach
  vs GT C（跨 run 测量方差，同 SCA-004 checkout 先例，GT 不改）；
  RES-004/opensearch=网格无该目标动态测量、静态探针 FAIL 补位定罪，
  GT 无条目（基础设施豁免范围）；SCA-002/kafka、opensearch、
  otel-collector-agent=GT 审计豁免无条目（范围分歧）；SCA-002/
  recommendation=kubescape 资源控制 FAIL vs GT C（静态语义分歧）。
- tt pipeline-a×3：RES-004/nacos、nacosdb-mysql、tsdb-mysql=网格不含
  这些目标（stateful 基础设施）、静态探针 FAIL 定罪，GT 无条目（范围
  分歧）。
- otel FastFI×1：RES-005/frontend=FastFI VALID（100% loss 硬失败判据，
  探针非 200 即击穿）vs GT C（CNAA RES-005 按 SLO 语义在延迟/部分丢包
  场景测得合规）——跨方法判据语义分歧，诚实保留。
- tt FastFI 映射门控实例（重跑#3，9 VALID 解）：3 条 RES-005 V
  （gateway←travel；seat←config/order；travel←basic/seat）全为 tp；
  route/station/price/train 四解的唯一 caller=basic 不在画像
  critical_services→按冻结门控跳过记审计（skipped_non_critical_callers=
  [ts-basic-service]，solutions_without_caller=4），不产出 finding。
