---
description: 默认身份来源、自定义 resolve 签名、UserIdentity 与 JWT 参数。
---

# 身份解析 API

## 默认解析与来源优先级

| 协议    | 候选用户声明                                                         |
| ----- | -------------------------------------------------------------- |
| REST  | 非空 X-User-ID → body.user\_id                                   |
| AG-UI | 非空 X-User-ID → forwardedProps.userId → forwardedProps.user\_id |
| 取消接口  | X-User-ID；自定义解析器也可从请求验证身份                                      |
| A2A   | 使用 A2A Key 与 context 的组织方式，不采用上面用户 Header 语义                   |

`ClaimedIdentityResolver` 信任上游声明，要求去空白后非空，返回稳定 user\_id。它不实现终端用户登录验证。

## 自定义 IdentityResolver

```python
from typing import Any
from meldfabric import UserIdentity
from meldfabric.errors import IdentityResolutionError

class GatewayIdentityResolver:
    async def resolve(self, request: Any, *, claimed_user_id: str | None) -> UserIdentity:
        # 仅适用于受信网关：网关验证用户，并覆盖该 Header。
        user_id = request.headers.get("X-Authenticated-User")
        if not user_id:
            raise IdentityResolutionError("An authenticated user is required")
        return UserIdentity(user_id=user_id, attributes={
            "tenant_id": request.headers.get("X-Tenant-ID", "default"),
        })

def create_resolver():
    return GatewayIdentityResolver()
```

| 参数 / 返回           | 类型                          | 含义                                                         |
| ----------------- | --------------------------- | ---------------------------------------------------------- |
| `request`         | HTTP Request 对象             | 可读取 Header 等验证输入                                           |
| `claimed_user_id` | `str \| None`，仅关键字          | 按字段定义得到的声明；由解析器决定是否信任/核对                                   |
| 返回 `UserIdentity` | 数据类                         | `user_id: str`，`attributes: dict[str, Any] \| None = None` |
| 失败                | 抛 `IdentityResolutionError` | 结束身份解析                                                     |

配置方式：`AgentKit(identity_resolver=对象)` 或 `AgentKit(identity_resolver_path="my_identity:create_resolver")`，二选一。路径可指向实例或零参数类/工厂；多 Worker 优先可导入路径。把上例保存为 `my_identity.py` 即可使用该路径。

## JWTIdentityResolver

导入：`from meldfabric.identity import JWTIdentityResolver`。

| 参数              | 类型 / 默认                                 | 含义                    |
| --------------- | --------------------------------------- | --------------------- |
| `key`           | `str`，必填                                | JWT 验证 Key，RS256 常用公钥 |
| `algorithms`    | `tuple[str, ...] = ("RS256",)`          | 允许算法                  |
| `subject_claim` | `str = "sub"`                           | 用户 ID claim，必须存在      |
| `audience`      | `str \| tuple[str, ...] \| None = None` | 期望 audience           |
| `issuer`        | `str \| None = None`                    | 期望 issuer             |
| `token_header`  | `str = "X-Identity-Token"`              | 用户 Token Header       |
| `token_scheme`  | `str = "Bearer"`                        | 前缀；空字符串表示不要求 scheme   |

`from_environment(key_env: str, **kwargs)` 从指定环境变量读取 key，再使用上述其他参数；环境变量未设置时抛配置错误。

## JWT 调用与校验结果

```http
Authorization: Bearer <agent-api-key>
X-Identity-Token: Bearer <user-jwt>
```

JWT 验证签名、算法及已配置 issuer/audience，要求 subject\_claim 为非空字符串或整数，并转换成字符串 user\_id。完整已验证 claims 保存到 attributes。若同时存在 claimed\_user\_id，去空白后必须与验证出的用户 ID 一致。

[身份接入教程](../../documentation/integration/identity.md) · [扩展如何读取身份](../contexts.md)
