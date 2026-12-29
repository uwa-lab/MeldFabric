---
description: 创建运行配置备份，预览恢复范围并确认应用。
---

# 配置备份与恢复 API

以下请求均使用管理员 Key。`version` 是备份编号，`source_generation` 是该备份对应的运行配置编号。

## 创建备份

1. 请求 `GET /admin/config/snapshots/preview`。核对 `active_generation` 和 `summary`，保存返回的 `confirmation`。
2. 请求 `POST /admin/config/snapshots`，使用同一次预览的确认值和最新编号。

```json
{
  "confirmation": "<confirmation>",
  "expected_generation": 15,
  "label": "客服上线前",
  "note": "保留当前端点授权"
}
```

`confirmation` 为必填字符串。`expected_generation` 为可选整数，用于校验 `latest_generation`。`label` 与 `note` 均为可选字符串。

例如，运行编号为 12，最新编号为 15，则返回记录的 `source_generation` 为 **12**。

| 接口                                         | 响应                       |
| ------------------------------------------ | ------------------------ |
| `POST /admin/config/snapshots`             | 一条备份记录                   |
| `GET /admin/config/snapshots`              | `items` 为备份记录数组          |
| `DELETE /admin/config/snapshots/{version}` | `{"deleted_version": 3}` |

每条记录含 `id`、`version`、`source_generation`、`label`、`note`、`created_at`、`fingerprint` 和 `legacy`。`legacy=true` 表示仅保存配置的旧备份。

## 预览恢复影响

`GET /admin/config/snapshots/{version}` 返回备份详情及恢复预览。恢复时使用本次返回的确认值。

| 字段                                                  | 含义                                                                                    |
| --------------------------------------------------- | ------------------------------------------------------------------------------------- |
| `summary`、`version`                                 | 配置摘要、保存备份时的应用版本。路径中的备份编号取自列表                                                          |
| `active_generation`、`latest_generation`             | 当前运行和最新配置编号                                                                           |
| `legacy`、`http`、`has_admin`、`grants`                | 是否为旧备份、HTTP 设置、是否含管理员凭据、端点授权记录                                                        |
| `registration_issues`                               | 与当前代码注册项不匹配的问题数                                                                       |
| `impact.resources`、`impact.keys`                    | 资源变化及逐项授权动作。`enable` 恢复启用、`disable` 停用、`detach` 因移除端点撤销、`expired` 已过期、`revoked` 已手动撤销 |
| `impact.http_changed`、`impact.admin_changed`        | HTTP 设置、管理员凭据是否有差异                                                                    |
| `impact.workspace_changed`、`impact.runtime_changed` | 工作空间和运行设置是否有差异                                                                        |
| `confirmation`、`code_catalog_digest`                | 恢复确认值与当前代码目录摘要                                                                        |

## POST /admin/config/snapshots/{version}/restore

```json
{
  "confirm": true,
  "expected_generation": 15,
  "expected_catalog_digest": "<code_catalog_digest>",
  "confirmation": "<confirmation>",
  "snapshot_before": true,
  "restore_admin": false
}
```

* `confirm` 必须为 `true`。三个校验字段分别取自恢复预览的 `latest_generation`、`code_catalog_digest`、`confirmation`。
* `snapshot_before` 默认 `true`，恢复前备份当前运行配置。
* `restore_admin` 默认 `false`。设为 `true` 时，另传 `current_admin_key` 和 `snapshot_admin_key` 两个字符串，分别验证当前和备份时的管理员 Key。

成功响应表示配置已应用。`admin_restored` 为 `true` 时，使用恢复后的 Key 重新认证。

```json
{"applied_generation": 16, "admin_restored": false}
```

若配置或授权已变化，请重新预览，核对影响后再提交。

{% content-ref url="../documentation/operations/snapshots.md" %}
[snapshots.md](../documentation/operations/snapshots.md)
{% endcontent-ref %}
