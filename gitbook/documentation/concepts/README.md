---
description: 理解工作空间、资源、Agent、编排与端点之间的关系。
---

# 核心概念

## 从业务代码到服务

```mermaid
flowchart LR
    Code[Python 业务能力] --> Registry[导入并注册]
    Registry --> Resources[资源与配置实例]
    Resources --> Agent[Agent]
    Agent --> Orchestration[可选编排]
    Agent --> Endpoint[发布端点]
    Orchestration --> Endpoint
    Endpoint --> Client[业务客户端]
```

<table data-view="cards"><thead><tr><th></th><th></th><th data-hidden data-card-target data-type="content-ref"></th></tr></thead><tbody><tr><td><strong>对象与资源</strong></td><td>工作空间、数据库、Agent 和端点各自负责什么。</td><td><a href="objects.md">objects.md</a></td></tr><tr><td><strong>配置如何生效</strong></td><td>区分保存、应用、运行配置和快照。</td><td><a href="configuration-lifecycle.md">configuration-lifecycle.md</a></td></tr><tr><td><strong>上下文与记忆</strong></td><td>区分上下文裁剪、会话快照和长期记忆。</td><td><a href="context-and-memory.md">context-and-memory.md</a></td></tr><tr><td><strong>能力边界</strong></td><td>确认当前实现覆盖的范围。</td><td><a href="scope.md">scope.md</a></td></tr></tbody></table>
