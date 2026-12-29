---
description: MeldFabric 是一个面向 Python 开发者的 Agent 服务开发框架，通过可视化配置快速构建并发布 Agent
icon: house
layout:
  width: wide
  title:
    visible: true
  description:
    visible: true
  tableOfContents:
    visible: false
  outline:
    visible: false
  pagination:
    visible: false
  metadata:
    visible: false
  tags:
    visible: true
  actions:
    visible: true
  anchors:
    visible: false
---

# MeldFabric

这是一个由配置驱动的 **Strands Agents** 服务库。将你的业务函数组织为可复用能力，在**管理后台**配置 Agent、协作方式和发布端点，再接入自己的产品。

<table data-view="cards"><thead><tr><th></th><th></th><th data-hidden data-card-target data-type="content-ref"></th><th data-hidden data-card-cover data-type="image">Cover image</th></tr></thead><tbody><tr><td><strong>快速上手</strong></td><td>从安装，到启动第一个可调用的 Agent 服务</td><td><a href="documentation/getting-started/quickstart.md">quickstart.md</a></td><td><a href=".gitbook/assets/Learning-amico.svg">Learning-amico.svg</a></td></tr><tr><td><strong>开发业务能力</strong></td><td>用 Tool、Plugin、Hook 和 Intervention 扩展你的 Agent</td><td><a href="documentation/extensions/">extensions</a></td><td><a href=".gitbook/assets/Programming-amico.svg">Programming-amico.svg</a></td></tr><tr><td><strong>多 Agent 协作</strong></td><td>按任务选择 Agent as Tool、Swarm、Graph 或 Workflow</td><td><a href="documentation/orchestration/">orchestration</a></td><td><a href=".gitbook/assets/Online world-amico.svg">Online world-amico.svg</a></td></tr><tr><td><strong>API 参考</strong></td><td>查阅 Python 入口、协议与 HTTP 接口</td><td><a href="api-reference/">api-reference</a></td><td><a href=".gitbook/assets/At the office-amico.svg">At the office-amico.svg</a></td></tr></tbody></table>

## 接下来怎么做

{% stepper %}
{% step %}
#### 快速上手

从几行简单的代码 [创建你的第一个 Agent 服务](documentation/getting-started/quickstart.md)，了解服务特性
{% endstep %}

{% step %}
#### 配置服务

在**管理后台**中 [配置你的服务](documentation/agents/)，添加模型、创建 Agent 与编排，生成一个真正可运行的 Agent
{% endstep %}

{% step %}
#### 扩展 Agent 能力

将现有 Python 业务交给 Agent。[封装工具、插件、钩子](documentation/extensions/)，为你的 Agent 挂载这些能力
{% endstep %}

{% step %}
#### 发布 Agent

在**管理后台**中选择你的开放协议，[创建端点与访问 Key](documentation/integration/endpoints.md)，发布你的 Agent 接口
{% endstep %}

{% step %}
#### 部署与运维

在 [服务部署](documentation/deployment/) 上线前，需要注意这些建议
{% endstep %}
{% endstepper %}

{% hint style="info" %}
**管理后台**用于配置和调试。终端用户界面、账户体系和业务权限由接入项目提供。[查看当前能力边界](documentation/concepts/scope.md)。
{% endhint %}

{% embed url="https://github.com/uwa-lab/MeldFabric" %}
