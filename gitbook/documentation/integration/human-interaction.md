---
description: 处理待确认操作、恢复执行与取消请求。
---

# 恢复人工交互与取消运行

人工交互通过中断机制暂停待执行操作。以下展示获得批准后的恢复过程：

```mermaid
sequenceDiagram
    participant C as 客户端
    participant A as Agent 服务
    participant T as 业务工具
    C->>A: 发起运行 run-001
    A-->>C: RUN_INPUT_REQUIRED 与中断 ID
    Note over C: 展示审批界面并取得批准
    C->>A: 原会话提交回答，使用 run-002
    A->>T: 执行已批准的操作
    T-->>A: 返回结果
    A-->>C: RUN_FINISHED
```

本页以 AG-UI 为例。A2A 使用任务状态和 DataPart 表达相同交互，格式见 [A2A 参考](../../api-reference/protocols/a2a-api.md)。

## 配置审批

* 挂载内置 Human in the Loop 或自定义 Intervention，并应用配置。
* 验证请求确实能够触发待确认操作。
* 需要跨请求、重启或 Worker 恢复时，启用会话快照并保留原工具和扩展。

## 接收交互请求

收到 `RUN_INPUT_REQUIRED` 后，客户端根据交互消息展示审批界面，并保存服务返回的中断 ID。以下为示例：

```json
{
  "type":"RUN_INPUT_REQUIRED",
  "threadId":"conversation-001",
  "runId":"run-001",
  "interrupt":{
    "id":"interrupt_from_server",
    "reason":"human_in_the_loop",
    "message":"是否确认提交订单？",
    "metadata":{"strands":{}}
  }
}
```

中断 ID 用于关联回答，不应由客户端自行生成或解析。附加交互数据由请求中断的扩展定义。

## 恢复执行

取得回答后，向相同 AG-UI 端点提交恢复请求。用户、端点与会话保持不变，本次恢复分配新的 run ID：

```json
{
  "threadId":"conversation-001",
  "runId":"run-002",
  "messages":[],
  "resume":[{
    "interruptId":"interrupt_from_server",
    "status":"resolved",
    "payload":true
  }]
}
```

| 用户意图         | 提交方式            | 影响              |
| ------------ | --------------- | --------------- |
| 批准默认 Confirm | `payload:true`  | 允许待确认操作         |
| 拒绝默认 Confirm | `payload:false` | 不批准该操作，后续由原流程处理 |
| 取消整个运行       | 调用取消接口          | 请求终止指定运行        |

其他扩展的回答结构以其约定为准。

## 取消运行

保存请求中的 `runId` 和 `threadId`。取消正在执行的 `run-001` 时，用原端点 Key 和用户身份，将会话 ID 放在查询参数 `thread_id` 中。

```bash
curl -sS -X POST \
  'http://127.0.0.1:8000/api/runs/run-001/cancel?thread_id=conversation-001' \
  -H 'Authorization: Bearer <agent-api-key>' \
  -H 'X-User-ID: user-001'
```

```json
{"run_id":"run-001","status":"cancellation_requested"}
```

多个会话复用同一运行 ID 时，省略 `thread_id` 可能收到 `409 RUN_CONFLICT`。服务不会任选一个运行取消。在共享工作空间的多 Worker 部署中，可将取消请求发送到其他 Worker。

{% hint style="warning" %}
收到 `cancellation_requested` 后继续读取原始流。`RUN_FINISHED` 中的 `outcome.type="cancelled"` 表示已取消。已经发生的外部业务写入不会自动回滚。
{% endhint %}

## API 参考

{% content-ref url="../../api-reference/protocols/ag-ui-api.md" %}
[ag-ui-api.md](../../api-reference/protocols/ag-ui-api.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/intervention-actions.md" %}
[intervention-actions.md](../../api-reference/intervention-actions.md)
{% endcontent-ref %}
