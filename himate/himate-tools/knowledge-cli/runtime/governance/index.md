# 治理规则导航

| 需要核对的内容 | 本包入口 |
|---|---|
| 卡 ID、文档与代码引用、定位和知识表达 | [卡片规范](specs/cards.md) |
| 六种决策与正式卡去向 | [生命周期](specs/lifecycle.md) |
| 来源标识、路径和版本 | [来源规范](specs/sources.md) |
| 处理记录与状态 | [记录规范](specs/records.md) |
| 只读检查边界 | [固定检查](specs/ci-runner.md) |
| 机器校验、业务执行和索引编写 | [Schema](schemas/)、[业务算法](contracts/)、[导航模板](templates/index.md) |

`framework.lock.yaml` 固定共享框架版本和摘要。知识根的 `governance/sources.lock.yaml` 单独记录本库的来源身份与处理进度。
