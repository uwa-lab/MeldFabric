---
description: 读取配置编号与能力摘要，再进行校验、修改和应用。
---

# 程序化管理配置

通常通过**管理后台**配置即可，不必自己编排管理 API。需要自动化时，以服务自身 `/docs`、`/openapi.json` 为字段和完整路由的权威参考。

默认管理前缀为 `/admin`；设置了自定义路径后，将下面路径前缀对应替换。

主要接口分组：

| 接口                                               | 用途                                    |
| ------------------------------------------------ | ------------------------------------- |
| `GET /admin/overview`                            | 工作空间概览和运行摘要                           |
| `GET /admin/config`                              | 最新有效配置                                |
| `GET /admin/config-schema`                       | 配置 Schema                             |
| `PATCH /admin/config`                            | 修改配置                                  |
| `POST /admin/config/preview`                     | 校验配置修改预览                              |
| `GET /admin/runtime/config-status`               | 最新/运行编号、应用状态和能力目录摘要                   |
| `POST /admin/runtime/apply`                      | 应用最新配置                                |
| `GET /admin/runtime/reconciliation`              | 资源失效与变动预警                             |
| `GET /admin/runtime/capabilities`                | 内置能力、代码注册目录及表单 Schema                 |
| `GET/POST /admin/agents`                         | Agent 列表/创建                           |
| `PUT/DELETE /admin/agents/{id}`                  | Agent 更新/删除                           |
| `GET/POST /admin/orchestrations`                 | 编排列表/创建                               |
| `PUT/DELETE /admin/orchestrations/{id}`          | 编排更新/删除                               |
| `GET/POST /admin/endpoints`                      | 端点列表/创建                               |
| `PUT/DELETE /admin/endpoints/{id}`               | 端点更新/删除                               |
| `GET/POST /admin/resources/{collection}`         | 资源列表/创建                               |
| `PUT/DELETE /admin/resources/{collection}/{id}`  | 资源更新/删除，工具另有专用接口                      |
| `PATCH /admin/resources/tools/{id}`              | 工具自定义描述和启用设置                          |
| `POST /admin/endpoints/{id}/keys`                | 生成端点访问 Key                            |
| `GET /admin/endpoints/{id}/keys`                 | Key 列表；`include_inactive=true` 包括非激活项 |
| `PATCH /admin/keys/{id}`                         | 修改 Key 状态                             |
| `GET/POST /admin/config/snapshots`               | 列出/创建快照                               |
| `POST /admin/config/snapshots/{version}/restore` | 恢复快照为最新配置                             |
| `DELETE /admin/config/snapshots/{version}`       | 删除快照                                  |
| `GET/PATCH /admin/system/startup-settings`       | 查询/保存 HTTP 启动设置                       |
| `PUT /admin/security/admin-key`                  | 修改管理员 Key                             |
| `POST /admin/system/backups`                     | 创建完整系统库备份                             |
| `POST /admin/runtime/management/disable`         | 关闭本次启动的管理能力                           |

资源 collection 为 `databases`、`model_providers`、`models`、`tools`、`mcp_servers`、`skill_sources`、`plugins`、`hooks`、`interventions`、`remote_agents`。通用资源路由中的下划线名，与部分专用测试路由的连字符名不同，请按 OpenAPI 调用。

创建和更新实体通常提交：

```json
{
  "resource": {"name": "example", "description": "..."},
  "expected_generation": 12,
  "expected_catalog_digest": "<digest-from-runtime-config-status>"
}
```

创建时不需要手填资源 ID。`expected_catalog_digest` 必填，使用接口返回的实际摘要；它不是密码。更新前读取最新配置编号，遇到并发冲突重新读取后处理。

应用请求：

```json
{
  "expected_generation": 13,
  "expected_catalog_digest": "<digest-from-runtime-config-status>"
}
```

HTTP 启动设置使用独立的 `expected_revision`，不能拿配置编号代替。密钥写入、模型发现/测试、MCP 测试、Skill 扫描、远程发现、引用查看和在线调试也有专用管理接口，见 OpenAPI；不要绕过这些接口直接修改系统库表。

{% hint style="info" %}
以下自动生成的 HTTP 参考展示默认 `/admin` 前缀。使用自定义管理路径时，需以对应路径替换。字段权威来源是运行版本的 `/openapi.json`。
{% endhint %}

{% content-ref url="http/" %}
[http](http/)
{% endcontent-ref %}

{% content-ref url="protocols/errors-api.md" %}
[errors-api.md](protocols/errors-api.md)
{% endcontent-ref %}

## 双数据库与配置版本

当前 WorkspaceConfig.schema\_version 为 "9"，default\_database\_ref 指向唯一启用的默认 Agent 存储引用，初始值为 db\_default。默认资源使用部署级 agent\_db，不能在配置中填写其 URL、options 或 database\_secret\_ref。

Agent 创建/更新可在 session\_manager、memory\_manager 中分别提交 database\_url；服务转换为内部数据库引用并加密保存 URL。底层数据库资源和完整配置读取不会返回已保存的明文 URL。连接测试、响应结构和字段见[数据库配置 API](protocols/database-api.md)。
