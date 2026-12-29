---
description: 配置发布协议、签发访问凭据并验证端点状态。
---

# 发布端点与访问 Key

发布端点将执行目标与对外协议关联。同一 Agent 或编排可被多个端点引用，不同端点可以使用不同协议和访问 Key。

## 创建发布端点

{% stepper %}
{% step %}
### 选择执行目标

创建端点并选择已有 Agent 或编排。用途备注用于管理；A2A Card 的名称与能力描述来自目标 Agent。
{% endstep %}

{% step %}
### 开放所需协议

| 协议         | 可选目标         |
| ---------- | ------------ |
| REST、AG-UI | Agent 或编排    |
| A2A        | 当前仅支持单 Agent |
{% endstep %}

{% step %}
### 应用并检查

保存端点后应用配置，在运行诊断中确认就绪。生成 Key 不会使尚未应用的端点自动参与调用。
{% endstep %}
{% endstepper %}

## 访问凭据

不同入口使用独立凭据：

| 凭据            | 用途                     |
| ------------- | ---------------------- |
| 管理员 Key       | **管理后台**及管理 API        |
| Agent API Key | 指定端点的 REST、AG-UI 与运行取消 |
| A2A Key       | 指定端点的 Card 发现与 A2A 调用  |

模型服务商、MCP 和远程 Agent 凭据用于出站连接，不用于访问本地发布端点。

## 签发与使用 Key

在端点中生成与协议对应的 Key，窗口同时提供调用地址和示例。

{% hint style="info" %}
完整 Key 仅在生成时展示一次，应在关闭窗口前保存。
{% endhint %}

调用时将 Key 作为 Bearer 凭据发送。例如，REST 请求包含：

```http
Authorization: Bearer <agent-api-key>
Content-Type: application/json
X-User-ID: user-001
```

`Authorization` 验证端点访问权限，用户标识由身份解析器处理。接入方式见[用户身份与隔离](identity.md)。

## 生命周期管理

| 操作                                   | 对访问的影响                                    |
| ------------------------------------ | ----------------------------------------- |
| 配置到期时间                               | 到期后不能继续调用                                 |
| 暂停访问                                 | 禁用该 Key；可按管理操作恢复                          |
| 撤销凭据                                 | 终止该 Key 的访问                               |
| 删除端点并应用                              | 撤销该端点的访问 Key。仅保存草稿时不会撤销                   |
| 同一端点切换执行目标                           | 保留已有 Key；应用前确认调用方允许访问新目标                  |
| [恢复配置备份](../operations/snapshots.md) | 以恢复预览为准。自动撤销的 Key 可能恢复，手动撤销或已过期的 Key 不会恢复 |

可为不同调用方分别签发 Key。验证调用时，协议与 Key 均须匹配目标端点。

## API 参考

{% content-ref url="../../api-reference/protocols/endpoint-api.md" %}
[endpoint-api.md](../../api-reference/protocols/endpoint-api.md)
{% endcontent-ref %}
