# 共享治理资产入口

先按[治理规则导航](index.md)选择适用规范。这里保存 Schema、规范、共用业务算法与导航模板。领域知识根保存原件、正式卡及各自的 `governance/sources.lock.yaml`。操作前确认执行端和目标知识根。

- 原件新增、修改、删除、恢复或未读完时走文档入库。代码巡检仅复核已有引用，详见[来源规范](specs/sources.md)。
- 新卡字段遵循[卡片规范](specs/cards.md)。写卡模板由独立的 `hs-knowledge-view-materialize` Skill 提供。机器检查通过后仍需独立审阅内容。
- 同一知识根的写流程串行执行。任务中断先核对[处理记录和恢复规则](specs/records.md#中断与恢复)，不要用新扫描探测未决批次。

`framework.lock.yaml` 固定共享治理资产的字节摘要，`../manifest.json` 固定运行包和框架锁。修改受锁资产时同步更新版本和摘要。
