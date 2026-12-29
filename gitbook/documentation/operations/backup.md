---
description: 迁移完整服务时，保留配置、会话数据、密钥和业务代码。
---

# 备份与迁移工作空间

只需还原线上配置时，使用[配置备份与恢复](snapshots.md)。要把某个 Agent 复制到另一个工作空间，使用[导出与导入配置](configuration-transfer.md)。

## 完整备份清单

使用数据库自身的备份工具保存一致的数据副本。下表列出默认路径，实际位置取决于部署参数。

| 备份项                    | 默认位置或来源                                           |
| ---------------------- | ------------------------------------------------- |
| 系统库，含配置历史、备份记录、授权与加密凭据 | `.meldfabric/system.db` 或 `system_db` 指向的数据库      |
| 默认会话、记忆和插件数据           | `.meldfabric/agent.db` 或 `agent_db` 指向的数据库        |
| 自定义存储                  | 各 Agent、插件和编排引用的数据库，包括仍用于历史配置的库                   |
| 工作空间加密密钥               | `.meldfabric/keys/<workspace_id>.key` 或部署环境中的显式密钥 |
| 业务代码与外部文件              | Python 模块、依赖版本、部署参数及业务仍需读取的文件                     |

{% hint style="warning" %}
系统库中加密的凭据依赖原工作空间密钥。保留密钥的独立副本，并在目标环境使用相同的值。
{% endhint %}

## 迁移服务

1. 暂停新请求，等待在途任务结束，停止旧实例后完成最终备份。
2. 恢复系统库、默认 Agent 库及自定义存储。为目标实例配置原密钥和业务模块。
3. 核对 `system_db` 与 `agent_db`。若省略后者，修改系统库地址可能使服务连接到另一个默认 Agent 库。
4. 启动目标实例，在 **管理后台** → **运行诊断 → 数据库连接** 验证两库。使用已有会话测试续聊、记忆和工具调用，再恢复流量。

{% content-ref url="../deployment/credentials.md" %}
[credentials.md](../deployment/credentials.md)
{% endcontent-ref %}

{% content-ref url="../agents/database-storage.md" %}
[database-storage.md](../agents/database-storage.md)
{% endcontent-ref %}
