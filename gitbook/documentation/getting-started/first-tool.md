---
description: 注册订单查询工具，用一条示例订单验证参数和返回值。
---

# 注册第一个业务工具

使用已有的 Agent 和端点完成本例。对话模型需支持工具调用。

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

| 声明                                 | 作用                                |
| ---------------------------------- | --------------------------------- |
| `id="example.tools.search_orders"` | 保留稳定的挂载关系                         |
| `name="search_orders"`             | 模型调用的名称，仅允许 1～64 个英文字母、数字、下划线或连字符 |
| `description`                      | 说明何时应查询订单                         |
| `keyword`、`limit`                  | 查询关键字、返回条数。`Field` 约束条数为 1～50     |
{% endstep %}

{% step %}
### 准备示例订单

在同一目录创建 `seed.py`，运行一次 `python seed.py`。示例数据库保存在 `search_orders_data/orders.sqlite3`。

```python
import sqlite3
from capabilities import ORDER_DATABASE

ORDER_DATABASE.parent.mkdir(parents=True, exist_ok=True)
with sqlite3.connect(ORDER_DATABASE) as db:
    db.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id TEXT PRIMARY KEY, customer_name TEXT,
            product_name TEXT, quantity INTEGER,
            unit_price_cents INTEGER, note TEXT, created_at TEXT
        )
    """)
    db.execute(
        "INSERT OR IGNORE INTO orders VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("ORD-001", "张三", "咖啡豆", 2, 5990, "周五送达", "2026-01-01"),
    )
```
{% endstep %}

{% step %}
### 加载模块并启动服务

{% tabs %}
{% tab title="CLI" %}
在 `capabilities.py` 所在目录执行以下命令。

```bash
meldfabric serve --load capabilities
```
{% endtab %}

{% tab title="Python" %}
在启动入口中先导入 `capabilities`，再启动服务。

```python
import capabilities
from meldfabric import AgentKit

if __name__ == "__main__":
    AgentKit().run()
```
{% endtab %}
{% endtabs %}
{% endstep %}

{% step %}
### 挂载到 Agent

打开 **管理后台** → **资源 → 工具**，确认 `search_orders` 可见。编辑目标 Agent，挂载工具，在 Prompt 中写入“查询订单时必须调用 search\_orders”。保存后点击 **应用更新**。
{% endstep %}

{% step %}
### 验证调用

在 **端点调试** 新建会话，发送“请查询订单 ORD-001，列出商品、数量和总价”。

| 检查位置 | 预期结果                                     |
| ---- | ---------------------------------------- |
| 工具调用 | `search_orders`，参数 `keyword` 为 `ORD-001` |
| 查询结果 | 咖啡豆，数量 2，单价 59.90 元，总价 119.80 元          |
{% endstep %}
{% endstepper %}

更多参数和返回类型示例见[开发 Tool](../extensions/tools.md)。

## API 参考

{% content-ref url="../../api-reference/decorators/tool-api.md" %}
[tool-api.md](../../api-reference/decorators/tool-api.md)
{% endcontent-ref %}
