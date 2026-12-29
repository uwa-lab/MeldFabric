---
description: 为 Agent 接入远程工具，以及可按需读取的技能说明。
---

# 使用 MCP 与 Skill

{% tabs %}
{% tab title="MCP：接入可调用工具" %}
## 连接 MCP 服务

当前支持 `streamable_http` 传输。

配置内容包括服务名、URL、超时、自定义 Header，以及可选凭据。默认凭据发送为：

```http
Authorization: Bearer <credential>
```

若服务使用 `X-API-Key`，把凭据 Header 改为 `X-API-Key`，凭据 scheme 留空。

保存后可以测试可达性和查看远端工具。把 MCP 服务挂载到 Agent 后，其工具才会进入该 Agent 的可用工具集合。

连接按使用需要建立；测试使用独立连接，不会替换正在被推理使用的连接。不同工具来源最终暴露给同一 Agent 的工具名称不能冲突。
{% endtab %}

{% tab title="Skill：按需读取说明" %}
## 准备 Skill 目录

Skill 是一份可被模型发现和按需读取的说明，不等于 Python 工具，也不自动拥有执行代码的能力。

Skill 目录建议放在 MeldFebric 的工作路径中，添加 Skill 目录时若使用相对路径，则会以该工作路径为根路径。

> 实例化 `AgentKit` 时，通过 `state_dir` 参数设置工作路径，默认为 `.meldfabric`

目录结构：

```
skills/
├── report_writer/
│   └── SKILL.md
└── fact_checker/
    └── SKILL.md
```

`report_writer/SKILL.md`：

```markdown
---
name: report_writer
description: 将研究材料整理成包含摘要、证据和结论的中文报告。
---

# 报告写作

1. 先确认报告主题和读者。
2. 将已经取得的事实与推测分开。
3. 输出摘要、主要发现、证据、局限与结论。
4. 缺少来源时明确说明，不编造链接。
```

使用流程：

1. 在“资源 → Skill 目录”添加 `skills` 的路径。
2. 扫描并查看发现的 Skill、错误和覆盖情况。
3. 在“扩展 → 插件”创建内置 AgentSkills 配置，选择一个或多个 Skill 目录。
4. 把该插件挂到 Agent。
5. 保存并应用配置。

扫描规则是目录下的 `*/SKILL.md`。Frontmatter 必须有非空 `name` 和 `description`。可写 `allowed-tools` 字符串或列表来声明使用工具，但它不会替你注册或挂载工具，也不是权限系统。

多个来源按 `order` 从小到大处理，后处理的同名 Skill 覆盖先处理的；相同 `order` 按资源列表顺序。建议给不同来源明确排序，避免同名歧义。

AgentSkills 的 `strict` 控制技能加载校验。当前不提供脚本执行或沙箱能力，不要把 Skill 当作 shell 脚本入口。Skill 内容不是配置快照的一部分；更新文件后应重新扫描核对，必要时重新应用配置或重启，不能用配置快照恢复文件内容。
{% endtab %}
{% endtabs %}

{% hint style="warning" %}
Skill 的 `allowed-tools` 是说明声明，不会自动注册、挂载工具或建立权限。当前 AgentSkills 不提供 shell、脚本执行或沙箱能力。
{% endhint %}
