---
description: REST 和 AG-UI 共用的输入消息：角色、ID、文本与多模态结构。
---

# Message 与内容块

## 消息对象

```json
{"id":"message-001","role":"user","content":"查询订单 A-100"}
```

| 字段        | 类型                      | 请求适配规则                     |
| --------- | ----------------------- | -------------------------- |
| `id`      | 建议使用非空字符串               | 用于识别已处理消息；底层可省略，但会失去可靠去重信息 |
| `role`    | `"user" \| "assistant"` | 推荐显式提供；省略按 user 处理，其他角色被忽略 |
| `content` | 字符串或内容块数组               | 推荐以下规范结构；省略按空文本处理          |

外层请求以 `list[dict]` 接收消息，不代表任意结构都会参与推理。`system` 不会覆盖**管理后台** Prompt，`tool` 角色也不按外部原生工具历史注入。

## 内容块

### 文本

```json
{
  "id":"message-text","role":"user",
  "content":[{"type":"text","text":"请查询订单"}]
}
```

| 字段     | 类型 / 允许值                              |
| ------ | ------------------------------------- |
| `type` | `"text"`；也识别 input\_text、output\_text |
| `text` | `string`                              |

最简单时直接用 `"content":"请查询订单"`。

### 图片

```json
{
  "id":"message-image","role":"user",
  "content":[
    {"type":"text","text":"描述图片"},
    {"type":"image_url","image_url":{"url":"data:image/png;base64,<base64-image>"}}
  ]
}
```

| 字段              | 类型 / 约束                        |
| --------------- | ------------------------------ |
| `type`          | `"image_url"`；也识别 input\_image |
| `image_url.url` | 字符串，必须是含合法 base64 的 data URL   |

上面的 base64 是占位文本，调用前需替换真实图片数据。服务不会自动下载 HTTP 图片地址。

### 音频

```json
{
  "id":"message-audio","role":"user",
  "content":[{"type":"input_audio","input_audio":{"data":"<base64-audio>","format":"wav"}}]
}
```

| 字段                   | 类型 / 默认                    |
| -------------------- | -------------------------- |
| `type`               | `"input_audio"`，也识别 audio  |
| `input_audio.data`   | base64 字符串；不包含 data URL 前缀 |
| `input_audio.format` | 格式字符串，未提供按 wav；上游必须支持      |

先将占位文本替换为真实音频数据。

### 文档

```json
{
  "id":"message-file","role":"user",
  "content":[{"type":"input_file","file":{
    "filename":"report.pdf",
    "file_data":"data:application/pdf;base64,<base64-pdf>"
  }}]
}
```

| 字段               | 类型 / 默认                 |
| ---------------- | ----------------------- |
| `type`           | `"input_file"`，也识别 file |
| `file.filename`  | 字符串，未提供为 document       |
| `file.file_data` | 含合法 base64 的 data URL   |

格式由 data URL MIME 后缀推导；服务不下载文件 URL。最终支持范围取决于模型、协议与能力配置。

## 能力校验与原生兼容入口

模型资源明确关闭对应输入能力时会拒绝输入。能力未知不等于保证模型支持，仍需验证实际服务和协议。

### 原生兼容结构

| 形式                                                                         | 处理                         |
| -------------------------------------------------------------------------- | -------------------------- |
| `{"text":"..."}`                                                           | 无 type 时识别为文本              |
| `{"type":"input_image","url":"data:..."}` 或 `{"image":{"url":"data:..."}}` | 同图片 data URL 解析            |
| `{"document":{...}}`                                                       | 原生文档字典透传                   |
| `{"audio":{"format":"wav","source":{...}}}`                                | 原生音频字典透传                   |
| `{"video":{...}}`                                                          | 原生视频字典透传，并检查 video\_inputs |

原生媒体透传不是通用 JSON 文件上传协议：source、字节和模型协议仍需符合 Strands/上游要求。HTTP 接入优先使用上方常用结构；不要猜测任意 URL 或字节数组都会自动转换。未知内容块会报 MODEL\_INPUT\_UNSUPPORTED。

## 历史与重复消息

| 情况                       | 正确做法                  |
| ------------------------ | --------------------- |
| 服务端启用会话快照                | 通常只发送新增消息             |
| 客户端发送完整历史                | 为旧消息保留原 ID，新消息使用新 ID  |
| 未启用快照                    | 客户端负责带上需要的历史          |
| Swarm / Graph / Workflow | 每次提供完整任务，只取本次最后一条用户消息 |

[REST 请求](rest-api.md) · [AG-UI 请求](ag-ui-api.md) · [原生返回消息与 Event](../events.md)
