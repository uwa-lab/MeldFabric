---
description: 使用 serve 命令加载能力、配置工作空间与 HTTP 服务，并启动多个 Worker。
---

# 使用 CLI 启动服务

`meldfabric serve` 导入指定的能力模块，创建 `AgentKit`，再调用内置 HTTP 运行入口。无需编写启动脚本；数据库、管理员凭据和配置应用规则与代码启动一致。

## 启动命令

```bash
export MELDFABRIC_ADMIN_KEY='replace-with-a-long-admin-key'
meldfabric serve
```

新工作空间默认在 `http://127.0.0.1:8000/admin` 提供**管理后台**。登录后配置模型、Agent 和发布端点，再应用配置；启动服务本身不会自动创建可调用的 Agent。

也可以通过 Python 模块入口启动，使用相同参数：

```bash
python -m meldfabric serve
```

| 查询   | 命令                                |
| ---- | --------------------------------- |
| 全局帮助 | `meldfabric --help`（或 `-h`）       |
| 启动选项 | `meldfabric serve --help`（或 `-h`） |
| 版本   | `meldfabric --version`            |

## 加载自定义能力

在项目目录创建 `capabilities.py`：

```python
from meldfabric import register


@register.tool(id="example.echo", description="返回输入文本。")
def echo(text: str) -> str:
    return text
```

在同一目录执行：

```bash
meldfabric serve --load capabilities
```

`--load` 接受 Python 模块名，导入时执行模块中的注册声明。在**管理后台**为 Agent 挂载工具并应用配置后，Agent 才能使用它。

| 项目结构或需求                 | 写法                                                     |
| ----------------------- | ------------------------------------------------------ |
| 当前目录的 `capabilities.py` | `--load capabilities`                                  |
| 包内的 `myapp/tools.py`    | `--load myapp.tools`                                   |
| 导入多个入口                  | `--load myapp.tools --load myapp.hooks`                |
| 源码位于 `/srv/project/src` | `--app-dir /srv/project/src --load myapp.capabilities` |

模块在创建 `AgentKit` 之前按首次出现的顺序导入，重复模块会去重。入口模块可以导入其他能力模块。CLI 不扫描目录，也不接受 `--load capabilities.py`、文件路径或 `app:app`。能力模块只声明或导入能力，避免在导入时调用 `run()`。

## 全部启动选项

以下选项均放在 `meldfabric serve` 后。除 `--load` 和 `--app-dir` 外，省略的选项不会传给 Python API，因此会沿用 `AgentKit` 和 `run()` 的默认规则。

### 模块导入

| 选项               | 取值             | 省略时 / 行为                            |
| ---------------- | -------------- | ----------------------------------- |
| `--load MODULE`  | Python 模块名，可重复 | 不额外导入业务模块；重复入口去重                    |
| `--app-dir PATH` | 目录路径           | 当前工作目录；将该目录加入 Python 模块搜索路径，不切换工作目录 |

### 工作空间与扩展入口

| 选项                                       | 取值      | 省略时 / 行为                                                                  |
| ---------------------------------------- | ------- | ------------------------------------------------------------------------- |
| `--system-db URL`                        | 数据库 URL | 使用 `state_dir` 下的 `system.db`（SQLite）                                     |
| `--agent-db URL`                         | 数据库 URL | SQLite 使用 `state_dir` 下的 `agent.db`；MySQL/PostgreSQL 沿用系统库服务，库名加 `_agent` |
| `--state-dir PATH`                       | 目录路径    | `.meldfabric`；保存默认 SQLite 数据库及工作空间文件                                      |
| `--debug`、`--no-debug`                   | 开关，无需传值 | 默认开启详细控制台日志。关闭后文件保留 INFO 及以上日志                                            |
| `--encryption-key VALUE`                 | 字符串     | 直接指定工作空间加密密钥，优先于环境变量。避免在命令历史中保留明文                                         |
| `--encryption-key-env NAME`              | 环境变量名   | 默认 `MELDFABRIC_MASTER_KEY`，未提供密钥时使用工作空间密钥文件                               |
| `--database-options JSON`                | JSON 对象 | 沿用默认连接选项；例如 `'{"pool_size": 5}'`，外层单引号用于 shell，数组和 `null` 不合法             |
| `--capability-registry MODULE:ATTRIBUTE` | 可导入对象路径 | 使用默认能力注册表；别名 `--capability-registry-path`                                 |
| `--identity-resolver MODULE:ATTRIBUTE`   | 可导入对象路径 | 使用默认身份解析器；别名 `--identity-resolver-path`                                   |

两个数据库必须指向不同的数据库或 SQLite 文件。MySQL/PostgreSQL 目标库需要事先创建。`--database-options` 配置系统库连接；省略 `--agent-db` 时派生连接沿用这些选项，显式指定 Agent 库时不继承。URL 格式及限制见页末数据库 API。

### HTTP 与管理员设置

| 选项                                          | 取值                                      | 省略时 / 行为                           |
| ------------------------------------------- | --------------------------------------- | ---------------------------------- |
| `--host HOST`                               | 监听地址，去除首尾空白后为 1～255 个字符                 | 已保存值；首次为 `127.0.0.1`               |
| `--port PORT`                               | 整数，1～65535                              | 已保存值；首次为 `8000`                    |
| `--workers WORKERS`                         | 整数，至少为 1                                | 已保存值；首次为 `1`                       |
| `--management-path PREFIX`                  | **管理后台**路由前缀；以 `/` 开头且不能为根路径，最多 255 个字符 | 已保存值；首次为 `/admin`，不能与保留路由冲突        |
| `--management-enabled`、`--management`       | 开关，不接取值                                 | 启用**管理后台**与管理 API；每次启动默认启用         |
| `--no-management-enabled`、`--no-management` | 开关，不接取值                                 | 本次启动关闭**管理后台**与管理 API；业务接口仍可访问     |
| `--admin-key KEY`                           | 管理员 Key 字符串                             | 仅用于初始化管理员凭据；省略时继续检查环境变量            |
| `--admin-key-env NAME`                      | 环境变量名                                   | `MELDFABRIC_ADMIN_KEY`；用于读取初始化 Key |

管理路径使用 URL 安全的 ASCII 字符，不含查询参数、片段或空路径段，也不能包含 `.`、`..` 路径段。末尾 `/` 会移除。不能使用 `/api`、`/a2a`、`/.well-known`、`/health`、`/ready`、`/docs`、`/redoc`、`/openapi.json` 及其子路径。开关直接写为 `--no-management`，不要写 `--management false`。

## 配置优先级与路径

| 设置                     | 生效规则                                                       |
| ---------------------- | ---------------------------------------------------------- |
| 监听地址、端口、Worker 数量、管理路径 | 本次 CLI 显式参数 > 系统数据库已保存值 > 首次默认值                            |
| 显式传入上述四项               | 本次运行中字段被锁定，不能在**管理后台**修改；不会覆盖数据库保存值                        |
| 省略上述四项                 | 使用已保存值；在**管理后台**修改后，需重启服务生效                                |
| 管理能力开关                 | 每次启动默认启用，不保存到数据库；使用关闭选项控制本次启动                              |
| 管理员 Key                | 已有凭据优先；需要初始化时依次使用 `--admin-key`、指定环境变量、随机生成值（启动时向标准错误输出一次） |

{% hint style="info" %}
已有管理员凭据时，`--admin-key` 或环境变量都不会重置 Key。需要更换时，在**管理后台**的系统设置中修改。管理员 Key 用于管理页面和管理 API，Agent 调用使用独立的 Agent API Key。
{% endhint %}

| 路径                                    | 解析基准                                |
| ------------------------------------- | ----------------------------------- |
| `--app-dir`                           | 相对路径以启动命令的工作目录为基准；仅影响模块导入           |
| `--state-dir`                         | 相对路径以启动命令的工作目录为基准；不受 `--app-dir` 改变 |
| 相对 SQLite URL，如 `sqlite:///system.db` | 相对于 `state_dir`                     |

例如，从任意目录加载项目源码，并将运行数据保存在固定位置：

```bash
meldfabric serve \
  --app-dir /srv/project/src \
  --load myapp.capabilities \
  --state-dir /var/lib/meldfabric \
  --host 0.0.0.0 \
  --port 9000
```

## 多 Worker 与扩展对象

```bash
meldfabric serve --load capabilities --workers 4
```

每个 Worker 会重新导入能力模块并创建运行时。模块必须可导入，不能依赖仅存在于入口进程内的对象。CLI 负责启动进程，无需编写带 `__main__` 保护的启动脚本；所有 Worker 仍需使用一致的数据库、代码和工作空间密钥。

自定义身份解析器和能力注册表通过 `module:attribute` 路径传入，以便每个 Worker 重建实例：

| 路径指向 | 加载方式         | 示例路径                         |
| ---- | ------------ | ---------------------------- |
| 实例   | 直接使用该对象      | `deployment:resolver`        |
| 类    | 无参数实例化       | `deployment:CustomResolver`  |
| 工厂函数 | 无参数调用，使用其返回值 | `deployment:create_registry` |

例如，`deployment.py` 中声明可导入入口（实际项目可在工厂中构建自定义实现）：

```python
from meldfabric.identity import ClaimedIdentityResolver
from meldfabric.resources import CapabilityRegistry


resolver = ClaimedIdentityResolver()


def create_registry() -> CapabilityRegistry:
    return CapabilityRegistry()
```

```bash
meldfabric serve \
  --load capabilities \
  --workers 4 \
  --identity-resolver deployment:resolver \
  --capability-registry deployment:create_registry
```

路径不带调用括号；支持嵌套属性，如 `deployment:container.create_registry`。类或工厂必须能无参调用，并返回所需类型；能力注册表必须为 `CapabilityRegistry`，身份解析器必须符合 `IdentityResolver` 协议。类型与接口要求见页末 API 参考。

## 常用部署命令

### 使用环境密钥并关闭详细控制台日志

部署环境已将工作空间密钥注入 `APP_MASTER_KEY` 时，执行以下命令。

```bash
meldfabric serve --encryption-key-env APP_MASTER_KEY --no-debug
```

管理员登录仍使用独立的管理员 Key。文件日志默认位于 `.meldfabric/log/meldfabric.log`。

### 外部数据库与连接选项

```bash
meldfabric serve \
  --load capabilities \
  --system-db 'postgresql://user:password@db.example.com/meldfabric_system' \
  --agent-db 'postgresql://user:password@db.example.com/meldfabric_agent' \
  --database-options '{"pool_size": 5}' \
  --state-dir /var/lib/meldfabric \
  --host 0.0.0.0 \
  --workers 4
```

### 从指定环境变量初始化管理员 Key

```bash
export PROJECT_ADMIN_KEY='replace-with-a-long-admin-key'
meldfabric serve --admin-key-env PROJECT_ADMIN_KEY
```

### 仅提供已发布的业务接口

```bash
meldfabric serve --load capabilities --no-management
```

命令在前台运行，使用 `Ctrl+C` 停止。容器或服务管理器应保持前台进程运行，并为工作空间文件配置持久化存储。

## 帮助与错误

| 情况                          | 退出码 / 行为       |
| --------------------------- | -------------- |
| `--help`、`--version`        | `0`；输出帮助或版本后退出 |
| 缺少命令、未知选项、整数或 JSON 参数解析失败   | `2`；输出参数错误与用法  |
| 能力导入失败、扩展入口配置错误、HTTP 设置校验失败 | `1`；输出错误原因     |

排查导入失败时，先检查模块名与 `--app-dir`；排查启动参数时，使用 `meldfabric serve --help`。导入错误和 JSON 解析错误发生在创建工作空间之前；HTTP 设置校验发生在初始化之后，可能已生成工作空间文件。

## 相关指南

{% content-ref url="credentials.md" %}
[credentials.md](credentials.md)
{% endcontent-ref %}

{% content-ref url="../operations/logs.md" %}
[logs.md](../operations/logs.md)
{% endcontent-ref %}

{% content-ref url="startup.md" %}
[startup.md](startup.md)
{% endcontent-ref %}

{% content-ref url="scaling.md" %}
[scaling.md](scaling.md)
{% endcontent-ref %}

## API 参考

{% content-ref url="../../api-reference/agentkit.md" %}
[agentkit.md](../../api-reference/agentkit.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/protocols/database-api.md" %}
[database-api.md](../../api-reference/protocols/database-api.md)
{% endcontent-ref %}

{% content-ref url="../../api-reference/protocols/identity-api.md" %}
[identity-api.md](../../api-reference/protocols/identity-api.md)
{% endcontent-ref %}
