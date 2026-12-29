---
description: register.tool 的全部参数、支持类型、签名、异步与返回校验。
---

# Tool API

```python
from meldfabric import register

# @register.tool 或 @register.tool(id=..., name=..., description=...)
```

## 装饰器参数

| 参数            | 类型 / 默认              | 含义                      |
| ------------- | -------------------- | ----------------------- |
| `id`          | `str \| None = None` | 稳定 ID；不填自动生成            |
| `name`        | `str \| None = None` | 工具名；从函数名回退后做模型名称规范化     |
| `description` | `str \| None = None` | 非空显式值 → docstring → 工具名 |

名称会归一化为 ASCII 字母/数字、下划线或连字符，最长 64 字符；空格和标点转为下划线，非 ASCII 名称带稳定后缀以避免混淆。建议使用清晰的 ASCII 工具名。

不接受 `config_model`、`priority` 或 `on_error`。**管理后台**可改展示名、工具/参数描述和启用状态，不改变函数实现和代码 ID。

## 函数签名

| 要求    | 规则                               |
| ----- | -------------------------------- |
| 参数注解  | 每个参数都要能生成 JSON Schema            |
| 返回注解  | 必须显式声明并通过类型检查                    |
| 参数默认值 | 无默认值为必填；有默认值可省略                  |
| 参数种类  | 推荐普通或仅关键字命名参数；调用按关键字传入，不使用位置专用参数 |
| 变长参数  | `*args`、`**kwargs` 不支持           |
| 异步    | 同步和 `async def` 都支持；I/O 优先异步客户端  |
| 运行上下文 | 普通工具不额外注入 `context`，需要时使用 Plugin |

## 支持的输入与返回类型

| 类型           | 示例 / 限制                                            |
| ------------ | -------------------------------------------------- |
| 基础值          | `str, int, float, bool, None`                      |
| 容器           | `list[T]`、`tuple[T, ...]`、`dict[str, T]`；字典键必须是字符串 |
| 选项           | `Literal[...]`、`Enum`                              |
| 约束           | `Annotated[T, Field(...)]`                         |
| 对象           | Pydantic `BaseModel`                               |
| 联合           | `str \| None` 等受支持类型的联合                            |
| JSON 动态值     | `dict[str, Any]`、`list[Any]`，实际值仍需可序列化；裸 `Any` 不支持 |
| `ToolResult` | 可作为返回类型，[字段定义](../tool-result.md)                  |

当前实现也接受裸 `dict`、`list`，但具体泛型或模型能给模型更明确的参数结构。返回的 Enum、tuple、Pydantic 对象会按声明序列化为 JSON 兼容值。

## 嵌套输入示例

```python
from typing import Annotated, Literal
from pydantic import BaseModel, Field
from meldfabric import register

class OrderFilter(BaseModel):
    status: Literal["paid", "pending"]
    limit: int = Field(default=10, ge=1, le=50)

@register.tool(id="reference.tools.filter_orders")
def filter_orders(
    query: Annotated[OrderFilter, Field(description="订单筛选条件")],
) -> list[dict[str, str]]:
    # 演示输入结构；业务项目应改为真实查询。
    return [{"status": query.status}]
```

模型调用参数为 `{"query":{"status":"paid","limit":10}}`。运行时将 `query` 校验成 `OrderFilter`。

## 异步示例

```python
import httpx
from meldfabric import register

@register.tool(id="reference.tools.health", description="检查固定服务的健康状态。")
async def fetch_health(verbose: bool = False) -> dict:
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get("https://service.example.com/health")
        response.raise_for_status()
    return {"reachable": True, "detail": response.json() if verbose else None}
```

安装并准备自己的业务依赖与服务连接。注册不会管理你的外部连接生命周期。

## 校验阶段

| 阶段    | 检查                | 错误表现                  |
| ----- | ----------------- | --------------------- |
| 导入注册  | 参数/返回注解、Schema、ID | 注册失败                  |
| 工具执行前 | 按 Schema 校验模型参数   | 工具输入不合法               |
| 工具返回后 | 按返回注解校验并序列化       | `TOOL_RESULT_INVALID` |

连接、句柄、生成器、任意对象、不可序列化值与 NaN/Infinity 不可作为结果。

[开发 Tool 教程](../../documentation/extensions/tools.md)
