---
description: 检查已应用端点、当前进程和其他实例的同步状态。
---

# 查看健康与运行诊断

| 地址                       | 用途                      |
| ------------------------ | ----------------------- |
| `/health`、`/health/live` | 服务存活                    |
| `/health/management`     | 管理能力健康状态，关闭**管理后台**后不可用 |
| `/health/business`       | 业务状态                    |
| `/ready`                 | 已应用端点的就绪信息和不可用原因        |

## 在**管理后台**排查

| 现象            | 检查位置                                          |
| ------------- | --------------------------------------------- |
| 保存后调用结果未变     | **运行诊断** 中对比最新、运行和当前实例配置编号                    |
| 只有部分请求失败      | 检查各实例的状态、配置编号和资源预警                            |
| 会话无法保存或记忆读取失败 | **运行诊断 → 数据库连接**，分别检查系统库和 Agent 库，再核对自定义连接    |
| 需要定位单次请求      | 保留响应头 `X-Request-ID`，按[日志查询步骤](logs.md)定位运行记录 |

[配置备份](snapshots.md)、[导出与导入](configuration-transfer.md)位于 **系统设置 → 系统配置管理**。

## 常见问题入口

<table data-view="cards"><thead><tr><th></th><th></th><th data-hidden data-card-target data-type="content-ref"></th></tr></thead><tbody><tr><td><strong>端点或配置没生效</strong></td><td>检查应用状态、运行配置和预警。</td><td><a href="../../help-center/configuration.md">configuration.md</a></td></tr><tr><td><strong>调用失败或返回冲突</strong></td><td>按错误码检查身份、凭据和运行状态。</td><td><a href="../../help-center/errors.md">errors.md</a></td></tr><tr><td><strong>没有续聊或输出不流式</strong></td><td>核对快照、消息 ID 和代理设置。</td><td><a href="../../help-center/conversations.md">conversations.md</a></td></tr></tbody></table>
