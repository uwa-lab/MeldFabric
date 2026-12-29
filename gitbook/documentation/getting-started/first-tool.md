---
description: 从一个带类型注解的 Python 函数走到实际工具调用
---

# 注册第一个业务工具

本示例将为 agent 系统注册一个订单查询工具。在**管理后台**可以将工具挂载到 Agent，使其具备查询订单信息的能力。

{% stepper %}
{% step %}
### 编写能力模块

新建 `capabilities.py`：

```python
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any
import aiosqlite
from pydantic import Field
from meldfabric import register


DEMO_DIR = Path(__file__).resolve().parent / "search_orders_data"
ORDER_DATABASE = DEMO_DIR / "orders.sqlite3"


@register.tool(
    id="example.tools.search_orders",
    name="search_orders",
    description="查询 SQLite 中真实保存的订单，按订单号、客户姓名或商品关键词搜索。"
    "关键词为空时返回最近订单。询问订单明细、数量或金额时使用，不要自行编造订单。",
)
async def search_orders(
    keyword: Annotated[
        str,
        Field(description="订单号、客户姓名或商品关键词；留空查询最近订单"),
    ] = "",
    limit: Annotated[
        int,
        Field(description="最多返回的订单数量，范围为 1～50", ge=1, le=50),
    ] = 10,
) -> list[dict[str, Any]]:
    query = f"%{keyword.strip()}%"
    async with aiosqlite.connect(ORDER_DATABASE, timeout=30) as connection:
        connection.row_factory = aiosqlite.Row
        async with connection.execute(
            "SELECT * FROM orders "
            "WHERE order_id LIKE ? OR customer_name LIKE ? OR product_name LIKE ? "
            "ORDER BY created_at DESC, order_id DESC LIMIT ?",
            (query, query, query, limit),
        ) as cursor:
            rows = await cursor.fetchall()

    orders = []
    for row in rows:
        order = dict(row)
        cents = order.pop("unit_price_cents")
        order["unit_price_yuan"] = f"{Decimal(cents) / 100:.2f}"
        order["total_amount_yuan"] = f"{Decimal(cents * order['quantity']) / 100:.2f}"
        orders.append(order)
    return orders

```

使用 `@register.tool` 注册工具。`name` 与 `description` 将用于 Agent 在运行时理解工具能力；自定义的工具参数（如本例中的 `keywords` 与 `limit` ）用于理解参数用法。函数的返回内容将作为工具输出注入 Agent。

工具的文本描述可以在**管理后台**中实时修改。更多用法与细节请参考 [开发 Tool](../extensions/tools.md)。
{% endstep %}

{% step %}
### 导入模块

```python
import capabilities
from meldfabric import AgentKit

if __name__ == "__main__":
    AgentKit().run()
```

在项目入口 Import 能力模块，然后重启服务。
{% endstep %}

{% step %}
### 在**管理后台**挂载

打开 **资源 → 工具**，确认 `order_status` 可见。编辑已有 Agent，挂载这个工具，并在 Prompt 中说明查询订单状态时必须使用工具。

保存后点击 **应用配置**。
{% endstep %}

{% step %}
### 验证工具过程

在 **端点调试** 新建会话，发送一条订单查询。
{% endstep %}
{% endstepper %}

{% hint style="info" %}
Agent 挂载了新工具后，旧会话不会包含该工具能力，需要创建新会话使用
{% endhint %}
