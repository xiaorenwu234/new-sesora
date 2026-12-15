# static-combo

**Static-Combo** 是 [cloud-native-active-assessment](../cloud-native-active-assessment/) 论文实验所需的**工业级静态分析基线套件**，联合四款 CLI 工具——**Fairwinds Polaris**、**StackRox KubeLinter**、**OPA Conftest**、**Semgrep**——对 Kubernetes 清单与多语言源码做纯静态分析，输出与 CNAA `detection_metrics.py` 完全同构的 `report.json`，可直接接入 `cli.py evaluate metrics` 得到 Comparison A/B、Precision / Recall / F1 与 `false_compliant` 指标。

## 定位

- **只读静态输入**：K8s manifest 目录、源码目录、CNAA 系统 profile。**不访问集群、不查 Prometheus / Jaeger / Neo4j、不调 LLM**。
- **代码树与主系统零耦合**：作为独立仓库存在，规则集与主系统分离，保障学术隔离性。
- **子集消融友好**：同一份代码通过 `--tools` 参数支持 Polaris-only / KubeLinter-only / Conftest+Semgrep 等任意组合。

## 目录结构

```
static-combo/
├── cli.py                        # scan / compare-tools / doctor / validate 入口
├── config.yaml                   # 系统路径与工具可执行文件配置
├── requirements.txt
├── scombo/
│   ├── models.py                 # ToolResult / AggregatedFinding / Report 数据模型 + 契约常量
│   ├── manifest_index.py         # 递归 K8s YAML 解析、隐式默认值归一化、HPA/PDB 关联
│   ├── adapters/
│   │   ├── polaris.py            # Polaris CLI 封装 + 双态 (VIOLATED/COMPLIANT) 映射
│   │   ├── kubelinter.py         # KubeLinter CLI 封装 + Diagnostic.Type 映射
│   │   ├── conftest.py           # Conftest --combine 封装 + msg/metadata 分离解析
│   │   └── semgrep.py            # Semgrep 多语言扫描 + 路径归属到 service
│   ├── aggregator.py             # Union + Provenance + COMPLIANT 准入 + baseline_supported
│   └── reporter.py               # 生成 CNAA 同构 report.json + 可读 report.md
├── policies/combo.rego           # 跨资源 Rego 策略（SCA-001/SCA-003/DEP-001/DEP-002/…）
├── rules/                        # 5 语言 Semgrep 规则包
│   ├── go.yaml
│   ├── java.yaml
│   ├── python.yaml
│   ├── js_ts.yaml
│   └── csharp.yaml
├── tests/                        # 离线 fixture 全覆盖单测（无需外部工具）
└── runs/                         # 输出目录：runs/<system>-<run-id>/report.{json,md}
```

## 快速开始

### 1. 环境准备

```bash
# Python 依赖
pip install -r requirements.txt

# 四个外部 CLI（需自行安装到 PATH）
# - polaris:    https://github.com/fairwinds/polaris/releases
# - kube-linter: https://github.com/StackRox/kube-linter/releases
# - conftest:   https://github.com/open-policy-agent/conftest/releases
# - semgrep:    pip install semgrep
python cli.py doctor
```

### 2. 单次扫描

```bash
# 完整 Static-Combo
python cli.py scan \
  --system online-boutique \
  --tools polaris,kubelinter,conftest,semgrep \
  --run-id combo-01

# 单工具消融：Polaris-only
python cli.py scan \
  --system online-boutique \
  --tools polaris \
  --run-id polaris-01
```

产物：

```
runs/online-boutique-combo-01/
├── report.json      # CNAA 兼容
├── report.md        # 人类可读
└── combine.json     # conftest --combine 输入
```

### 3. 消融对比

```bash
python cli.py compare-tools --system online-boutique
```

输出一张覆盖度对比表：各单工具与完整组合下 VIOLATED / COMPLIANT / Polaris score 的差异。

### 4. 接入 CNAA 计算指标

```bash
cd ../cloud-native-active-assessment
python cli.py evaluate metrics \
  --ours     runs/<cnaa-run>/report.json \
  --baseline ../static-combo/runs/online-boutique-combo-01/report.json \
  --gt       benchmarks/ground_truth/boutique_ground_truth.yaml
```

## 关键设计

### 双态映射（Polaris）

Polaris 对通过的检查会显式返回 `Success: true`，因此同一个 check 既能报 VIOLATED 又能报 COMPLIANT。这在四工具中是**唯一原生给出 PASS 信号**的能力，`STATIC_DECIDABLE_CONTRACTS = {RES-004, SCA-001, SCA-002, DEP-001}` 的 COMPLIANT 判定主要依赖 Polaris，其他工具仅补充证据或提供交叉验证。

### 严格 COMPLIANT 准入

`aggregator.py` 的核心不变量：

- 非 `STATIC_DECIDABLE_CONTRACTS` 中的契约（如 RES-001、OBS-002、DEP-002）**绝不**因"没扫出问题"就标 COMPLIANT，防止制造不真实的统计偏差；
- 同 `(contract, target)` 只要**任一工具报 VIOLATED**，即使其他工具报 PASS 也最终落 VIOLATED；
- 只有全部命中工具都 PASS 且属静态可判定契约时才输出 COMPLIANT。

### 路径归属修复

Semgrep 报的绝对路径先 `resolve().relative_to(repo_root)` 转 POSIX，再用**最长前缀匹配**归属到 `service_mapping[svc].source_dir`，同时兼容：

- Online Boutique / OTel Demo 的 `src/frontend` 命名；
- TrainTicket 的 `ts-order-service` 顶层目录命名；
- `source_dir: null`（如 redis-cart）不参与匹配，避免误归。

### 跨资源 Conftest

`manifest_index.to_combine_json()` 把 `{workloads, hpas, pdbs}` 打包为单个 JSON，配合 `conftest --combine` 与 `policies/combo.rego`，能实现单 YAML 视野下无法做到的跨资源判断：

```rego
# replicas < 2 且没有 HPA target 这个 Deployment → SCA-001 VIOLATED
violation contains v if {
    some w in workloads
    w.role == "main"
    w.kind == "Deployment"
    not w.hpa
    replicas := object.get(w, "replicas", 1)
    replicas < 2
    ...
}
```

## 契约覆盖矩阵

| 契约 | 语义 | Polaris | KubeLinter | Conftest | Semgrep |
|---|---|:---:|:---:|:---:|:---:|
| RES-001 | HTTP/gRPC 无超时 |   |   |   | ✅ |
| RES-002 | 吞异常 |   |   |   | ✅ |
| RES-003 | 无界重试 |   |   |   | ✅ |
| RES-004 | 探针缺失 | ✅ | ✅ | ✅ |   |
| SCA-001 | 副本不足 | ✅ | ✅ | ✅ |   |
| SCA-002 | 资源 limits/requests | ✅ | ✅ | ✅ |   |
| SCA-003 | 本地卷挂载 |   |   | ✅ |   |
| DEP-001 | 镜像 tag / 拉取策略 / 滚动更新 | ✅ | ✅ | ✅ |   |
| DEP-002 | preStop / grace period |   |   | ✅ |   |
| DEP-003 | 硬编码端点 |   |   |   | ✅ |
| OBS-002 | 无日志吞异常 |   |   |   | ✅ |

## 测试

```bash
pytest tests/ -v
```

覆盖：
- `test_polaris_adapter.py` — Polaris JSON 双态映射 + 超范围项进 raw
- `test_aggregator.py` — Union / Provenance / COMPLIANT 准入 / Infra 过滤 / baseline_supported
- `test_mapping.py` — 递归 manifest 扫描、replicas 归一化、HPA 关联、Semgrep 路径归属

所有单测**不依赖外部工具**，通过 `tests/fixtures/*.json` 做纯解析验证。

## 与 CNAA 的边界

- 输入契约：CNAA `benchmarks/systems/*.yaml` 直接被本套件读取作为 profile；
- 输出契约：`report.json` 顶层的 `compliance_findings / compliant / validated_runtime_findings / baseline_supported` 完全对齐 [detection_metrics.finding_keys](../cloud-native-active-assessment/evaluation/metrics/detection_metrics.py)；
- 消融支持：CNAA 的 `compare()` 依赖 `baseline_supported` 集合裁剪 Comparison A 的 GT 子集，本套件在 `aggregator.py::_build_baseline_supported` 中依据启用工具能力矩阵自动生成，保证对比公平。
