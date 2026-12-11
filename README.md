# MeldFabric

MeldFabric 是一个基于 Strands Agents 的配置驱动 Agent 服务库。它把 Agent、模型、工具、会话记忆、编排和发布端点统一到一个 FastAPI 服务与可视化管理后台中。

## 安装

主包已包含 Strands、FastAPI、管理后台、MCP、A2A，以及 SQLite、MySQL、PostgreSQL 支持：

```bash
pip install meldfabric
```

## 五分钟启动

创建 `app.py`：

```python
from typing import Annotated

from pydantic import Field

from meldfabric import AgentKit, register


@register.tool(id="orders.status", description="查询订单状态")
def order_status(
    order_id: Annotated[str, Field(description="订单编号")],
) -> dict[str, str]:
    return {"order_id": order_id, "status": "paid"}


kit = AgentKit()
kit.run()
```

启动服务：

```bash
export MELDFABRIC_ADMIN_KEY='replace-with-a-strong-key'
python app.py
```

打开：

- 管理后台：`http://127.0.0.1:8000/admin`
- OpenAPI：`http://127.0.0.1:8000/docs`
- 运行诊断：`http://127.0.0.1:8000/ready`

未配置系统库时，新工作区会使用 `.meldfabric/system.db`。如果首次启动也没有提供管理员 Key，服务会随机生成一个并在初始化日志中显示一次。

进入后台后，按以下顺序完成首个端点：

1. 在“模型”中创建服务商、发现并注册模型；
1. 在“工具”中确认代码工具已经出现；
1. 创建 Agent，选择模型并挂载工具；
1. 创建发布端点并生成访问 Key；
1. 保存并应用最新配置，然后在“端点测试”中对话。

## CLI 启动

不需要启动脚本时，可以直接运行：

```bash
meldfabric serve
# 也可以使用同一个 Python 环境：
python -m meldfabric serve
```

加载自定义工具、插件、Hook、Intervention 和 Graph 条件时，使用模块名，不是文件路径：

```bash
meldfabric serve --load search_orders_example
meldfabric serve --load my_project.tools --load my_project.plugins --workers 4
```

`--load` 等同于启动前执行 import，不扫描目录。包中的能力可由一个聚合模块导入；导入失败会停止启动，显式入口也会在每个 Worker 中重新加载。业务模块只声明能力，不应在导入时启动服务。

CLI 支持 `AgentKit` 初始化参数和 `run()` 启动参数：

```bash
meldfabric serve \
  --app-dir ./src \
  --load my_project.capabilities \
  --system-db "$SYSTEM_DATABASE_URL" \
  --agent-db "$AGENT_DATABASE_URL" \
  --state-dir /data/meldfabric \
  --host 0.0.0.0 --port 8000 --workers 4 \
  --admin-key-env MELDFABRIC_ADMIN_KEY
```

`--app-dir` 只添加 Python 模块搜索路径，不改变工作目录。数据库连接选项使用 `--database-options '{"pool_size": 5}'`。对象参数使用 `--identity-resolver module:attribute`、`--capability-registry module:attribute`，入口可以是实例、类或无参数工厂，并支持多 Worker。也支持与 Python 参数同名的 `--identity-resolver-path`、`--capability-registry-path`。

`--management-path` 设置**管理后台**路径，`--no-management` 关闭本次启动的**管理后台**，业务接口保留；`--management` 可显式开启。管理员 Key 可用 `--admin-key` 初始化，但更推荐已有的管理员 Key 环境变量。

未传参数沿用 Python API 的默认和数据库读取逻辑；显式传入的 HTTP 启动字段会在**管理后台**锁定，不覆盖数据库保存值。管理员凭据的首次初始化规则也保持不变。CLI 不额外读取一套启动环境变量，数据库 URL 等可像上例一样由 shell 环境变量传入。

完整参数见 `meldfabric serve --help`，版本查看使用 `meldfabric --version`。

## 调用 AG-UI

使用发布端点生成的访问 Key，而不是管理员 Key：

```bash
curl -N -sS -X POST 'http://127.0.0.1:8000/api/ag-ui' \
  -H 'Authorization: Bearer <agent-api-key>' \
  -H 'Content-Type: application/json' \
  -H 'Accept: text/event-stream' \
  -H 'X-User-ID: user-001' \
  -d '{
    "threadId": "conversation-001",
    "runId": "run-001",
    "messages": [
      {"id": "message-001", "role": "user", "content": "查询订单 A-100"}
    ]
  }'
```

正常响应包含 `RUN_STARTED`、文本或工具事件，以及 `RUN_FINISHED`。

## 代码注册

MeldFabric 使用统一的 `register` 入口：

- `@register.tool`：工具；
- `@register.plugin`：插件；
- `@register.hook` / `@register.hook_group`：生命周期 Hook；
- `@register.intervention` / `@register.intervention_group`：执行干预；
- `@register.graph_condition`：Graph 条件。

装饰器只有在 Python 导入并执行其所在模块后才会注册。请在创建 `AgentKit` 前导入能力模块；不需要配置扫描目录或 `tool_modules`。

所有参数和返回值都必须有受支持的类型注解，并能生成合法 JSON Schema。可以使用 `Annotated[T, Field(description="...")]` 描述参数。生产代码建议显式设置稳定的 `id`；修改自动生成 ID 所依赖的模块路径或函数名，会被视为删除旧注册项并新增一项。

插件、Hook 和 Intervention 的完整签名及双模式示例可在管理后台“开发指南”中查看。

## 数据库与密钥

通过 `system_db` 和 `agent_db` 分别指定系统库和 Agent 存储库的完整连接 URL：

```python
kit = AgentKit(
    system_db="postgresql://meldfabric@system-db/meldfabric_system",
    agent_db="postgresql://meldfabric@agent-db/meldfabric_agent",
)
kit.run(admin_key_env="MELDFABRIC_ADMIN_KEY")
```

系统库保存配置、快照、加密凭据和运行协调数据。Agent 存储库保存默认的会话、长期记忆和插件数据。两个库可以位于同一实例，也可以使用独立服务。MySQL 和 PostgreSQL 的目标库由部署时创建。省略 `agent_db` 时，应用按 `<系统库名>_agent` 派生同实例的存储库名。派生名超出长度限制时，须显式设置 `agent_db`。已有部署可在 `agent_db` 中填入原 Agent 存储库的连接 URL。

SQLite 的 `AgentKit()` 默认在状态目录使用 `system.db` 和 `agent.db`。

「系统设置 → 数据库」显示两个库名。同实例共用一条地址，独立服务分别显示地址，两库均可测试连接。修改部署连接后重启生效。Agent 的会话和长期记忆可以各自覆盖、测试连接。

只配置系统库时，可写成 `AgentKit(system_db=url)` 或 `AgentKit(url)`。本版本使用 v9 配置。已有 v8 或更早的配置及快照须使用对应版本读取。在新路径启动会初始化独立的工作区，原有数据库文件原地保留。

出站凭据由工作空间密钥加密。默认密钥文件位于 `.meldfabric/keys/<workspace_id>.key`，备份或迁移系统库时也需要保存该文件。

配置“保存”只创建新的配置版本；点击“应用配置”后，新任务才使用它，正在执行的任务继续使用启动时的配置。

系统库表结构在服务启动时由 Alembic 升级，内置多 Worker 模式由主进程先完成准备。涉及表结构变化时，请先备份并停止旧实例，再启动新版本。迁移支持从当前统一基线开始，此前开发版本的系统库需要重建。

系统库备份会在指定目标库创建当前结构、复制并校验系统表。覆盖备份需要明确确认，目标应处于离线状态。Agent 数据表和工作空间密钥文件需另行备份，包括历史绑定仍在使用的库。恢复配置快照会还原绑定，两个部署库的连接由启动配置决定。

## 本地开发

```bash
uv sync --dev
npm --prefix web ci
npm --prefix web run build
uv run pre-commit install
uv run pre-commit run --all-files
uv run pytest
```

构建 wheel 和 sdist：

```bash
bash scripts/build-package.sh
```

脚本会先构建 Vue 管理后台，再执行 Python 打包。不要直接用 `uv build` 代替完整构建。

修改系统库的表定义后，用独立的开发数据库生成迁移。检查列改名和历史数据回填，在 SQLite、MySQL、PostgreSQL 上验证带数据升级与重试行为。已发布的迁移保持不变，修正通过新增迁移完成。配置 JSON 的格式转换集中在 `config/documents.py`，读取时转换，历史配置原文保留。

```bash
export MELDFABRIC_MIGRATION_DATABASE=sqlite:////tmp/meldfabric-migrations.db
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "describe the schema change"
uv run alembic upgrade head
uv run alembic check
```

## 发布

每次 push 和 pull request 都会运行质量流水线。发布流水线从受保护分支手动触发：

- `dev` 发布 beta；
- `main` 发布正式版本。

提交信息遵循 Conventional Commits。`update:` 触发 minor，`feat:`、`fix:`、`perf:` 触发 patch；其余允许的类型不单独提升版本。发布流水线生成版本、构建前端与 Python 发行包，并将同一份产物上传到 PyPI 和 GitHub Release。
