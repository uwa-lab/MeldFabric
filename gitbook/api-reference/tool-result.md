---
description: 普通结果、ToolResult 字段及原生工具结果的区别。
---

# 工具返回值与 ToolResult

工具返回值先按类型注解校验，再转换为 JSON 兼容数据。文本或对象通常进入模型上下文，供模型组织最终回复。

## 返回形式

| 返回方式                        | 何时使用              | 处理                  |
| --------------------------- | ----------------- | ------------------- |
| `str`、JSON 兼容值或 Pydantic 对象 | 普通业务查询            | 按返回注解校验、序列化并交给模型    |
| `meldfabric.ToolResult`     | 统一组织内容与附加数据       | 三个字段一起序列化，不存在默认私有字段 |
| 含 `status` 和 `content` 的字典  | 原生 Strands 工具结果适配 | 高级约定，普通工具避免无意使用同名结构 |

## ToolResult

```python
from meldfabric import ToolResult, register

@register.tool(id="reference.tools.summary", description="生成摘要文件内容。")
def make_summary(topic: str) -> ToolResult:
    return ToolResult(
        content=f"已整理主题：{topic}",
        artifact={"filename": "summary.md", "text": f"# {topic}"},
        metadata={"format": "markdown"},
    )
```

| 字段         | 类型 / 默认                                             | 含义        |
| ---------- | --------------------------------------------------- | --------- |
| `content`  | `str \| dict[str, Any] \| list[Any] \| None = None` | 主内容       |
| `artifact` | `dict[str, Any] \| None = None`                     | 业务自定义产物描述 |
| `metadata` | `dict[str, Any]`，默认新空字典                             | 业务附加数据    |

`artifact` 不自动上传文件；`metadata` 不会隐藏于模型之外。不要放密钥或不可交给模型的数据。

## NativeToolResult

事件 `AfterToolCallEvent.result` 是原生 `{"toolUseId":str,"status":"success"|"error","content":[...]}`，不是上面三个字段的 ToolResult。其内容块可为文本或 JSON 等，见[事件嵌套类型](events.md)。

## 错误与验证

| 情况                          | 结果                    |
| --------------------------- | --------------------- |
| 返回值与注解不兼容                   | `TOOL_RESULT_INVALID` |
| 含 NaN/Infinity 或无法 JSON 序列化 | `TOOL_RESULT_INVALID` |
| 返回声明的 Pydantic 模型           | 序列化为 JSON 对象          |

[工具类型规则](decorators/tool-api.md) · [开发 Tool](../documentation/extensions/tools.md)
