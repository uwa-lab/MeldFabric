---
description: 将工具、Hook 和初始化逻辑封装为可配置的扩展。
---

# 开发 Plugin

Plugin 将相关工具、生命周期回调和初始化逻辑组织到同一个实例。它适用于需要共享配置、访问调用身份或统一管理资源的组合能力。

插件类通过 `@register.plugin` 注册，无需继承 Strands Plugin。

| 插件组成              | 触发方式          |
| ----------------- | ------------- |
| `@plugin_tool` 成员 | 模型按需调用        |
| `@plugin_hook` 成员 | 对应生命周期事件触发    |
| `init_agent`      | 构建 Agent 时初始化 |
| `close`           | 释放执行对象时清理     |

成员能力随插件配置实例一同挂载。

## 支持的生命周期事件

`@plugin_hook` 成员随插件挂载到 Agent，支持与独立 Hook 相同的 11 种单 Agent 事件：

| 生命周期阶段        | 可订阅的事件                                         |
| ------------- | ---------------------------------------------- |
| Agent 初始化完成   | `AgentInitializedEvent`                        |
| 一次 Agent 调用前后 | `BeforeInvocationEvent`、`AfterInvocationEvent` |
| 每次模型调用前后      | `BeforeModelCallEvent`、`AfterModelCallEvent`   |
| 一批工具执行前后      | `BeforeToolsEvent`、`AfterToolsEvent`           |
| 单个工具执行前后      | `BeforeToolCallEvent`、`AfterToolCallEvent`     |
| 消息添加、更新       | `MessageAddedEvent`、`MessageUpdatedEvent`      |

事件由成员方法的 Event 类型注解决定，方法名称可自定义。支持单个事件或事件联合类型；`AgentInitializedEvent` 必须同步，其余事件支持同步或异步。

{% hint style="info" %}
通过**管理后台**挂载时，回调关联到 Agent。多 Agent 容器事件（如 `BeforeNodeCallEvent`）虽可被注册器识别，但不会因此自动触发；具体边界见[多 Agent 容器事件](../../api-reference/events.md)。
{% endhint %}

`init_agent` 与 `close` 按下文的生命周期方法约定调用。`@plugin_hook` 的 Event 字段与触发条件见[生命周期事件参考](../../api-reference/events.md)。

## 声明插件

以下插件向 Agent 提供读取当前调用者资料的工具，并在调用开始时记录用户信息：

```python
import logging
from meldfabric import PluginContext, plugin_hook, plugin_tool, register
from meldfabric.events import BeforeInvocationEvent

logger = logging.getLogger(__name__)

@register.plugin(id="guide.plugins.user_profile")
class UserProfilePlugin:
    def __init__(self, context: PluginContext):
        self.context = context

    @plugin_tool(description="读取当前调用者的身份资料。")
    def current_user_profile(self) -> dict:
        return {
            "user_id": self.context.user_id,
            "attributes": self.context.identity.attributes or {},
        }

    @plugin_hook
    def record_invocation(self, event: BeforeInvocationEvent) -> None:
        logger.info("profile_plugin user=%s", self.context.user_id)
```

* `current_user_profile`：按工具规则接受模型调用，用户信息从可信上下文读取。
* `record_invocation`：由事件触发，不依赖模型是否调用资料工具。

{% hint style="info" %}
插件成员随插件挂载。`@plugin_tool` 省略 `name` 时方法名必须符合[工具命名规则](../../api-reference/decorators/tool-api.md)。同一 Agent 的普通工具、MCP 和各插件工具名称必须唯一。
{% endhint %}

## 配置与初始化

配置模型定义插件的参数表单。在**管理后台**创建插件配置实例并填写参数后，构造函数通过 `context.config` 读取该实例经校验的值。同一插件实现可创建多个实例，各自保存参数。模型定义方法见[配置表单指南](configuration-forms.md)。

需要在构建 Agent 时补充指令或初始化状态，可定义 `init_agent(self, agent)`：

```python
from meldfabric import PluginAgent, register

@register.plugin(id="guide.plugins.answer_policy")
class AnswerPolicyPlugin:
    def init_agent(self, agent: PluginAgent) -> None:
        original = str(agent.system_prompt or "")
        agent.system_prompt = "回答时区分已核实事实与推测。\n" + original
```

`agent` 是受限的 `PluginAgent` 视图，提供 Prompt 和状态等公开成员。新增工具和 Hook 通过装饰器声明，而非在初始化时动态注册。

## 生命周期与资源管理

```mermaid
flowchart LR
    Create["构建插件实例"] --> Init["初始化 Agent"]
    Init --> Execute["执行工具与生命周期回调"]
    Execute --> Release["释放执行对象"]
    Release --> Close["执行可选的 close"]
```

需要释放自建连接或客户端时，定义同步或异步 `close(self)`。局部属性仅属于当前执行对象；跨请求、跨重启状态使用外部持久化存储。

## **管理后台**接入

1. 导入实现并重启，选择插件实现并创建配置实例。
2. 将实例挂载到 Agent，保存并应用。
3. 在端点调试中分别检查插件工具与事件回调。

## API 参考

{% content-ref url="../../api-reference/decorators/plugin-api.md" %}
[plugin-api.md](../../api-reference/decorators/plugin-api.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/contexts.md" %}
[contexts.md](../../api-reference/contexts.md)
{% endcontent-ref %}
