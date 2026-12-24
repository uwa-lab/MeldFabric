<div align="center">
  <img src="web/src/assets/meldfabric-icon.svg" alt="MeldFabric Logo" width="120" height="120" />
</div>
<h1 align="center">MeldFabric</h1>
<p align="center"><strong>通过可视化配置构建与发布 Agent 服务</strong></p>
<p align="center">
  <a href="https://pypi.org/project/meldfabric/">
    <img src="https://img.shields.io/pypi/v/meldfabric?include_prereleases" alt="PyPI version" />
  </a>
  <a href="https://pypi.org/project/meldfabric/">
    <img src="https://img.shields.io/badge/Python-3.11%2B-blue.svg" alt="Python 3.11+" />
  </a>
  <a href="https://github.com/uwa-lab/MeldFabric/blob/main/LICENSE">
    <img src="https://img.shields.io/badge/License-Apache--2.0-green.svg" alt="Apache-2.0 License" />
  </a>
</p>

MeldFabric 是基于 Strands Agents 的配置驱动 Agent 服务库。通过自带的管理后台，将模型、工具、Skill 等可复用资源组合成 Agent，配置多 Agent 编排，并发布为 API 服务。

## 安装

需要 Python 3.11 或更高版本。

```bash
pip install meldfabric
```

## 快速开始

### 指令启动

直接启动 HTTP 服务：

```bash
meldfabric serve
```

如需加载自己编写的工具、插件等能力模块，使用 `--load` 指定 Python 模块名：

```bash
meldfabric serve --load my_project.tools --load my_project.plugins
```

完整启动参数见 `meldfabric serve --help`。

### 代码启动

也可以在项目中通过 Python 代码启动同一个 HTTP 服务。创建 `app.py`：

```python
from meldfabric import AgentKit

if __name__ == "__main__":
    kit = AgentKit()
    kit.run()
```

运行：

```bash
python app.py
```

工具、插件等能力定义在其他模块时，在创建 `AgentKit` 前导入这些模块即可完成注册。代码用法与示例见后台「开发指南」。

### 访问后台

两种方式启动后，默认访问地址相同：

- 管理后台：<http://127.0.0.1:8000/admin>
- API 文档：<http://127.0.0.1:8000/docs>

首次启动未指定管理员 Key 时，会自动生成并在终端显示；也可通过 `MELDFABRIC_ADMIN_KEY` 环境变量指定。配置与数据默认保存在当前目录的 `.meldfabric/` 中。

默认在终端显示详细日志，同时写入工作区的 `log/meldfabric.log`。终端显示简短 ID，文件保留完整 ID，可按 `request_id` 或 `run_id` 追踪一次请求或推理。使用 `meldfabric serve --no-debug` 或 `AgentKit(debug=False)` 可关闭终端日志，文件仍记录 INFO 及以上级别的日志。

进入后台后，依次完成 **添加提供商 → 注册模型 → 创建 Agent → 发布端点 → 保存并应用更新**，即可在「端点调试」中开始对话。

## 功能

| 功能          | 支持内容                                                            |
| ------------- | ------------------------------------------------------------------- |
| 可视化配置    | 在后台管理资源、创建多个 Agent，并配置资源挂载关系                  |
| 模型管理      | 配置服务商、发现并注册模型，设置推理参数与模型能力                  |
| 代码工具      | 通过 `@register.tool` 注册函数，在后台调整工具和参数描述            |
| 插件与 Hook   | 注册插件、生命周期 Hook、Intervention 和 Graph 条件，配置后挂载使用 |
| Skill         | 多目录技能加载、扫描与挂载                                          |
| MCP           | 通过 Streamable HTTP 接入工具服务                                   |
| 会话与记忆    | 会话上下文恢复、长期记忆，以及用户与会话隔离                        |
| 多 Agent 编排 | Agent as Tool、Swarm、Graph、Workflow，支持可视化配置               |
| 服务发布      | REST、AG-UI 流式接口与单 Agent A2A 发布，支持访问 Key 管理          |
| 远程协作      | 接入 A2A 远程 Agent，配置鉴权并挂载到本地 Agent 或编排              |
| 配置管理      | 保存与显式应用、版本快照、快照恢复和系统数据库导出                  |
| 运行与调试    | 在线对话测试、历史会话管理、运行诊断和多 Worker 支持                |
| 数据库        | 内置 SQLite、MySQL、PostgreSQL 支持                                 |

## 许可证

本项目基于 [Apache License 2.0](LICENSE) 开源，允许商业使用、修改和分发，具体条款见许可证文件。
