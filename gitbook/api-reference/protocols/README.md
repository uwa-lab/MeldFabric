---
description: REST、AG-UI 与 A2A 协议模型的参考入口。
---

# 协议与字段约定

MeldFabric 提供 REST、AG-UI 和 A2A 三类服务接口。各协议使用独立的请求与返回结构。

## 协议对照

| 项目    | REST          | AG-UI         | A2A 0.3         |
| ----- | ------------- | ------------- | --------------- |
| 请求    | HTTP JSON     | HTTP JSON     | JSON-RPC        |
| 响应    | 完整 JSON       | SSE           | JSON 或 SSE      |
| 凭据    | Agent API Key | Agent API Key | A2A Key         |
| 会话    | thread\_id    | threadId      | contextId       |
| 运行或任务 | 服务生成 run\_id  | 客户端提供 runId   | Task ID         |
| 交互恢复  | 无恢复字段         | resume        | DataPart 中的中断回答 |

## 请求与返回

| 参考                              | 定义                                   |
| ------------------------------- | ------------------------------------ |
| [REST 推理](rest-api.md)          | InvokeRequest、执行结果、中断和错误             |
| [Message 与内容块](messages-api.md) | REST、AG-UI 共用的消息输入结构                 |
| [AG-UI 请求](ag-ui-api.md)        | 运行输入、恢复条目和取消接口                       |
| [AG-UI 事件](ag-ui-events.md)     | 流式输出的事件定义                            |
| [A2A](a2a-api.md)               | Agent Card、JSON-RPC、Message、Task 和事件 |

## 配置与认证

| 参考                              | 定义                     |
| ------------------------------- | ---------------------- |
| [端点与 Key](endpoint-api.md)      | 发布配置、凭据签发和状态           |
| [身份解析](identity-api.md)         | 用户声明、Resolver 与 JWT 配置 |
| [远程 Agent](remote-agent-api.md) | 出站连接、认证和委派策略           |

各协议保留真实字段名，例如 thread\_id 与 threadId、structured\_output 与 structuredOutput。业务接入流程见[发布与业务接入](../../documentation/integration/)。

{% content-ref url="errors-api.md" %}
[errors-api.md](errors-api.md)
{% endcontent-ref %}

{% content-ref url="database-api.md" %}
[database-api.md](database-api.md)
{% endcontent-ref %}
