---
description: 完整输入模型、人工回答、取消路由和可处理分块的 SSE 客户端示例。
---

# AG-UI 请求、恢复与取消

## 路由与认证

`POST /api/ag-ui` 或 `POST /api/endpoints/{endpoint_id}/ag-ui`。第二种校验端点匹配。Header 与 REST 相同，Key 为 Agent API Key；响应 `text/event-stream`，可发送 `Accept: text/event-stream`。

## 输出范围与兼容性

本服务实际输出 11 种事件，完整字段、终止顺序及标准未实现项见[AG-UI 事件参考](ag-ui-events.md)。等待输入使用扩展 `RUN_INPUT_REQUIRED`，客户端需按此事件发起恢复；不能假定会收到标准的 STATE\_DELTA、STEP\_STARTED 或推理事件。

## 请求：AGUIRunInput

文档使用 JSON 的 camelCase 名称；Python 模型也支持内部 snake\_case 字段名。**未声明的顶层字段会被拒绝**。

| 字段                | JSON 类型 / 默认                             | 必填 | 实际使用                          |
| ----------------- | ---------------------------------------- | -- | ----------------------------- |
| `threadId`        | 非空 string                                | 是  | 会话 ID                         |
| `runId`           | 非空 string                                | 是  | 本次新运行 ID                      |
| `messages`        | `Message[]`                              | 是  | 正常调用需有新增消息；恢复时可为空             |
| `protocolVersion` | `string \| null = null`                  | 否  | 接收但不协商协议；输出使用 1.0             |
| `parentRunId`     | `string \| null = null`                  | 否  | 关联父运行，在开始事件中回传                |
| `state`           | 任意 JSON / null                           | 否  | 接收但不覆盖服务器 Agent 状态            |
| `tools`           | `object[] \| null = null`                | 否  | 接收但不向运行时注入任意工具                |
| `context`         | `object<string,string>[] \| null = null` | 否  | 接收但不覆盖服务器上下文或配置               |
| `forwardedProps`  | 任意 JSON / null                           | 否  | 对象时可读取 userId 或 user\_id 声明身份 |
| `resume`          | `ResumeEntry[] \| null = null`           | 否  | 非 null 时走恢复路径                 |

身份优先取非空 `X-User-ID`，否则取 forwardedProps.userId / user\_id；最终由配置的解析器验证。普通请求不会通过 state、tools、context 改写**管理后台**配置。

## ResumeEntry

| 字段            | 类型 / 默认                     | 必填 | 规则                     |
| ------------- | --------------------------- | -- | ---------------------- |
| `interruptId` | `string`                    | 是  | 对应中断，运行校验要求非空且不重复      |
| `status`      | `"resolved" \| "cancelled"` | 是  | cancelled 会转为 false 回答 |
| `payload`     | JSON 值 / `null`             | 条件 | resolved 的实际恢复不允许 null |
| `metadata`    | `object \| null = null`     | 否  | 可附加接收，当前不传为干预回答        |

```json
{
  "threadId":"conversation-001","runId":"run-002","messages":[],
  "resume":[{"interruptId":"interrupt_server","status":"resolved","payload":true}]
}
```

恢复必须使用原端点、用户和会话，新 runId；resume 数组至少一项。跨重启或 Worker 恢复需要会话快照及原扩展代码。

等待回答的会话收到普通消息会触发 `THREAD_AWAITING_RESUME`。若返回 `INTERRUPT_STATE_MISMATCH`，核对原会话是否仍保存相应中断，避免重复提交审批。HTTP 错误为 409；已建立的流检查 `RUN_ERROR.code`。

## 取消运行

| 项目             | 定义                                                   |
| -------------- | ---------------------------------------------------- |
| 方法             | `POST /api/runs/{run_id}/cancel`                     |
| 路径 `run_id`    | string，待取消运行 ID                                      |
| 查询 `thread_id` | string，可选。填原请求的 `threadId`，跨会话复用运行 ID 时请提供           |
| Header         | 原端点 Agent API Key、相同用户身份                             |
| 请求体            | 不需要                                                  |
| 成功结果           | `{"run_id":"...","status":"cancellation_requested"}` |

`cancellation_requested` 仅表示已受理。AG-UI 流通过 `RUN_FINISHED` 的 `outcome.type="cancelled"` 确认取消。已完成的外部写操作不会回滚。

| HTTP 状态与错误码           | 处理                                  |
| --------------------- | ----------------------------------- |
| 404 · `RUN_NOT_FOUND` | 没有匹配的活动运行。检查端点、用户、会话与运行 ID，确认运行尚未结束 |
| 409 · `RUN_CONFLICT`  | 匹配到多个活动运行，未执行取消。补充原 `thread_id` 后重试 |

## HTTP 错误与流内错误

| 阶段                        | 响应形式                                        | 处理                           |
| ------------------------- | ------------------------------------------- | ---------------------------- |
| 建立流前：请求校验、Key、身份或配置代数检查失败 | HTTP 非 2xx 和 JSON error                     | 先检查 response.ok，不能按 SSE 解析   |
| 建立流后：执行或转码失败              | SSE `RUN_ERROR`，只有 type、code、message        | 记录当前流的 threadId/runId，结束加载状态 |
| 建立流后：服务接受取消               | SSE `RUN_FINISHED`，outcome.type 为 cancelled | 使用取消分支，不读取成功 result 字段       |
| 网络中断、代理超时或客户端断开           | 不保证还有终止事件                                   | 由客户端识别传输失败；断开不等于服务端取消        |

完整内置错误码及统一 JSON 结构见[错误参考](errors-api.md)。

## SSE 格式与客户端示例

每条事件为 `data: <JSON>` 加空行；网络 chunk 与事件边界不一致。下面示例使用浏览器标准 fetch、ReadableStream 和 TextDecoder，不依赖 SDK：

### JavaScript 客户端

```javascript
async function runAgent(apiKey, signal) {
  const response = await fetch("http://127.0.0.1:8000/api/ag-ui", {
    method: "POST", signal,
    headers: {
      Authorization: "Bearer " + apiKey,
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      "X-User-ID": "user-001",
    },
    body: JSON.stringify({
      threadId: "conversation-001", runId: crypto.randomUUID(),
      messages: [{id: crypto.randomUUID(), role: "user", content: "你好"}],
    }),
  });
  if (!response.ok) throw new Error(await response.text());
  if (!response.body) throw new Error("Missing SSE response body");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  function consumeFrames() {
    let match;
    while ((match = /\r?\n\r?\n/.exec(buffer))) {
      const frame = buffer.slice(0, match.index);
      buffer = buffer.slice(match.index + match[0].length);
      const data = frame.split(/\r?\n/)
        .filter(line => line.startsWith("data:"))
        .map(line => line.slice(5).trimStart()).join("\n");
      if (data) handleEvent(JSON.parse(data));
    }
  }
  try {
    for (;;) {
      const {value, done} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream: true});
      consumeFrames();
    }
    buffer += decoder.decode();
    consumeFrames();
  } finally {
    reader.releaseLock();
  }
}
function handleEvent(event) {
  // 实际应用在此处更新消息、工具过程、错误或交互表单。
  console.log(event.type, event);
}
```

页面部署需允许相应跨域请求或使用业务后端代理。关闭网络连接不等于调用服务端取消接口；需要取消时使用上面的 cancel 路由。

## 终止状态

| 最后事件                       | 处理               |
| -------------------------- | ---------------- |
| `RUN_FINISHED` + success   | 读取最终 result      |
| `RUN_FINISHED` + cancelled | 显示取消             |
| `RUN_INPUT_REQUIRED`       | 保存中断，等待回答后新发恢复请求 |
| `RUN_ERROR`                | 显示 code/message  |

[全部 SSE 事件类型与结构](ag-ui-events.md) · [消息内容](messages-api.md) · [接入教程](../../documentation/integration/ag-ui.md)
