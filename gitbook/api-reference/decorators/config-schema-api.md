---
description: Field 约束、必填语义、动态资源选项与表单控件提示。
---

# 配置模型与表单参考

配置模型同时定义表单字段和配置值的校验规则。**管理后台**按字段生成表单，保存每个配置实例填写的值；运行时将值校验并构造成模型对象，交给扩展读取。

| 名称               | 类型                | 含义                                                         |
| ---------------- | ----------------- | ---------------------------------------------------------- |
| `config_model`   | `type[BaseModel]` | 注册时指定的配置模型类，声明字段、默认值和约束                                    |
| `config_schema`  | JSON Schema 对象    | 由模型类生成，供**管理后台**渲染表单                                       |
| 配置实例的 `config`   | JSON 对象           | 此实例保存的字段值，如 `{"channel": "orders", "include_user": false}` |
| `context.config` | 所声明模型的实例          | 经校验的运行时配置对象，如 `context.config.channel`                     |

## 适用范围

`register.plugin`、`hook`、`hook_group`、`intervention`、`intervention_group`、`graph_condition` 的 `config_model` 接受 Pydantic `BaseModel` 子类。Tool 用函数参数声明输入，不接受它。

## 字段声明

| 写法                                               | 必填？ | 默认 / 校验       |
| ------------------------------------------------ | --- | ------------- |
| `name: str`                                      | 是   | 无默认           |
| `name: str = "audit"`                            | 否   | 默认 audit      |
| `name: str \| None`                              | 是   | 必须提供，值可为 null |
| `name: str \| None = None`                       | 否   | 可省略或为 null    |
| `items: list[str] = Field(default_factory=list)` | 否   | 每实例新建空列表      |
| `count: int = Field(default=10, ge=1, le=100)`   | 否   | 范围 1–100      |

表中联合类型的 `|` 表示可选类型，不改变有无默认值决定的必填性。

## 常用 Field 参数

| 参数                        | 值类型    | 作用                        |
| ------------------------- | ------ | ------------------------- |
| `title`                   | `str`  | 字段标签                      |
| `description`             | `str`  | 字段说明                      |
| `default`                 | 字段类型   | 默认值                       |
| `default_factory`         | 零参数工厂  | 构造默认容器等值                  |
| `ge / gt / le / lt`       | 数值     | 含/不含边界的范围                 |
| `min_length / max_length` | `int`  | 字符串等长度约束                  |
| `json_schema_extra`       | `dict` | 下列**管理后台**提示；值必须可表示为 JSON |

## 支持的控件

| Schema 类型     | **管理后台**形式   |
| ------------- | ------------ |
| 字符串 / 布尔 / 数值 | 文本 / 开关 / 数字 |
| 枚举 / Literal  | 选项           |
| 列表 / 字典       | 条目编辑 / 键值编辑  |
| 嵌套模型          | 对象字段         |
| 可空类型          | 空值处理         |

## JSON Schema 扩展

| 键                            | 值            | 含义              |
| ---------------------------- | ------------ | --------------- |
| `x-meldfabric-widget`        | `"textarea"` | 多行文本            |
| `x-meldfabric-option-source` | 下方资源名        | 从页面提供的来源显示动态选择器 |

```python
from pydantic import BaseModel, Field

class ReviewConfig(BaseModel):
    note: str = Field(default="", json_schema_extra={"x-meldfabric-widget":"textarea"})
    tool_id: str = Field(json_schema_extra={"x-meldfabric-option-source":"tools"})
```

| 来源                                                          | 含义                             |
| ----------------------------------------------------------- | ------------------------------ |
| `graph_nodes`                                               | 当前图中的节点，供 Graph 条件参数使用         |
| `agents` / `orchestrations` / `endpoints`                   | Agent / 编排 / 端点                |
| `model_providers` / `models` / `databases`                  | 服务商 / 模型 / 数据库                 |
| `tools` / `mcp_servers` / `skill_sources` / `remote_agents` | 工具 / MCP / Skill 来源 / 远程 Agent |
| `plugins` / `hooks` / `interventions`                       | 扩展实例                           |

来源必须由当前页面提供；不能写任意字符串就自动查询资源。选项值是资源 ID，不自动挂载资源。

## 校验与模型可见性

* 注册时验证 Schema，保存和执行时验证配置值；只支持本地 `$ref`，不支持远程 Schema。
* 省略 config\_model 表示空配置，拒绝额外字段。
* 配置字段只交给扩展；只有扩展显式写入 Prompt 或结果时，模型才会看见。
* 新增无默认值的必填字段可能使旧配置失效，变更后检查预警。

[表单教程](../../documentation/extensions/configuration-forms.md)
