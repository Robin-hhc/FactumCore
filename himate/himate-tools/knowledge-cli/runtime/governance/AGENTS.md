# 共享治理资产入口

本目录维护 Schema、规范、共用业务算法和导航模板。先读[治理规则](index.md)。每个知识根的 `governance/sources.lock.yaml` 记录本库的来源身份、版本和处理进度。

`framework.lock.yaml` 固定共享治理字节，`../manifest.json` 固定运行包和框架锁。修改受锁资产时同步更新版本和摘要。锁与 Schema 只做机械检查，P4 仍由独立 Agent 审阅内容。

新卡字段遵循[卡片规范](specs/cards.md)，写作模板由独立的 `hs-knowledge-view-materialize` Skill 提供。
