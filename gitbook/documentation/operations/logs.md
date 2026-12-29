---
description: 从客户端收到的请求 ID 查找一次调用的日志。
---

# 查看日志与定位请求

## 查找一次失败的调用

1. 在客户端保留响应头 `X-Request-ID`、请求时间和 HTTP 状态码。
2. 在处理请求的服务实例上，按完整 `request_id` 搜索日志。
3. 找到对应的 `run_id` 后，继续按运行 ID 查找工具调用、中断、恢复或取消的记录。

```bash
# 将示例值替换为实际响应头中的 ID
grep -F 'your-request-id' .meldfabric/log/meldfabric.log
```

多实例部署中，可用 `instance_id` 区分实例，用 `workspace_id` 确认工作空间。日志目录跟随 `state_dir`。

## 控制日志输出

| 启动方式                           | 控制台        | 文件            |
| ------------------------------ | ---------- | ------------- |
| `meldfabric serve --debug`（默认） | 详细日志，标识符缩写 | 保留完整标识符       |
| `meldfabric serve --no-debug`  | 关闭详细调试输出   | 保留 INFO 及以上级别 |

Python 启动时使用 `AgentKit(debug=False)` 关闭详细调试输出。日志文件 `meldfabric.log` 达到 50 MiB 后轮转，最多保留 5 个历史文件。

{% hint style="info" %}
提交问题时，附上相关时间段的日志片段。移除访问 Key、数据库连接串、业务消息和用户身份信息。
{% endhint %}

{% content-ref url="diagnostics.md" %}
[diagnostics.md](diagnostics.md)
{% endcontent-ref %}

{% content-ref url="../../help-center/reporting.md" %}
[reporting.md](../../help-center/reporting.md)
{% endcontent-ref %}
