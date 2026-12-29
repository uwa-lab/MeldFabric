---
description: 执行动作的构造参数与适用约束。
---

# Intervention 动作

动作从 `meldfabric.interventions` 导入。各拦截点允许的动作见 [Intervention API](decorators/intervention-api.md)。

## Proceed

```
Proceed(reason=None)
```

允许当前操作继续。

| 参数     | 类型         | 默认值  | 说明             |
| ------ | ---------- | ---- | -------------- |
| reason | str 或 None | None | 调试或记录信息，不展示给模型 |

## Deny

```
Deny(reason="")
```

阻止当前操作，并使用 reason 作为取消信息。

| 参数     | 类型  | 默认值  | 说明         |
| ------ | --- | ---- | ---------- |
| reason | str | 空字符串 | 提供给模型的拒绝原因 |

## Guide

```
Guide(feedback="", reason=None)
```

向模型提供纠正反馈。行为取决于拦截位置：调用或工具执行前取消当前操作并反馈；模型调用前插入反馈；模型调用后丢弃当前响应并重试。

| 参数       | 类型         | 默认值  | 说明        |
| -------- | ---------- | ---- | --------- |
| feedback | str        | 空字符串 | 模型可见的纠正内容 |
| reason   | str 或 None | None | 可选原因      |

模型调用后的纠正重试不提供自动收敛保证。实现应限制纠正次数，必要时在允许拒绝的位置终止执行。

## Confirm

```
Confirm(prompt="", reason=None, response=None, evaluate=default_evaluate)
```

请求外部确认，仅支持工具调用前事件。未提供 response 时产生中断；提供预先回答时，由中断机制处理该回答。

| 参数       | 类型                             | 默认值               | 说明          |
| -------- | ------------------------------ | ----------------- | ----------- |
| prompt   | str                            | 空字符串              | 向调用方展示的确认问题 |
| reason   | str 或 None                     | None              | 可选原因        |
| response | Any                            | None              | 预先提供的回答     |
| evaluate | Callable\[\[Any], bool] 或 None | default\_evaluate | 将回答判定为批准或拒绝 |

默认判定接受布尔 True，或忽略首尾空白和大小写的字符串 y、yes；其他值不批准。客户端回答结构见[交互恢复](protocols/ag-ui-api.md)及 [A2A 参考](protocols/a2a-api.md)。

## Transform

```
Transform(apply=<no-op>, reason=None)
```

通过同步函数原地修改当前事件，后续处理器读取修改后的数据。

| 参数     | 类型                        | 默认值   | 说明        |
| ------ | ------------------------- | ----- | --------- |
| apply  | Callable\[\[Event], None] | 空操作函数 | 对事件进行原地修改 |
| reason | str 或 None                | None  | 可选原因      |

例如，以下函数规范化工具输入中的订单编号：

```python
from meldfabric.events import BeforeToolCallEvent
from meldfabric.interventions import Transform


def normalize_order_id(event: BeforeToolCallEvent) -> None:
    inputs = event.tool_use["input"]
    if isinstance(inputs, dict) and isinstance(inputs.get("order_id"), str):
        inputs["order_id"] = inputs["order_id"].strip()


normalize_action = Transform(apply=normalize_order_id)
```
