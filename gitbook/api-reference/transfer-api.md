---
description: 选择源版本，生成加密配置包，在目标工作空间预览并提交。
---

# 配置导出与导入 API

以下路径使用默认前缀 `/admin`。源端与目标端分别使用该工作空间的 `Authorization: Bearer <admin-key>`。POST 请求体为 JSON。

## 选择源版本

| 请求                                                   | 返回                                                                                                                                    |
| ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /admin/config/generations`                      | `active_generation`（运行编号）、`latest_generation`（最新编号）、`items`（每条含 `generation` 和 `created_at`）、`has_more`（是否可继续查询）。传入 `before` 整数查询更早版本 |
| `GET /admin/config/generations/{generation}/summary` | `workspace`（名称）、`settings`（是否含设置）、`generation`（编号）和 `groups`（按资源类型分组的数组）                                                              |

`groups` 中每项包含 `id`、`name`、`enabled`、`detail` 和 `dependencies`（依赖 ID 数组）。从备份导出时，使用备份记录的 `source_generation`。

## POST /admin/config/export

```json
{
  "generation": 12,
  "admin_key": "<source-admin-key>",
  "selection": ["endpoint_support"]
}
```

| 字段           | 类型               | 说明                                                    |
| ------------ | ---------------- | ----------------------------------------------------- |
| `generation` | integer，必填       | 源配置编号，至少为 1                                           |
| `admin_key`  | string，必填        | 再次校验源端管理员 Key                                         |
| `selection`  | string\[] 或 null | 省略或 null 导出全部。指定时至少一项，依赖自动包含。`@workspace` 代表工作空间和运行设置 |

响应示例中的密文和密钥已省略。

```json
{
  "filename": "meldfabric-v12-20261229.mfc",
  "package": "<encrypted-text>",
  "key": "<package-key>"
}
```

将 `package` 字符串原样写入 `filename` 指定的文件，单独保存 `key`。不要把整个 JSON 响应写入配置文件。

## POST /admin/config/import/preview

先从目标端 `GET /admin/runtime/config-status` 取得 `latest_generation` 和 `code_catalog_digest`。下例中目标端最新编号为 7。

```json
{
  "package": "<encrypted-text>",
  "key": "<package-key>",
  "expected_generation": 7,
  "strategy": "merge"
}
```

| 字段                    | 类型               | 说明                                     |
| --------------------- | ---------------- | -------------------------------------- |
| `package`、`key`       | string，必填        | 文件文本及配套密钥                              |
| `expected_generation` | integer，必填       | 目标端最新编号                                |
| `strategy`            | string           | `merge`（默认）合并；`replace`（覆盖导入）按所选内容生成配置 |
| `base_generation`     | integer 或 null   | 合并基础，默认目标端最新版本                         |
| `selection`           | string\[] 或 null | 配置包中要导入的 ID，默认全部                       |
| `resolutions`         | object           | 按来源 ID 提交冲突处理方式，默认 `{}`                |

例如，要复用本地模型，将以下字段加入预览请求。`target_id` 使用冲突项给出的目标 ID，`action` 可按可用选项取 `keep`、`replace` 或 `copy`。副本可指定 `name`。

```json
{
  "resolutions": {
    "model_source": {"action": "keep", "target_id": "model_local"}
  }
}
```

| 预览响应                              | 读取方式                                                       |
| --------------------------------- | ---------------------------------------------------------- |
| `summary`、`version`、`exported_at` | 来源资源摘要、版本及导出时间                                             |
| `has_draft`、`base_generation`     | 是否有未应用修改、合并基础编号                                            |
| `selected`、`reused`、`outcomes`    | 所选与复用项为数组；处理结果为对象                                          |
| `ready`、`conflicts`、`issues`      | `ready` 为布尔值。为 false 时先处理冲突和校验问题两个数组中的项目，再次预览              |
| `changes`、`impact`                | 可导入时返回。前者对比最新配置，后者列出对运行端点及 Key 的影响。`indirect` 列出受依赖变更影响的端点 |

## POST /admin/config/import

沿用最后一次预览请求的全部字段，追加下表参数。修改选择或冲突处理方式后重新预览。

| 字段                        | 类型与默认值        | 说明                               |
| ------------------------- | ------------- | -------------------------------- |
| `expected_catalog_digest` | string，必填     | 目标端 `code_catalog_digest`        |
| `snapshot_before`         | boolean，true  | 先备份运行配置                          |
| `apply`                   | boolean，false | 默认仅保存；true 表示保存后应用               |
| `confirmation`            | string 或 null | 选择应用时回传预览的 `impact.confirmation` |

```json
{"saved_generation": 8, "applied": false}
```

`saved_generation` 是新配置编号。若请求了应用且响应包含 `apply_error` 字符串，配置已保存。修复后调用[应用接口](management-api.md)，避免重复导入。
