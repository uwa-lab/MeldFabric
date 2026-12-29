---
description: 根据当前应用 OpenAPI 生成的 HTTP 接口。
---

# HTTP API

HTTP 操作页由当前 FastAPI 应用导出的 OpenAPI 生成，覆盖推理、管理、资源、调试与健康检查。默认管理前缀为 `/admin`，自定义部署应替换为实际路径。

## 认证

| 接口              | 凭据                    |
| --------------- | --------------------- |
| 管理 API          | 管理员 Key               |
| REST、AG-UI、运行取消 | Agent API Key 及适用用户身份 |
| A2A             | A2A Key               |

## 管理操作

| 任务                 | 请求示例与返回值                                      |
| ------------------ | --------------------------------------------- |
| 保存配置、预览端点和 Key 的变化 | [程序化管理配置](../management-api.md)               |
| 批量添加模型或 Skill      | [模型与 Skill 导入 API](../resource-import-api.md) |
| 在工作空间间迁移资源         | [配置导出与导入 API](../transfer-api.md)             |
| 还原配置与授权            | [配置备份与恢复 API](../backup-api.md)               |

## 关联数据模型

部分运行结果在自动 Schema 中表现为通用对象，详细定义如下：

* [REST 执行结果、中断与错误](../protocols/rest-api.md)
* [AG-UI 请求、恢复与取消](../protocols/ag-ui-api.md)
* [AG-UI 输出事件](../protocols/ag-ui-events.md)
* [消息与媒体内容](../protocols/messages-api.md)

A2A 由独立挂载的协议应用处理，JSON-RPC 结构见 [A2A 参考](../protocols/a2a-api.md)。
