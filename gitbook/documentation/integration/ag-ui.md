---
description: 使用 SSE 事件构建流式交互界面。
---

# 接入 AG-UI 流式交互

AG-UI 将执行过程映射为 SSE 事件，供客户端展示文本增量、工具调用和运行状态。需要人工审批时，同一协议还用于通知交互请求并提交恢复回答。

## 提交运行

以下请求开启一次流式运行：

```bash
curl -N -sS -X POST 'http://127.0.0.1:8000/api/ag-ui' \
  -H 'Authorization: Bearer <agent-api-key>' \
  -H 'Content-Type: application/json' \
  -H 'Accept: text/event-stream' \
  -H 'X-User-ID: user-001' \
  -d '{
    "threadId":"conversation-001",
    "runId":"run-001",
    "messages":[{"id":"message-001","role":"user","content":"查询订单 A-100"}]
  }'
```

| 标识       | 同一对话的下一轮         |
| -------- | ---------------- |
| 用户 ID    | 保持相同             |
| threadId | 保持相同             |
| runId    | 使用新值             |
| 新增消息 id  | 使用新值；重发的历史保留原 ID |

消息与历史处理方式与 REST 一致。

## 接收文本事件

每条 SSE 事件的 `data:` 部分是一个 JSON 对象。客户端根据事件类型和关联 ID 更新界面。以下为文本输出过程的节选：

```
data: {"type":"TEXT_MESSAGE_START","messageId":"message_ai","role":"assistant"}

data: {"type":"TEXT_MESSAGE_CONTENT","messageId":"message_ai","delta":"订单已支付。"}

data: {"type":"TEXT_MESSAGE_END","messageId":"message_ai"}

```

| 文本事件                   | 界面动作             |
| ---------------------- | ---------------- |
| TEXT\_MESSAGE\_START   | 按 messageId 创建消息 |
| TEXT\_MESSAGE\_CONTENT | 将 delta 追加到同一消息  |
| TEXT\_MESSAGE\_END     | 标记该条文本完成         |

工具过程按 toolCallId 关联参数增量和结果。

{% hint style="info" %}
网络分块不等于 SSE 事件。先缓存并按空行划分完整事件，再解析 data 中的 JSON。
{% endhint %}

客户端实现见 [AG-UI 请求参考](../../api-reference/protocols/ag-ui-api.md)。

## 运行结束与人工输入

运行结果应根据结束事件判定：

| 事件                   | 客户端处理            |
| -------------------- | ---------------- |
| `RUN_FINISHED`       | 读取最终结果，并区分成功与取消  |
| `RUN_INPUT_REQUIRED` | 保存中断信息，向用户展示交互界面 |
| `RUN_ERROR`          | 展示错误，结束当前运行状态    |

{% hint style="warning" %}
HTTP 200 仅代表流已建立。RUN\_INPUT\_REQUIRED 可结束当前流；取得回答后应新发恢复请求，不等待原连接继续。
{% endhint %}

恢复和取消流程见[恢复人工交互与取消运行](human-interaction.md)。反向代理应支持长连接并关闭响应缓冲，参见[并发与反向代理](../deployment/reliability.md)。

## API 参考

{% content-ref url="../../api-reference/protocols/ag-ui-api.md" %}
[ag-ui-api.md](../../api-reference/protocols/ag-ui-api.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/protocols/ag-ui-events.md" %}
[ag-ui-events.md](../../api-reference/protocols/ag-ui-events.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/protocols/messages-api.md" %}
[messages-api.md](../../api-reference/protocols/messages-api.md)
{% endcontent-ref %}
