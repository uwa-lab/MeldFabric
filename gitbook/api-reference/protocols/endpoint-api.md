---
description: 端点配置、生成 Key 的请求/返回以及状态管理字段。
---

# 端点与 Key API

## 端点配置

| 字段            | 类型 / 默认                                | 约束与用途                                     |
| ------------- | -------------------------------------- | ----------------------------------------- |
| `id`          | string，服务生成                            | 配置资源 ID                                   |
| `name`        | string                                 | 端点名称                                      |
| `description` | string，默认空                             | 管理用途备注                                    |
| `enabled`     | boolean，默认 true                        | 是否启用                                      |
| `target_type` | `"agent" \| "orchestration" = "agent"` | 执行目标类别                                    |
| `target_ref`  | string，必填                              | 对应 Agent 或编排 ID                           |
| `protocols`   | 字符串数组，默认 `["rest","ag_ui"]`            | 非空且不重复；允许 rest、ag\_ui、a2a；a2a 要求 agent 目标 |

管理端点创建/更新使用 `{"resource":{...},"expected_generation":...,"expected_catalog_digest":"..."}`，详见[程序化管理配置](../management-api.md)。保存后还需应用才进入运行配置。

## 生成 Key

`POST /admin/endpoints/{endpoint_id}/keys`，管理员认证；管理路径可按部署替换。

| 请求字段         | 类型 / 默认                                        | 含义                                                                  |
| ------------ | ---------------------------------------------- | ------------------------------------------------------------------- |
| `kind`       | `"agent_api" \| "remote_access" = "agent_api"` | Agent API Key / A2A Key                                             |
| `scopes`     | `string[] \| null = null`                      | 空或未给时按 kind 默认；agent\_api 为 invoke，remote\_access 为 discover、invoke |
| `expires_at` | ISO datetime 字符串 / null                        | 到期时间，默认无到期时间                                                        |

```json
{"kind":"agent_api","scopes":["invoke"],"expires_at":null}
```

## 生成结果

```json
{
  "id":"key_example","value":"<one-time-full-key>","prefix":"<display-prefix>",
  "endpoint_id":"endpoint_example","kind":"agent_api","scopes":["invoke"],
  "connections":[{"protocol":"rest","url":"http://127.0.0.1:8000/api/endpoints/endpoint_example/runs","published":true}]
}
```

| 字段            | JSON 类型                     | 含义                         |
| ------------- | --------------------------- | -------------------------- |
| `id`          | string                      | Key 记录 ID，用于状态管理           |
| `value`       | string                      | 完整 Key，仅生成时返回；调用使用它，不使用 id |
| `prefix`      | string                      | 展示前缀，不可当完整 Key             |
| `endpoint_id` | string                      | 绑定端点                       |
| `kind`        | agent\_api / remote\_access | Key 类别                     |
| `scopes`      | string\[]                   | 授权范围                       |
| `connections` | Connection\[]               | 连接信息，相应条目                  |

| Connection 字段    | 类型                  | 含义              |
| ---------------- | ------------------- | --------------- |
| `protocol`       | rest / ag\_ui / a2a | 调用协议            |
| `url`            | string              | 实际调用地址          |
| `published`      | boolean             | 该协议是否已进入启用的运行端点 |
| `agent_card_url` | string，仅 A2A        | Card 发现地址       |

## 列表与状态

| 路由                                        | 请求 / 返回                                                          |
| ----------------------------------------- | ---------------------------------------------------------------- |
| `GET /admin/endpoints/{endpoint_id}/keys` | 默认 active；`include_inactive=true` 请求全部状态                         |
| `PATCH /admin/keys/{key_id}`              | body 为 `{"status":"active"\|"disabled"\|"revoked"}`；返回 id、status |

列表为 `{"items":[...]}`。每项有 `id, prefix, kind, scopes, status`，以及 ISO datetime `created_at`、可空 `expires_at` / `last_used_at`，不返回完整 Key。到期时间仍独立于状态检查。

[端点发布教程](../../documentation/integration/endpoints.md) · [HTTP 自动参考](../http/)
