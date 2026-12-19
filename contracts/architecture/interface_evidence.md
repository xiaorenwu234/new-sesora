# 接口检测配置

在受测系统画像的 `interface_checks` 中登记要检查的服务和接口。服务名使用 `service_mapping` 中的规范名。每个接口可启用其中任意一项。相对路径以 `source.repo_path` 为基准，也可使用绝对路径。快照支持 YAML 和 JSON。

```yaml
interface_checks:
  orders:
    orders-api:
      interface_compatibility:
        baseline: contracts/orders-published.yaml
        candidate: contracts/orders-candidate.yaml
      interface_permissions:
        expected: policies/orders-expected.yaml
        effective: policies/orders-effective.yaml
```

## ARCH-013 接口兼容性问题

基线选用仍承诺支持的版本。基线和候选快照采用相同格式，以稳定的操作 ID 和字段 ID 对齐。快照可由源码、接口定义或构建产物生成。

```yaml
version: "2026.12"
operations:
  read-order:
    inputs:
      order-id: {type: string, required: true}
    outputs:
      status: {type: string, required: true}
    errors: [not-found]
```

删除操作或字段、改变字段类型、新增必填输入、把可选输入变为必填、把必定返回的字段变为可选或变更错误标识集合，都会产生违规。新增操作、可选输入或输出字段属于首版允许的变更。对同一字段使用稳定的类型标识。需要保持的嵌套字段可用完整路径作标识。合规结论覆盖快照里声明的结构规则，业务行为和协议特有的兼容规则需要另行验证。

## ARCH-014 接口权限问题

预期策略和生效权限都采用以下格式，每条记录对应一个具体授权条件。为已知应拒绝的组合显式写出 `deny`。生效快照由环境或策略评估器导出，导出时应解析角色继承、资源范围和默认授权。

```yaml
decisions:
  - subject: support-reader
    operation: cancel-order
    resource: orders
    context: same-tenant
    decision: deny
```

判定函数按主体、操作、资源和条件标识对齐。预期为拒绝而实际允许时报告违规。任一侧缺少相应决策时报告不确定。该契约检查超额授权，预期允许而实际拒绝的情形属于访问可用性问题。

运行 `python cli.py assess --static-only --profile <系统画像路径>`。声明了检查但快照无法读取、格式无效或授权条件缺失时，报告会指出证据缺口。一个服务可登记多个接口，按服务聚合结果，已确认的违规优先于同一服务下的证据缺口。报告中的证据 ID 可回溯到原始快照文件。

## 从源码自动采集

将 `baseline`、`candidate` 或 `effective` 的快照路径替换为源码配置即可调用现有 LLM 客户端。按项目的 `llm` 配置连接模型，并通过 `llm.api_key_env` 指定的环境变量提供凭据。

```yaml
interface_checks:
  orders:
    orders-api:
      interface_compatibility:
        baseline: {ref: "v1.4.0", files: [src/orders/api.py, src/orders/schema.py]}
        candidate: {files: [src/orders/api.py, src/orders/schema.py]}
      interface_permissions:
        expected: policies/orders-expected.yaml
        effective: {files: [src/orders/api.py, src/orders/authorization.py]}
```

`files` 是被测仓库内的相对路径，每侧最多 8 个 UTF-8 文件、合计 48,000 字节。`ref` 可指定 Git 提交或标签，省略时使用工作区。选定的文件原文会发送给配置的模型服务。兼容性基线应指向项目承诺支持的版本。权限检查仍从 `expected` 读取预期策略和具体授权场景，由模型从指定源码提取这些场景的生效决策。

采集器验证模型引用的路径、行号和原文，图谱保留引用位置、版本和提取结果。引用通过校验只说明对应源码存在，不能确认模型对代码的解释。由模型提取得到的差异标为 `RISK_UNCONFIRMED`，没有发现差异或缺少模型、源码、引用时标为 `INCONCLUSIVE`。使用可复核的结构快照可得到确定性判定。
