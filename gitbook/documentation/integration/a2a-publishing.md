---
description: 通过 Agent Card 与 A2A 任务接口向其他 Agent 提供服务。
---

# 通过 A2A 发布 Agent

A2A 用于 Agent 服务之间的能力发现和任务交互。MeldFabric 当前发布 A2A 0.3 JSON-RPC 服务，目标必须为本地单 Agent。

## 发布 Agent

{% stepper %}
{% step %}
### 开放 A2A

端点选择本地单 Agent，启用 A2A，保存并应用配置。
{% endstep %}

{% step %}
### 签发访问 Key

为调用方生成 A2A Key。Card 发现与后续调用均使用该凭据。
{% endstep %}

{% step %}
### 读取 Agent Card

用下方地址发现能力、认证要求及实际调用 URL。
{% endstep %}
{% endstepper %}

```bash
curl -sS \
  'http://127.0.0.1:8000/a2a/<endpoint-id>/.well-known/agent-card.json' \
  -H 'Authorization: Bearer <a2a-key>'
```

Card 的名称和说明来自目标 Agent。接入方应使用 Card 返回的 URL，不依赖自行拼接的调用路径。

## 发送消息

向 Card 的 URL 发送 JSON-RPC 请求，并携带 Bearer Key 和 JSON Content-Type。首次消息不指定尚未由服务生成的 context 或 task：

```json
{
  "jsonrpc":"2.0",
  "id":"request-001",
  "method":"message/send",
  "params":{
    "message":{
      "kind":"message",
      "role":"user",
      "messageId":"message-001",
      "parts":[{"kind":"text","text":"请介绍可提供的服务"}]
    }
  }
}
```

| 标识          | 作用与来源               |
| ----------- | ------------------- |
| JSON-RPC id | 客户端生成，关联一次请求和响应     |
| messageId   | 客户端生成，标识一条消息        |
| contextId   | 服务生成，后续消息用于续聊       |
| taskId      | 服务生成，用于查询、取消或恢复特定任务 |

## 处理结果与任务

| 返回类型    | 承载内容    | 客户端处理        |
| ------- | ------- | ------------ |
| Message | 直接回复内容  | 读取消息内容       |
| Task    | 执行状态与产物 | 按状态处理任务，读取产物 |

| 后续操作     | 关联要求                     |
| -------- | ------------------------ |
| 续聊       | 在原 context 中发送新消息        |
| 恢复等待输入任务 | 原 context、原 task 及对应中断回答 |

数据结构与恢复请求见 [A2A 参考](../../api-reference/protocols/a2a-api.md)。

## 流式任务

| 需求            | 使用方式                                               |
| ------------- | -------------------------------------------------- |
| 接收新任务的流式更新    | message/stream                                     |
| 断线后继续接收更新     | 对 `submitted` 或 `working` 任务使用 `tasks/resubscribe` |
| 查看等待输入或已结束的任务 | `tasks/get`                                        |
| 取消执行中的任务      | `tasks/cancel`，传入原任务 `id`                          |

重新订阅时先读取当前 Task。后续收到 `append=false` 的产物时，用返回内容替换同一产物的本地副本，避免重连后输出重复。查询、取消和重新订阅均使用创建任务时的 Key。

## API 参考

{% content-ref url="../../api-reference/protocols/a2a-api.md" %}
[a2a-api.md](../../api-reference/protocols/a2a-api.md)
{% endcontent-ref %}
