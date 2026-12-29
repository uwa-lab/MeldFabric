---
description: 使用函数式 Hook 或分组 Hook 订阅 Agent 生命周期事件。
---

# 开发 Hook

Hook 在 Agent 生命周期的指定时机执行回调，适用于审计、监控和自定义生命周期处理。

| 形式       | 组织方式            | 适用情况            |
| -------- | --------------- | --------------- |
| 函数式 Hook | 一个函数声明一个回调      | 单个处理逻辑          |
| 分组 Hook  | 类中组织多个回调，共享实例状态 | 多个时机需要共享配置或局部状态 |

事件类型决定触发时机；`event` 提供执行现场，`context` 提供实例配置和调用身份。

## 支持的生命周期事件

函数式 Hook 与分组 Hook 的事件支持范围相同。通过**管理后台**挂载到 Agent 后，可订阅下表中的 11 种单 Agent 事件：

| 生命周期阶段        | 可订阅的事件                                         |
| ------------- | ---------------------------------------------- |
| Agent 初始化完成   | `AgentInitializedEvent`                        |
| 一次 Agent 调用前后 | `BeforeInvocationEvent`、`AfterInvocationEvent` |
| 每次模型调用前后      | `BeforeModelCallEvent`、`AfterModelCallEvent`   |
| 一批工具执行前后      | `BeforeToolsEvent`、`AfterToolsEvent`           |
| 单个工具执行前后      | `BeforeToolCallEvent`、`AfterToolCallEvent`     |
| 消息添加、更新       | `MessageAddedEvent`、`MessageUpdatedEvent`      |

回调的事件参数类型注解决定订阅哪个事件。`AgentInitializedEvent` 必须使用同步回调；其余事件支持同步或异步回调。一个回调可以使用具体 Event 的联合类型订阅多个事件，处理时按实际类型读取字段。

{% hint style="info" %}
通过**管理后台**挂载时，回调关联到 Agent。多 Agent 容器事件（如 `BeforeNodeCallEvent`）虽可被注册器识别，但不会因此自动触发；具体边界见[多 Agent 容器事件](../../api-reference/events.md)。
{% endhint %}

事件字段、触发条件和可修改内容见[生命周期事件参考](../../api-reference/events.md)。

## 函数式 Hook

使用 `@register.hook` 注册函数。以下回调在每次工具执行前记录工具名称和调用用户：

```python
import logging
from meldfabric import HookContext, register
from meldfabric.events import BeforeToolCallEvent

logger = logging.getLogger(__name__)

@register.hook(id="guide.hooks.audit_tool", priority=-10)
def audit_tool(
    event: BeforeToolCallEvent,
    context: HookContext,
) -> None:
    logger.info("user=%s tool=%s",
                context.user_id, event.tool_use["name"])
```

| 示例要素                  | 含义                   |
| --------------------- | -------------------- |
| `BeforeToolCallEvent` | 在每个工具执行前触发，不由函数名称决定  |
| `event.tool_use`      | 当前工具调用信息             |
| `context.user_id`     | 身份解析得到的用户，无需模型填写     |
| `priority=-10`        | 同一事件中先于默认优先级 0 的回调执行 |

函数名称可自定义；完整排序规则见 [Hook API](../../api-reference/decorators/hook-api.md)。

## 分组 Hook

使用 `@register.hook_group` 注册类，并以 `@hook_callback` 标记成员回调。以下分组同时处理工具执行前、执行后两个事件，并共享计数状态：

```python
import logging
from meldfabric import hook_callback, register
from meldfabric.events import BeforeToolCallEvent, AfterToolCallEvent

logger = logging.getLogger(__name__)

@register.hook_group(id="guide.hooks.tool_audit")
class ToolAudit:
    def __init__(self, context):
        self.context = context
        self.call_count = 0

    @hook_callback(priority=-10)
    def record_start(self, event: BeforeToolCallEvent) -> None:
        self.call_count += 1

    @hook_callback
    def record_result(self, event: AfterToolCallEvent) -> None:
        logger.info("calls=%s tool=%s status=%s", self.call_count,
                    event.tool_use["name"], event.result["status"])
```

类名和回调方法名均可自定义。`record_start` 和 `record_result` 分别由其 Event 注解订阅事件；优先级配置在成员装饰器上。`__init__` 中初始化的状态由该分组的回调共享，作用范围限于当前执行对象。

构造参数使用固定名称 `context`。需要清理资源时可定义 `close(self)`；完整的类与回调签名要求见 [Hook API](../../api-reference/decorators/hook-api.md)。

需要可配置参数时，用 `config_model` 声明参数表单。在**管理后台**创建 Hook 配置实例并填写参数后，回调通过 `context.config` 读取该实例的值。配置方式见[配置表单指南](configuration-forms.md)。

## **管理后台**接入

1. 导入实现并重启，创建 Hook 配置实例。
2. 将实例挂载到 Agent，保存并应用。
3. 执行会触发对应事件的业务请求，检查回调结果。

日志示例需将业务日志级别配置为 INFO。

## API 参考

{% content-ref url="../../api-reference/decorators/hook-api.md" %}
[hook-api.md](../../api-reference/decorators/hook-api.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/events.md" %}
[events.md](../../api-reference/events.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/contexts.md" %}
[contexts.md](../../api-reference/contexts.md)
{% endcontent-ref %}
