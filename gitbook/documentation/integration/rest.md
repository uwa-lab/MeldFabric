---
description: 使用 REST 提交消息并读取完整执行结果。
---

# 通过 REST 调用

REST 适用于等待一次 Agent 执行完成后处理结果的调用方。

{% hint style="info" %}
调用前提：端点已开放 REST、配置已应用，并持有该端点的 Agent API Key。
{% endhint %}

## 提交请求

以下请求向订单助手发送一条消息：

```bash
curl -sS -X POST 'http://127.0.0.1:8000/api/invoke' \
  -H 'Authorization: Bearer <agent-api-key>' \
  -H 'Content-Type: application/json' \
  -H 'X-User-ID: user-001' \
  -d '{
    "thread_id": "conversation-001",
    "messages": [
      {"id":"message-001","role":"user","content":"查询订单 A-100"}
    ]
  }'
```

| 请求要素                | 在本例中的作用                   |
| ------------------- | ------------------------- |
| Agent API Key       | 确定端点；显式端点地址还会校验路径与 Key 匹配 |
| 用户 Header / 请求体身份声明 | 交给身份解析器处理                 |
| thread\_id          | 标识一段对话，续聊时保持              |
| 消息 id               | 标识具体输入，新增消息使用新 ID         |

## 处理执行结果

成功响应包含运行信息和 `result`。以下为节选，省略了历史消息、状态和指标等字段：

```json
{
  "run_id":"run_generated",
  "endpoint_id":"endpoint_example",
  "user_id":"user-001",
  "thread_id":"conversation-001",
  "config_generation":12,
  "status":"completed",
  "result":{
    "executable_id":"agent_example",
    "output":"订单 A-100 已支付。",
    "stop_reason":"end_turn",
    "interrupts":[],
    "structured_output":null
  }
}
```

| 处理目标    | 读取位置                              |
| ------- | --------------------------------- |
| 显示文本回复  | `result.output`                   |
| 使用结构化结果 | `result.structured_output`，需启用该能力 |
| 核对配置生效  | `config_generation`               |
| 识别等待输入  | `status="interrupted"`，检查中断结果     |

REST 没有恢复请求格式；交互型客户端采用 [AG-UI](ag-ui.md) 或 A2A。

## 连续对话

| 条件      | 客户端处理               |
| ------- | ------------------- |
| 已启用会话快照 | 通常只发送本轮新增消息         |
| 未启用会话快照 | 自行提供所需历史            |
| 发送完整历史  | 保留旧消息 ID，新增消息分配新 ID |

图片、音频和文档使用模型支持的内容块，见 [Message 与内容块](../../api-reference/protocols/messages-api.md)。

## 错误处理

执行前校验和推理错误通过 HTTP 状态及错误对象返回。客户端应读取错误码和可读原因，并区分授权失败、请求不合法、会话冲突和上游模型错误。

## API 参考

{% content-ref url="../../api-reference/protocols/rest-api.md" %}
[rest-api.md](../../api-reference/protocols/rest-api.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/protocols/messages-api.md" %}
[messages-api.md](../../api-reference/protocols/messages-api.md)
{% endcontent-ref %}
