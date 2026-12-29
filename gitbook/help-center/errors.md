---
description: 按错误代码检查配置、凭据、模型和会话运行状态。
---

# 调用错误与冲突排查

普通 HTTP 错误通常返回：

```json
{
  "error": {
    "code": "CONFIG_VALIDATION_FAILED",
    "message": "A readable explanation with the field and reason",
    "details": {}
  }
}
```

**管理后台**直接展示后端提供的具体原因，例如重复名称、缺少字段或上游服务拒绝参数；接口错误通常使用英文。A2A 使用自己的 JSON-RPC 错误结构，不能强行按上述格式解析。

常见排查：

| 现象/代码                              | 优先检查                                              |
| ---------------------------------- | ------------------------------------------------- |
| `ADMIN_UNAUTHORIZED`               | 是否使用当前管理员 Key                                     |
| `ENDPOINT_KEY_INVALID`             | 端点 Key 是否正确、过期、禁用或撤销                              |
| `ENDPOINT_KEY_SCOPE_MISMATCH`      | 是否混用了 API Key、A2A Key，或端点不匹配                      |
| `PROTOCOL_NOT_PUBLISHED`           | 运行配置是否开放对应协议                                      |
| `MODEL_NOT_CONFIGURED`             | Agent 是否选择了已启用模型                                  |
| `MODEL_SERVICE_ERROR`              | 上游错误、协议、参数和凭据                                     |
| `MODEL_TIMEOUT`                    | 服务超时、网络和超时配置                                      |
| `MODEL_INPUT_UNSUPPORTED`          | 模型能力开关和消息媒体内容                                     |
| `TOOL_RESULT_INVALID`              | 工具实际返回类型与注解是否一致                                   |
| `RUN_ALREADY_ACTIVE`、`THREAD_BUSY` | 同会话是否已有任务                                         |
| `RUN_ID_ALREADY_USED`              | 是否重复使用 run ID                                     |
| `THREAD_AWAITING_RESUME`           | 是否应发送交互恢复而非普通消息                                   |
| `INTERRUPT_STATE_MISMATCH`         | 检查原会话的快照与中断 ID，核实业务操作是否已执行再决定后续处理                 |
| `RUN_CONFLICT`                     | 取消请求有多个匹配项时补充 `thread_id`                         |
| `AGENT_STORAGE_UNAVAILABLE`        | 在 **管理后台** → **运行诊断 → 数据库连接** 检查 Agent 库，并核对自定义连接 |
| `CONFIG_GENERATION_CONFLICT`       | 页面基于旧配置保存；刷新后重新核对                                 |
| `CODE_CATALOG_CONFLICT`            | 进程间注册能力不一致，或页面持有旧目录                               |
| `STARTUP_FIELDS_LOCKED`            | 是否修改了本次代码显式指定的启动字段                                |
| `SECRET_DECRYPTION_FAILED`         | 工作空间密钥是否丢失或与系统库不匹配                                |

出现 `CODE_CATALOG_CONFLICT` 时，核对共享同一系统库的服务是否加载相同版本的代码和注册模块。若为相互独立的服务，应分别配置系统库。刷新页面后再提交。

排查单次失败时，根据响应头 `X-Request-ID` 查找[对应日志](../documentation/operations/logs.md)。

{% hint style="warning" %}
SSE 开始后的错误通过 `RUN_ERROR` 返回；A2A 使用 JSON-RPC 错误结构。客户端不要只判断 HTTP 状态码。
{% endhint %}
