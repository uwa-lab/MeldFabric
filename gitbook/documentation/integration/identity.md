---
description: 将业务用户认证结果用于 Agent 执行和会话隔离。
---

# 接入用户身份与隔离会话

MeldFabric 使用身份解析器确定请求对应的业务用户，业务系统仍负责终端用户注册和租户管理。

| 信息     | 职责         |
| ------ | ---------- |
| 端点 Key | 授权访问哪个服务端点 |
| 用户身份   | 确定对话与持久化范围 |

| 认证方式   | 适用部署           |
| ------ | -------------- |
| 上游认证   | 业务后端或受信网关已验证用户 |
| JWT 认证 | 由服务验证用户 Token  |
| 自定义认证  | 接入自有验证流程或身份系统  |

## 上游认证

默认解析器信任调用方声明的用户 ID，适用于由业务后端或受信网关转发请求的部署：

```http
Authorization: Bearer <agent-api-key>
X-User-ID: user-001
```

上游应先验证用户并提供稳定标识。REST 还支持请求体中的用户声明，AG-UI 支持转发属性中的用户声明；默认来源优先级见[身份解析 API](../../api-reference/protocols/identity-api.md)。

## JWT 认证

配置 `JWTIdentityResolver` 后，服务验证用户 Token，并从指定 claim 得到用户标识：

```python
from meldfabric import AgentKit
from meldfabric.identity import JWTIdentityResolver

resolver = JWTIdentityResolver.from_environment(
    "MY_JWT_VERIFY_KEY",
    algorithms=("RS256",),
    issuer="https://identity.example.com",
    audience="my-agent-service",
)
kit = AgentKit(identity_resolver=resolver)
```

示例从环境变量读取验证公钥。调用方将用户 JWT 放在独立身份 Header 中，避免与端点 Key 共用 Authorization：

```http
Authorization: Bearer <agent-api-key>
X-Identity-Token: Bearer <user-jwt>
```

默认使用已验证 JWT 的 `sub` 作为用户标识；若请求还声明了用户 ID，则必须与验证结果一致。

## 自定义认证

自定义解析器实现异步身份解析方法，验证请求后返回用户身份，也可以携带租户等已验证属性。扩展通过上下文读取这些属性，不能将模型提供的参数视为可信身份。

多 Worker 部署建议通过可导入路径提供解析器或零参数工厂。接口签名和完整示例见[身份解析 API](../../api-reference/protocols/identity-api.md)。

## 会话隔离

| 标识约定               | 隔离效果         |
| ------------------ | ------------ |
| 使用稳定用户 ID，不使用可变展示名 | 同一用户持续对应同一身份 |
| 同一用户使用多个会话 ID      | 区分该用户的多段对话   |
| 不同用户使用相同会话 ID      | 仍按各自用户范围隔离   |
| 续聊保持用户与会话 ID       | 恢复对应对话       |

A2A 按访问 Key 与服务 context 组织任务，不采用 REST、AG-UI 用户 Header 语义。

## API 参考

{% content-ref url="../../api-reference/protocols/identity-api.md" %}
[identity-api.md](../../api-reference/protocols/identity-api.md)
{% endcontent-ref %}
