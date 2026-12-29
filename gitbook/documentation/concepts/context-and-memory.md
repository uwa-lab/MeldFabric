---
description: 三个功能分别处理输入长度、对话恢复与跨会话信息。
---

# 上下文、会话与长期记忆

| 需要解决的问题        | 使用什么                      | 是否要求持久化数据库      |
| -------------- | ------------------------- | --------------- |
| 历史太长、工具结果太大    | 上下文管理、可选 ContextOffloader | 上下文裁剪不要求；卸载插件需要 |
| 下次请求接着同一段对话    | 会话快照                      | 是               |
| 新会话使用已有知识或偏好   | 长期记忆                      | 是               |
| **管理后台**查看调试消息 | 调试历史                      | 系统数据库           |

{% hint style="warning" %}
启用长期记忆不等于自动提取每轮对话。当前内置 SQL 存储使用关键词检索，需要已有记忆来源。
{% endhint %}

## 选择配置

* [控制历史长度](../agents/context.md)
* [保存和恢复会话](../agents/sessions.md)
* [使用长期记忆](../agents/memory.md)

调试界面的聊天记录用于展示；删除它不会清空 Agent 的会话与长期记忆存储。

会话快照与长期记忆默认写入部署级 Agent 数据库，也可各自覆盖连接；调试历史仍保存在系统数据库。

{% content-ref url="../agents/database-storage.md" %}
[database-storage.md](../agents/database-storage.md)
{% endcontent-ref %}
