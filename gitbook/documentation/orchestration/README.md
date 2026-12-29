---
description: 先选择协作方式，再配置成员、任务与执行路径。
---

# 编排：多 Agent 协作

| 模式            | 谁决定下一步              | 常见用途              |
| ------------- | ------------------- | ----------------- |
| Agent as Tool | 协调 Agent 根据工具描述决定   | 一个面向用户的助手调用多个专家   |
| Swarm         | 多个平级 Agent 根据职责自主交接 | 开放式协作、专家之间自主分工    |
| Graph         | 节点、边和条件约束执行路径       | 分支、汇合、受控循环和复杂任务流程 |
| Workflow      | 预先配置的任务及依赖          | 固定步骤、并行准备后汇总      |

<table data-view="cards"><thead><tr><th></th><th></th><th data-hidden data-card-target data-type="content-ref"></th></tr></thead><tbody><tr><td><strong>Agent as Tool</strong></td><td>让一个协调助手按需调用专家。</td><td><a href="agent-as-tool.md">agent-as-tool.md</a></td></tr><tr><td><strong>Swarm</strong></td><td>让多个平级专家自主交接。</td><td><a href="swarm.md">swarm.md</a></td></tr><tr><td><strong>Graph</strong></td><td>通过节点、边与条件控制路径。</td><td><a href="graph.md">graph.md</a></td></tr><tr><td><strong>Workflow</strong></td><td>按任务依赖组织执行。</td><td><a href="workflow.md">workflow.md</a></td></tr></tbody></table>

{% hint style="warning" %}
需要连续聊天时，优先选择单 Agent 或 Agent as Tool。其他三种编排按单次完整任务组织输入。
{% endhint %}
