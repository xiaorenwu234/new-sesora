# otel-demo-full 冻结 GT v1 审计记录

冻结日期：2026-12-18
GT 文件：`benchmarks/ground_truth/otel_demo_ground_truth.yaml`（102 条：60 VIOLATED / 23 COMPLIANT / 19 NOT_APPLICABLE）

## 1. 方法论（与 boutique GT v5 同口径，反循环论证）

- 全部条目由**独立证据**裁决，全程未查看/采信 CNAA run（otel-full-01）的 findings：
  - 静态 92 条：`verification/audit_otel_static.py`（独立 kubectl/Prometheus/git 审计，
    不 import CNAA 模块），产物 `runs/gt-otel-static-audit.json`（2026-12-18，drift=0，RED 14/14）。
  - 动态 10 条：`verification/verify_otel.py` 独立注入战役（不 import CNAA 评估/实验模块），
    阈值唯一来源 = 冻结 `benchmarks/slo/astronomy_slo.yaml`。
- verification 字段只写独立复现指令/审计产物路径，不引用 CNAA run_id（已脚本断言核验）。
- 缺测不定罪：未注入验证的契约-目标对不入 GT（如 ARCH-002/008、多数服务的 RES-004）。
- NA 不计 TP/FP，以 na_claims 审计；本版无 pending_review 条目。

## 2. 动态战役（2026-12-18 15:09–15:50，第 7 次启动成功）

编排：`runs/gt-otel-campaign.sh`（9 实验串行 + 每实验前健康门禁冒烟下单链路，零触发）。
日志：`runs/gt-otel-campaign.log`；9 实验全部 rc=0，基线均干净，副本已还原，CR 零残留。

| 实验 | 注入 | 关键观测 | 裁决 |
|---|---|---|---|
| net-delay product-catalog 3000ms/120s | frontend p99 45→6210ms（SLO 2000） | RES-001 frontend VIOLATED |
| net-delay payment 3000ms/120s | checkout p99 45→3066ms（SLO 3000），locust err 1.3→3.9% | RES-001 checkout VIOLATED |
| loss recommendation 60%/120s | frontend err=0、p99 74→62ms 零影响 | RES-005 frontend COMPLIANT |
| loss currency 60%/120s | checkout err 0→10.4%、p99 61→41468ms | RES-005 checkout VIOLATED |
| loss payment 60%/120s | checkout err 0.16% 零重启；52 订单不变量零违反；p99 4323ms | RES-002 checkout COMPLIANT；CONS-001 checkout COMPLIANT；RES-005 checkout VIOLATED（佐证） |
| dep002 frontend（scale2 删最旧） | 终止窗 err 增量 0.17%/0.08% < 1% | DEP-002 frontend COMPLIANT |
| dep002 payment | 增量 -0.18%/0 | DEP-002 payment COMPLIANT |
| pod-recovery cart | 新 pod Ready 15.3s < 60s | RES-004 cart COMPLIANT |
| pod-recovery frontend | 新 pod Ready 5.3s < 60s | RES-004 frontend COMPLIANT |

数据权威快照 = 各 `runs/gt-otel-*/result.json`（实验时点落盘）。jaeger 内存 trace
容量 15000 会滚动淘汰历史窗，事后重查不作为裁决依据（exp5 recovery p99=34s 为
故障窗残留长请求，窗内 PlaceOrder 无 >5s 样本，不影响裁决）。

## 3. 环境维护记录（仅 infra/资源配额，业务契约字段零变更）

前 6 次战役启动均因环境问题失败/污染，稳定化修复如下（均已同步重导出 manifest、
重跑独立审计 drift=0；不改变 requests/probes/replicas/strategy 等契约判定字段）：

1. frontend limits 250Mi→512Mi（Next.js OOM 崩溃循环污染基线）。
2. jaeger limits 600Mi→1200Mi→2Gi、MEMORY_MAX_TRACES=15000（trace 内存 OOM）。
3. collector cm：logs 管道摘除 opensearch exporter（opensearch-0 崩溃循环 65+ 次，
   日志导出背压拖垮 quote PHP 事件循环）；telemetry metrics reader 由自引用 OTLP push
   （http://otel-collector:4318，重启时 svc 无 endpoint 致启动死锁 exit 2 无日志）
   改为 pull prometheus :8888。
4. astronomy-db limits 100Mi→512Mi（PG OOMKilled 7 次致 product-catalog 启动即退）。
5. product-catalog limits 20Mi→128Mi（Go+OTLP SDK 启动即崩，demo 原配缺陷）。
6. checkout limits 20Mi→256Mi（.NET 运行时极限压缩致病态慢：下游毫秒级而自身调用
   秒级，PlaceOrder 挂起 300s+；demo 原配缺陷）。
7. harness 修复：blade CR 等待 300s（高负载 create ~110s）；destroy 给 operator 90s
   正常回收窗、仅超时才清 finalizer 兜底（提前清会跳过 tc 清理）；locust 测量完成即
   terminate；fetch_traces 6 次退避重试；战役加健康门禁防级联污染。

## 4. detection 重算（otel-full-01，GT v1 102 条）

`runs/serial_metrics.py`（GT_MAP 已接入 otel-demo-full）：
P=0.3885 R=0.90 F1=0.5427，tp=54 fp=85 fn=6，false_compliant=0，na_claims=0，GT覆盖=0.8795。

fp=85 构成审计：
- 76 条为 GT 范围外契约-目标对（ARCH-002×21、ARCH-008×18、未测 RES-004×18 等）——
  按"缺测不定罪"原则这些对不入 GT，CNAA 对其 VIOLATED 声称无法独立证实，计 fp；
- 9 条与 GT COMPLIANT 直接矛盾：DEP-004×3（cart/checkout/product-catalog）、
  OBS-003×3（checkout/product-catalog/shipping）、RES-004×2（cart/frontend）、
  RES-005 frontend。背景：CNAA run 执行于环境不稳定期（collector 崩溃循环、
  服务 OOM/病态慢），GT 裁决于稳定化后的独立战役——矛盾声称反映 run 时点观测
  受环境故障污染，而非 GT 错误；GT 不回改（冻结约束）。

## 5. 冻结核验清单（全部通过）

- [x] YAML 可被 detection_metrics.load_ground_truth 解析，102 条
- [x] (contract_id,target) 无重复对
- [x] 每条含 rationale + verification，verification 无 CNAA run_id 引用
- [x] 无 pending_review
- [x] 战役副本还原（frontend/payment/cart=1）、gt-otel CR 零残留
- [x] 静态审计 drift=0、RED 14/14、HPA=0、30 pod 共置 dell-52
- [x] serial-3sys-summary.txt 已用 102 条 GT 重算