---
description: 生命周期事件及相关原生数据类型的字段定义。
---

# 生命周期事件

生命周期事件描述 Agent 在特定执行阶段的状态，作为 Python 对象传入 Hook 或 Intervention 回调。字段访问形式为 `event.field`。

```python
from meldfabric.events import BeforeToolCallEvent
```

## 适用范围

| 使用入口                                            | 接受的事件范围                                                                                                         | 订阅规则                               |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| `register.hook`、`hook_callback`                 | 下文的 11 种单 Agent 具体事件                                                                                            | 单个事件或事件联合类型                        |
| `plugin_hook`                                   | 与 Hook 相同                                                                                                       | 单个事件或事件联合类型                        |
| `register.intervention`、`intervention_callback` | `BeforeInvocationEvent`、`BeforeToolCallEvent`、`AfterToolCallEvent`、`BeforeModelCallEvent`、`AfterModelCallEvent` | 每个回调只接受一种事件；动作范围受事件限制              |
| 多 Agent 容器事件                                    | Hook 与 Plugin 的注册器能识别类型                                                                                         | 当前**管理后台**的挂载目标为 Agent，不自动订阅编排容器事件 |

`BaseHookEvent` 和 `HookEvent` 是类型基类；订阅时使用具体事件，它们不提供“接收全部事件”的通配行为。`AgentInitializedEvent` 和 `MultiAgentInitializedEvent` 回调必须同步，其余具体事件支持同步或异步。

使用说明：[开发 Hook](../documentation/extensions/hooks.md) · [开发 Plugin](../documentation/extensions/plugins.md) · [开发 Intervention](../documentation/extensions/interventions.md)。

## 公共字段

| 字段                   | 类型 / 默认                            | 含义                            |
| -------------------- | ---------------------------------- | ----------------------------- |
| `agent`              | 原生 Strands Agent                   | 触发事件的执行对象，不是 PluginAgent 受限视图 |
| `invocation_context` | `InvocationContext \| None = None` | 底层请求上下文，初始化或非调用路径可为空          |

上述公共字段适用于单 Agent 事件；各条目列出其余字段，未列默认值的字段由运行时提供。多 Agent 容器事件的字段见该节。

## 调用事件

### AgentInitializedEvent

Agent 已构建完成；同步回调。

无其他数据字段。

### BeforeInvocationEvent

一次 Agent 调用开始，先于模型与工具执行。

| 字段                 | 类型 / 默认                              | 含义                 |
| ------------------ | ------------------------------------ | ------------------ |
| `invocation_state` | `dict[str, Any]，默认空`                 | 本次调用状态             |
| `messages`         | `list[NativeMessage] \| None = None` | 本次输入，可变换；不保证非空     |
| `cancel`           | `bool \| str = False`                | 设为 True 或原因文本可取消调用 |

### AfterInvocationEvent

调用结束时触发，包含异常清理路径；同优先级回调逆序。

| 字段                 | 类型 / 默认                      | 含义                      |
| ------------------ | ---------------------------- | ----------------------- |
| `invocation_state` | `dict[str, Any]，默认空`         | 本次调用状态                  |
| `result`           | `AgentResult \| None = None` | 执行结果；结构化输出等路径可为空        |
| `resume`           | `AgentInput \| None = None`  | 设为非空原生输入会再次发起一次调用；需控制循环 |

## 模型调用事件

### BeforeModelCallEvent

每次模型调用前；原生 structured\_output 的专用调用不触发此事件。

| 字段                       | 类型 / 默认               | 含义                   |
| ------------------------ | --------------------- | -------------------- |
| `invocation_state`       | `dict[str, Any]，默认空`  | 本次调用状态               |
| `projected_input_tokens` | `int \| None = None`  | 预估输入 token 数，估计失败可为空 |
| `cancel`                 | `bool \| str = False` | 取消这次模型调用             |

### AfterModelCallEvent

模型请求后，无论成功或失败；同优先级逆序。

| 字段                 | 类型 / 默认                            | 含义                           |
| ------------------ | ---------------------------------- | ---------------------------- |
| `invocation_state` | `dict[str, Any]，默认空`               | 本次调用状态                       |
| `stop_response`    | `ModelStopResponse \| None = None` | 成功模型响应，见关联类型                 |
| `exception`        | `Exception \| None = None`         | 失败异常                         |
| `retry`            | `bool = False`                     | 设 True 丢弃当前模型响应并重试；流式内容可能已发出 |

## 工具执行事件

### BeforeToolsEvent

一批工具执行前。

| 字段                 | 类型 / 默认               | 含义                         |
| ------------------ | --------------------- | -------------------------- |
| `message`          | `NativeMessage`       | 含 toolUse 请求的 assistant 消息 |
| `invocation_state` | `dict[str, Any]`      | 本次调用状态                     |
| `cancel`           | `bool \| str = False` | 取消这一批工具                    |

### BeforeToolCallEvent

单个工具执行前。

| 字段                 | 类型 / 默认               | 含义                |
| ------------------ | --------------------- | ----------------- |
| `selected_tool`    | `AgentTool \| None`   | 选中的原生工具对象；查找失败可为空 |
| `tool_use`         | `ToolUse`             | 工具 ID、名称、输入；见关联类型 |
| `invocation_state` | `dict[str, Any]`      | 本次调用状态            |
| `cancel_tool`      | `bool \| str = False` | 跳过工具并生成错误结果       |

### AfterToolCallEvent

工具执行后，无论成功或失败；同优先级逆序。

| 字段                 | 类型 / 默认                    | 含义                          |
| ------------------ | -------------------------- | --------------------------- |
| `selected_tool`    | `AgentTool \| None`        | 实际调用工具，查找失败可为空              |
| `tool_use`         | `ToolUse`                  | 原工具调用信息                     |
| `invocation_state` | `dict[str, Any]`           | 本次调用状态                      |
| `result`           | `NativeToolResult`         | 原生工具结果，不是库的 ToolResult 包装类型 |
| `exception`        | `Exception \| None = None` | 工具异常                        |
| `cancel_message`   | `str \| None = None`       | 取消原因                        |
| `duration`         | `float \| None = None`     | 工具执行秒数；执行前即取消可为空            |
| `retry`            | `bool = False`             | 设 True 重试，原结果不会进入最终历史       |

### AfterToolsEvent

一批工具结果收集完成；同优先级逆序。

| 字段                 | 类型 / 默认                                     | 含义                      |
| ------------------ | ------------------------------------------- | ----------------------- |
| `message`          | `NativeMessage`                             | 包含 toolResult 的 user 消息 |
| `invocation_state` | `dict[str, Any]`                            | 本次调用状态                  |
| `end_turn`         | `bool \| str \| list[ContentBlock] = False` | 终止本轮；字符串/内容块可作为最终回复     |

## 消息事件

### MessageAddedEvent

框架向历史添加消息时；手工 append 不保证触发。

| 字段        | 类型 / 默认         | 含义       |
| --------- | --------------- | -------- |
| `message` | `NativeMessage` | 已添加的原生消息 |

### MessageUpdatedEvent

框架替换历史消息后。

| 字段            | 类型 / 默认         | 含义         |
| ------------- | --------------- | ---------- |
| `tracking_id` | `str`           | 被替换消息的稳定标识 |
| `message`     | `NativeMessage` | 替换后的原生消息   |

## 关联类型

### ToolUse

| 字段                   | 类型          | 含义        |
| -------------------- | ----------- | --------- |
| `toolUseId`          | `str`       | 本次工具调用 ID |
| `name`               | `str`       | 模型侧工具名称   |
| `input`              | JSON 值，通常对象 | 工具输入      |
| `reasoningSignature` | `str`，可省略   | 上游关联推理的标记 |

```python
# event: BeforeToolCallEvent
# event.tool_use["name"]        -> "order_status"
# event.tool_use["input"]       -> {"order_id": "A-100"}
# event.tool_use["toolUseId"]   -> "call_1"
```

### NativeToolResult

| 字段          | 类型                     | 含义                                                     |
| ----------- | ---------------------- | ------------------------------------------------------ |
| `toolUseId` | `str`                  | 对应工具调用 ID                                              |
| `status`    | `"success" \| "error"` | 工具结果状态                                                 |
| `content`   | 内容块数组                  | 例如 `[{"text":"订单已支付"}]`、`[{"json":{"status":"paid"}}]` |

这是 `event.result` 的形状。[meldfabric.ToolResult](tool-result.md) 是业务工具可返回的另一种包装类型。

### NativeMessage

| 字段        | 类型                      | 含义                                                                             |
| --------- | ----------------------- | ------------------------------------------------------------------------------ |
| `role`    | `"user" \| "assistant"` | 原生消息角色                                                                         |
| `content` | 原生内容块数组                 | 文本 `{"text":"..."}`、工具调用 `{"toolUse":...}`、工具结果 `{"toolResult":...}` 或模型支持的媒体等 |

| 其他可选字段        | 类型                | 含义                           |
| ------------- | ----------------- | ---------------------------- |
| `tracking_id` | `str`             | 原生历史消息的稳定标识；不是 HTTP 请求消息的 id |
| `metadata`    | `MessageMetadata` | 该消息的用量、性能与业务元数据              |

### MessageMetadata、Usage 与 Metrics

MessageMetadata 的三个字段均可缺省；提供 Usage 或 Metrics 对象时，下表标为必需的字段须存在。

| 对象                | 字段                                             | 类型 / 含义                   |
| ----------------- | ---------------------------------------------- | ------------------------- |
| `MessageMetadata` | `usage`                                        | `Usage`，该消息关联的模型用量        |
| `MessageMetadata` | `metrics`                                      | `Metrics`，模型请求指标          |
| `MessageMetadata` | `custom`                                       | `dict[str, Any]`，自定义数据    |
| `Usage`           | `inputTokens`、`outputTokens`、`totalTokens`     | `int`，必需，分别为输入、输出、总 token |
| `Usage`           | `cacheReadInputTokens`、`cacheWriteInputTokens` | `int`，可省略，缓存读取/写入用量       |
| `Metrics`         | `latencyMs`                                    | `int`，必需，模型请求耗时毫秒         |
| `Metrics`         | `timeToFirstByteMs`                            | `int`，可省略，首个内容块耗时毫秒       |

### NativeContentBlock

原生内容块使用以下 11 种键；这是一组原生数据形状，不使用外部消息的 type 字段。某种媒体能否被处理仍由模型和执行路径决定。

| 键                  | 值结构                                                                                                                          |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------- |
| `text`             | `str`                                                                                                                        |
| `toolUse`          | 上文 ToolUse                                                                                                                   |
| `toolResult`       | 上文 NativeToolResult；其 content 条目可为 text、json、image 或 document                                                                |
| `image`            | `{format, source}`；format 为 png、jpeg、gif 或 webp                                                                              |
| `audio`            | `{format, source}`；format 为 mp3、opus、wav、aac、flac、mp4、ogg、mkv、mka、x-aac、m4a、mpeg、mpga、pcm 或 webm                             |
| `video`            | `{format, source}`；format 为 flv、mkv、mov、mpeg、mpg、mp4、three\_gp、webm 或 wmv                                                    |
| `document`         | `{format, name, source, citations?, context?}`；format 为 pdf、csv、doc、docx、xls、xlsx、html、txt 或 md；context 为字符串；citations 为引用配置 |
| `cachePoint`       | `{type: str, ttl?: str}`                                                                                                     |
| `guardContent`     | `{text: {text: str, qualifiers: list[Literal["grounding_source", "query", "guard_content"]]}}`                               |
| `reasoningContent` | `reasoningText: {text: str, signature: str \| None}` 或 `redactedContent: bytes`                                              |
| `citationsContent` | `{content: CitationGeneratedContent[], citations: Citation[]}`，引用生成内容与来源位置                                                   |

媒体 source 可包含 `bytes: bytes` 或 `location`。location 的公共字段为 `type: str`；S3 位置包含 `uri: str`，并可带 `type="s3"`、`bucketOwner: str`。原生 bytes 是 Python 字节对象；HTTP 输入按 [Message 与内容块](protocols/messages-api.md) 中的 base64 结构提交。

这与外部 REST 的 `{"type":"text","text":"..."}` 内容块不同；外部消息会先被适配。

### 引用内容的完整结构

| 对象                         | 字段                                                                                    |
| -------------------------- | ------------------------------------------------------------------------------------- |
| `CitationsConfig`          | `enabled: bool`，必需                                                                    |
| `CitationGeneratedContent` | 可选 `text: str`，引用对应的生成文本                                                              |
| `CitationSourceContent`    | 可选 `text: str`，来源原文                                                                   |
| `Citation`                 | 可选 `location: CitationLocation`、`sourceContent: CitationSourceContent[]`、`title: str` |

CitationLocation 是带键的联合类型，完整分支如下；位置对象内的各字段均可缺省，提供的索引和范围值为整数。

| 分支键                    | 值对象                                               |
| ---------------------- | ------------------------------------------------- |
| `documentChar`         | `documentIndex: int`、`start: int`、`end: int`，字符位置 |
| `documentPage`         | 同上，页范围                                            |
| `documentChunk`        | 同上，分块范围                                           |
| `searchResultLocation` | `searchResultIndex: int`、`start: int`、`end: int`  |
| `web`                  | `url: str`、`domain: str`                          |

### ModelStopResponse

`event.stop_response` 是对象，可为 None；非空时：

| 字段            | 类型            | 含义                                                                                                                                                                                                                                     |
| ------------- | ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `message`     | NativeMessage | 模型生成消息                                                                                                                                                                                                                                 |
| `stop_reason` | 原生停止原因字符串     | 当前原生类型允许 `cancelled`、`checkpoint`、`content_filtered`、`end_turn`、`guardrail_intervened`、`interrupt`、`limit_output_tokens`、`limit_structured_output_attempts`、`limit_total_tokens`、`limit_turns`、`max_tokens`、`stop_sequence`、`tool_use` |

先判断非空，再读 `event.stop_response.message`。`AgentInput` 指原生文本、内容块、原生消息或中断回答数组。

### AgentResult

`AfterInvocationEvent.result` 非空时是原生 AgentResult 对象，包含以下全部数据字段。它与 REST 的 ExecutionResult 是不同类型。

| 字段                   | 类型 / 默认                              | 含义                                 |
| -------------------- | ------------------------------------ | ---------------------------------- |
| `stop_reason`        | `StopReason`                         | 上文列出的停止原因                          |
| `message`            | `NativeMessage`                      | 最后一条 Agent 输出消息，注意是单数              |
| `metrics`            | `EventLoopMetrics`                   | 当前 Agent 的原生指标对象                   |
| `state`              | `Any`                                | 当前原生事件循环状态                         |
| `interrupts`         | `Sequence[Interrupt] \| None = None` | 原生中断对象；每项有 id、name、reason、response |
| `structured_output`  | `BaseModel \| None = None`           | 已解析的结构化结果模型                        |
| `checkpoint`         | `Checkpoint \| None = None`          | 底层 durable execution 的检查点，常规执行可为空  |
| `invocation_context` | `InvocationContext \| None = None`   | 本次请求的用量上下文                         |

另外，`context_size`、`projected_context_size` 为只读的 `int | None` 属性，分别表示最近一次上下文 token 数与下一次调用的预估值。不要假定每条结束事件都有非空 result。

### InvocationContext

`event.invocation_context` 是 Strands 为当前请求提供的对象，不是 MeldFabric 的 HookContext。可为空；非空时读取只读的 `usage`，不要直接构造或修改该对象。

| `usage` 字段              | 类型    | 必填 | 含义               |
| ----------------------- | ----- | -- | ---------------- |
| `turns_taken`           | `int` | 是  | 当前请求及其嵌套调用已执行的轮次 |
| `inputTokens`           | `int` | 是  | 输入 token 总量      |
| `outputTokens`          | `int` | 是  | 输出 token 总量      |
| `totalTokens`           | `int` | 是  | 总 token 用量       |
| `cacheReadInputTokens`  | `int` | 否  | 缓存读取 token       |
| `cacheWriteInputTokens` | `int` | 否  | 缓存写入 token       |

该对象的用量在执行过程中持续累计，范围可以大于单个 Agent 的 metrics。

## 多 Agent 容器事件

以下类型可由 Hook 或 Plugin 的生命周期回调声明，注册器能够识别。当前**管理后台**仅将这些扩展关联到 Agent，不会将回调安装到编排容器；因此，注册成功不代表容器事件会触发。Intervention 不接受这些事件类型。

以下 5 种事件都具有这三个公共字段：

| 字段                   | 类型 / 默认                            | 含义          |
| -------------------- | ---------------------------------- | ----------- |
| `invocation_context` | `InvocationContext \| None = None` | 请求用量上下文     |
| `source`             | `MultiAgentBase`                   | 触发事件的原生编排容器 |
| `invocation_state`   | `dict[str, Any] \| None = None`    | 当前容器调用状态    |

| Event                             | 触发时机           | 除上述公共字段外的全部字段                                     |
| --------------------------------- | -------------- | ------------------------------------------------- |
| `MultiAgentInitializedEvent`      | 容器初始化完成；回调必须同步 | 无                                                 |
| `BeforeMultiAgentInvocationEvent` | 容器调用开始前        | 无                                                 |
| `AfterMultiAgentInvocationEvent`  | 容器调用结束         | 无                                                 |
| `BeforeNodeCallEvent`             | 节点调用前          | `node_id: str`；`cancel_node: bool \| str = False` |
| `AfterNodeCallEvent`              | 节点调用后          | `node_id: str`                                    |

`BaseHookEvent` 是带 invocation\_context 的基类；`HookEvent` 为单 Agent 事件补充 agent。它们是类型基类，不是需要依靠基类订阅来接收全部事件的通配符。

[回调签名和 priority](decorators/hook-api.md) · [context](contexts.md) · [干预允许事件](intervention-actions.md)
