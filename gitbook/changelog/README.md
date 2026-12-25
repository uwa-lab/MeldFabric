# 更新日志

{% updates format="full" %}

{% update date="2026-12-25" tags="beta" %}

## v0.1.1-beta.2

### 新增功能

- Preview configuration transfers and endpoint changes
- Select configuration dependencies and review import decisions
- Show model providers first and clarify update and database export actions
- Unify configuration backups and move database checks to diagnostics
- Replace database backups with encrypted configuration transfers
- Snapshot and restore the active workspace and its access settings
- Support selective exports and version-based imports
- Record workspace activity and trace agent execution
- Show named workspace events and enable console logs by default
- Configure workspace encryption keys and remove stored admin key prefixes

### 问题修复

- Explain registration conflicts across services sharing a database
- Keep the deployment database available in storage selectors
- Refine HTTP startup settings and stabilize configuration previews
- Match MySQL's reflected default for revoked_by_publication

### 功能改进

- Share configuration details across import and export previews

### 文档更新

- Restore missing beta.2 entries
- Update setup steps and database export terminology

[查看完整发布说明](https://github.com/uwa-lab/MeldFabric/releases/tag/v0.1.1-beta.2)

{% endupdate %}

{% update date="2026-12-23" tags="beta" %}

## v0.1.1-beta.1

[查看完整发布说明](https://github.com/uwa-lab/MeldFabric/releases/tag/v0.1.1-beta.1)

{% endupdate %}

{% update date="2026-12-14" tags="stable" %}

## v0.1.0

### 构建与发布

- 现在可以直接运行 `meldfabric serve` 启动服务，用 `--load` 加载自定义工具、插件和其他能力。
- 在模型目录中管理服务商和模型。将 Skill 导入资源池后，可以为每个 Agent 单独选择要使用的 Skill。
- 通过 A2A 发布 Agent，也可以接入其他服务发布的 Agent。原有私有远程调用协议已移除。

### 部署与维护

- 系统配置与 Agent 会话可以使用不同的数据库。系统表结构由 Alembic 管理。
- 可以在启动时指定 HTTP 服务参数，后台会标出由代码锁定的设置。
- 修复了审批提示文本在 AG-UI 中显示异常的问题。配置校验失败时，后台会显示具体原因。

[查看完整发布说明](https://github.com/uwa-lab/MeldFabric/releases/tag/v0.1.0)

{% endupdate %}

{% update date="2026-11-20" tags="beta" %}

## v0.1.0-beta.2

- 修复了通过安装包部署后，管理后台因缺少静态资源而无法打开的问题。
- 统一了后台编辑器的表单处理方式，修复了发布流水线上传 GitHub Release 附件时的分支识别问题。

[查看版本差异](https://github.com/uwa-lab/MeldFabric/compare/v0.1.0-beta.1...v0.1.0-beta.2)

{% endupdate %}

{% update date="2026-11-20" tags="beta" %}

## v0.1.0-beta.1

MeldFabric 首个公开测试版。你可以用 Python 注册工具，在管理后台配置模型、创建 Agent 和多 Agent 编排，再将它们发布为可调用的服务端点。

[查看完整发布说明](https://github.com/uwa-lab/MeldFabric/releases/tag/v0.1.0-beta.1)

{% endupdate %}

{% endupdates %}
