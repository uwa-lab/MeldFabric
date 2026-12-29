---
description: 装饰器参数、可选注入参数、GraphState 与 NodeResult。
---

# Graph 条件 API

## 注册与签名

```
register.graph_condition(function=None, *, id=None, name=None,
                         description=None, config_model=None)
```

`function` 为被装饰的同步条件函数，默认 None，通常由装饰器语法传入。支持 `@register.graph_condition` 和 `@register.graph_condition(...)` 两种形式，返回原函数。

`register.graph_condition` 支持 `id, name, description: str | None = None` 和 `config_model: type[BaseModel] | None = None`；语义见[通用参数](./)。

```python
from meldfabric import GraphConditionContext, GraphState, register

@register.graph_condition(id="reference.conditions.source_done")
def source_done(
    state: GraphState,
    *,
    context: GraphConditionContext,
    invocation_state: dict,
) -> bool:
    return context.source_node_id in state.results
```

| 参数                 | 类型                              | 必需 | 含义                        |
| ------------------ | ------------------------------- | -- | ------------------------- |
| `state`            | `GraphState`                    | 是  | 第一位置参数，名字必须为 state        |
| `context`          | `GraphConditionContext[Config]` | 否  | 当前边配置与关联 ID，按关键字注入        |
| `invocation_state` | `dict[str, Any]`                | 否  | 本次调用状态，按关键字注入；自定义字段需先确认存在 |

函数名可自定义；必须同步，实际返回值必须是 `bool`。注解可省略但推荐完整声明；返回注解若存在必须为 `bool`。禁止其他参数名。

## GraphConditionContext

| 字段                                  | 类型             | 含义           |
| ----------------------------------- | -------------- | ------------ |
| `config`                            | 你的 Pydantic 模型 | 当前边填写并校验后的参数 |
| `workspace_id`                      | `str`          | 工作空间         |
| `orchestration_id`                  | `str`          | 编排           |
| `edge_id`                           | `str`          | 当前边          |
| `source_node_id` / `target_node_id` | `str`          | 当前边两端的节点 ID  |

## GraphState

| 字段                                                       | 类型                                  | 含义                   |
| -------------------------------------------------------- | ----------------------------------- | -------------------- |
| `task`                                                   | 文本或原生内容/中断回答块数组                     | 本次图输入                |
| `status`                                                 | Strands `Status` 枚举                 | 图当前执行状态              |
| `results`                                                | `dict[str, NodeResult]`             | 节点 ID → 节点执行结果       |
| `completed_nodes` / `failed_nodes` / `interrupted_nodes` | `set[GraphNode]`                    | 已完成、失败或中断的节点对象       |
| `execution_order`                                        | `list[GraphNode]`                   | 节点执行顺序               |
| `start_time`                                             | `float`                             | 当前调用开始时间戳            |
| `execution_count`                                        | `int`                               | 已执行次数                |
| `execution_time`                                         | `int`                               | 当前调用执行时间，毫秒；不含等待回答时间 |
| `total_nodes`                                            | `int`                               | 节点总数                 |
| `edges`                                                  | `list[tuple[GraphNode, GraphNode]]` | 图边对象                 |
| `entry_points`                                           | `list[GraphNode]`                   | 入口节点                 |
| `accumulated_usage` / `accumulated_metrics`              | Strands 用量/指标对象                     | 累计用量与执行指标            |

`results` 中的值是节点结果对象，不是直接的聊天字符串；使用前先检查键是否存在。`NodeResult` 的字段如下：

| 字段                                          | 类型 / 默认                                        | 含义                                                                    |
| ------------------------------------------- | ---------------------------------------------- | --------------------------------------------------------------------- |
| `result`                                    | `AgentResult \| MultiAgentResult \| Exception` | 本地/嵌套执行结果或异常                                                          |
| `status`                                    | `Status = PENDING`                             | `pending / dispatched / executing / completed / failed / interrupted` |
| `execution_time`                            | `int = 0`                                      | 执行耗时                                                                  |
| `execution_count`                           | `int = 0`                                      | 累计执行次数                                                                |
| `accumulated_usage` / `accumulated_metrics` | Strands 用量/指标                                  | 节点累计指标                                                                |
| `interrupts`                                | `list[Interrupt] = []`                         | 节点中断；字段见[中断结构](../protocols/rest-api.md)                              |

## 使用边界

条件应快速且无副作用；需要网络查询时先安排执行节点，再在条件中判断其结果。边上的参数与扩展资源实例不同；`graph_nodes` 选项值为节点 ID，不是 Agent ID。

[Graph 条件教程](../../documentation/extensions/graph-conditions.md)
