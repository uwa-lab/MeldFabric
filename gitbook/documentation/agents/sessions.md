---
description: 让客户端发送新增消息，并在后续请求恢复同一段对话。
---

# 保存和恢复会话

启用会话快照并选择默认 Agent 数据库或自定义连接，可保存 Agent 的会话上下文和执行状态，用于下次请求恢复同一个会话。

主要设置：

* 存储连接：默认使用部署级 Agent 数据库，也可为该 Agent 单独填写完整连接 URL；保存后的 database\_ref 由配置系统维护。
* `save_latest_on`：在调用完成 `invocation` 或消息变化 `message` 时保存。
* `checkpointing`：是否启用检查点。

客户端续聊时保持用户 ID 和 `thread_id`/`threadId`，每轮换新的消息 ID，流式请求另换新的 `runId`。

未启用会话快照时，不要把进程内状态当成跨请求、跨重启或跨 Worker 的可靠记忆。客户端可自行携带所需历史。

## 客户端需要保持什么

| 标识                       | 同一会话的下一轮 |
| ------------------------ | -------- |
| 用户 ID                    | 保持相同     |
| `thread_id` / `threadId` | 保持相同     |
| 新消息 ID                   | 使用新的值    |
| AG-UI `runId`            | 使用新的值    |

{% hint style="warning" %}
若发送完整历史，旧消息保留稳定 ID。每次给旧消息重新生成 ID，可能使它们被当成新输入处理。
{% endhint %}

## 验证续聊

{% stepper %}
{% step %}
### 选择数据库

在**管理后台**启用 Agent 的会话快照，选择“使用系统默认”；需要隔离存储时选择“自定义连接”，填写完整 URL 并测试连接，再保存并应用。
{% endstep %}

{% step %}
### 发送第一轮

创建一个用户 ID 和会话 ID，发送“请记住本次对话的订单号是 A-100”。
{% endstep %}

{% step %}
### 发送第二轮

保持用户和会话 ID，换新消息 ID（流式还需新 runId），只发送“订单号是什么？”。检查是否能恢复上下文。
{% endstep %}
{% endstepper %}

{% hint style="info" %}
Swarm、Graph、Workflow 是任务型编排，其快照语义与单 Agent 连续聊天不同。[查看编排输入边界](../orchestration/orchestration-input.md)。
{% endhint %}

切换连接不会复制旧库中的会话数据。需要恢复旧会话时，还需保持正确的存储、用户与会话标识。

{% content-ref url="database-storage.md" %}
[database-storage.md](database-storage.md)
{% endcontent-ref %}
