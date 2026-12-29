---
description: MeldFabric 的公开 Python 接口与服务协议参考。
---

# API 参考

本章按公开接口和协议对象组织。概念及操作说明位于 [Documentation](../documentation/)；本章定义签名、参数、字段、返回值与约束。

## Python 接口

| 参考                                         | 内容                      |
| ------------------------------------------ | ----------------------- |
| [AgentKit](agentkit.md)                    | 初始化、HTTP 服务、向量与重排调用     |
| [注册接口](decorators/)                        | 顶层装饰器、成员标记及公共参数         |
| [扩展上下文](contexts.md)                       | 配置、身份、运行信息与 PluginAgent |
| [生命周期事件](events.md)                        | Event 字段及原生消息、工具结果等关联类型 |
| [Intervention 动作](intervention-actions.md) | 动作参数与执行语义               |
| [ToolResult](tool-result.md)               | 工具结果与附加数据               |

调用 Agent 或编排时使用 REST、AG-UI 或 A2A。向量和重排模型可在 Python 中直接调用。

## 服务协议

| 参考                                         | 内容                        |
| ------------------------------------------ | ------------------------- |
| [协议导航](protocols/)                         | REST、AG-UI、A2A 的数据模型和认证入口 |
| [HTTP API](http/)                          | 根据应用 OpenAPI 生成的 HTTP 操作  |
| [程序化管理](management-api.md)                 | 配置校验、并发控制和应用流程            |
| [模型与 Skill 导入 API](resource-import-api.md) | 批量注册模型、上传或选择技能            |
| [配置导出与导入 API](transfer-api.md)             | 选择版本、迁移资源、处理冲突            |
| [配置备份与恢复 API](backup-api.md)               | 创建备份、预览与确认恢复              |

接口定义以当前运行版本为准。外部消息、原生生命周期事件与流式事件分别属于不同模型，不应混用字段名称或返回结构。

{% content-ref url="protocols/errors-api.md" %}
[errors-api.md](protocols/errors-api.md)
{% endcontent-ref %}
