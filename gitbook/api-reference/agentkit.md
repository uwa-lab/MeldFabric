---
description: 工作空间初始化、内置 HTTP 启动与 FastAPI 集成。
---

# AgentKit

## 初始化

```
AgentKit(system_db=None, *, agent_db=None, state_dir=".meldfabric",
         encryption_key=None, encryption_key_env="MELDFABRIC_MASTER_KEY",
         debug=True, database_options=None, capability_registry=None,
         capability_registry_path=None,
         identity_resolver=None, identity_resolver_path=None)
```

```python
from meldfabric import AgentKit


kit = AgentKit(
    system_db="postgresql://user:password@db.example.com/meldfabric",
    state_dir="/var/lib/meldfabric",
    database_options={"pool_size": 5},
)
```

| 参数                         | 默认值                     | 使用说明                                                  |
| -------------------------- | ----------------------- | ----------------------------------------------------- |
| `system_db`                | `None`                  | 系统数据库 URL；不传则使用 `state_dir` 下的 `system.db`            |
| `agent_db`                 | `None`                  | Agent 数据库 URL；省略时按下文规则推导                              |
| `state_dir`                | `.meldfabric`           | 工作目录，保存默认 SQLite 数据库，并作为相对路径的基准                       |
| `encryption_key`           | `None`                  | 工作空间加密密钥，显式字符串优先于环境变量和文件                              |
| `encryption_key_env`       | `MELDFABRIC_MASTER_KEY` | 读取密钥的环境变量名，未提供密钥时使用工作空间密钥文件                           |
| `debug`                    | `True`                  | bool，控制详细控制台日志。设为 `False` 后仍记录 INFO 及以上文件日志           |
| `database_options`         | `None`                  | 系统数据库连接选项，例如连接池参数；通常无需设置                              |
| `identity_resolver`        | `None`                  | 自定义调用者身份解析器对象，见身份章节                                   |
| `identity_resolver_path`   | `None`                  | `module:attribute` 形式的身份解析器入口，适用于多 Worker             |
| `capability_registry`      | `None`                  | 自定义能力注册表，面向适配器开发；普通项目无需传入                             |
| `capability_registry_path` | `None`                  | `module:attribute` 形式的能力注册表入口，支持实例、无参类或工厂，适用于多 Worker |

`agent_db: str | None = None` 指定 Agent 执行数据所用的数据库 URL。省略时按 system\_db 推导：

| 系统数据库            | 省略 agent\_db 时的 Agent 数据库                   |
| ---------------- | ------------------------------------------- |
| 默认或显式 SQLite     | state\_dir 下的 `agent.db`；默认系统库为 `system.db` |
| MySQL、PostgreSQL | 相同服务、凭据与连接选项，数据库名为系统数据库名加 `_agent`          |
| 显式传入 agent\_db   | 使用该 URL；不继承 database\_options 中的连接选项        |

两个数据库必须是不同的实际数据库或 SQLite 文件。非 SQLite 的系统库和 Agent 库均需预先准备；自动推导名字不等于自动创建服务端数据库。

`identity_resolver` 与 `identity_resolver_path` 二选一；`capability_registry` 与 `capability_registry_path` 二选一。同一组同时传对象和路径会抛出 `ValueError`。

| 路径参数                       | 所需实例类型                      |
| -------------------------- | --------------------------- |
| `identity_resolver_path`   | 符合 `IdentityResolver` 协议的实例 |
| `capability_registry_path` | `CapabilityRegistry` 实例     |

路径使用 `module:attribute`，支持 `module:container.factory` 这样的嵌套属性。指向实例时直接使用；指向类或工厂时无参数调用，并校验返回类型。路径导入、属性查找、调用或类型校验失败会抛出 `ConfigurationError`。内置多 Worker 启动需要通过路径配置自定义扩展对象，以便子进程重建。

系统数据库 URL 示例：

```
sqlite:///system.db
sqlite:////var/lib/meldfabric/system.db
mysql://user:password@127.0.0.1:3306/meldfabric
postgresql://user:password@127.0.0.1:5432/meldfabric
```

相对 SQLite 系统库路径相对于 `state_dir`，不是脚本所在目录。系统库必须是持久化数据库，不支持内存 SQLite。MySQL、PostgreSQL 的数据库和账号需事先准备，并允许服务创建和升级自己的表。URL 中账号或密码含 `@`、`/`、`#` 等保留字符时，需要正确进行 URL 编码，不能用替换空格的方式处理连接凭据。

实例化不是启动 HTTP 服务；真正启动使用 `run()`，或先创建 ASGI 应用交给自己的服务器运行。

## aembed()

```python
async def aembed(self, model_ref: str, texts: str | list[str]) -> list[list[float]]: ...
```

| 参数          | 约束                       |
| ----------- | ------------------------ |
| `model_ref` | 已启用的 `embedding` 模型资源 ID |
| `texts`     | 一个非空字符串，或由非空字符串组成的非空列表   |

返回向量列表，与输入顺序一致。单条输入仍返回二维列表。

```python
vectors = await kit.aembed("model_embedding", ["退货流程", "运费说明"])
first = vectors[0]
```

## arerank()

```python
async def arerank(
    self, model_ref: str, query: str, documents: list[str],
    *, top_n: int | None = None
) -> list[dict[str, Any]]: ...
```

| 参数          | 约束                     |
| ----------- | ---------------------- |
| `model_ref` | 已启用的 `rerank` 模型资源 ID  |
| `query`     | 非空查询字符串                |
| `documents` | 非空候选列表，每项为非空字符串        |
| `top_n`     | 仅限关键字，正整数。省略时由上游决定返回数量 |

示例返回值中 `index` 是从 0 开始的原文下标，`relevance_score` 是相关度。上游提供的其他字段也会保留。

```json
[{"index": 1, "relevance_score": 0.9}]
```

两种调用都从运行配置读取模型。模型或提供商未启用时抛出 `ModelNotConfiguredError`；类别错误、仅含空白的输入或无效的 `top_n` 会触发 `ModelInputUnsupportedError`。完整示例见[连接与使用模型](../documentation/agents/models.md)。

## run()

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

## create\_app()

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
管理员 Key 的初始化与已有凭据优先级见[启动与管理员配置](../documentation/deployment/startup.md)。
{% endhint %}

## 数据库连接与格式兼容

当前配置格式固定为 v9。v8 或更早的配置与快照不会自动转换，读取时返回 SYSTEM\_DATABASE\_CORRUPT。新目录或新系统库创建独立工作空间。

PostgreSQL 数据库名最多 63 个 UTF-8 字节，MySQL 最多 64 个字符。派生 Agent 库名加 \_agent 后超限会报错，需要显式提供 agent\_db；不会自动截断。两个部署连接还禁止在 URL 查询或 connect\_args 中用 database、dbname、db 覆盖数据库名。

数据库状态、测试及 Agent 自定义连接的请求/返回见[数据库 API](protocols/database-api.md)。
