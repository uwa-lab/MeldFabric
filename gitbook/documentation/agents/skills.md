---
description: 将 Markdown 说明导入技能库，指定可使用它的 Agent。
---

# 导入与挂载 Skill

Skill 适合保存写作规范、审核清单等可重复使用的说明。Agent 根据 `description` 判断何时读取正文。

## 编写说明文件

将以下内容保存为 `report.md`。文件开头的 `name` 和 `description` 均为必填项。

```markdown
---
name: report-writer
description: 用户要求根据访谈记录撰写研究报告时使用。
---

# 报告格式

1. 先概述结论，再按主题列出证据。
2. 每条证据注明访谈编号。
3. 将尚未验证的推测列入“待确认事项”。
```

## 导入技能库

打开 **管理后台** → **资源 → Skill → 添加 Skill**，选择文件所在的位置。

{% tabs %}
{% tab title="上传导入" %}
从浏览器选择 `report.md`。可一次上传多个 Markdown 文件或 ZIP 包，文件总大小上限为 **10 MiB**。

如需打包目录，请在各技能目录中放置 `SKILL.md`。

```
skills.zip
└── report-writer/
    └── SKILL.md
```
{% endtab %}

{% tab title="本地导入" %}
填写**服务所在机器**可读取的 Markdown 文件或目录路径。相对路径以 `state_dir` 为基准。

例如，使用默认工作目录时，输入 `skills` 可导入以下目录中的技能。

```
.meldfabric/
└── skills/
    └── report-writer/
        └── SKILL.md
```
{% endtab %}
{% endtabs %}

{% stepper %}
{% step %}
### 预览并选择

点击 **下一步**，核对名称和描述，勾选 `report-writer` 并导入。同名 Skill 无法重复导入。
{% endstep %}

{% step %}
### 挂载到 Agent

编辑目标 Agent，在 Skill 列表中选择 `report-writer`，保存并点击 **应用更新**。
{% endstep %}

{% step %}
### 验证输出

在调试对话中输入“请根据访谈 01 和 02 的记录撰写研究报告”，附上两份记录，检查证据编号和待确认事项。
{% endstep %}
{% endstepper %}

{% hint style="info" %}
导入后修改原文件不会更新已挂载的内容。可用新名称导入修订版，在 Agent 中替换原有选择并应用更新。
{% endhint %}

## 在 Skill 中使用工具

`allowed-tools` 可填写工具名称字符串或列表。需要调用工具时，还需给 Agent 挂载对应的[自定义工具](../extensions/tools.md)或 [MCP 服务](mcp-and-skills.md)。导入 Skill 不会授予权限或执行脚本。

## API 参考

{% content-ref url="../../api-reference/resource-import-api.md" %}
[resource-import-api.md](../../api-reference/resource-import-api.md)
{% endcontent-ref %}
