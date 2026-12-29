---
description: 在代码中定义参数表单，为配置实例填写值，并在扩展中读取。
---

# 定义配置与可视化表单

自定义配置模型用于定义一张可在**管理后台**填写的参数表单。代码声明字段、类型、默认值和校验规则；使用者为配置实例填写具体值；扩展运行时通过 `context.config` 读取这些值。

{% stepper %}
{% step %}
### 代码声明

定义数据模型：有哪些参数、允许什么值、默认值是什么
{% endstep %}

{% step %}
### **管理后台配置**

在**管理后台**创建配置实例，为各字段填写具体值
{% endstep %}

{% step %}
### 扩展执行

运行，系统读取当前实例的参数，按这些参数执行业务逻辑
{% endstep %}
{% endstepper %}

## 示例：可配置的审计 Hook

以下 Hook 提供两个配置项：`channel` 决定日志的频道标记，`include_user` 决定是否记录用户 ID。

```python
import logging
from pydantic import BaseModel, Field
from meldfabric import HookContext, register
from meldfabric.events import BeforeInvocationEvent

logger = logging.getLogger(__name__)

class AuditConfig(BaseModel):
    channel: str = Field(default="audit", description="日志频道")
    include_user: bool = True

@register.hook(id="guide.hooks.configured_audit", config_model=AuditConfig)
def audit_request(
    event: BeforeInvocationEvent,
    context: HookContext[AuditConfig],
) -> None:
    user = context.user_id if context.config.include_user else "-"
    logger.info("[%s] user=%s", context.config.channel, user)
```

`config_model=AuditConfig` 将表单定义关联到这个 Hook；

`HookContext[AuditConfig]` 标明运行时配置的类型。

`context.config` 承载配置信息，可读取你在后台中配置的值。

<table><thead><tr><th width="154.4765625">代码中的字段定义</th><th width="145.08203125">生成的表单控件</th><th width="92.28515625">填写示例</th><th>运行时读取结果</th></tr></thead><tbody><tr><td><code>channel</code></td><td>文本输入框</td><td><code>orders</code></td><td><code>context.config.channel == "orders"</code></td></tr><tr><td><code>include_user</code></td><td>默认开启的开关</td><td>关闭</td><td><code>context.config.include_user is False</code></td></tr></tbody></table>

按上表填写后，日志使用 `orders` 频道，用户位置记录 `-`。

## 在**管理后台**配置并使用

{% stepper %}
{% step %}
### 创建配置实例

导入实现并重启服务。在**管理后台**的 Hook 资源页新建实例，“代码注册项”选择 `audit_request`（本例注册 ID 为 `guide.hooks.configured_audit`）。
{% endstep %}

{% step %}
### 填写参数

进入“参数配置”，填写 `channel`，设置 `include_user` 开关，再保存实例。表单来自 `AuditConfig` 的字段声明。
{% endstep %}

{% step %}
### 挂载并应用

将该 Hook 实例挂载到 Agent，保存并应用配置。新请求触发 Hook 时，`context.config` 中就是该实例填写并经校验的参数。
{% endstep %}
{% endstepper %}

## 同一实现，不同配置实例

同一个 Hook 可以创建多个配置实例，供不同 Agent 使用：

| 配置实例 | `channel` | `include_user` | 挂载到      |
| ---- | --------- | -------------- | -------- |
| 订单审计 | `orders`  | `True`         | 订单 Agent |
| 客服审计 | `support` | `False`        | 客服 Agent |

两者复用同一份 Python 实现，各自保存参数值。调整实例参数只需保存并应用配置；修改 Python 实现或字段声明后需要重启服务。

## 适用范围与字段规则

| 项目                       | 用法                                                                    |
| ------------------------ | --------------------------------------------------------------------- |
| Plugin、Hook、Intervention | 通过 `config_model` 声明表单，创建配置实例后挂载到 Agent；分组 Hook 和分组 Intervention 同样支持 |
| Graph 条件                 | 通过 `config_model` 声明表单，参数直接配置在图的边上，随边保存                               |
| Tool                     | 模型调用时的输入由函数签名声明，不接受 `config_model`                                    |

| 字段规则  | 效果                            |
| ----- | ----------------------------- |
| 有默认值  | 未提供该字段时使用默认值                  |
| 无默认值  | 必须提供；新增此类字段后需检查已有实例           |
| 类型与约束 | 可用 `Literal`、数值范围、嵌套模型等约束填写值  |
| 可保存内容 | 参数须能表示为 JSON；连接和客户端等运行对象由实现创建 |

配置参数交给扩展代码使用。只有代码显式将参数写入 Prompt 或结果时，模型才会看到这些内容。

## 动态资源选择

需要从已有资源中选取参数时，可声明选项来源。以下字段在表单中显示工具资源选择器，并保存选中工具的 ID：

```python
from pydantic import BaseModel, Field

class ToolSelectionConfig(BaseModel):
    tool_id: str = Field(
        description="关联的工具",
        json_schema_extra={"x-meldfabric-option-source": "tools"},
    )
```

可用选项由当前页面提供。选中资源只保存引用；资源是否挂载到 Agent 需另行配置。Graph 条件可使用 `graph_nodes` 选择当前图节点。

## API 参考

{% content-ref url="../../api-reference/decorators/config-schema-api.md" %}
[config-schema-api.md](../../api-reference/decorators/config-schema-api.md)
{% endcontent-ref %}
