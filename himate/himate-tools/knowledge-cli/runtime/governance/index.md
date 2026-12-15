# 治理规则导航

以执行端选定的知识根为准。调用 CLI 时显式传 `--knowledge-root`，使用 Knowledge MCP 时沿用连接的知识根。工具负责检查和落位，作者及独立审阅者负责核实结论。

| 任务 | 入口 |
|---|---|
| 填写卡头、追溯文档和代码 | [卡片规范](specs/cards.md) |
| 决定新建、更新、合并、拆分、退役或暂缓 | [生命周期](specs/lifecycle.md) |
| 处理被撤回的原件及受影响的卡 | [文档撤回和恢复](specs/sources.md#文档撤回和恢复) |
| 复核代码变更或单纯的行号移动 | [已引用代码的复核](specs/sources.md#已引用代码的复核) |
| 分批审阅长文档、查原文件与历史版本 | [来源规范](specs/sources.md) |
| 判断发布进度、查回执、恢复异常批次 | [记录规范](specs/records.md) |
| 区分正式库校验、候选检查和独立审阅 | [固定检查](specs/ci-runner.md) |
| 核对字段约束、业务实现和导航格式 | [Schema](schemas/)、[业务算法](contracts/)、[导航模板](templates/index.md) |

`framework.lock.yaml` 固定本工具的治理资产版本和摘要。每个知识根的 `governance/sources.lock.yaml` 另行保存来源身份、处理进度和历史定位。更新工具时保留各库的来源登记。
