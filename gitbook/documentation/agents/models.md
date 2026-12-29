---
description: 注册对话、向量和重排模型，并验证各类模型的调用结果。
---

# 连接与使用模型

| 使用场景         | 注册类别              | 使用方式                     |
| ------------ | ----------------- | ------------------------ |
| 对话、工具调用、生成内容 | 大语言模型（`llm`）      | 在 Agent 中选择              |
| 将文本转换为向量     | 向量模型（`embedding`） | `await kit.aembed(...)`  |
| 按查询相关度排列候选文档 | 重排模型（`rerank`）    | `await kit.arerank(...)` |

## 连接提供商

{% stepper %}
{% step %}
### 添加提供商

打开 **管理后台** → **资源 → 模型 → 模型提供商**，点击 **添加提供商**。填写名称、Base URL（如 `https://api.example.com/v1`）和 API Key。按需设置超时和自定义请求头。
{% endstep %}

{% step %}
### 注册模型

进入提供商详情，点击 **探测模型**，勾选所需模型并为每项确认类别，可一次注册多项。若提供商未开放 `/models`，选择 **添加模型**，手动填写提供商接受的模型名称。
{% endstep %}

{% step %}
### 测试并应用

在 **模型广场** 按提供商和类别查找已注册模型。测试所需能力，确认模型和提供商均已启用，保存后点击 **应用更新**。
{% endstep %}
{% endstepper %}

{% hint style="warning" %}
停用模型或提供商并应用更新后，仍引用它的 Agent 将无法发起新的模型调用。停用前请先检查引用并切换模型。
{% endhint %}

## 选择使用方式

{% tabs %}
{% tab title="对话" %}
编辑 Agent，在模型列表中选择已启用的 **LLM**。按上游接口选择 `Chat Completions` 或 `Responses`。

| 需要的能力         | 配置与验证                                |
| ------------- | ------------------------------------ |
| 调用工具          | 启用工具调用，挂载工具，用一条需要查询的消息测试             |
| 图片、音频、视频或 PDF | 按上游支持情况设置输入能力，用相应附件验证                |
| 调整生成结果        | 仅设置模型支持的温度（0～2）、`top_p`（0～1）和自定义推理参数 |

保存并应用后，在端点调试中发送一条消息。发现列表只能验证模型可见性，具体能力需通过推理测试确认。
{% endtab %}

{% tab title="向量" %}
提供商需支持 `/embeddings`。把示例中的 `model_embedding` 换成已应用的**模型资源 ID**。

```python
import asyncio
from meldfabric import AgentKit

kit = AgentKit()  # 使用服务所在的工作空间
vectors = asyncio.run(kit.aembed("model_embedding", ["退货流程", "运费说明"]))
print(len(vectors), len(vectors[0]))  # 文本数量、向量维度
```

每条文本对应一个向量，顺序与输入一致。只传一个字符串时，用 `vectors[0]` 取得向量。
{% endtab %}

{% tab title="重排" %}
提供商需支持 `/rerank`。把 `model_rerank` 换成已应用的**模型资源 ID**。

```python
import asyncio
from meldfabric import AgentKit

kit = AgentKit()
docs = ["订单如何开票", "退货运费由谁承担"]
rows = asyncio.run(kit.arerank("model_rerank", "退货邮费", docs, top_n=1))
for row in rows:
    print(docs[row["index"]], row["relevance_score"])
```

`index` 指向输入列表中的原始位置。上例只取相关性最高的一项。
{% endtab %}
{% endtabs %}

{% hint style="info" %}
Python 示例使用默认工作空间。若服务指定了 `state_dir`、`system_db` 或加密密钥，调用时使用相同设置。在 **模型广场** 打开已注册模型的编辑窗口，复制 **模型 ID**。也可读取 `GET /admin/resources/models` 的 `items[].id`。调用时请勿填入上游 `model_name`。
{% endhint %}

## API 参考

{% content-ref url="../../api-reference/agentkit.md" %}
[agentkit.md](../../api-reference/agentkit.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/resource-import-api.md" %}
[resource-import-api.md](../../api-reference/resource-import-api.md)
{% endcontent-ref %}
