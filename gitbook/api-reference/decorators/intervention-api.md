---
description: 干预函数、分组及回调约束。
---

# Intervention API

Intervention 回调返回执行动作，运行时校验动作是否适用于当前事件。使用说明见[开发 Intervention](../../documentation/extensions/interventions.md)。

## register.intervention

```
register.intervention(function=None, *, id=None, name=None,
                      description=None, config_model=None, on_error="throw")
```

注册干预函数，返回原函数。

| 参数             | 类型                   | 默认值   | 说明           |
| -------------- | -------------------- | ----- | ------------ |
| `function`     | 可调用对象或 None          | None  | 被装饰函数        |
| `id`           | str 或 None           | None  | 稳定实现标识       |
| `name`         | str 或 None           | None  | 实现名称         |
| `description`  | str 或 None           | None  | 实现说明         |
| `config_model` | Pydantic 模型类或 None   | None  | 实例参数模型       |
| `on_error`     | throw、proceed 或 deny | throw | 干预实现报错时的处理策略 |

## register.intervention\_group

```
register.intervention_group(cls=None, *, id=None, name=None,
                            description=None, config_model=None, on_error="throw")
```

注册干预分组类，返回原类。`cls` 为被装饰类，其他参数与函数式接口一致。类中至少声明一个 `@intervention_callback`。

类和成员名称可以自定义；每种事件在同一个分组中最多声明一次。构造与清理方法遵循[类扩展生命周期](plugin-api.md)。

## intervention\_callback

```
intervention_callback(function=None)
```

标记干预分组的成员回调，返回原方法。无其他配置参数，不接受 priority。

## 回调签名

```
callback(event: Event) -> InterventionAction
callback(event: Event, context: InterventionContext) -> InterventionAction
callback(event: Event, *, context: InterventionContext) -> InterventionAction
```

事件参数须具有一种受支持的具体类型，不支持 Event 联合订阅。额外参数只能是可选 context。分组成员在事件参数前声明 self。同步与异步回调均受支持。

## 支持的事件与动作

函数式干预和分组干预仅接受下表中的 5 种事件。其他事件类型在注册时抛出 `CodeRegistrationError`，包括初始化、调用结束、消息、批量工具和多 Agent 容器事件。

| 事件                      | 可返回动作                                |
| ----------------------- | ------------------------------------ |
| `BeforeInvocationEvent` | Proceed、Deny、Guide、Transform         |
| `BeforeToolCallEvent`   | Proceed、Deny、Guide、Confirm、Transform |
| `AfterToolCallEvent`    | Proceed、Transform                    |
| `BeforeModelCallEvent`  | Proceed、Deny、Guide、Transform         |
| `AfterModelCallEvent`   | Proceed、Guide、Transform              |

返回值必须为允许的动作对象，不能使用 bool、字符串或 None。动作参数见[Intervention 动作](../intervention-actions.md)，事件和上下文见[生命周期事件](../events.md)及[扩展上下文](../contexts.md)。

## 异常策略

| on\_error | 行为      |
| --------- | ------- |
| throw     | 抛出实现错误  |
| proceed   | 实现报错后放行 |
| deny      | 实现报错后拒绝 |

**管理后台**配置实例可覆盖注册默认策略。正常业务判断应返回动作，异常策略仅用于处理实现错误。
