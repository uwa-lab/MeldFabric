---
description: 插件注册、成员声明与生命周期接口。
---

# Plugin API

Plugin 将工具、Hook、配置和初始化逻辑绑定到同一实例。使用说明见[开发 Plugin](../../documentation/extensions/plugins.md)。

## register.plugin

```
register.plugin(cls=None, *, id=None, name=None,
                description=None, config_model=None)
```

注册普通 Python 类，返回原类，无需继承 Strands Plugin。

| 参数             | 类型                 | 默认值  | 说明     |
| -------------- | ------------------ | ---- | ------ |
| `cls`          | 类或 None            | None | 被装饰类   |
| `id`           | str 或 None         | None | 稳定实现标识 |
| `name`         | str 或 None         | None | 实现名称   |
| `description`  | str 或 None         | None | 实现说明   |
| `config_model` | Pydantic 模型类或 None | None | 实例配置模型 |

公共参数的生成与校验规则见[注册参考](./)。

## plugin\_tool

```
plugin_tool(function=None, *, id=None, name=None, description=None)
```

将成员方法声明为插件工具，返回原方法。`id`、`name` 和 `description` 均为可空字符串，默认 None。字段含义、参数类型和返回校验遵循 [Tool API](tool-api.md)，生成 Schema 时排除 self。

该工具随所属插件实例挂载，不产生可独立选择的全局工具资源。

## plugin\_hook

```
plugin_hook(function=None, *, priority=0)
```

将成员方法声明为生命周期回调。`priority: float` 默认为 0。事件注解、可选 context、同步/异步限制和顺序规则与 [Hook 回调](hook-api.md) 一致。

## 支持的事件与挂载范围

`plugin_hook` 支持与独立 Hook 相同的 11 种单 Agent 具体事件及事件联合类型，完整列表见[生命周期事件](../events.md)。`AgentInitializedEvent` 必须同步，其余单 Agent 事件支持同步或异步。

回调安装在插件所属的 Agent 上。多 Agent 容器事件的类型可被注册器识别，但通过当前**管理后台**挂载插件不会自动订阅这些事件。类型基类不提供通配订阅。

## 生命周期方法

| 方法                                           | 同步或异步 | 调用语义                               |
| -------------------------------------------- | ----- | ---------------------------------- |
| `__init__(self)` 或 `__init__(self, context)` | 同步    | 创建当前插件实例，context 为 PluginContext   |
| `init_agent(self, agent)`                    | 均支持   | 初始化 Agent，agent 为受限 PluginAgent 视图 |
| `close(self)`                                | 均支持   | 执行对象释放时清理自建资源                      |

生命周期方法均可省略。名称和参数名称按表中约定；构造函数不能增加其他业务参数。成员工具与 Hook 方法可以自定义命名。`@plugin_tool` 的 `name` 省略时使用方法名，须符合[工具名校验规则](tool-api.md)。

`PluginAgent` 的可用属性和状态方法见[上下文与 Agent 视图](../contexts.md)。工具与 Hook 应通过成员装饰器声明。

## 配置与实例范围

同一实现可创建多个**管理后台**配置实例。每个实例读取其经过校验的配置；各实例提供给同一 Agent 的工具名仍须唯一。

插件随 Agent 执行对象构建和释放，不是进程级单例。跨请求、跨重启的业务状态应存放于外部持久化存储。
