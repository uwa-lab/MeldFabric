---
description: 读取配置编号与能力摘要，再进行校验、修改和应用。
---

# 程序化管理配置

默认前缀为 `/admin`。自定义管理路径时替换前缀。请求头使用 `Authorization: Bearer <admin-key>` 或 `X-Admin-Key: <admin-key>`。以下写入示例使用 JSON。

## 常用接口

| 接口                                              | 用途                                    |
| ----------------------------------------------- | ------------------------------------- |
| `GET /admin/overview`                           | 工作空间概览和运行摘要                           |
| `GET /admin/config`                             | 最新保存的配置，可能尚未应用                        |
| `GET /admin/config-schema`                      | 配置 Schema                             |
| `PATCH /admin/config`                           | 修改配置                                  |
| `POST /admin/config/preview`                    | 校验配置修改预览                              |
| `GET /admin/runtime/config-status`              | 最新/运行编号、应用状态和能力目录摘要                   |
| `GET /admin/runtime/apply-impact`               | 预览应用对端点与 Key 的影响                      |
| `POST /admin/runtime/apply`                     | 应用最新配置                                |
| `POST /admin/config/rebuild-draft`              | 从当前生效配置创建新草稿                          |
| `GET /admin/runtime/reconciliation`             | 资源失效与变动预警                             |
| `GET /admin/runtime/capabilities`               | 内置能力、代码注册目录及表单 Schema                 |
| `GET/POST /admin/agents`                        | Agent 列表/创建                           |
| `PUT/DELETE /admin/agents/{id}`                 | Agent 更新/删除                           |
| `GET/POST /admin/orchestrations`                | 编排列表/创建                               |
| `PUT/DELETE /admin/orchestrations/{id}`         | 编排更新/删除                               |
| `GET/POST /admin/endpoints`                     | 端点列表/创建                               |
| `PUT/DELETE /admin/endpoints/{id}`              | 端点更新/删除                               |
| `GET/POST /admin/resources/{collection}`        | 资源列表/创建                               |
| `PUT/DELETE /admin/resources/{collection}/{id}` | 资源更新/删除，工具另有专用接口                      |
| `PATCH /admin/resources/tools/{id}`             | 工具自定义描述和启用设置                          |
| `POST /admin/endpoints/{id}/keys`               | 生成端点访问 Key                            |
| `GET /admin/endpoints/{id}/keys`                | Key 列表；`include_inactive=true` 包括非激活项 |
| `PATCH /admin/keys/{id}`                        | 修改 Key 状态                             |
| `GET/PATCH /admin/system/startup-settings`      | 查询/保存 HTTP 启动设置                       |
| `PUT /admin/security/admin-key`                 | 修改管理员 Key                             |
| `POST /admin/runtime/management/disable`        | 关闭本次启动的管理能力                           |

## 保存修改

资源 collection 为 `databases`、`model_providers`、`models`、`tools`、`mcp_servers`、`skill_sources`、`plugins`、`hooks`、`interventions`、`remote_agents`。通用资源路由中的下划线名，与部分专用测试路由的连字符名不同，请按 OpenAPI 调用。

创建和更新实体时，`resource` 按资源类型填写。下例展示请求外层结构。

```json
{
  "resource": {"name": "example", "description": "..."},
  "expected_generation": 12,
  "expected_catalog_digest": "<digest-from-runtime-config-status>"
}
```

创建时不需要手填资源 ID。`expected_catalog_digest` 必填，使用接口返回的实际摘要；它不是密码。更新前读取最新配置编号，遇到并发冲突重新读取后处理。

## 应用更新

### 1. 读取版本

`GET /admin/runtime/config-status` 返回以下状态。

| 字段                                      | 用法                                       |
| --------------------------------------- | ---------------------------------------- |
| `latest_generation`                     | 最新配置编号，写入时作为 `expected_generation`       |
| `active_generation`、`local_generation`  | 已发布的运行编号、当前实例加载的编号                       |
| `code_catalog_digest`                   | 当前代码目录摘要，写入时作为 `expected_catalog_digest` |
| `has_unapplied_changes`、`fully_applied` | 是否有未应用修改、各实例是否已同步                        |
| `catalog_consistent`                    | 已就绪实例的注册项是否一致                            |
| `instances`                             | 实例状态数组，用于检查配置编号与同步进度                     |
| `draft_error`                           | 无错误时为 null，否则含 `code` 和 `message`        |

### 2. 预览影响

```http
GET /admin/runtime/apply-impact?expected_generation=13
Authorization: Bearer <admin-key>
```

以下示例将端点从旧客服切换到新客服，保留两个访问 Key。

```json
{
  "added": 0, "retained": 1, "retained_keys": 2,
  "removed": [],
  "changed": [{
    "id": "endpoint_support", "name": "客服", "keys": 2,
    "before_id": "agent_a", "before": "旧客服",
    "after_id": "agent_b", "after": "新客服"
  }],
  "confirmation": "<confirmation>"
}
```

`added`、`retained` 和 `retained_keys` 是新增端点、保留端点和保留 Key 的数量。`removed` 中每项包含 `id`、`name`、`keys`，对应 Key 在应用后撤销。`changed` 列出执行目标变化的端点。

### 3. 确认并应用

`POST /admin/runtime/apply` 使用同一版本的编号和摘要。`confirmation` 取预览返回的字符串；预览返回 null 时可省略。

```json
{
  "expected_generation": 13,
  "expected_catalog_digest": "<code_catalog_digest>",
  "confirmation": "<confirmation>"
}
```

成功返回更新后的配置状态。遇到版本或确认冲突时，重新读取状态并预览，核实变化后再提交。

## 重建无法读取的草稿

`POST /admin/config/rebuild-draft` 从运行配置创建新草稿。返回新配置对象，核对后再应用。

```json
{
  "confirm": true,
  "expected_generation": 13,
  "expected_catalog_digest": "<code_catalog_digest>"
}
```

HTTP 启动设置使用独立的 `expected_revision`，修改后需重启。

## 双数据库与配置版本

当前 WorkspaceConfig.schema\_version 为 "9"，default\_database\_ref 指向唯一启用的默认 Agent 存储引用，初始值为 db\_default。默认资源使用部署级 agent\_db，不能在配置中填写其 URL、options 或 database\_secret\_ref。

Agent 创建/更新可在 session\_manager、memory\_manager 中分别提交 database\_url；服务转换为内部数据库引用并加密保存 URL。底层数据库资源和完整配置读取不会返回已保存的明文 URL。连接测试、响应结构和字段见[数据库配置 API](protocols/database-api.md)。

## 相关接口

{% content-ref url="resource-import-api.md" %}
[resource-import-api.md](resource-import-api.md)
{% endcontent-ref %}

{% content-ref url="transfer-api.md" %}
[transfer-api.md](transfer-api.md)
{% endcontent-ref %}

{% content-ref url="backup-api.md" %}
[backup-api.md](backup-api.md)
{% endcontent-ref %}

{% content-ref url="http/" %}
[http](http/)
{% endcontent-ref %}

{% content-ref url="protocols/errors-api.md" %}
[errors-api.md](protocols/errors-api.md)
{% endcontent-ref %}
