---
description: 为 Agent 挂载远程工具，并验证凭据和工具名称。
---

# 连接 MCP 服务

在 **管理后台** → **资源** 中添加 MCP 服务，填写名称、URL 和超时，传输方式选择 `streamable_http`。

## 配置认证

{% tabs %}
{% tab title="Bearer Token" %}
填写凭据，使用默认请求头和认证方式。

```http
Authorization: Bearer <credential>
```
{% endtab %}

{% tab title="自定义请求头" %}
例如，服务要求 `X-API-Key` 时，将凭据 Header 设为 `X-API-Key`，凭据 scheme 留空。

```http
X-API-Key: <credential>
```
{% endtab %}
{% endtabs %}

## 挂载并测试

1. 保存服务并测试连接，核对远程返回的工具列表。
2. 在 Agent 中选择该 MCP 服务，检查工具名与其他服务、普通工具和插件工具是否重复。
3. 保存并点击 **应用更新**。在调试对话中发起需要调用远程工具的请求，确认工具名称、输入和返回结果。

若需为 Agent 提供操作步骤或写作规范，参见[导入与挂载 Skill](skills.md)。
