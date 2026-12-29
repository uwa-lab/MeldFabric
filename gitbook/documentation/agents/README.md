---
description: 准备资源，配置行为，再验证完整调用。
---

# 构建与配置 Agent

<table data-view="cards"><thead><tr><th></th><th></th><th data-hidden data-card-target data-type="content-ref"></th></tr></thead><tbody><tr><td><strong>连接模型</strong></td><td>注册对话、向量和重排模型。</td><td><a href="models.md">models.md</a></td></tr><tr><td><strong>选择存储数据库</strong></td><td>为会话和记忆选择默认或自定义连接。</td><td><a href="database-storage.md">database-storage.md</a></td></tr><tr><td><strong>Prompt 与能力挂载</strong></td><td>维护 Prompt 版本并选择业务工具。</td><td><a href="prompts.md">prompts.md</a></td></tr><tr><td><strong>连接 MCP 服务</strong></td><td>接入远程工具并验证认证方式。</td><td><a href="mcp-and-skills.md">mcp-and-skills.md</a></td></tr><tr><td><strong>导入与挂载 Skill</strong></td><td>从 Markdown、ZIP 或服务端路径导入技能。</td><td><a href="skills.md">skills.md</a></td></tr><tr><td><strong>上下文管理</strong></td><td>控制历史消息和工具结果的长度。</td><td><a href="context.md">context.md</a></td></tr><tr><td><strong>会话快照</strong></td><td>使用稳定身份和消息 ID 恢复对话。</td><td><a href="sessions.md">sessions.md</a></td></tr><tr><td><strong>长期记忆</strong></td><td>跨会话检索已有知识和偏好。</td><td><a href="memory.md">memory.md</a></td></tr><tr><td><strong>结构化输出与运行</strong></td><td>约束 JSON 结果，调整重试。</td><td><a href="output-and-runtime.md">output-and-runtime.md</a></td></tr><tr><td><strong>内置插件</strong></td><td>使用 ContextOffloader 和 GoalLoop。</td><td><a href="builtin-plugins.md">builtin-plugins.md</a></td></tr></tbody></table>

{% hint style="info" %}
推荐先验证一个简单 Agent，再逐项增加能力。保存后点击 **应用更新**，在端点调试中检查结果。
{% endhint %}
