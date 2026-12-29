---
description: 认证、全部请求字段、执行结果、原生消息、中断与错误结构。
---

# REST 推理 API

## 路由与认证

| 方法 / 地址                                  | 行为                   |
| ---------------------------------------- | -------------------- |
| `POST /api/invoke`                       | 用 Agent API Key 选择端点 |
| `POST /api/endpoints/{endpoint_id}/runs` | 同上，并检查路径端点与 Key 匹配   |

| Header          | 类型  | 要求                                        |
| --------------- | --- | ----------------------------------------- |
| `Authorization` | 字符串 | `Bearer <agent-api-key>`，需 invoke scope   |
| `Content-Type`  | 字符串 | application/json                          |
| `X-User-ID`     | 字符串 | 默认身份解析时，与请求体 user\_id 至少提供一处；非空 Header 优先 |

## 请求体：InvokeRequest

| 字段          | 类型 / 默认                 | 必填 | 约束与语义                              |
| ----------- | ----------------------- | -- | ---------------------------------- |
| `messages`  | `Message[]`             | 是  | 数组至少一项；消息适配后需有新增 user/assistant 输入 |
| `thread_id` | `string`                | 是  | 长度至少 1，同一对话保持                      |
| `user_id`   | `string \| null = null` | 条件 | Header 未提供且无自定义解析器时需要              |

当前 REST 外层模型对未声明字段采用 Pydantic 默认忽略行为，不将它们作为 Agent 配置。尤其不能传 resume、tools 或 system\_prompt 来改写服务端行为。

```json
{
  "thread_id":"conversation-001",
  "messages":[{"id":"message-001","role":"user","content":"查询订单 A-100"}]
}
```

消息 id、角色及全部内容块见 [Message 定义](messages-api.md)。

## 成功响应：顶层

| 字段                  | 类型                             | 含义               |
| ------------------- | ------------------------------ | ---------------- |
| `run_id`            | `string`                       | 服务生成的运行 ID，可用于取消 |
| `endpoint_id`       | `string`                       | 实际调用端点           |
| `user_id`           | `string`                       | 解析后的调用者          |
| `thread_id`         | `string`                       | 本次会话             |
| `config_generation` | `integer`                      | 使用的运行配置编号        |
| `status`            | `"completed" \| "interrupted"` | 根据结果是否含中断判定      |
| `result`            | ExecutionResult 对象             | 相应条目             |

## result：ExecutionResult

| 字段                  | 类型                           | 含义 / 可变性                                                    |
| ------------------- | ---------------------------- | ----------------------------------------------------------- |
| `executable_id`     | `string`                     | Agent 或编排执行目标 ID                                            |
| `output`            | `string`                     | 主要文本输出                                                      |
| `messages`          | `NativeMessage[]`            | 原生消息历史；任务编排完成后可为聚合结果消息                                      |
| `state`             | `object<string, JSON value>` | 运行状态，字段由执行与扩展决定                                             |
| `stop_reason`       | `string \| null`             | 底层停止原因，如 end\_turn、tool\_use、interrupt、max\_tokens；并非本库封闭枚举 |
| `interrupts`        | `Interrupt[]`                | 无中断为空数组                                                     |
| `structured_output` | JSON 值或 `null`               | 通常是配置 Schema 对应对象；未启用可为空                                    |
| `metrics`           | JSON 值或 `null`               | 底层指标序列化，结构由执行类型与依赖决定                                        |

`NativeMessage` 为 `{"role":"user"|"assistant","content":[...]}`；文本块是 `{"text":"..."}`，还可含 toolUse、toolResult 和原生媒体块。它不等于外部请求消息的 type/text 格式。嵌套工具块见[事件类型](../events.md)。

### completed 示例

```json
{
  "run_id":"run_generated","endpoint_id":"endpoint_example",
  "user_id":"user-001","thread_id":"conversation-001",
  "config_generation":12,"status":"completed",
  "result":{
    "executable_id":"agent_example","output":"订单已支付。",
    "messages":[{"role":"assistant","content":[{"text":"订单已支付。"}]}],
    "state":{},"stop_reason":"end_turn","interrupts":[],
    "structured_output":null,"metrics":null
  }
}
```

state 和 metrics 的空值仅用于展示允许形状，不代表每次都为空。

### interrupted 示例

```json
{
  "run_id":"run_generated","endpoint_id":"endpoint_example",
  "user_id":"user-001","thread_id":"conversation-001",
  "config_generation":12,"status":"interrupted",
  "result":{
    "executable_id":"agent_example","output":"",
    "messages":[],"state":{},"stop_reason":"interrupt",
    "interrupts":[{"id":"interrupt_server","name":"approval","reason":{"message":"确认操作？"},"response":null}],
    "structured_output":null,"metrics":null
  }
}
```

中断 id/name/reason 为示意；实际值必须以服务返回为准。REST 本身没有恢复字段，使用 AG-UI resume。

## Interrupt

| 字段         | 类型             | 含义                  |
| ---------- | -------------- | ------------------- |
| `id`       | `string`       | 中断 ID，原样传回，不解析或自行构造 |
| `name`     | `string`       | 中断名称                |
| `reason`   | JSON 值，可能 null | 扩展提供的原因或交互数据        |
| `response` | JSON 值，可能 null | 已有回答或尚未回答的空值        |

## 错误响应

```json
{"error":{"code":"REQUEST_VALIDATION_FAILED","message":"Request validation failed","details":{}}}
```

| 字段              | 类型       | 含义                             |
| --------------- | -------- | ------------------------------ |
| `error.code`    | `string` | 稳定错误码                          |
| `error.message` | `string` | 可读原因                           |
| `error.details` | `object` | 始终为对象，无细节时为 {}；可能含下列 errors 数组 |

字段校验失败时，`error.details.errors` 为数组，每项完整结构如下：

| 字段     | 类型                     | 含义                        |
| ------ | ---------------------- | ------------------------- |
| `type` | `string`               | 校验错误类别                    |
| `loc`  | `(string 或 integer)[]` | 字段路径，可能以 body、query 等来源开头 |
| `msg`  | `string`               | 该字段的校验原因                  |

完整内置错误码与逐码 HTTP 映射见[错误参考](errors-api.md)。下表为常见 HTTP 状态，不能据此推断所有同类异常都使用相同状态。

| HTTP 状态   | 常见原因                            |
| --------- | ------------------------------- |
| 401       | Key 无效、过期、禁用或缺少要求的 scope        |
| 403       | Key 类型/端点不匹配，或协议未发布             |
| 404       | 端点或运行不存在                        |
| 409       | 同会话已有运行、运行 ID 冲突、等待中断回答或中断状态不一致 |
| 422       | 请求校验、身份或执行输入等领域错误               |
| 502 / 504 | 上游模型错误 / 超时                     |
| 503       | 执行目标未就绪、暂停服务、系统库或 Agent 存储不可用   |

[调用教程](../../documentation/integration/rest.md) · [取消与恢复](ag-ui-api.md) · [HTTP 自动参考](../http/)
