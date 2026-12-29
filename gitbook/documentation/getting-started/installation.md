---
description: 选择安装方式，了解入口脚本与业务能力模块
---

# 安装与项目结构

## 安装方式

使用 Python 3.11 或更新版本，建议为业务项目使用独立虚拟环境。

{% tabs %}
{% tab title="pip" %}
```bash
pip install meldfabric
```
{% endtab %}

{% tab title="uv" %}
```bash
uv add meldfabric
```
{% endtab %}
{% endtabs %}

预发布版本需指定版本或使用 `pip install --pre meldfabric` 完成安装。

## 组织业务项目

`state_dir` 指定工作目录，默认是 `.meldfabric`。默认 SQLite 数据库和相对文件路径以此为基准；使用 MySQL 或 PostgreSQL 时，数据位于对应的数据库服务。

```
my_project/
├── app.py
├── capabilities.py
└── .meldfabric/
    ├── system.db                 # 默认系统数据库
    ├── agent.db                  # 默认 Agent 数据库，按持久化使用情况创建
    ├── keys/
    │   └── <workspace_id>.key     # 工作空间加密密钥
    ├── log/
    │   └── meldfabric.log        # 服务日志
    └── skills/                   # 可选，本地导入 Skill 的源目录
        └── report_writer/
            └── SKILL.md
```

首次启动会初始化工作空间与默认存储引用；启用存储或使用加密凭据时，会按需创建相应文件。真实模型、业务 Agent、端点和 Skill 内容由项目配置。

已准备好的 Markdown 或 ZIP 也可直接在**管理后台**[上传导入](../agents/skills.md)。密钥文件用途见[管理密钥](../deployment/credentials.md)。

默认双数据库及自定义连接的选择见[存储数据库指南](../agents/database-storage.md)。

在该示例中，`capabilities.py` 放工具、插件等代码注册项，`app.py` 为系统启动入口。

你需要在启动前导入 `capabilities.py` 以保证这些注册项被正确加载：

```python
import capabilities  # 导入时执行注册，不是扫描文件目录
from meldfabric import AgentKit


if __name__ == "__main__":
    AgentKit().run()
```

{% hint style="info" %}
若注册项较少，可以直接放入启动脚本中；

若注册项分包存放，需确保在启动入口中导入相应模块，使注册代码在服务启动时执行
{% endhint %}
