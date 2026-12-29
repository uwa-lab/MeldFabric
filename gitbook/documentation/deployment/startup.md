---
description: 配置工作目录、管理入口与 HTTP 运行方式。
---

# 启动设置与 ASGI 集成

本页介绍代码启动和 ASGI 集成。使用命令行启动时，可通过 CLI 选项设置同一组初始化与 HTTP 参数：

{% content-ref url="cli.md" %}
[cli.md](cli.md)
{% endcontent-ref %}

## 指定两个部署数据库

```python
from meldfabric import AgentKit

kit = AgentKit(
    system_db="postgresql://user:password@db.example.com/meldfabric_system",
    agent_db="postgresql://user:password@db.example.com/meldfabric_agent",
    state_dir="/var/lib/meldfabric",
)
```

| 启动方式                               | 系统数据库                   | 默认 Agent 数据库           |
| ---------------------------------- | ----------------------- | ---------------------- |
| AgentKit()                         | state\_dir 下的 system.db | 同目录的 agent.db          |
| 仅指定 system\_db，使用 SQLite           | URL 指定的文件               | state\_dir 下的 agent.db |
| 仅指定 system\_db，使用 MySQL/PostgreSQL | URL 指定的数据库              | 同一服务、系统库名加 \_agent     |
| 同时指定两个 URL                         | 各自 URL 指定的数据库，可使用独立服务   | 各自 URL 指定的数据库          |

两个部署连接必须指向不同的数据库或 SQLite 文件。MySQL/PostgreSQL 的目标库需事先创建；修改连接后重启服务，保存或应用 Agent 配置不会更改部署连接。

完整参数、URL 限制及派生规则见[AgentKit API](../../api-reference/agentkit.md)。实例化完成后，使用 run() 启动，或创建 ASGI 应用交给外部服务器运行。

## HTTP 启动设置

```python
kit.run(
    host="0.0.0.0",
    port=8000,
    workers=1,
    management_path="/admin",
    management_enabled=True,
    admin_key=None,
    admin_key_env="MELDFABRIC_ADMIN_KEY",
)
```

| 参数                   | 未显式传入时                                 | 是否需要重启           |
| -------------------- | -------------------------------------- | ---------------- |
| `host`               | 读取已保存的启动设置；首次默认 `127.0.0.1`            | 是                |
| `port`               | 读取已保存的启动设置；首次默认 `8000`                 | 是                |
| `workers`            | 读取已保存的启动设置；首次默认 `1`                    | 是                |
| `management_path`    | 读取已保存的启动设置；首次默认 `/admin`               | 是                |
| `management_enabled` | 每次启动默认 `True`，不存入数据库                   | 本次运行可在**管理后台**关闭 |
| `admin_key`          | 仅在需要初始化管理员凭据时使用                        | 已有凭据时不覆盖         |
| `admin_key_env`      | 初始化时读取的环境变量名，默认 `MELDFABRIC_ADMIN_KEY` | 已有凭据时不覆盖         |

前四项实际默认参数为 `None`。优先级是：**本次代码显式传值 > 数据库保存值 > 首次默认值**。

例如本次传入 `port=9000`：服务在 9000 启动，**管理后台**展示 9000 且字段带锁；不能通过管理 API 修改这个字段，但也不会把 9000 覆盖写入数据库。以后不再传 `port`，仍使用数据库保存的端口。

**管理后台**修改未锁定的启动设置会保存到数据库，供下次启动使用，不会当场重绑定端口或改变 Worker 数量。

管理路径不能与 `/api`、`/a2a`、`/docs` 等保留地址冲突。

## 管理员凭据

管理员 Key 只保护**管理后台**和管理 API，不是 Agent 调用 Key，也不是模型服务商 Key。

初始化顺序：

1. 数据库已有管理员凭据：继续使用它。
2. 没有凭据且 `run(admin_key=...)` 有值：用这个值初始化。
3. 否则读取 `admin_key_env` 指定的环境变量。
4. 均未提供时，首次初始化会生成管理员 Key。请及时保存启动时显示的值。

工作空间加密密钥用于读取出站凭据。指定密钥和环境变量的方式见[管理密钥](credentials.md)。

因此，已有数据库时，仅修改环境变量不会重置**管理后台**密码。请在系统设置中修改管理员 Key；修改后前端会退出登录，新请求使用新 Key。**管理后台**修改要求新 Key 长度为 16～1024 个字符。

管理 API 支持：

```http
Authorization: Bearer <admin-key>
```

也支持 `X-Admin-Key: <admin-key>`。**管理后台**登录后会代为携带凭据，不需要使用者实现额外的登录服务。

## 关闭管理能力

```python
kit.run(management_enabled=False)
```

这只关闭管理页面和管理接口，已经发布的业务接口继续存在。

也可以在**管理后台**运行时关闭管理能力；本次启动中的所有内置 Worker 共享这个开关。整个服务重启后，重新依据 `management_enabled` 初始化。独立启动的其他服务实例不是同一次启动，不共享这个内存开关。

“关闭**管理后台**”与“暂停整个运行服务”不是同一动作；后者会拒绝业务请求，需要重启恢复。

## 交给自己的 ASGI 服务器

```python
from meldfabric import AgentKit

kit = AgentKit()
app = kit.create_app(management_enabled=True)
```

```bash
uvicorn app:app --host 0.0.0.0 --port 8000
```

`create_app()` 返回包含**管理后台**和发布接口的 FastAPI 应用，可传 `admin_key`、`admin_key_env`、`management_enabled`。选择这个入口时，监听地址、端口及 Worker 参数由外部 ASGI 服务器负责，不是再调用一次 `kit.run()`。

{% hint style="info" %}
本次代码显式传入的 host、port、workers 和 management\_path 优先于数据库保存值，且不会覆盖数据库。外部 ASGI 服务器的监听与 Worker 参数由它自己管理。
{% endhint %}
