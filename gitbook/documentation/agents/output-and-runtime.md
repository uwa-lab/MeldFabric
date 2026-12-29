---
description: 设置结构化结果、重试和初始状态。
---

# 结构化输出与运行行为

* **结构化输出**：启用后提供根类型为对象的 JSON Schema、输出名称、可选说明和额外引导 Prompt。结果单独出现在 `structured_output` 或流式最终结果的 `structuredOutput` 中。
* **模型重试**：默认开启，默认最大尝试 6 次、初始等待 4 秒、最大等待 128 秒；可以调整或关闭。它与模型客户端 `max_retries` 是不同设置。
* **初始状态**：给 Agent 一个 JSON 对象，供执行过程和自定义代码使用，不是自动附加到每条用户消息的文本。
* **后台任务**：启用 Strands 的后台任务能力，不等于提供任意业务定时任务调度器。

结构化输出 Schema 示例：

```json
{
  "type": "object",
  "properties": {
    "summary": {"type": "string", "description": "结论摘要"},
    "confidence": {"type": "number", "minimum": 0, "maximum": 1}
  },
  "required": ["summary", "confidence"],
  "additionalProperties": false
}
```

Schema 应自包含，可以使用本地 `$ref`，不支持依赖远程 URL 的 Schema 引用。结构化输出仍依赖所选模型和协议具备相应能力。

{% hint style="info" %}
结构化结果读取位置：REST 为 `structured_output`；AG-UI 最终结果为 `structuredOutput`。不要仅从自然语言回复中猜测 JSON 结果。
{% endhint %}

[REST 调用](../integration/rest.md) · [AG-UI 事件处理](../integration/ag-ui.md)
