---
description: 检查 Python 环境、安装来源和已有管理员凭据。
---

# 启动与登录问题

<details>

<summary>安装后应该运行什么？</summary>

在终端运行 `meldfabric serve`，或在业务入口中使用 `AgentKit().run()` 后执行该 Python 文件。最小示例见[快速上手](../documentation/getting-started/quickstart.md)。已构建发行包包含**管理后台**，不需要使用者安装 Node。

</details>

<details>

<summary>首次登录用哪个 Key？</summary>

初始化时优先使用 `--admin-key` 或代码显式传入的管理员 Key，其次读取 `MELDFABRIC_ADMIN_KEY`。都没有时会随机生成并在启动时向标准错误输出一次。已有管理员凭据时继续使用原 Key。`keys/<workspace_id>.key` 用于解密已保存的凭据，不能登录。参见[管理密钥](../documentation/deployment/credentials.md)。

</details>

<details>

<summary>改了环境变量，为什么登录 Key 没变？</summary>

数据库已有管理员凭据时，环境变量不会覆盖它。请使用当前有效管理员 Key 登录，在系统设置中修改。修改后前端会退出登录。

</details>

<details>

<summary>为什么<strong>管理后台</strong>返回 404？</summary>

检查是否设置了自定义 `management_path`，以及本次启动是否关闭管理能力。`management_enabled=False` 会关闭管理页面与管理 API。

</details>

<details>

<summary>源码安装后没有<strong>管理后台</strong>页面？</summary>

源码构建需先编译前端。运行 `bash scripts/build-package.sh`，再安装 `dist/` 中生成的 wheel；直接 Python 打包不会自动编译 Vue。

</details>

{% hint style="warning" %}
管理员 Key、Agent API Key、A2A Key 和模型服务商 Key 不能混用。
{% endhint %}

<details>

<summary>升级或修改启动连接后，为什么配置看起来变空了？</summary>

先检查当前 system\_db 和 state\_dir。默认系统库文件现在是 system.db；改用新路径会创建独立工作空间，旧的 control.db 不会因此被删除。旧工作空间若为 v8 或更早格式，需使用匹配版本读取；当前版本不自动转换旧格式。不要因界面为空就删除旧数据库。

</details>

<details>

<summary>省略 agent_db 后，为什么找不到原来的会话？</summary>

SQLite 默认使用 state\_dir 下的 agent.db；MySQL/PostgreSQL 按系统库名加 \_agent 推导。修改 system\_db 或目录可能改变实际默认存储。核对原 Agent 库、自定义连接和工作空间/Agent/用户/会话标识；切换连接不会搬迁历史数据。

</details>
