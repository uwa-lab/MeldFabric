---
description: 区分登录、业务调用、凭据加密与配置包解密所用的密钥。
---

# 管理密钥

| 需要执行的操作                  | 使用的密钥               |
| ------------------------ | ------------------- |
| 登录**管理后台**、调用管理 API、确认导出 | 管理员 Key             |
| 调用 REST、AG-UI 或取消运行      | 对应端点的 Agent API Key |
| 调用 A2A 服务                | 对应端点的 A2A Key       |
| 解密系统库中保存的出站凭据            | 工作空间加密密钥            |
| 导入 `.mfc` 文件             | 导出该文件时生成的解密密钥       |

## 选择工作空间加密密钥

服务按下列顺序取值，使用优先级最高的可用配置。

| 优先级 | Python                                | CLI                            |
| --- | ------------------------------------- | ------------------------------ |
| 1   | `encryption_key`                      | `--encryption-key`             |
| 2   | `encryption_key_env` 指定的环境变量          | `--encryption-key-env` 指定的环境变量 |
| 3   | `<state_dir>/keys/<workspace_id>.key` | 同左                             |

{% tabs %}
{% tab title="默认文件" %}
首次启动时若未提供密钥，服务在工作目录下生成密钥文件。默认路径为 `.meldfabric/keys/<workspace_id>.key`。备份系统库时，请单独保管该文件。
{% endtab %}

{% tab title="环境变量" %}
默认读取 `MELDFABRIC_MASTER_KEY`。如部署平台已将密钥注入 `APP_MASTER_KEY`，可指定变量名。

```bash
meldfabric serve --encryption-key-env APP_MASTER_KEY
```

```python
from meldfabric import AgentKit

kit = AgentKit(encryption_key_env="APP_MASTER_KEY")
```

为新工作空间生成随机值后，保存到部署环境的密钥管理服务。所有实例应使用相同的值。
{% endtab %}
{% endtabs %}

{% hint style="warning" %}
迁移已有工作空间时，请保留原加密密钥。更换管理员 Key 无法恢复对已加密凭据的访问。避免将密钥明文写入源码或命令历史。
{% endhint %}

{% content-ref url="../operations/backup.md" %}
[backup.md](../operations/backup.md)
{% endcontent-ref %}

{% content-ref url="cli.md" %}
[cli.md](cli.md)
{% endcontent-ref %}
