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

**管理后台**“运行诊断”可查看最新与运行配置、当前进程、共享系统库中其他实例的状态、执行记录和资源问题。实例状态结合心跳判断，不是永远停留在最后一次写入的“ready”。

“系统设置”管理工作空间名称/时区、维护间隔、HTTP 启动设置、管理员 Key、快照和备份。

## 常见问题入口

<table data-view="cards"><thead><tr><th></th><th></th><th data-hidden data-card-target data-type="content-ref"></th></tr></thead><tbody><tr><td><strong>端点或配置没生效</strong></td><td>检查应用状态、运行配置和预警。</td><td><a href="../../help-center/configuration.md">configuration.md</a></td></tr><tr><td><strong>调用失败或返回冲突</strong></td><td>按错误码检查身份、凭据和运行状态。</td><td><a href="../../help-center/errors.md">errors.md</a></td></tr><tr><td><strong>没有续聊或输出不流式</strong></td><td>核对快照、消息 ID 和代理设置。</td><td><a href="../../help-center/conversations.md">conversations.md</a></td></tr></tbody></table>
