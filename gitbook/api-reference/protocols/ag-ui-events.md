---
description: AG-UI 输出事件的类型、关联字段和结果结构。
---

# AG-UI 事件参考

本页完整定义当前 MeldFabric 适配器实际输出的 **11 种事件**。每条 SSE 帧使用 `data: <JSON>` 加空行编码；`type` 区分事件，关联字段按下表使用。网络分块不等于事件边界。

当前输出包含 10 种 AG-UI 1.0 标准同名事件，以及 MeldFabric 的 `RUN_INPUT_REQUIRED` 扩展。协议标准中其余事件的实现状态在页末逐项列出。客户端应按本页的实际字段与终止规则接入。

## 事件索引

| type                   | 关联字段                              | 触发条件                         |
| ---------------------- | --------------------------------- | ---------------------------- |
| `RUN_STARTED`          | `threadId`、`runId`                | SSE 转码开始，始终为该流的第一条事件         |
| `TEXT_MESSAGE_START`   | `messageId`                       | 收到第一段非空文本                    |
| `TEXT_MESSAGE_CONTENT` | `messageId`                       | 文本增量或编排节点前缀                  |
| `TEXT_MESSAGE_END`     | `messageId`                       | 原生流正常遍历结束，且此前创建过文本消息         |
| `TOOL_CALL_START`      | `toolCallId`                      | 识别到工具开始；或可识别名称和 ID 的首段参数补建调用 |
| `TOOL_CALL_ARGS`       | `toolCallId`                      | 收到可关联的工具参数增量                 |
| `TOOL_CALL_END`        | `toolCallId`                      | 收到该工具结果，或在原生流遍历结束时关闭未结束的调用   |
| `TOOL_CALL_RESULT`     | `toolCallId`、`messageId`          | 原生 user 消息中出现工具结果            |
| `RUN_INPUT_REQUIRED`   | `threadId`、`runId`、`interrupt.id` | 最终结果包含中断，每个中断单独一条            |
| `RUN_FINISHED`         | `threadId`、`runId`                | 正常完成或捕获运行取消                  |
| `RUN_ERROR`            | 当前响应流                             | 转码或运行抛出未按取消处理的异常             |

所有事件都包含必填的 `type`，其值与条目名称一致。以下字段表中，只有明确标注“可省略”的字段可能不存在；`null` 与字段不存在分别处理。`threadId`、`runId` 并不出现在每条事件中，客户端需保存当前流的运行关联信息。

当前适配器不附加通用的 `timestamp`、`rawEvent`、事件级 `metadata` 或 `subagentRunId`。`interrupt.metadata` 是中断对象的独立字段，不能据此推断所有事件都有 metadata。

## RUN\_STARTED

标记本轮开始。

| 字段                | JSON 类型      | 含义                     |
| ----------------- | ------------ | ---------------------- |
| `threadId`        | `string`     | 会话                     |
| `runId`           | `string`     | 本次运行                   |
| `protocolVersion` | `"1.0"`      | 当前输出协议                 |
| `parentRunId`     | `string，可省略` | 请求提供非空 parentRunId 时回传 |

```json
{
  "type": "RUN_STARTED",
  "threadId": "conversation-001",
  "runId": "run-001",
  "protocolVersion": "1.0"
}
```

## TEXT\_MESSAGE\_START

创建消息。

| 字段          | JSON 类型       | 含义        |
| ----------- | ------------- | --------- |
| `messageId` | `string`      | 后续文本增量关联值 |
| `role`      | `"assistant"` | 文本角色      |

```json
{
  "type": "TEXT_MESSAGE_START",
  "messageId": "message_ai",
  "role": "assistant"
}
```

## TEXT\_MESSAGE\_CONTENT

追加文本，不覆盖已有内容。

| 字段          | JSON 类型  | 含义     |
| ----------- | -------- | ------ |
| `messageId` | `string` | 关联消息   |
| `delta`     | `string` | 本次文本增量 |

```json
{
  "type": "TEXT_MESSAGE_CONTENT",
  "messageId": "message_ai",
  "delta": "订单已支付。"
}
```

## TEXT\_MESSAGE\_END

该条文本消息结束。

| 字段          | JSON 类型  | 含义   |
| ----------- | -------- | ---- |
| `messageId` | `string` | 关联消息 |

```json
{
  "type": "TEXT_MESSAGE_END",
  "messageId": "message_ai"
}
```

## TOOL\_CALL\_START

创建工具调用条目。

| 字段                | JSON 类型      | 含义            |
| ----------------- | ------------ | ------------- |
| `toolCallId`      | `string`     | 工具调用关联 ID     |
| `toolCallName`    | `string`     | 模型侧工具名        |
| `parentMessageId` | `string，可省略` | 已有文本消息时的关联 ID |

```json
{
  "type": "TOOL_CALL_START",
  "toolCallId": "call_1",
  "toolCallName": "order_status"
}
```

## TOOL\_CALL\_ARGS

累计参数文本，增量不保证单独是合法 JSON。

| 字段           | JSON 类型  | 含义          |
| ------------ | -------- | ----------- |
| `toolCallId` | `string` | 关联工具调用      |
| `delta`      | `string` | 参数 JSON 的一段 |

```json
{
  "type": "TOOL_CALL_ARGS",
  "toolCallId": "call_1",
  "delta": "{\"order_id\":\"A-100\"}"
}
```

## TOOL\_CALL\_END

标记该工具调用条目结束。本实现不使用原生 `contentBlockStop` 触发它：通常在收到工具结果时先发送 `TOOL_CALL_END`，再发送 `TOOL_CALL_RESULT`；流遍历结束也会关闭仍未结束的调用。因此，不能把此事件当作严格的“参数已经收齐”或“工具成功”信号。

| 字段           | JSON 类型  | 含义     |
| ------------ | -------- | ------ |
| `toolCallId` | `string` | 关联工具调用 |

```json
{
  "type": "TOOL_CALL_END",
  "toolCallId": "call_1"
}
```

## TOOL\_CALL\_RESULT

展示工具返回内容。此事件不提供独立的 status 或 exception 字段，不能通过 event.status 判断工具成功与否。

| 字段           | JSON 类型  | 含义                                                                     |
| ------------ | -------- | ---------------------------------------------------------------------- |
| `messageId`  | `string` | 结果消息 ID                                                                |
| `toolCallId` | `string` | 对应工具调用                                                                 |
| `content`    | `string` | 原生 content 为字符串时直接使用；数组包含 text 时仅按换行拼接 text；否则序列化整个 content 为 JSON 字符串 |
| `role`       | `"tool"` | 结果角色                                                                   |

```json
{
  "type": "TOOL_CALL_RESULT",
  "messageId": "message_tool",
  "toolCallId": "call_1",
  "content": "{\"status\":\"paid\"}",
  "role": "tool"
}
```

## RUN\_INPUT\_REQUIRED

最终结果存在中断时，为每个中断输出一条事件，然后结束当前 SSE 流；不会再发送 `RUN_FINISHED`。保存全部 `interrupt.id`，提交回答时使用新的运行请求。

| 字段                 | JSON 类型  | 含义    |
| ------------------ | -------- | ----- |
| `threadId / runId` | `string` | 会话与运行 |
| `interrupt`        | `object` | 下方结构  |

```json
{
  "type": "RUN_INPUT_REQUIRED",
  "threadId": "conversation-001",
  "runId": "run-001",
  "interrupt": {
    "id": "interrupt_server",
    "reason": "human_in_the_loop",
    "message": "确认操作？",
    "metadata": {
      "strands": {}
    }
  }
}
```

## RUN\_FINISHED

成功完成或取消，按 outcome.type 分支处理。

| 字段                 | JSON 类型  | 含义                         |
| ------------------ | -------- | -------------------------- |
| `threadId / runId` | `string` | 会话与运行                      |
| `result`           | `object` | 成功/取消结构不同，见下表              |
| `outcome`          | `object` | type 为 success 或 cancelled |

```json
{
  "type": "RUN_FINISHED",
  "threadId": "conversation-001",
  "runId": "run-001",
  "result": {
    "output": "订单已支付。",
    "structuredOutput": null,
    "stopReason": "end_turn",
    "configGeneration": 12
  },
  "outcome": {
    "type": "success"
  }
}
```

## RUN\_ERROR

运行失败；该事件表示当前运行失败。

| 字段        | JSON 类型  | 含义     |
| --------- | -------- | ------ |
| `code`    | `string` | 公开错误码  |
| `message` | `string` | 可读错误原因 |

```json
{
  "type": "RUN_ERROR",
  "code": "MODEL_TIMEOUT",
  "message": "The model request timed out."
}
```

## RUN\_FINISHED 的两种 result

| 字段                        | success       | cancelled     |
| ------------------------- | ------------- | ------------- |
| `result.configGeneration` | integer       | integer       |
| `result.output`           | string，主要文本   | 不提供           |
| `result.structuredOutput` | JSON 值 / null | 不提供           |
| `result.stopReason`       | string / null | 不提供           |
| `outcome.type`            | `"success"`   | `"cancelled"` |
| `outcome.message`         | 不提供           | string，取消原因   |

## interrupt 结构

| 字段                 | JSON 类型               | 含义                                                   |
| ------------------ | --------------------- | ---------------------------------------------------- |
| `id`               | string                | 服务器中断 ID，恢复时原样提交                                     |
| `reason`           | `"human_in_the_loop"` | 当前映射出的原因类别                                           |
| `message`          | string                | 展示给用户的问题                                             |
| `metadata.strands` | JSON 值                | JSON 兼容化后的原生 reason、value 或整个中断对象，可为对象、字符串等；按非空值依次选择 |

## 取消示例

```json
{
  "type": "RUN_FINISHED",
  "threadId": "conversation-001",
  "runId": "run-001",
  "result": {"configGeneration": 12},
  "outcome": {"type": "cancelled", "message": "The run was cancelled."}
}
```

取消时不提供成功结果的 `output`、`structuredOutput`、`stopReason`。`outcome.message` 是本实现扩展的取消说明字段。

## 事件顺序与结束行为

| 场景          | 顺序与客户端处理                                                                                                         |
| ----------- | ---------------------------------------------------------------------------------------------------------------- |
| 纯文本完成       | `RUN_STARTED` → `TEXT_MESSAGE_START` → 一个或多个 `TEXT_MESSAGE_CONTENT` → `TEXT_MESSAGE_END` → `RUN_FINISHED`        |
| 工具返回        | 通常先 `TOOL_CALL_START`，随后零个或多个 `TOOL_CALL_ARGS`，再 `TOOL_CALL_END`、`TOOL_CALL_RESULT`；只有结果而没有已识别的开始时，也可直接收到 RESULT |
| 多个工具        | 按 toolCallId 分别累计参数。增量可交错；单个 delta 不保证是完整 JSON                                                                   |
| 等待输入        | 正常关闭已打开的文本/工具条目后，为每个中断输出 INPUT\_REQUIRED，再关闭连接；可以连续出现多条                                                          |
| 运行取消        | 以 `RUN_FINISHED` 和 `outcome.type=cancelled` 结束，不是成功结果                                                            |
| 运行异常        | `RUN_ERROR` 后结束；异常路径不保证补发文本 END 或工具 END，客户端应结束尚在加载的条目                                                            |
| 没有文本        | 不创建空的 TEXT\_MESSAGE\_START/END；最终 output 仍通过成功 result 返回                                                         |
| 空流或缺少最终执行结果 | 输出 `RUN_ERROR`；不会伪造成功结束                                                                                          |

文本与工具事件可以交错，不能假定只有一种固定序列。当上游只在参数增量中提供工具 ID、没有提供名称时，也可能先收到 ARGS 而没有 START；客户端可按 ID 补建待识别条目。工具结果的 `messageId` 是独立生成的结果消息 ID，不要求对应一组 TEXT\_MESSAGE\_START/END。工具结果缺少原生调用 ID 时使用 `unknown_tool_call`，客户端不应将它当成可靠的唯一调用标识。

单次转码通常把多个文本片段放在同一个 assistant 消息中。编排节点变化时会额外追加 `node_id:` ，后续节点前缀带换行；节点前缀本身是 CONTENT 的 delta，不是结构化步骤事件。

## AG-UI 1.0 中当前不输出的事件

下表列全标准 31 种事件中未被当前适配器映射的 **21 种**；它们不是可以等待的服务输出。标准事件集合与结构依据 [AG-UI 1.0 Event Model](https://docs.ag-ui.com/spec/1.0/basic) 和 [官方 JSON Schema](https://docs.ag-ui.com/spec/1.0/schema.json)。

| 类别      | 未输出的完整 type 名称                                                                                                                                                        |
| ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 步骤      | `STEP_STARTED`、`STEP_FINISHED`                                                                                                                                        |
| 合并分块    | `TEXT_MESSAGE_CHUNK`、`TOOL_CALL_CHUNK`                                                                                                                                |
| 状态与消息快照 | `STATE_SNAPSHOT`、`STATE_DELTA`、`MESSAGES_SNAPSHOT`                                                                                                                    |
| 活动      | `ACTIVITY_SNAPSHOT`、`ACTIVITY_DELTA`                                                                                                                                  |
| 透传与自定义  | `RAW`、`CUSTOM`                                                                                                                                                        |
| 推理      | `REASONING_START`、`REASONING_MESSAGE_START`、`REASONING_MESSAGE_CONTENT`、`REASONING_MESSAGE_END`、`REASONING_MESSAGE_CHUNK`、`REASONING_END`、`REASONING_ENCRYPTED_VALUE` |
| 子 Agent | `SUBAGENT_STARTED`、`SUBAGENT_FINISHED`、`SUBAGENT_ERROR`                                                                                                               |

`RUN_INPUT_REQUIRED` 不在标准 1.0 的事件枚举中。标准使用 `RUN_FINISHED.outcome.type=interrupt` 表达等待输入，当前 MeldFabric 使用本页定义的扩展事件；连接通用 AG-UI 客户端时需适配该差异。`protocolVersion="1.0"` 也不表示上述未映射功能已实现。

## 处理约束

* `TOOL_CALL_RESULT.content` 是字符串，不是直接可取字段的对象；需要时由业务方识别并解析 JSON 文本。
* `RUN_INPUT_REQUIRED` 可以结束当前流；回答时新发请求，不等待原连接恢复。
* 任务编排的文本可能带节点 ID 前缀。
* 标准未映射事件见上表；当前输出的全部字段和扩展行为以本页为准。

[SSE 解析示例与请求字段](ag-ui-api.md) · [人工恢复](../../documentation/integration/human-interaction.md)

{% content-ref url="errors-api.md" %}
[errors-api.md](errors-api.md)
{% endcontent-ref %}
