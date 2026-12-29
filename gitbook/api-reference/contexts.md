---
description: 当前扩展配置、调用身份、边上下文与 PluginAgent 的完整公开字段。
---

# 上下文与 Agent 视图

## RuntimeCodeContext 及三种扩展上下文

从 `meldfabric` 导入 `PluginContext`、`HookContext`、`InterventionContext`。三者继承相同运行上下文，泛型参数是你的 Pydantic 配置类。

| 字段                 | 类型                   | 含义                                                         |
| ------------------ | -------------------- | ---------------------------------------------------------- |
| `config`           | `ConfigT`            | 当前配置实例的已校验参数；无模型时为空配置                                      |
| `workspace_id`     | `str`                | 工作空间 ID                                                    |
| `agent_id`         | `str`                | 当前**管理后台** Agent ID                                        |
| `resource_id`      | `str`                | 当前挂载配置实例 ID，不是实现注册 ID                                      |
| `resource_name`    | `str`                | 当前实例名称                                                     |
| `user_id`          | `str`                | 当前解析后的用户 ID                                                |
| `thread_id`        | `str`                | 当前会话 ID                                                    |
| `identity`         | `UserIdentity`       | `user_id: str`、`attributes: dict[str, Any] \| None = None` |
| `endpoint_id`      | `str \| None = None` | 当前端点，未提供时为空                                                |
| `run_id`           | `str \| None = None` | 当前运行，未提供时为空                                                |
| `trace_attributes` | `Mapping[str, Any]`  | 只读追踪属性映射，默认空                                               |

上下文是冻结的数据类；不要给它的字段重新赋值。`config` 是已验证模型；身份属性应先用 `context.identity.attributes or {}` 处理缺省情况。

## 数据来源

| 需要的信息    | 从哪里读                                           |
| -------- | ---------------------------------------------- |
| 当前工具名和输入 | `event.tool_use`                               |
| 该扩展的业务设置 | `context.config`                               |
| 已认证用户与会话 | `context.user_id / context.thread_id`          |
| Agent 状态 | Plugin 初始化中的 `agent.state`，或原生事件 `event.agent` |

## PluginAgent

`init_agent(self, agent)` 收到受限视图，无需直接操作原生 Agent。

| 成员              | 类型 / 能否修改            | 含义                                              |
| --------------- | -------------------- | ----------------------------------------------- |
| `id`            | `str`，只读             | 底层执行 Agent ID；**管理后台**配置 ID 用 context.agent\_id |
| `name`          | `str`，只读             | 底层 Agent 名称                                     |
| `system_prompt` | 原生 Prompt 值，可赋值      | 通常为字符串，也可能为内容块                                  |
| `state`         | Strands `AgentState` | 通过下方状态方法读取/写入                                   |
| `tool_names`    | `tuple[str, ...]`，只读 | 工具名集合                                           |
| `model_name`    | `str`，只读             | 底层模型对象类型名，不是**管理后台**模型资源 ID                     |

| state 方法                    | 返回 / 作用         |
| --------------------------- | --------------- |
| `get()`                     | 完整状态字典          |
| `get(key: str)`             | 对应值；键不存在时为 None |
| `set(key: str, value: Any)` | 保存 JSON 可序列化状态  |
| `delete(key: str)`          | 删除指定状态键         |

PluginAgent 不暴露 `add_tool` 等完整 Agent 方法；工具和 Hook 应由成员装饰器声明。

## GraphConditionContext

`config` 加 `workspace_id, orchestration_id, edge_id, source_node_id, target_node_id`；类型与使用方法见[Graph 条件 API](decorators/graph-condition-api.md)。
