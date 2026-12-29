---
description: 检查持久化、身份、消息 ID、交互恢复与代理缓冲。
---

# 会话、记忆与流式交互问题

<details>

<summary>第二轮为什么不记得上一轮？</summary>

确认启用了 Agent 会话快照并应用配置。两轮保持相同用户 ID 和 thread ID，为新消息生成新 ID；多 Worker 需要共享持久化存储。没有快照时由客户端携带历史。

</details>

<details>

<summary>明明发送完整历史，为什么内容重复？</summary>

旧消息需要保留稳定 ID。每次重新生成所有旧消息 ID，可能使它们被当成新输入。已有服务端快照时通常只发新增消息。

</details>

<details>

<summary>开启长期记忆后为什么没有内容？</summary>

当前 SQL 记忆不会自动提取每轮对话。先确认存在写入来源，再核对用户、命名空间和检索/注入开关。

</details>

<details>

<summary>删了调试历史，为什么 Agent 仍记得信息？</summary>

调试历史在系统库中负责界面展示；会话快照和长期记忆按 Agent 配置存储在默认 Agent 数据库或自定义连接中。删除展示历史不会清空这些存储。

</details>

<details>

<summary>为什么流式回复等到最后一次性出现？</summary>

确认客户端按 SSE 事件边界解析，而不是把每个网络 chunk 当成完整事件。反向代理需要关闭响应缓冲，并配置足够长的连接超时。

</details>

<details>

<summary>收到 RUN_INPUT_REQUIRED 后怎么办？</summary>

保留 interrupt ID。使用相同用户与会话、新 runId，通过 `resume` 提交回答。不同扩展要求的 payload 不同，不能一律填 true。[查看恢复示例](../documentation/integration/human-interaction.md)。

</details>

<details>

<summary>为什么提示 THREAD_BUSY 或 THREAD_AWAITING_RESUME？</summary>

同会话正在运行或等待恢复。先等待、取消或完成交互；不要换一个 ID 绕过原任务。

</details>

<details>

<summary>Graph 或 Workflow 为什么忽略前面消息？</summary>

Swarm、Graph 和 Workflow 只取最后一条用户消息。每次发送完整任务要求；连续聊天优先使用单 Agent 或 Agent as Tool。

</details>
