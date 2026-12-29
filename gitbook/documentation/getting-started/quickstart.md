---
description: 启动服务、配置模型、发布端点，并完成一次真实调用
---

# 创建第一个 Agent 服务

本教程将创建一个不带业务工具的助手。完成后，你会获得一个能用 REST 调用的 Agent 端点。

{% stepper %}
{% step %}
### 启动**管理后台**

先设置首次登录使用的管理员 Key：

```bash
export MELDFABRIC_ADMIN_KEY='replace-with-a-long-admin-key'
```

选择一种方式启动：

{% tabs %}
{% tab title="CLI 启动" %}
安装 MeldFabric 后，在终端执行：

```bash
meldfabric serve
```
{% endtab %}

{% tab title="代码启动" %}
创建 `app.py`：

```python
from meldfabric import AgentKit

if __name__ == "__main__":
    AgentKit().run()
```

执行：

```bash
python app.py
```
{% endtab %}
{% endtabs %}

新工作空间默认在 `http://127.0.0.1:8000/admin` 提供**管理后台**，使用上面设置的 Key 登录。CLI 的能力加载、监听参数与部署选项见：

{% content-ref url="../deployment/cli.md" %}
[cli.md](../deployment/cli.md)
{% endcontent-ref %}
{% endstep %}

{% step %}
### 连接模型

进入 **资源 → 模型 → 模型提供商**，添加提供商，填写 Base URL 和 API Key。进入提供商详情，点击 **探测模型**，选择一个对话模型，按 **LLM** 类别注册。若无法获取列表，可手动添加模型。

按提供商要求选择 Chat Completions 或 Responses，完成一次[模型测试](../agents/models.md)。
{% endstep %}

{% step %}
### 创建 Agent

创建名为 `assistant` 的 Agent，选择刚注册的模型，填写 Prompt，例如：

```
你是一个简洁、准确的中文助手。遇到信息不足时明确说明。
```
{% endstep %}

{% step %}
### 发布并应用

创建发布端点，执行目标选择 `assistant`，启用 REST 和 AG-UI。保存后点击 **应用更新**。

在 **端点调试** 新建会话，选择这个端点并发送消息。
{% endstep %}

{% step %}
### 完成第一次 API 调用

在端点生成 **Agent API Key**，复制完整 Key。然后执行：

```bash
curl -sS -X POST 'http://127.0.0.1:8000/api/invoke' \
  -H 'Authorization: Bearer <agent-api-key>' \
  -H 'Content-Type: application/json' \
  -H 'X-User-ID: user-001' \
  -d '{"thread_id":"conversation-001","messages":[{"id":"message-001","role":"user","content":"介绍一下你自己"}]}'
```
{% endstep %}
{% endstepper %}

{% hint style="success" %}
验证成功：响应 `status` 为 `completed`，`result.output` 包含回复。**管理后台**登录 Key 与 Agent API Key 用途不同。
{% endhint %}
