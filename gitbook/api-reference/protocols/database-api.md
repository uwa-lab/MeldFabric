---
description: 部署数据库状态、连接测试、Agent 存储覆盖和加密数据库资源的完整字段。
---

# 系统与 Agent 数据库 API

所有接口使用管理员 Key，例如 `Authorization: Bearer <admin-key>`。默认路径前缀为 /admin，自定义管理路径时替换前缀。部署连接的构造参数见[AgentKit](../agentkit.md)。

## GET /admin/system/database

无请求体。返回两个部署数据库的显示信息，不返回用户密码或完整连接 URL。

```json
{
  "service": {"engine": "sqlite", "address": "/var/lib/meldfabric"},
  "system_db": {"name": "system.db"},
  "agent_db": {"name": "agent.db"}
}
```

| 字段                                   | 类型与存在条件                     | 含义                    |
| ------------------------------------ | --------------------------- | --------------------- |
| service                              | object 或 null，始终存在          | 两库地址相同时为公共服务；否则为 null |
| service.engine                       | sqlite、mysql 或 postgresql   | 公共服务的数据库类型            |
| service.address                      | string                      | 公共服务地址，SQLite 为状态目录   |
| system\_db.name                      | string                      | 系统库名或文件名，始终存在         |
| agent\_db.name                       | string                      | Agent 库名或文件名，始终存在     |
| `system_db.engine`、`agent_db.engine` | string，仅 `service=null` 时提供 | 各自的数据库类型              |
| system\_db.address                   | string，仅 service=null 时提供   | 系统库服务地址               |
| agent\_db.address                    | string，仅 service=null 时提供   | Agent 库服务地址           |

独立服务示例：

```json
{
  "service": null,
  "system_db": {"name": "system", "engine": "postgresql", "address": "postgresql://system-db:5432"},
  "agent_db": {"name": "agent", "engine": "mysql", "address": "mysql://agent-db:3306"}
}
```

## POST /admin/system/database/test

请求模型 SystemDatabaseTestRequest 拒绝额外字段。

| 请求字段   | 类型                         | 必填 | 含义        |
| ------ | -------------------------- | -- | --------- |
| target | "system\_db" 或 "agent\_db" | 是  | 测试对应的部署连接 |

```json
{"target": "agent_db"}
```

## POST /admin/agents/database/test

| 请求字段          | 类型 / 默认                                | 必填 | 含义                  |
| ------------- | -------------------------------------- | -- | ------------------- |
| field         | "session\_manager" 或 "memory\_manager" | 是  | 测试哪一项 Agent 绑定      |
| agent\_id     | string 或 null，默认 null                  | 否  | 已保存 Agent 的 ID      |
| database\_url | string 或 null，默认 null                  | 条件 | 要测试的完整 URL；优先于已保存连接 |

```json
{"field": "session_manager", "database_url": "sqlite:///sessions.db"}
```

| 输入情况                           | 实际测试对象                     |
| ------------------------------ | -------------------------- |
| database\_url 非空               | 该 URL，即使同时提供 agent\_id     |
| URL 未提供，且 agent\_id 对应字段有自定义绑定 | 已加密保存的该字段连接                |
| 无 URL，字段未启用或只使用默认引用            | 返回配置错误；测试部署默认库应调用上一个接口     |
| agent\_id 不存在且没有优先 URL         | HTTP 404，AGENT\_NOT\_FOUND |

## 测试结果（上面两种 POST 共用）

```json
{"reachable": true, "latency_ms": 3.25, "error": null}
```

| 返回字段        | JSON 类型       | 含义                  |
| ----------- | ------------- | ------------------- |
| reachable   | boolean       | 连接并执行 SELECT 1 是否成功 |
| latency\_ms | number        | 测试耗时，毫秒             |
| error       | string 或 null | 成功为 null，连接失败为概要说明  |

连接失败通常仍返回 HTTP 200 且 reachable=false；URL 格式错误、参数错误或鉴权失败则使用相应 HTTP 错误。测试不保存配置代数或凭据版本，也不验证业务表初始化权限。

POST /admin/resources/databases/{database\_id}/test 无请求体，测试相应资源绑定；返回上述字段，并增加 database\_id:string 和 capabilities:string\[]。内置 SQL 连接的能力包括 relational、session\_storage、memory\_storage；自定义能力注册表可改变其声明。

## 自定义连接 URL 的完整写法范围

Agent 的 database\_url 便利输入使用下列 scheme；未列出的 scheme 被拒绝。URL 必须含文件名或数据库名，不接受空目标或 SQLite 的 :memory:。

| 数据库        | 接受的 scheme                                                |
| ---------- | --------------------------------------------------------- |
| SQLite     | sqlite、sqlite+aiosqlite                                   |
| PostgreSQL | postgres、postgresql、postgresql+asyncpg、postgresql+psycopg |
| MySQL      | mysql、mysql+pymysql、mysql+asyncmy                         |

agent\_id、database\_ref、database\_secret\_ref 及 default\_database\_ref 使用 Identifier：1–128 个字符，以 ASCII 字母开头，其余可为字母、数字、下划线、点或连字符。

## Agent 创建与更新中的连接字段

POST /admin/agents 与 PUT /admin/agents/{id} 接收 EntityMutationRequest。两个持久化对象均可为 null，表示关闭功能。

| resource 内字段                   | 接收值        | 保存规则                                            |
| ------------------------------ | ---------- | ----------------------------------------------- |
| session\_manager.database\_url | string；可省略 | 非空时创建新的自定义连接并绑定                                 |
| memory\_manager.database\_url  | string；可省略 | 同上，与会话连接独立                                      |
| 对应对象的 database\_ref            | string；可省略 | 未提供 URL 时保留显式引用；两者均未提供则填 default\_database\_ref |

保存已有自定义连接时，保留原 database\_ref 并省略或传空 database\_url。切回默认时显式设置 database\_ref=db\_default，而不是只清空 URL。database\_url 是这两个保存接口的便利输入字段，不是 SessionManagerConfig/MemoryManagerConfig 的持久化字段。

```json
{
  "resource": {
    "name": "support",
    "session_manager": {"database_url": "sqlite:///sessions.db", "save_latest_on": "invocation", "checkpointing": false},
    "memory_manager": {"database_ref": "db_default", "namespace": "orders", "search_tool": true, "add_tool": false, "injection": true}
  },
  "expected_generation": 1,
  "expected_catalog_digest": "0000000000000000000000000000000000000000000000000000000000000000"
}
```

示例摘要必须替换为当前运行配置状态返回的实际 code\_catalog\_digest，并同步核对配置代数。PUT 需提交要保存的完整 Agent 配置；这里展示持久化相关字段。保存后调用应用接口，新请求才使用新绑定。

### SessionManagerConfig 的全部字段

| 字段               | 类型 / 默认                                |
| ---------------- | -------------------------------------- |
| database\_ref    | string，必需                              |
| save\_latest\_on | "invocation" 或 "message"，默认 invocation |
| checkpointing    | boolean，默认 false                       |

### MemoryManagerConfig 的全部字段

| 字段            | 类型 / 默认               |
| ------------- | --------------------- |
| database\_ref | string，必需             |
| namespace     | string 或 null，默认 null |
| search\_tool  | boolean，默认 true       |
| add\_tool     | boolean，默认 false      |
| injection     | boolean，默认 true       |

## DatabaseConnection 的全部字段

| 字段                    | 类型 / 默认                             | 含义                               |
| --------------------- | ----------------------------------- | -------------------------------- |
| id                    | string；模型可自动生成                      | API 创建时由服务生成，更新由路径 ID 决定         |
| name                  | string，必需                           | 资源名                              |
| display\_name         | string 或 null，默认 null               | 展示名                              |
| enabled               | boolean，默认 true                     | 是否启用                             |
| managed\_by           | config、code 或 remote，默认 config      | 管理来源                             |
| metadata              | JSON 对象，默认 {}                       | 附加元数据                            |
| engine                | sqlite、postgresql、mysql 或 custom，必需 | 资源声明类型；默认引用的实际类型以部署 agent\_db 为准 |
| url                   | string，默认空字符串                       | 新连接 URL；保存后清空，不回传明文              |
| options               | JSON 对象，默认 {}                       | 下表连接与连接池选项                       |
| database\_secret\_ref | string 或 null，默认 null               | 保存 URL 后生成的加密凭据引用                |
| use\_agent\_database  | boolean，默认 false                    | true 时解析到部署 agent\_db            |

配置中必须恰有一个启用的默认资源，其 id 等于 WorkspaceConfig.default\_database\_ref（初始 db\_default）。该资源 use\_agent\_database=true，url、options 和 database\_secret\_ref 不能包含自定义值。普通连接使用 use\_agent\_database=false。

### options 的全部内置键

SQLite、MySQL、PostgreSQL 使用以下封闭键集；custom 接受由适配器解释的 JSON 对象。默认值列是 Schema 的控件提示，校验器不会把未填写的默认项写回 options，省略时由实际 SQLAlchemy 引擎/驱动决定。

| 键                   | 类型 / 约束           | Schema 默认提示 | 作用                     |
| ------------------- | ----------------- | ----------- | ---------------------- |
| `pool_size`         | integer；≥1        | 5           | 连接池长期保留的连接数量           |
| `max_overflow`      | integer；≥-1       | 10          | 连接池满载后允许临时创建的连接数       |
| `pool_timeout`      | number；>0         | 30          | 从连接池等待连接的最长秒数          |
| `pool_recycle`      | number；≥-1        | -1          | 连接存活多少秒后回收             |
| `pool_use_lifo`     | boolean           | false       | 优先复用最近归还的连接            |
| `isolation_level`   | string            | "未声明"       | 留空时使用数据库驱动默认隔离级别       |
| `query_cache_size`  | integer；≥0        | 500         | SQL 语句编译缓存的目标数量        |
| `connect_args`      | object            | {}          | 直接传给数据库驱动的 JSON 参数     |
| `execution_options` | object            | {}          | 应用到引擎的 SQLAlchemy 执行选项 |
| `echo`              | boolean 或 "debug" | false       | 输出 SQL 日志              |
| `echo_pool`         | boolean 或 "debug" | false       | 输出连接池日志                |

connect\_args 和 execution\_options 均为开放 JSON 对象，具体子键由驱动或 SQLAlchemy 解释。已保存的 URL 连同凭据版本关联到配置代数；恢复配置备份可恢复旧绑定，默认部署连接仍由启动参数指定。

## 应用失败与重试

新增或改变且将被使用的存储连接需要在应用时成功准备；失败返回配置错误，最新配置保留未应用状态。修复后可重试同一代配置。连接变化不会迁移旧数据。

{% content-ref url="../../documentation/agents/database-storage.md" %}
[database-storage.md](../../documentation/agents/database-storage.md)
{% endcontent-ref %}

{% content-ref url="errors-api.md" %}
[errors-api.md](errors-api.md)
{% endcontent-ref %}
