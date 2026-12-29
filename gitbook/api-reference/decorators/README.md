---
description: 代码注册接口与成员装饰器的公共约定。
---

# 注册与成员装饰器

顶层装饰器在模块导入时注册代码实现。成员装饰器标记已注册类中的工具或回调，随所属实例生效。

```python
from meldfabric import register
from meldfabric import hook_callback, plugin_hook, plugin_tool, intervention_callback
```

## 注册接口

| 接口                            | 注册对象     | 专项参考                                    |
| ----------------------------- | -------- | --------------------------------------- |
| `register.tool`               | 工具函数     | [Tool API](tool-api.md)                 |
| `register.hook`               | 生命周期回调函数 | [Hook API](hook-api.md)                 |
| `register.hook_group`         | Hook 分组类 | [Hook API](hook-api.md)                 |
| `register.plugin`             | 插件类      | [Plugin API](plugin-api.md)             |
| `register.intervention`       | 干预函数     | [Intervention API](intervention-api.md) |
| `register.intervention_group` | 干预分组类    | [Intervention API](intervention-api.md) |
| `register.graph_condition`    | 同步条件函数   | [Graph 条件 API](graph-condition-api.md)  |

以上接口均支持裸装饰器和带参数形式。配置参数按关键字传入；被装饰函数或类由装饰器接收。

## 公共参数

| 参数             | 类型                        | 默认值    | 说明                         |
| -------------- | ------------------------- | ------ | -------------------------- |
| `id`           | `str \| None`             | `None` | 全局唯一实现 ID；省略时按类型、模块及限定名称生成 |
| `name`         | `str \| None`             | `None` | 实现名称；省略时由函数或类名生成           |
| `description`  | `str \| None`             | `None` | 实现说明；依次回退至 docstring 和名称   |
| `config_model` | `type[BaseModel] \| None` | `None` | 实例配置模型；Tool 不接受此参数         |

未提供配置模型时使用禁止额外字段的空配置。Hook 的 `priority`、Intervention 的 `on_error` 及其他专属约束在对应接口页中定义。

## 标识规则

`id` 使用 `[A-Za-z][A-Za-z0-9_.-]{0,127}`，并在各能力类型之间保持唯一。自动 ID 依赖模块与限定名称，代码迁移可能改变它。

非工具实现的名称使用相同字符规则；默认名称从函数或类名生成，并处理 CamelCase 和约定后缀。工具名称另按模型侧命名规则规范化，见 [Tool API](tool-api.md)。

## 成员装饰器

| 装饰器                     | 所属注册类   | 参数                      |
| ----------------------- | ------- | ----------------------- |
| `hook_callback`         | Hook 分组 | `priority: float = 0`   |
| `plugin_hook`           | Plugin  | `priority: float = 0`   |
| `plugin_tool`           | Plugin  | `id, name, description` |
| `intervention_callback` | 干预分组    | 无业务参数                   |

成员回调名称可以自定义，触发事件由类型注解决定。成员标记必须与所属注册类匹配。

使用流程见[代码注册与稳定标识](../../documentation/extensions/registration.md)。
