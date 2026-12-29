---
description: 每个进程拥有独立运行时，通过共享存储协调配置与会话。
---

# 多 Worker 与多实例部署

## 多 Worker

`workers > 1` 会启动多个 Python 进程。每个进程都有 HTTP 接口和 Agent 运行时，不是只复制接口而共享一份 Python 算法对象。

同一个会话的连续请求可以被不同 Worker 处理。可靠续聊依赖共享的持久化配置，而不是依赖流量总落在原进程。

使用示例：

```python
import capabilities
from meldfabric import AgentKit


if __name__ == "__main__":
    AgentKit().run(host="0.0.0.0", port=8000, workers=4)
```

使用 CLI 时，显式加载同一个能力模块：

```bash
meldfabric serve --load capabilities --host 0.0.0.0 --port 8000 --workers 4
```

要求：

* `run()` 放在 `if __name__ == "__main__":` 保护内，避免子进程重复启动服务。
* 注册能力放在可导入模块，如 `capabilities.py`，不要直接定义在作为 `__main__` 执行的入口文件里再开启多 Worker。
* 自定义身份解析器使用 `identity_resolver_path`，自定义能力注册表使用 `capability_registry_path`；CLI 对应 `--identity-resolver` 和 `--capability-registry`。
* 所有 Worker 使用相同的 system\_db、agent\_db 与工作空间加密密钥；自定义会话/记忆连接也必须能被各 Worker 访问。

**管理后台**改 Worker 数量后，要用符合这些条件的入口重启。

## 多实例与 Kubernetes

多个独立服务使用同一系统数据库共享配置，并为默认 Agent 数据库与自定义连接提供一致的访问配置。每个请求只会由负载均衡选中的一个实例处理，不会自动广播到所有 Pod。

各实例应使用一致的业务代码、依赖和注册目录。注册能力不一致时，系统会报告能力目录不一致，保存或应用可能被拒绝。

多实例需要使用者准备可靠共享的数据库和密钥，需要从服务端路径导入 Skill 时，请确保处理导入请求的实例能读取源文件。SQLite 共享卷的文件系统语义、容器存储和数据库可用性属于部署环境要求；实际多节点部署优先考虑 MySQL 或 PostgreSQL。

{% hint style="warning" %}
能力目录需要一致：所有实例应导入相同的业务能力，使用相同代码、依赖、数据库和工作空间密钥。
{% endhint %}

## 部署连接与配置应用

部署时为每个实例设置相同的 system\_db、agent\_db、业务代码与密钥。配置备份保存 Agent 的存储绑定，不保存这两个启动 URL；修改部署连接后需重启相应实例。

## CLI 用法

{% content-ref url="cli.md" %}
[cli.md](cli.md)
{% endcontent-ref %}
