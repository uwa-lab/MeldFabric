---
description: 在执行生命周期中实施策略控制与人工审批。
---

# 开发 Intervention

Intervention 在指定拦截点返回动作，由运行时实施继续、拒绝、纠正、变换或请求确认。与用于生命周期处理的 Hook 相比，Intervention 明确表达执行决策，并校验该动作是否适用于当前事件。

## 支持的生命周期事件

函数式干预与分组干预均仅支持下表中的 5 种事件：

| 拦截时机        | 事件类型                    | 典型用途             |
| ----------- | ----------------------- | ---------------- |
| Agent 调用开始前 | `BeforeInvocationEvent` | 检查请求、处理输入        |
| 单个工具执行前     | `BeforeToolCallEvent`   | 校验工具输入、拒绝调用或请求审批 |
| 单个工具执行后     | `AfterToolCallEvent`    | 检查并处理工具结果        |
| 模型调用前       | `BeforeModelCallEvent`  | 检查模型调用条件         |
| 模型调用后       | `AfterModelCallEvent`   | 检查响应、提供纠正反馈      |

此表是 Intervention 的完整事件范围。初始化、调用结束、消息变化、批量工具及多 Agent 容器事件均不在支持范围内，使用这些类型会在注册时被拒绝。

每个回调只能声明一种具体事件，支持同步或异步；分组内每种事件最多声明一个回调。回调需返回该事件允许的动作，见[事件与动作对应表](../../api-reference/intervention-actions.md)；事件字段见[生命周期事件参考](../../api-reference/events.md)。

## 函数式干预

使用 `@register.intervention` 注册函数。以下规则对指定工具请求确认，其他工具继续执行：

```python
from meldfabric import register
from meldfabric.events import BeforeToolCallEvent
from meldfabric.interventions import Confirm, Proceed

@register.intervention(id="guide.interventions.order_approval")
def approve_order(event: BeforeToolCallEvent) -> Confirm | Proceed:
    if event.tool_use["name"] == "submit_order":
        return Confirm(prompt="是否确认提交订单？")
    return Proceed()
```

`BeforeToolCallEvent` 将规则应用于工具调用前。命中工具名称时，`Confirm` 暂停执行并向调用方请求回答；未命中时，`Proceed` 允许继续。返回值必须是当前事件允许的动作对象。

工具名称可以通过配置模型声明为实例参数，避免将部署差异固定在实现中。配置通过可选的 `context` 参数读取，方式与其他扩展一致。

## 分组干预

使用 `@register.intervention_group` 将多个拦截点组织为同一策略，并以 `@intervention_callback` 声明成员：

```python
from meldfabric import intervention_callback, register
from meldfabric.events import BeforeInvocationEvent, BeforeToolCallEvent
from meldfabric.interventions import Deny, Proceed

@register.intervention_group(id="guide.interventions.order_policy")
class OrderPolicy:
    @intervention_callback
    def inspect_request(self, event: BeforeInvocationEvent) -> Proceed:
        return Proceed()

    @intervention_callback
    def inspect_tool(self, event: BeforeToolCallEvent) -> Deny | Proceed:
        if event.tool_use["name"] == "delete_all_records":
            return Deny(reason="当前策略不允许批量删除。")
        return Proceed()
```

类和回调方法名称可以自定义，事件由类型注解决定。每种事件在一个组内最多声明一个回调；需要共享配置或状态时，可在构造函数中接收 `context`。

## 执行动作

| 动作        | 执行意图         |
| --------- | ------------ |
| Proceed   | 继续当前操作       |
| Deny      | 拒绝当前操作       |
| Guide     | 提供纠正反馈       |
| Transform | 原地变换事件       |
| Confirm   | 在工具调用前请求外部确认 |

动作须适用于当前事件，具体范围见[动作参考](../../api-reference/intervention-actions.md)。

| 干预代码报错时的策略 | 行为               |
| ---------- | ---------------- |
| 默认抛错       | 终止并报告实现错误        |
| 放行         | 按 on\_error 配置继续 |
| 拒绝         | 按 on\_error 配置阻止 |

异常策略处理实现错误，正常业务决策仍应返回动作。

## 人工审批

```mermaid
flowchart LR
    Confirm["返回 Confirm"] --> Wait["客户端展示确认"]
    Wait --> Answer{"提交回答"}
    Answer -->|批准| Continue["继续待确认操作"]
    Answer -->|拒绝| Denied["不执行该操作"]
```

| 调用方          | 中断的呈现方式    |
| ------------ | ---------- |
| AG-UI 客户端    | 等待输入事件     |
| A2A 客户端      | 任务进入等待输入状态 |
| **管理后台**端点调试 | 内置交互界面     |

恢复方式见[人工交互指南](../integration/human-interaction.md)。跨重启或 Worker 恢复需会话快照及原实现。

无需代码时，可创建内置 Human in the Loop，选择审批工具并挂载。

## **管理后台**接入

1. 导入并重启，创建干预配置实例并挂载到 Agent。
2. 保存并应用配置。
3. 分别测试允许、拒绝和等待输入三类路径。

## API 参考

{% content-ref url="../../api-reference/decorators/intervention-api.md" %}
[intervention-api.md](../../api-reference/decorators/intervention-api.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/intervention-actions.md" %}
[intervention-actions.md](../../api-reference/intervention-actions.md)
{% endcontent-ref %}
