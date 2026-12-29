---
description: 业务工具的声明、参数描述、异步实现与结果处理。
---

# 开发 Tool

Tool 将 Python 函数声明为模型可调用的业务操作。模型根据工具说明和参数 Schema 选择工具，运行时校验输入并执行函数，再将结果提供给模型。

## 注册工具

以下工具接收订单编号并返回订单状态：

```python
from typing import Annotated
from pydantic import Field
from meldfabric import register

@register.tool(
    id="guide.tools.order_status",
    name="order_status",
    description="查询订单状态。用户询问订单进展时使用。",
)
def order_status(
    order_id: Annotated[str, Field(description="订单编号，例如 A-100")],
) -> dict[str, str]:
    # 示例数据；业务项目中应替换为真实查询。
    return {"order_id": order_id, "status": "paid"}
```

`id` 用于保存挂载关系，`name` 是模型调用的工具名。上例的 `guide.tools.order_status` 可作为 ID，工具名用 `order_status`。工具名仅允许 1～64 个英文字母、数字、下划线或连字符。省略 `name` 时使用函数名。

| 示例声明                           | 作用                  |
| ------------------------------ | ------------------- |
| 工具 `description`               | 说明操作用途与适用场景，供模型选择   |
| 参数注解与 `Field(description=...)` | 定义可接受输入，补充模型可见的参数说明 |
| 返回注解                           | 校验结果能否按声明序列化并参与后续推理 |

装饰器保留原函数的直接调用方式，并额外生成模型调用所需的说明与 Schema。

## 参数与默认值

| 参数形式        | 模型调用时的含义      |
| ----------- | ------------- |
| 无默认值        | 必须提供          |
| 带默认值        | 可以省略，使用声明的默认值 |
| 枚举或 Literal | 从规定选项中选择      |
| Pydantic 模型 | 提交嵌套业务对象      |

数据库连接和客户端对象由实现内部管理。**管理后台**可以覆盖工具及参数描述；函数签名仍由代码维护。完整约束见 [Tool API](../../api-reference/decorators/tool-api.md)。

## 异步工具

网络请求和异步数据库访问可使用 `async def`。注册方式与同步工具相同：

```python
import httpx
from meldfabric import register

@register.tool(
    id="guide.tools.service_health",
    description="检查业务服务的健康状态。",
)
async def service_health() -> dict:
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get("https://service.example.com/health")
        response.raise_for_status()
        return response.json()
```

示例依赖可访问的业务服务。连接、凭据和连接池等资源由业务代码管理；需要当前用户、可配置参数或统一清理逻辑时，可将工具组织到 [Plugin](plugins.md) 中。

## 结果处理

工具结果通常进入模型上下文，由模型生成最终回复；流式客户端也可展示结果。

| 情况                | 处理结果                                                            |
| ----------------- | --------------------------------------------------------------- |
| 返回值符合声明且可转换为 JSON | 提供给模型继续推理                                                       |
| 缺少返回注解或声明不支持的类型   | 注册失败                                                            |
| 实际结果与返回注解不兼容      | 调用时报结果校验错误                                                      |
| 需要附加产物或元数据        | 使用 [ToolResult](../../api-reference/tool-result.md) 组织，字段同样会序列化 |

## **管理后台**接入

1. 导入能力模块并重启服务，在资源列表确认工具可见。
2. 将工具挂载到目标 Agent，保存并应用配置。
3. 通过端点调试触发业务请求，核对工具名称、参数和结果。

## API 参考

{% content-ref url="../../api-reference/decorators/tool-api.md" %}
[tool-api.md](../../api-reference/decorators/tool-api.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/tool-result.md" %}
[tool-result.md](../../api-reference/tool-result.md)
{% endcontent-ref %}
