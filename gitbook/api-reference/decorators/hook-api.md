---
description: 函数式 Hook、Hook 分组及回调的接口定义。
---

# Hook API

导入入口为 `meldfabric.register` 和 `meldfabric.hook_callback`。使用说明见[开发 Hook](../../documentation/extensions/hooks.md)。

## register.hook

```
register.hook(function=None, *, id=None, name=None,
              description=None, config_model=None, priority=0)
```

注册一个生命周期回调函数，返回原函数。

| 参数             | 类型                 | 默认值  | 说明                  |
| -------------- | ------------------ | ---- | ------------------- |
| `function`     | 可调用对象或 None        | None | 被装饰函数；通常由装饰器语法提供    |
| `id`           | str 或 None         | None | 稳定实现标识              |
| `name`         | str 或 None         | None | 实现名称                |
| `description`  | str 或 None         | None | **管理后台**说明          |
| `config_model` | Pydantic 模型类或 None | None | 当前实例的参数模型           |
| `priority`     | float              | 0    | 同一事件中的执行顺序，数值较小者先执行 |

标识、名称及说明的默认生成方式见[公共参数](./)。

## register.hook\_group

```
register.hook_group(cls=None, *, id=None, name=None,
                    description=None, config_model=None)
```

注册包含生命周期回调的类，返回原类。`cls` 为被装饰类；其他参数与 `register.hook` 的同名参数一致。该接口不接受 `priority`，优先级由各成员回调指定。

类须包含至少一个 `@hook_callback` 方法。类名和回调方法名可以自定义。构造函数可省略，或采用 `__init__(self)`、`__init__(self, context)`；可选 `close(self)` 支持同步或异步清理。

## hook\_callback

```
hook_callback(function=None, *, priority=0)
```

标记 Hook 分组中的回调方法，返回原方法。`priority` 为 float，默认 0。支持 `@hook_callback` 和 `@hook_callback(...)` 两种形式。

## 回调签名

```
callback(event: Event) -> None
callback(event: Event, context: HookContext) -> None
callback(event: Event, *, context: HookContext) -> None
```

| 项目    | 约束                                   |
| ----- | ------------------------------------ |
| 事件参数  | 必须位于首个业务参数位置，具有具体 Event 或 Event 联合注解 |
| 上下文参数 | 可省略；存在时必须名为 context，可为普通或仅关键字参数      |
| 分组方法  | 事件前声明 self；方法名称不影响订阅                 |
| 其他参数  | 不接受额外业务参数、变长位置或变长关键字参数               |
| 返回值   | 通常为 None；不按 Intervention 动作解释        |
| 注解解析  | 注解必须能在注册时解析                          |

普通事件支持同步或异步回调。`AgentInitializedEvent` 和 `MultiAgentInitializedEvent` 要求同步函数。同步回调不得返回 awaitable。

联合类型会为其中每种事件注册回调，函数内部须区分事件类型。完整事件字段见[生命周期事件](../events.md)，上下文字段见[扩展上下文](../contexts.md)。

## 支持的事件与挂载范围

函数式 Hook 和 Hook 分组支持相同的 11 种单 Agent 具体事件，完整列表及字段见[生命周期事件](../events.md)。两种形式均支持事件联合类型。

注册器也能识别多 Agent 容器事件类型；当前**管理后台**将 Hook 挂载到 Agent，不会自动订阅编排容器事件。`BaseHookEvent`、`HookEvent` 为基类，不提供通配订阅。

## 回调顺序

同一事件按优先级数值升序执行。普通事件在相同优先级内保持注册顺序。

`AfterInvocationEvent`、`AfterModelCallEvent`、`AfterToolCallEvent` 和 `AfterToolsEvent` 在相同优先级内部按反向注册顺序执行；优先级数值的升序关系不变。需要明确先后关系的业务回调应使用不同优先级。

## 实例范围

函数式 Hook 通过上下文取得当前实例配置。分组 Hook 的成员共享同一个用户类实例及其局部属性；该实例不承担跨请求持久化状态。
