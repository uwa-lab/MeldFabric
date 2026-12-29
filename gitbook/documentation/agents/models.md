---
description: 添加 OpenAI-compatible 服务，注册模型并验证推理。
---

# 连接模型服务商

{% stepper %}
{% step %}
### 准备连接

在 **资源 → 模型** 添加服务商，输入 Base URL、API Key 和可选的自定义 Header。
{% endstep %}

{% step %}
### 发现并注册

发现列表后注册需要的模型。若服务不提供 `/models`，按模型名称手工配置。
{% endstep %}

{% step %}
### 选择协议并测试

选择上游实际支持的 `Chat Completions` 或 `Responses`，设置能力和参数后测试推理。
{% endstep %}
{% endstepper %}

## 配置参考

一个服务商表示一个 OpenAI-compatible 服务连接；一个模型表示该连接下已注册、可被 Agent 选择的模型。

服务商需要配置：

* 自定义服务商名称。
* Base URL，例如 `https://api.example.com/v1`。
* 服务商 API Key。
* 连接超时。
* 按需设置自定义请求 Header。

点击“发现模型”，会请求该服务商的 `/models` 列表，并在弹窗中展示。可以搜索并连续注册多个模型，不必逐个进入编辑页。

当前内置适配器为 OpenAI-compatible，包括 Chat Completions 和 Responses 两种调用协议；不是自动支持 Strands 所有原生模型服务商。

发现成功只表示服务商返回了模型列表，不代表每个模型都支持工具、图片或某个推理参数。不支持模型列表发现的服务，可按模型名称手工配置。

已注册模型的可选名称统一为 `服务商名/模型名`。

模型可分别配置：

| 设置                   | 含义                               |
| -------------------- | -------------------------------- |
| 模型名称 `model_name`    | 服务商实际接受的模型 ID，不是本地资源 ID          |
| 协议 `protocol`        | `chat_completions` 或 `responses` |
| 工具能力 `tool_calling`  | 是否允许使用工具调用                       |
| 输入能力                 | 图片、音频、视频、PDF 能力声明                |
| 超时 `timeout_seconds` | 覆盖服务商默认超时                        |
| 温度 `temperature`     | 按模型支持情况填写，范围 0～2                 |
| `top_p`              | 按模型支持情况填写，范围 0～1                 |
| `max_retries`        | 模型客户端重试次数                        |
| 自定义推理参数 `parameters` | 如输出 Token、停止词、seed 等服务商支持的参数     |

未验证的能力可以保持未知；明确关闭的能力会被限制。发现结果只有在包含明确能力字段时才能提供参考，系统不会根据模型名称写特殊判断来猜协议或能力。

`chat_completions` 与 `responses` 必须与上游实际支持的接口一致。不要把 `base_url`、`api_key`、`model`、`protocol` 等连接字段重复塞进自定义推理参数。

可以使用模型测试功能检查连接和推理。模型不支持温度、工具调用等参数时，应调整模型配置，而不是修改业务 Prompt 绕过接口错误。

{% hint style="warning" %}
模型发现成功不代表支持工具或多模态。不要根据模型名称猜测能力；请结合上游说明和模型测试确认。
{% endhint %}
