---
description: 批量注册模型，预览并导入 Skill，获取 Agent 引用所需的资源 ID。
---

# 模型与 Skill 导入 API

请求使用管理员 Key。从 `GET /admin/runtime/config-status` 取得 `latest_generation` 和 `code_catalog_digest`，分别用于 `expected_generation` 和 `expected_catalog_digest`。每次写入成功后使用返回的新配置编号。

## 批量注册模型

`GET /admin/resources/model-providers/{provider_id}/discovery` 读取已保存的发现结果。`model_ids` 为上游模型名数组，`discovered_at` 为发现时间。尚无记录或连接配置变化时返回 null。

`POST /admin/resources/model-providers/discover-preview` 接受 `resource`（提供商对象）和可选 `api_key`（临时凭据），返回 `items` 数组。使用已保存的提供商且省略临时 Key 时，响应还包含 `discovery`。

`POST /admin/resources/model-providers/{provider_id}/models` 接受 JSON。

```json
{
  "expected_generation": 7,
  "expected_catalog_digest": "<code_catalog_digest>",
  "models": [
    {"model_name": "example-chat", "category": "llm"},
    {"model_name": "example-embed", "category": "embedding"},
    {"model_name": "example-rerank", "category": "rerank"}
  ]
}
```

`models` 每项必填上游名称 `model_name` 和类别 `category`，可附加 `capabilities` 对象。其中 `tool_calling`、`image_inputs`、`audio_inputs`、`video_inputs`、`pdf_inputs` 分别表示工具及各类输入能力，取 true、false 或 null（未知）。返回的 `items` 为新增模型数组，`config_generation` 为保存后的编号。使用 `items[].id` 引用已注册模型。

## 预览 Skill

`POST /admin/resources/skill-sources/import-preview` 使用 `multipart/form-data`。以下两种来源只能选择一种。

| 表单字段    | 类型       | 内容                               |
| ------- | -------- | -------------------------------- |
| `path`  | string   | 服务端 Markdown 文件或技能目录路径           |
| `files` | file，可重复 | Markdown 或 ZIP 文件，文件总计不超过 10 MiB |

```bash
curl "$BASE_URL/admin/resources/skill-sources/import-preview" \
  -H "Authorization: Bearer $ADMIN_KEY" \
  -F 'files=@report.md'
```

返回 `items` 和 `errors` 两个数组。每个候选项包含以下字段。

| 字段                    | 类型                    | 用途                             |
| --------------------- | --------------------- | ------------------------------ |
| `id`                  | string                | 64 字符的候选标识，提交导入时传给 `selected`  |
| `name`、`description`  | string                | 技能名与用途                         |
| `origin`、`file_index` | string、integer 或 null | 来源及从 0 开始的上传文件序号；本地路径的序号为 null |
| `registered`          | boolean               | 是否已有同名资源                       |

## 提交 Skill

`POST /admin/resources/skill-sources/import` 使用相同的文件或路径，表单中每个 `selected` 对应一个候选 ID，至少选择一项。两个版本校验参数放在 URL 查询串中。

```bash
curl "$BASE_URL/admin/resources/skill-sources/import?expected_generation=$GENERATION&expected_catalog_digest=$DIGEST" \
  -H "Authorization: Bearer $ADMIN_KEY" \
  -F 'files=@report.md' \
  -F "selected=$CANDIDATE_ID"
```

返回 `items`（已注册的 Skill 资源数组）和 `config_generation`（整数）。文件变化时重新预览；存在同名 Skill 时先处理名称冲突。

## 挂载到 Agent

将以下字段放入 Agent 的 `resource` 对象。`skill_source_ref` 取导入响应的 `items[].id`，`skill_name` 取技能名。同一 Agent 内技能名不可重复。保存后应用配置。

```json
{
  "skill_source_refs": [
    {"skill_source_ref": "skill_source_report", "skill_name": "report-writer"}
  ]
}
```

{% content-ref url="../documentation/agents/skills.md" %}
[skills.md](../documentation/agents/skills.md)
{% endcontent-ref %}

{% content-ref url="management-api.md" %}
[management-api.md](management-api.md)
{% endcontent-ref %}
