---
description: 模块导入、注册标识与代码变更对配置的影响。
---

# 代码注册与稳定标识

代码注册用于将 Python 实现加入当前进程的能力目录。注册信息包含稳定标识、说明，以及由函数签名或配置模型生成的 Schema。

## 导入能力模块

在业务模块中声明工具或其他扩展，并在启动入口导入该模块。例如，将以下工具保存为 `capabilities.py`：

```python
from meldfabric import register

@register.tool(
    id="guide.tools.echo",
    description="返回调用方提供的文本。",
)
def echo(text: str) -> str:
    return text
```

启动入口 `app.py` 显式导入能力模块：

```python
import capabilities
from meldfabric import AgentKit

if __name__ == "__main__":
    AgentKit().run()
```

Python 执行导入语句时运行装饰器，随后**管理后台**可以读取能力目录。仅将文件放入某个目录不会注册实现。大型业务项目可以将能力拆分到多个模块，由包入口统一导入。

## 实现标识与配置实例

| 对象        | 标识来源            | 引用关系                     |
| --------- | --------------- | ------------------------ |
| 代码实现      | 装饰器 `id`，建议显式设置 | **管理后台**配置通过该 ID 选择实现    |
| 配置实例      | 系统生成独立 ID       | Agent 关联具体实例，不直接关联一套临时参数 |
| 同一实现的多个实例 | 共用实现 ID，各有实例 ID | 可以分别配置审计频道等参数            |

建议使用稳定 ID，例如 `company.hooks.audit`。未指定时，系统根据能力类型、模块路径和限定名称生成；移动模块或改名会改变自动 ID，原引用不会自动迁移。

Tool 和 Graph 条件的配置方式见[扩展概述](./)。

## 代码变更与配置校验

| 变更                 | 影响与处理                 |
| ------------------ | --------------------- |
| 修改函数内部逻辑           | 重启加载新实现，原配置继续使用       |
| 修改参数、Schema 或默认值   | 重新校验已有配置，检查资源失效预警     |
| 修改 ID，或改变自动 ID 的来源 | 产生新实现标识，检查并重新关联旧引用    |
| 移除实现或不再导入模块        | 对应能力不可用，检查受影响的实例与执行路径 |

{% hint style="warning" %}
Graph 条件失效时，对应边恢复为无条件；Intervention 失效时，该干预不再参与执行。部署前应检查预警并验证相关路径。
{% endhint %}

配置备份不包含 Python 源码。多 Worker 或多实例必须加载一致的业务能力，见[部署要求](../deployment/scaling.md)。

## API 参考

{% content-ref url="../../api-reference/decorators/" %}
[decorators](../../api-reference/decorators/)
{% endcontent-ref %}
