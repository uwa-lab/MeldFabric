---
description: 使用同步条件控制 Graph 边的通行。
---

# 开发 Graph 条件

Graph 条件在执行过程中判断一条边是否允许通行。条件接收当前图状态，返回布尔值；参数保存在边上，同一实现可以被多条边使用。

## 声明条件

以下条件在当前边的源节点已有结果时允许通行：

```python
from meldfabric import GraphConditionContext, GraphState, register

@register.graph_condition(id="guide.conditions.source_has_result")
def source_has_result(
    state: GraphState,
    context: GraphConditionContext,
) -> bool:
    return context.source_node_id in state.results
```

| 示例要素                     | 作用              |
| ------------------------ | --------------- |
| `state.results`          | 按节点 ID 查询已产生的结果 |
| `context.source_node_id` | 当前边的源节点，无需重复配置  |
| 返回 True / False          | 本次允许 / 不允许该边通行  |

条件保持同步、快速、无副作用；耗时查询由执行节点完成。

## 配置条件参数

需要检查其他指定节点时，可通过配置模型提供节点选择：

```python
from pydantic import BaseModel, Field
from meldfabric import GraphConditionContext, GraphState, register

class HasResultConfig(BaseModel):
    node_id: str = Field(
        description="需要检查的节点",
        json_schema_extra={"x-meldfabric-option-source": "graph_nodes"},
    )

@register.graph_condition(
    id="guide.conditions.has_result", config_model=HasResultConfig,
)
def has_result(
    state: GraphState,
    context: GraphConditionContext[HasResultConfig],
) -> bool:
    return context.config.node_id in state.results
```

**管理后台**根据 `graph_nodes` 生成当前图的节点选择器，所选值传入 `context.config.node_id`。节点 ID 与 Agent ID 不同，同一 Agent 在图中可对应多个节点。

## **管理后台**接入

1. 导入条件模块并重启服务。
2. 编辑 Graph 的边，选择条件实现并填写参数。
3. 保存并应用，验证条件成立和不成立时的路径。

条件直接关联边，不创建独立实例，也不挂载到 Agent。

{% hint style="warning" %}
节点 ID 不等于 Agent ID。实现或 Schema 变更后检查预警；条件失效可能使边恢复为无条件通行。
{% endhint %}

## API 参考

{% content-ref url="../../api-reference/decorators/graph-condition-api.md" %}
[graph-condition-api.md](../../api-reference/decorators/graph-condition-api.md)
{% endcontent-ref %}
