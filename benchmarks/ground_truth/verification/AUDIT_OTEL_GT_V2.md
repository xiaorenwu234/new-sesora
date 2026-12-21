# otel-demo-full Ground Truth v2 扩覆盖审计记录

冻结日期：2026-12-18 ｜ 条目：102（v1 逐字保留）+ 97（静态扩覆盖）+ 16（RES-004 动态网格）= **215 条**
状态分布：VIOLATED 132 / COMPLIANT 64 / NOT_APPLICABLE 19
v1 归档：`otel_demo_ground_truth_v1_frozen.yaml`（同目录）

## 1. 方法论（反循环论证约束，与 v1 一致）

1. **范围按契约×工作负载网格系统性补全，非按 CNAA 声称挑选**——避免选择偏差：
   - ARCH-002 / ARCH-008（requires=[]，适用全部工作负载）× 全部 30 个工作负载 + namespace；
   - DEP-004 × 全部 28 个有 manifest 的 Deployment；
   - DEP-001 / OBS-003 / SCA-001 / SCA-002 / ARCH-006 补 v1 缺口目标；
   - RES-004 × 全部 16 个单副本 serving/stateful 服务（v1 仅 cart/frontend 2 个）。
2. **证据全部独立采集，不读 CNAA run 产物**：
   - 静态：`audit_otel_static_v2.py`（独立 kubectl / Jaeger / metrics-server，不 import CNAA 模块），
     产物 `runs/gt-otel-static-audit-v2.json`（105 提议，人工逐项复核）；
   - 动态：`verify_otel.py pod-recovery` 独立战役（`runs/gt-otel-res004-campaign.sh`），
     产物 `runs/gt-otel-pod-recovery-<svc>/result.json` × 16。
3. **阈值唯一来源 = 冻结 SLO** `astronomy_slo.yaml` `global.recovery_time_s_max=60`。
4. **缺测不定罪**：无法独立归因的对不入 GT（见 §4 排除项）。
5. **v1 冻结条目不回改**：逐字保留；verification 字段不引用任何 CNAA run_id（冻结核验正则检查）。
6. CNAA 系统侧零改动（通用性判据）；本扩覆盖只动 GT 与独立 harness。

## 2. 静态扩覆盖（97 条新增）

审计提议 105 = 72 VIOLATED + 32 COMPLIANT + 1 EXCLUDE；
其中 7 条 DEP-004 与 v1 重复（不覆盖）、1 条 EXCLUDE → 净新增 97。

| 契约 | 新增 | 判定要点 |
|---|---|---|
| ARCH-002 | 31 V | 全容器（含 init/sidecar）探针/requests/limits(cpu+mem)/显式不安全 securityContext/hostPath 检查；典型：jaeger 缺 cpu req+limits、flagd 12 项、checkout 8 项（含 wait-for-kafka init） |
| ARCH-008 | 29 V + 1 C | 缺 request 即 issue；峰值利用率用 kubectl top 6 轮×15s 采样最大值近似（Prometheus 无 cadvisor 序列）；kafka mem 651Mi 达 limit 700Mi 的 93%（近限）；otel-collector-agent 用量健康判 C |
| DEP-001 | 4 V | astronomy-db/chatbot/kafka/valkey-cart 无 readiness 探针，滚动更新不安全 |
| DEP-004 | 21 C | manifest vs live 逐项比对（replicas/limits/readiness/image），全部 drift=0 |
| OBS-003 | 3 C + 3 V | RED 序列在位→C（accounting/email/quote）；三分法归因→V（astronomy-db/kafka/valkey-cart：上游活跃流量而本服务无 span，OTEL env 残留但无 javaagent 实际未插桩） |
| SCA-001 | 1 V | chatbot 单副本无 HPA（无状态 serving 工作负载，虽列画像 infra 仍按契约语义参与判定） |
| SCA-002 | 3 V | astronomy-db/chatbot/valkey-cart 非 init 容器缺 requests+limits 成对配置 |
| ARCH-006 | 1 V | frontend-proxy：入口 frontend-proxy-cnaa NodePort 31218 selector 命中其 pod，replicas=1 单点 |

## 3. 动态 RES-004 全服务网格（16 条，全部 COMPLIANT）

战役 2026-12-18 21:02–21:31（accounting 首跑因无 Service 对象失败，harness 修复
`svc_selector_and_port` 回退 deployment selector 后补跑成功）。
流程：locust 20 users 背景负载 → 15s 预热 + 30s 基线 → 删唯一 pod → 5s 轮询新 pod Ready
（240s deadline）→ 恢复时长 vs 60s SLO。业务 13 服务先行，stateful 3 服务压轴 + 依赖稳定化。

| 服务 | recovery_s | 删除窗 locust err 增量 | 判定 |
|---|---|---|---|
| accounting | 10.4 | 0 | C |
| ad | 15.3 | 0 | C |
| chatbot | 5.2 | 0 | C |
| checkout | 15.4 | +2.5% | C |
| currency | 10.2 | +0.1% | C |
| email | 10.3 | 0 | C |
| fraud-detection | 5.2 | 0 | C |
| frontend-proxy | 5.2 | -0.2% | C |
| payment | 5.2 | +3.4% | C |
| product-catalog | 10.2 | +40.8% | C |
| quote | 5.2 | +2.4% | C |
| recommendation | 10.2 | 0 | C |
| shipping | 5.2 | -0.1% | C |
| valkey-cart | 10.3 | +2.2% | C |
| kafka | 5.1 | 0 | C |
| astronomy-db | 10.3 | +37.1% | C |

- 删除窗错误增量属单副本 SPOF 范畴（ARCH-006），不影响 RES-004（恢复时长）判定，已写入 rationale。
- stateful 删除安全性：astronomy-db 无 PVC（空数据目录自动重跑 postgresql-init 重建 schema）、
  kafka topic 自动创建、valkey 购物车数据本就易失。kafka 实验后 checkout 健康门禁触发并自动恢复。
- 收尾核验：chaos CR 0、全部 deployment 副本 1、pod 全 Ready、冒烟下单 200。

## 4. 排除项（缺测不定罪，不入 GT）

| 对 | 原因 |
|---|---|
| OBS-003 / chatbot | 有插桩配置但零流量（无任何上游调用 span），RED 缺失不可归因 |
| OBS-004 × 3（checkout/frontend/shipping） | 需 fault_localization 类新测量机制，本轮无独立测量手段 |
| OBS-002 × 2（frontend-proxy/shipping） | Envoy 无应用源码，日志语义无法独立核验 |
| RES-001/002/005 部分目标 | v1 已按 NA 判据处理者维持不变；新增缺测对留待后续战役 |
| load-generator | 维持 v1 NA（流量源非 serving 工作负载，冻结不回改） |

## 5. 指标影响（同一 run otel-full-02，仅 GT 版本变化，run 产物零改动）

| 口径 | GT v1 (102) | GT v2 (215) |
|---|---|---|
| 严格 P / R / F1 | 0.4014 / 0.95 / 0.5644 | **0.7606 / 0.8182 / 0.7883** |
| tp / fp / fn | 57 / 85 / 3 | 108 / 34 / 24 |
| GT 范围内 P / F1 | 0.919 / 0.934 | 0.824 / 0.821 |

- fp 85→34：80 条缺测 fp 中 69 条被 v2 覆盖（其中 ARCH-002/008 静态证实转 tp）；
  剩余 11 条缺测 fp + 23 条真实矛盾 fp（RES-004×18 "缺探针即定罪" vs 动态实测全合规、
  DEP-004×5 "limits drift" vs drift=0——均为 CNAA 静态启发式的真实误报）。
- fn 3→24：新增 21 条为 v2 覆盖的 infra/可观测工作负载 ARCH-002/008 违规而 CNAA 静态分析
  未评估这些目标（真实漏报）；其余 3 条与 v1 相同（RES-001 frontend + SCM×2）。
- 参考 otel-full-01（GT v2）：P=0.7554 R=0.7955 F1=0.7749。
- 解读：v1 的高 recall（0.95）是小 GT 上的幸存者偏差；v2 暴露了 CNAA 两类真实弱点——
  静态启发式误报（RES-004/DEP-004）与 infra 工作负载静态分析覆盖缺口。

## 6. 方法学局限

1. ARCH-008 峰值利用率为 kubectl top 采样近似（6 轮×15s），非连续监控窗口最大值；
   采样窗外的瞬时峰值可能漏判"近限"，但缺 request 类 issue 不受影响。
2. RES-004 恢复时长含 5s 轮询粒度误差（±5s），全部结果距 60s 阈值裕量 >44s，不影响判定。
3. 静态审计与 CNAA 静态分析共享契约语义（读契约 yaml 对齐检查项定义），但证据采集、
   阈值、判定完全独立；语义对齐不构成循环论证（GT 不读 CNAA 输出）。

## 7. 复现指令

```bash
# 静态审计（独立证据）
python benchmarks/ground_truth/verification/audit_otel_static_v2.py
# 动态战役（16 服务，约 30 分钟）
bash runs/gt-otel-res004-campaign.sh
# 冻结（含核验：条数/重复对/无 CNAA run_id 引用/load_ground_truth 解析）
python benchmarks/ground_truth/verification/freeze_otel_v2.py
# 指标重算
python runs/serial_metrics.py otel-full-02
```