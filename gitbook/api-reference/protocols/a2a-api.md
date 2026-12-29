---
description: Card、JSON-RPC、Message、Part、Task、流式事件和人工恢复的字段参考。
---

# A2A 0.3 API

当前为 **A2A 0.3 JSON-RPC**。使用 A2A Key；它在管理 API 中的 kind 为 remote\_access，不是 Agent API Key。

## 地址与认证

| 地址                                               | 方法 / 用途                                   | scope    |
| ------------------------------------------------ | ----------------------------------------- | -------- |
| `/a2a/{endpoint_id}/.well-known/agent-card.json` | GET，指定端点 Card                             | discover |
| `/.well-known/agent-card.json`                   | GET，按 Key 选择 Card                         | discover |
| Card 返回的 `url`                                   | POST，JSON-RPC 调用；通常 `/a2a/{endpoint_id}/` | invoke   |

Header 为 `Authorization: Bearer <a2a-key>`。POST 使用 application/json；流式方法响应为 SSE。端点需以单 Agent 为目标并已应用 A2A 配置。

## Agent Card：实际输出字段

| 字段                                       | JSON 类型       | 语义                                     |
| ---------------------------------------- | ------------- | -------------------------------------- |
| `name / description`                     | string        | 目标 Agent 名称与描述                         |
| `url`                                    | string        | 调用 URL，以返回值为准                          |
| `protocolVersion`                        | `"0.3.0"`     | 协议版本                                   |
| `version`                                | string        | MeldFabric 包版本                         |
| `preferredTransport`                     | `"JSONRPC"`   | 首选传输                                   |
| `capabilities`                           | object        | 当前包含 `streaming:true`                  |
| `defaultInputModes / defaultOutputModes` | string\[]     | 当前 `["text/plain","application/json"]` |
| `skills`                                 | AgentSkill\[] | 当前目标的能力声明，相应条目                         |
| `securitySchemes`                        | object        | `remoteAccessKey` 对应 HTTP bearer 方案    |
| `security`                               | object\[]     | 当前 `[{"remoteAccessKey":[]}]`          |

| AgentSkill 字段              | 类型        | 语义          |
| -------------------------- | --------- | ----------- |
| `id / name / description`  | string    | 目标 ID、名称、描述 |
| `tags`                     | string\[] | 当前包含 agent  |
| `inputModes / outputModes` | string\[] | 能力的内容类型声明   |

其他可选 A2A Card 扩展字段并不代表 MeldFabric 全部实现；以实际 Card 为准。

## JSON-RPC 信封

```json
{
  "jsonrpc":"2.0","id":"request-001","method":"message/send",
  "params":{"message":{
    "kind":"message","role":"user","messageId":"message-001",
    "parts":[{"kind":"text","text":"你好"}]
  }}
}
```

| 字段        | 类型 / 值     | 语义                     |
| --------- | ---------- | ---------------------- |
| `jsonrpc` | `"2.0"`    | 固定版本                   |
| `id`      | string 或整数 | 请求关联 ID；此处使用可关联响应的普通请求 |
| `method`  | 相应条目方法名    | 不是 HTTP 路径             |
| `params`  | object     | 对应方法参数                 |

| method              | params                                               | 结果                      |
| ------------------- | ---------------------------------------------------- | ----------------------- |
| `message/send`      | MessageSendParams                                    | Message 或 Task          |
| `message/stream`    | 同上                                                   | SSE，逐事件 JSON-RPC result |
| `tasks/get`         | `id:string`，可选 `historyLength:int`、`metadata:object` | Task                    |
| `tasks/cancel`      | `id:string`，可选 metadata                              | Task；不能取消时报错            |
| `tasks/resubscribe` | `id:string`，可选 metadata                              | 仍在执行任务的 SSE 更新          |

### 未启用的方法

下表补齐当前 SDK 中存在但本服务未启用的其余方法。不要把 SDK 中有请求模型理解为服务已实现该功能。

| method                                | 当前状态                          |
| ------------------------------------- | ----------------------------- |
| `tasks/pushNotificationConfig/set`    | 未配置推送存储与发送器，操作不受支持            |
| `tasks/pushNotificationConfig/get`    | 同上                            |
| `tasks/pushNotificationConfig/list`   | 同上                            |
| `tasks/pushNotificationConfig/delete` | 同上                            |
| `agent/getAuthenticatedExtendedCard`  | 未配置认证扩展 Card；使用上文公开 Card 发现入口 |

## MessageSendParams

| 字段              | 类型 / 默认       | 语义                     |
| --------------- | ------------- | ---------------------- |
| `message`       | Message，必填    | 相应定义                   |
| `configuration` | object / null | 可选发送设置，见下表             |
| `metadata`      | object / null | 协议附加元数据，不自动覆盖 Agent 配置 |

### configuration 的协议字段

| 字段                       | 类型 / 默认          | 作用                                        |
| ------------------------ | ---------------- | ----------------------------------------- |
| `acceptedOutputModes`    | string\[] / null | 可接受输出类型声明                                 |
| `blocking`               | boolean / null   | message/send 是否等待最终结果的协议设置                |
| `historyLength`          | integer / null   | 返回任务历史长度设置                                |
| `pushNotificationConfig` | object / null    | A2A SDK 模型允许该字段，但本服务未配置推送通知发送器，不作为受支持流程使用 |

这些是 A2A SDK 的协议设置，不是模型参数。普通接入可省略整个 configuration。

## Message

| 字段                 | 类型 / 必填                | 语义                         |
| ------------------ | ---------------------- | -------------------------- |
| `kind`             | `"message"`，默认值        | 消息判别字段                     |
| `role`             | `"user" \| "agent"`，必填 | A2A 角色，不是 REST 的 assistant |
| `messageId`        | string，必填              | 每条新消息用新值                   |
| `parts`            | Part\[]，必填             | 下方三种内容                     |
| `contextId`        | string / null          | 首次省略，续聊用服务器返回的 context     |
| `taskId`           | string / null          | 恢复同一等待任务时指定                |
| `metadata`         | object / null          | 附加数据                       |
| `extensions`       | string\[] / null       | 协议扩展声明，不代表本服务支持任意扩展        |
| `referenceTaskIds` | string\[] / null       | 协议关联任务 ID，不替代 taskId 的恢复语义 |

## Part 的三种形状

### text

```json
{"kind":"text","text":"查询订单 A-100"}
```

`text:string` 必填，`metadata:object|null` 可选。

### data

```json
{"kind":"data","data":{"topic":"orders"}}
```

`data:object` 必填，metadata 可选。普通数据在当前执行适配中转为 JSON 文本；中断回答使用下面专门约定。

### file

```json
{"kind":"file","file":{"bytes":"<base64-file>","mimeType":"application/pdf","name":"report.pdf"}}
```

`file` 必填，可以为两种形状：

| 形状            | 字段                                                |
| ------------- | ------------------------------------------------- |
| FileWithBytes | `bytes:string` 必填；`mimeType/name:string\|null` 可选 |
| FileWithUri   | `uri:string` 必填；`mimeType/name` 可选                |

外层 metadata 可选。当前执行适配会将内联图片/文档字节转为对应输入；URI 不会自动下载，而是转为文件说明文本。替换占位 base64 并验证模型支持。

## 普通响应与错误

| 信封          | 形状                                                                             |
| ----------- | ------------------------------------------------------------------------------ |
| 成功          | `{"jsonrpc":"2.0","id":原请求ID,"result": Message或Task}`                          |
| JSON-RPC 错误 | `{"jsonrpc":"2.0","id":原请求ID,"error":{"code":整数,"message":字符串,"data":可选JSON}}` |

例如 InvalidParams 使用 `-32602`。在进入 JSON-RPC 之前的鉴权失败还可能直接返回 HTTP 401/403；端点路径网关的错误可为 `{"detail":{"code":"..."}}`，不能一律按 REST 的 error 结构读取。

## Task 与状态

| 字段          | 类型                 | 语义                      |
| ----------- | ------------------ | ----------------------- |
| `kind`      | `"task"`           | 判别字段                    |
| `id`        | string，必填          | Task ID，用于查询/取消         |
| `contextId` | string，必填          | 后续会话 context            |
| `status`    | TaskStatus，必填      | 相应定义                    |
| `artifacts` | Artifact\[] / null | 回复或产物                   |
| `history`   | Message\[] / null  | 任务历史                    |
| `metadata`  | object / null      | 服务运行关联信息等，不作固定业务 Schema |

| TaskStatus 字段 | 类型             | 语义                                                                                        |
| ------------- | -------------- | ----------------------------------------------------------------------------------------- |
| `state`       | 固定状态字符串        | submitted、working、input-required、completed、canceled、failed、rejected、auth-required、unknown |
| `message`     | Message / null | 状态说明；等待输入时可含中断 DataPart                                                                   |
| `timestamp`   | 时间字符串 / null   | 状态时间                                                                                      |

以下覆盖 SDK 的全部 9 种状态；不要把状态枚举等同于当前执行器一定会产生所有状态。

| state            | 当前行为                           |
| ---------------- | ------------------------------ |
| `submitted`      | 新 Task 的初始状态                   |
| `working`        | 开始执行或恢复执行                      |
| `input-required` | 已产生中断且具备会话快照，可等待后续回答           |
| `completed`      | 正常产生最终产物并完成                    |
| `canceled`       | 取消或执行任务被取消                     |
| `failed`         | 执行失败，或产生中断但未配置会话管理器，无法提供可恢复任务  |
| `rejected`       | SDK 枚举存在；当前执行器不主动产生            |
| `auth-required`  | SDK 枚举存在；当前执行器不主动产生；不能当作普通中断恢复 |
| `unknown`        | SDK 枚举存在；当前执行器不主动产生            |

| Artifact 字段          | 类型               | 语义           |
| -------------------- | ---------------- | ------------ |
| `artifactId`         | string，必填        | 产物关联 ID      |
| `parts`              | Part\[]，必填       | 文本/数据/文件产物内容 |
| `name / description` | string / null    | 产物名称与说明      |
| `metadata`           | object / null    | 自定义元数据       |
| `extensions`         | string\[] / null | 可选扩展声明       |

## message/stream 与 tasks/resubscribe

每条 SSE 的 data 仍是 JSON-RPC 信封，其 result 可能为 Message、Task 或以下两类更新，不是 AG-UI 事件。

| result.kind       | 必需字段                                                                | 可选字段                                                      |
| ----------------- | ------------------------------------------------------------------- | --------------------------------------------------------- |
| `status-update`   | `taskId:string, contextId:string, status:TaskStatus, final:boolean` | metadata:object/null                                      |
| `artifact-update` | `taskId:string, contextId:string, artifact:Artifact`                | `append:boolean\|null`、`lastChunk:boolean\|null`、metadata |

`final=true` 表示本次状态更新结束当前事件序列，不代表任务一定成功；input-required 也可终止当前流。按 artifactId 累计 append 产物。

### TaskStatusUpdateEvent

所有字段除 metadata 外均随事件提供。`status` 使用上文 TaskStatus，`final` 只表示此事件流是否结束。

```json
{
  "jsonrpc": "2.0", "id": "request-001",
  "result": {
    "kind": "status-update", "taskId": "task-001", "contextId": "context-001",
    "status": {"state": "working"}, "final": false,
    "metadata": {"meldfabric": {"runId": "run-001", "configGeneration": 12}}
  }
}
```

### TaskArtifactUpdateEvent

`append=true` 追加到相同 artifactId，false 或未提供时按替换处理。`lastChunk=true` 表示该产物的最后一块，不等于整项任务成功。

```json
{
  "jsonrpc": "2.0", "id": "request-001",
  "result": {
    "kind": "artifact-update", "taskId": "task-001", "contextId": "context-001",
    "artifact": {"artifactId": "artifact-001", "name": "agent_response", "parts": [{"kind": "text", "text": "订单已支付。"}]},
    "append": false, "lastChunk": false
  }
}
```

### 流内完整形状与状态关联

| 形状                     | 产生与处理规则                                                                  |
| ---------------------- | ------------------------------------------------------------------------ |
| `kind=task`            | 首次创建任务或重订阅时的 Task 快照，字段见上文 Task                                          |
| `kind=message`         | SDK 信封允许 Message；当前 MeldFabric 执行器以 Task 和更新事件为主要输出                      |
| `kind=artifact-update` | 原生文本增量逐块写入同一产物；结束时发送 lastChunk。没有流式文本时，从最终结果创建产物                         |
| `kind=status-update`   | working 后进入 completed、input-required、failed 或 canceled；final=true 时关闭本次流 |
| JSON-RPC error         | 在 result 之外使用 error；没有 result.kind                                       |

`metadata.meldfabric.runId: string`、`metadata.meldfabric.configGeneration: integer` 是服务提供的执行关联值；其他 metadata 为开放对象。

`tasks/resubscribe` 仅接受 `submitted` 或 `working` 任务。第一条事件是当前 Task，此后若产物变化，按 `artifactId` 替换 `append=false` 的完整产物。已等待输入或已结束的任务使用 `tasks/get` 查询。恢复使用 `message/send` 或 `message/stream`。

### 查询与取消

在共享工作空间的多 Worker 部署中，请求可由其他 Worker 处理。沿用创建任务时的 Key 与任务 `id`。例如，取消执行中的任务时发送以下 JSON-RPC 请求。

```json
{"jsonrpc":"2.0","id":"cancel-1","method":"tasks/cancel","params":{"id":"task-001"}}
```

外层 `id` 标识请求，`params.id` 标识任务。成功时 `result` 为 Task；任务不可取消时检查 `error.code=-32002`。

## JSON-RPC 完整内置错误码

以下为当前 A2A SDK 的全部具名错误码；具体方法只会使用其中适用的错误。message 可以补充具体原因，客户端按 code 分支。

| code     | 名称                                          | 含义                  |
| -------- | ------------------------------------------- | ------------------- |
| `-32700` | JSONParseError                              | JSON 无法解析           |
| `-32600` | InvalidRequestError                         | JSON-RPC 请求信封无效     |
| `-32601` | MethodNotFoundError                         | 方法不存在               |
| `-32602` | InvalidParamsError                          | 参数、任务与会话关联或中断回答无效   |
| `-32603` | InternalError                               | 服务内部无法完成该操作         |
| `-32001` | TaskNotFoundError                           | 当前端点/Key 范围内找不到任务   |
| `-32002` | TaskNotCancelableError                      | 任务不能取消              |
| `-32003` | PushNotificationNotSupportedError           | 不支持推送通知             |
| `-32004` | UnsupportedOperationError                   | 操作未启用；当前推送配置操作使用此错误 |
| `-32005` | ContentTypeNotSupportedError                | 内容类型不兼容             |
| `-32006` | InvalidAgentResponseError                   | 无法处理 Agent 响应       |
| `-32007` | AuthenticatedExtendedCardNotConfiguredError | 未配置认证扩展 Card        |

流开始前，A2A 网关仍可能直接返回 HTTP 错误；与统一 REST error 的差别见[错误参考](errors-api.md)。

## 人工输入恢复：MeldFabric 约定

从 `Task.status.message.parts[].data.interrupts` 读取数组，每项 `interruptId:string`，以及可选/可空的 `name`、JSON `reason`。

```json
{
  "jsonrpc":"2.0","id":"request-002","method":"message/send",
  "params":{"message":{
    "kind":"message","role":"user","messageId":"message-002",
    "taskId":"task_from_server","contextId":"context_from_server",
    "parts":[{"kind":"data","data":{"interruptResponse":{
      "interruptId":"interrupt_from_server","response":true
    }}}]
  }}
}
```

| 字段 / 规则            | 要求                                           |
| ------------------ | -------------------------------------------- |
| taskId / contextId | 使用等待输入任务的原值，Key 也保持相同                        |
| messageId          | 新消息 ID                                       |
| interruptId        | 对应该任务的中断，非空且不重复                              |
| response           | 非 null JSON 值，由扩展判定；默认 Confirm 可用 true/false |
| parts              | 恢复回答不可与普通 text/file 等内容混合                    |

该约定位于标准 DataPart 内，不保证任意第三方 A2A 服务也使用相同键。跨重启恢复要求 Agent 会话快照和原扩展代码。

[发布与首次调用教程](../../documentation/integration/a2a-publishing.md) · [接入远程 Agent](../../documentation/integration/remote-agents.md)
