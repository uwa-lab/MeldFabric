---
description: 远程连接、认证、挂载会话与交互策略的准确字段和默认值。
---

# 远程 Agent 配置参考

## 远程资源

| 字段                      | 类型 / 默认                 | 含义                         |
| ----------------------- | ----------------------- | -------------------------- |
| `name`                  | string，必填               | 本地名称                       |
| `description`           | string，默认空              | 模型可见的委派说明                  |
| `base_url`              | string，必填               | 远程服务或 Card 发现地址            |
| `auth`                  | RemoteAgentAuth，默认 auto | 相应条目                       |
| `timeout_seconds`       | number = 60，必须 >0       | 远程调用超时                     |
| `credential_secret_ref` | string / null           | 系统保存的凭据引用；**管理后台**单独提交完整凭据 |
| `id / enabled`          | string / boolean        | 服务生成的资源 ID / 默认启用          |

## RemoteAgentAuth

| 字段            | 类型 / 默认                                                          | 用途                    |
| ------------- | ---------------------------------------------------------------- | --------------------- |
| `kind`        | `"auto" \| "none" \| "bearer" \| "api_key" \| "oauth2" = "auto"` | 认证方案                  |
| `header_name` | string / null                                                    | api\_key 的 Header 名   |
| `client_id`   | string / null                                                    | OAuth Client ID       |
| `token_url`   | string / null                                                    | OAuth HTTPS Token URL |
| `scopes`      | string\[]，默认空                                                    | OAuth scopes          |

| kind     | 凭据内容与要求                                  |
| -------- | ---------------------------------------- |
| none     | 不发送凭据                                    |
| bearer   | 凭据作为 Bearer Token                        |
| api\_key | 凭据发送到 header\_name                       |
| oauth2   | 凭据作为 Client Secret，使用 Client Credentials |
| auto     | 按 Card 选择支持的认证方案；复杂情况手动确认                |

携带凭据时 Card 与调用地址要求同源。未覆盖任意 Cookie/Query Key/Basic 或 OAuth 用户交互认证。

## 作为工具挂载：RemoteToolBinding

| 字段                   | 类型 / 默认                                                             | 用途         |
| -------------------- | ------------------------------------------------------------------- | ---------- |
| `id`                 | string，自动生成                                                         | 挂载 ID      |
| `enabled`            | boolean = true                                                      | 启用挂载       |
| `remote_agent_ref`   | string，必填                                                           | 远程资源 ID    |
| `session_policy`     | `per_call \| parent_thread \| per_user = parent_thread`             | 远程会话复用策略   |
| `interaction_policy` | `fail \| bubble_to_parent \| parent_auto_answer = bubble_to_parent` | 远程需要交互时的处理 |

| 会话值            | 映射范围                 |
| -------------- | -------------------- |
| parent\_thread | 同一父用户/会话复用远程 context |
| per\_user      | 同一用户跨父会话复用           |
| per\_call      | 每次新建，必须搭配 fail       |

| 交互值                  | 效果               |
| -------------------- | ---------------- |
| fail                 | 报告不能处理远程交互       |
| bubble\_to\_parent   | 传递交互给父客户端回答      |
| parent\_auto\_answer | 父 Agent 尝试回答远程问题 |

映射保存在系统数据库。Graph 远程节点按单次调用，不使用这些工具挂载策略，不支持远程交互恢复。拓扑展示本地已知直接关系，不递归发现远端下游。

## 程序化发现

| 路由                                                           | 用途                 |
| ------------------------------------------------------------ | ------------------ |
| `POST /admin/resources/remote-agents/discover`               | 按临时输入发现            |
| `POST /admin/resources/remote-agents/{resource_id}/discover` | 按已保存资源发现，无需相应条目请求体 |

临时发现请求：

| 字段                | JSON 类型 / 默认            | 说明                      |
| ----------------- | ----------------------- | ----------------------- |
| `base_url`        | 非空 string，必填            | 服务或 Card URL            |
| `credential`      | string / null = null    | 本次发现凭据；资源匹配且未提供时可复用已存凭据 |
| `auth`            | RemoteAgentAuth，默认 auto | 见上方认证定义                 |
| `resource_id`     | string / null = null    | 可选已存资源 ID，供匹配凭据使用       |
| `timeout_seconds` | number = 60，>0          | 本次发现超时                  |

响应为 RemoteAgentDescriptor：

| 字段                   | JSON 类型            | 说明           |
| -------------------- | ------------------ | ------------ |
| `name / description` | string             | 远端能力名称和说明    |
| `url`                | string             | Card 解析的调用地址 |
| `protocol_version`   | string             | 远端协议版本       |
| `streaming`          | boolean            | 是否声明流式能力     |
| `auth_options`       | RemoteAgentAuth\[] | 已识别的可选认证方案   |

不要将完整 credential 写进资源说明。

[**管理后台**接入教程](../../documentation/integration/remote-agents.md) · [HTTP 自动参考](../http/)
