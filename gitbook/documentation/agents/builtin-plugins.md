---
description: 通过配置挂载技能加载、工具结果卸载与目标循环。
---

# 使用内置插件

| 插件               | 用途                    | 主要配置                                              |
| ---------------- | --------------------- | ------------------------------------------------- |
| AgentSkills      | 发现并按需加载本地技能说明         | Skill 目录、`strict`                                 |
| ContextOffloader | 大工具结果卸载到持久化存储，减小上下文压力 | 数据库、`max_result_tokens`、`preview_tokens`、是否提供检索工具 |
| GoalLoop         | 围绕明确目标检查结果并继续尝试       | `goal`、最大尝试次数、超时、是否保留上下文                          |

ContextOffloader 默认结果阈值 2500、预览 1000 Token；GoalLoop 默认最多 3 次、超时 300 秒。它们是显式创建和挂载的插件，不是每个 Agent 默认启用的功能。

{% stepper %}
{% step %}
### 创建配置实例

在 **扩展 → 插件** 选择内置实现，填写其参数与资源引用。
{% endstep %}

{% step %}
### 挂载到 Agent

在目标 Agent 中选择该插件配置实例。
{% endstep %}

{% step %}
### 应用并验证

保存并应用配置，在端点调试中验证工具、上下文或循环行为。
{% endstep %}
{% endstepper %}

{% hint style="info" %}
插件不会默认对所有 Agent 生效。GoalLoop 适用于明确目标的结果检查与重试，不是任意业务定时任务调度器。
{% endhint %}

ContextOffloader 使用所选数据库引用；选择默认 Agent 存储引用时，实际连接来自部署级 agent\_db。会话和记忆中的单独连接覆盖不会自动改变插件绑定。
