---
description: 统一 HTTP 错误结构、完整内置错误码、AG-UI 与 A2A 的错误分支。
---

# 错误结构与错误码

## 各协议的错误形式

| 场景                        | 结构                                               |
| ------------------------- | ------------------------------------------------ |
| REST、管理 API，以及 AG-UI 建立流前 | HTTP 非 2xx，统一 JSON error 对象                      |
| AG-UI 建立流后                | SSE `RUN_ERROR`，仅包含 type、code、message            |
| A2A JSON-RPC              | error.code 为整数，error.message 为字符串，可有 error.data  |
| A2A 网关鉴权或路由失败             | 可能直接返回 HTTP 401/403/404 等及 detail，不经过统一 error 对象 |

## 统一 HTTP 错误

```json
{
  "error": {
    "code": "REQUEST_VALIDATION_FAILED",
    "message": "Request validation failed",
    "details": {"errors": [{"type": "missing", "loc": ["body", "thread_id"], "msg": "Field required"}]}
  }
}
```

| 字段                     | 类型                      | 是否存在           |
| ---------------------- | ----------------------- | -------------- |
| `error.code`           | `string`                | 始终存在，按此字段分支    |
| `error.message`        | `string`                | 始终存在，可包含字段校验原因 |
| `error.details`        | `object`                | 始终存在，无细节时为 {}  |
| `error.details.errors` | `ValidationErrorItem[]` | 仅有字段错误时提供      |

每个 ValidationErrorItem 包含 `type: string`、`loc: (string | integer)[]`、`msg: string`。其他 details 是开放对象，按相应错误使用。

## 全部内置领域错误码

下表列出内置错误码及对应的 HTTP 状态。对于已建立的 AG-UI 流，按事件类型和错误码处理。

| code                               | HTTP | 含义                      |
| ---------------------------------- | ---- | ----------------------- |
| `AGENT_KIT_ERROR`                  | 422  | 库异常基类                   |
| `CONFIG_VALIDATION_FAILED`         | 422  | 配置内容无效                  |
| `CONFIG_GENERATION_CONFLICT`       | 409  | 配置代数发生冲突                |
| `CODE_CATALOG_CONFLICT`            | 409  | 代码能力目录摘要不一致             |
| `STARTUP_SETTINGS_CONFLICT`        | 409  | 启动设置版本冲突                |
| `STARTUP_FIELDS_LOCKED`            | 409  | 尝试修改代码锁定的启动字段           |
| `SYSTEM_DATABASE_ERROR`            | 422  | 系统数据库操作失败               |
| `SYSTEM_DATABASE_UNAVAILABLE`      | 503  | 系统数据库不可用                |
| `AGENT_STORAGE_UNAVAILABLE`        | 503  | Agent 存储不可用，检查默认库或自定义连接 |
| `SYSTEM_DATABASE_CORRUPT`          | 422  | 系统数据库内容损坏或配置格式不受支持      |
| `RESOURCE_NOT_FOUND`               | 422  | 引用的资源不存在                |
| `RESOURCE_CAPABILITY_MISMATCH`     | 422  | 资源不具备所需能力               |
| `TOOL_REGISTRATION_FAILED`         | 422  | 工具声明或注册失败               |
| `CODE_REGISTRATION_FAILED`         | 422  | 代码扩展声明或注册失败             |
| `TOOL_RESULT_INVALID`              | 422  | 工具返回值校验或序列化失败           |
| `OPTIONAL_DEPENDENCY_MISSING`      | 422  | 缺少所需依赖                  |
| `AGENT_NOT_FOUND`                  | 404  | 执行目标不存在                 |
| `AGENT_DISABLED`                   | 403  | 执行目标被禁用                 |
| `AGENT_NOT_READY`                  | 503  | 执行目标尚未就绪                |
| `SERVICE_SUSPENDED`                | 503  | 运行服务已暂停                 |
| `CONFIG_REVISION_UNAVAILABLE`      | 422  | 所需运行配置版本不可用             |
| `MODEL_NOT_CONFIGURED`             | 422  | 尚未配置模型                  |
| `MODEL_CREDENTIAL_MISSING`         | 422  | 模型凭据缺失                  |
| `MODEL_SERVICE_ERROR`              | 502  | 模型连接或服务请求失败             |
| `MODEL_INPUT_UNSUPPORTED`          | 422  | 输入结构或媒体类型不受支持           |
| `MODEL_TIMEOUT`                    | 504  | 模型请求超时                  |
| `AGENT_RUN_FAILED`                 | 422  | 未进一步分类的执行错误             |
| `PROMPT_RENDER_FAILED`             | 422  | Prompt 渲染失败             |
| `IDENTITY_RESOLUTION_FAILED`       | 422  | 用户身份解析失败                |
| `REMOTE_AGENT_ERROR`               | 422  | 远程 Agent 通用错误           |
| `REMOTE_AGENT_UNREACHABLE`         | 422  | 无法连接远程 Agent            |
| `REMOTE_INTERACTION_NOT_SUPPORTED` | 422  | 远程调用策略不支持此次交互           |
| `REMOTE_TASK_FAILED`               | 422  | 远程任务失败                  |
| `RUN_CONFLICT`                     | 409  | 运行状态冲突                  |
| `THREAD_BUSY`                      | 409  | 同一会话正在执行                |
| `RUN_ALREADY_ACTIVE`               | 409  | 运行已经处于活动状态              |
| `RUN_ID_ALREADY_USED`              | 409  | 运行 ID 已被使用              |
| `THREAD_AWAITING_RESUME`           | 409  | 会话正在等待中断回答，使用原中断 ID 恢复  |
| `INTERRUPT_STATE_MISMATCH`         | 409  | 保存的会话状态与待恢复的中断不一致       |
| `RUN_LEASE_LOST`                   | 422  | 失去运行协调租约                |
| `RUN_NOT_FOUND`                    | 404  | 运行不存在                   |
| `INTERRUPT_RESUME_INVALID`         | 422  | 中断恢复参数或状态无效             |
| `RUN_CANCELLED`                    | 422  | 运行被取消                   |

`RUN_CANCELLED` 在 AG-UI 中被专门转换为 `RUN_FINISHED` 的 cancelled 结果，不是 RUN\_ERROR。A2A 也有自己的任务取消和错误转换。自定义扩展可以抛出带自定义 code 的库异常，因此客户端仍应保留未知错误码分支。

## HTTP 路由与网关错误码

下表覆盖当前路由中直接构造的具名 HTTP 错误；与上一表重名时以实际发生路径为准。

| code                             | HTTP                                         |
| -------------------------------- | -------------------------------------------- |
| `ADMIN_UNAUTHORIZED`             | 401                                          |
| `AGENT_NOT_FOUND`                | 404                                          |
| `CODE_MANAGED_RESOURCE`          | 405                                          |
| `CONVERSATION_NOT_FOUND`         | 404                                          |
| `CONVERSATION_WAITING_FOR_INPUT` | 409                                          |
| `DATABASE_NOT_FOUND`             | 404                                          |
| `ENDPOINT_DISABLED`              | 409                                          |
| `ENDPOINT_KEY_INVALID`           | 401                                          |
| `ENDPOINT_KEY_SCOPE_MISMATCH`    | 403                                          |
| `ENDPOINT_NOT_APPLIED`           | 409                                          |
| `ENDPOINT_NOT_FOUND`             | 404                                          |
| `INTERRUPT_NOT_FOUND`            | 409                                          |
| `KEY_NOT_FOUND`                  | 404                                          |
| `MCP_SERVER_NOT_FOUND`           | 404                                          |
| `MESSAGE_ALREADY_EXISTS`         | 409                                          |
| `MODEL_PROVIDER_NOT_FOUND`       | 404                                          |
| `PROTOCOL_NOT_PUBLISHED`         | 403                                          |
| `REMOTE_AGENT_NOT_FOUND`         | 404                                          |
| `RESOURCE_NOT_FOUND`             | 404                                          |
| `RESOURCE_TYPE_NOT_FOUND`        | 404                                          |
| `SECRET_RESOURCE_TYPE_NOT_FOUND` | 404                                          |
| `SKILL_SOURCE_NOT_FOUND`         | 404                                          |
| `TOOL_NOT_FOUND`                 | 404                                          |
| `REQUEST_VALIDATION_FAILED`      | 422                                          |
| `HTTP_<status>`                  | 对应 status；路由错误未提供具名 code 时的回退形式，例如 HTTP\_404 |

缺少 Key、Key 失效或缺少要求的 scope，使用 401 的 ENDPOINT\_KEY\_INVALID。Key 类型或路径端点不匹配使用 403 的 ENDPOINT\_KEY\_SCOPE\_MISMATCH；端点未开放协议使用 403 的 PROTOCOL\_NOT\_PUBLISHED。

## AG-UI 流内错误

```json
{"type": "RUN_ERROR", "code": "AGENT_RUN_FAILED", "message": "Agent execution failed; inspect the service log for details"}
```

RUN\_ERROR 不包含 HTTP error.details，也不重复 threadId/runId。流建立后 HTTP 状态通常已经是 200，客户端必须继续检查事件的 type。未分类异常映射为 AGENT\_RUN\_FAILED；模型超时和模型服务异常分别使用 MODEL\_TIMEOUT、MODEL\_SERVICE\_ERROR。

## A2A JSON-RPC 错误

A2A 使用独立的整数 code，不将本页的字符串 code 作为 JSON-RPC code。全部 12 个具名 SDK 错误见 [A2A 0.3 API](a2a-api.md)。

## 数据库错误码升级对照

| 旧错误码（不再输出）                     | 当前错误码                         |
| ------------------------------ | ----------------------------- |
| CONTROL\_DATABASE\_ERROR       | SYSTEM\_DATABASE\_ERROR       |
| CONTROL\_DATABASE\_UNAVAILABLE | SYSTEM\_DATABASE\_UNAVAILABLE |
| CONTROL\_DATABASE\_CORRUPT     | SYSTEM\_DATABASE\_CORRUPT     |

旧配置格式不受支持也会使用 SYSTEM\_DATABASE\_CORRUPT；客户端应同时查看 message/details，不能据此认定数据库物理文件已经损坏。
