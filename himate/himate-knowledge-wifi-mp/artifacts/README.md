# 本机索引、缓存和报告

| 相对本目录的位置 | 用途 |
|---|---|
| `knowledge.sqlite` | 正式卡检索、关联查询、发布视图，以及维护批次的固定输入与发布恢复标记 |
| `usage.sqlite`、`usage-gap-*` | 本库的使用统计、事件去重记录和统计缺口标记，独立于可重建的索引 |
| `ingest/parsed/` | 全文转换和阅读缓存 |
| `ingest/latest.json` | 最近的文档入库回执（P5） |
| `maintenance/latest.json` | 最近的代码引用维护回执（L6） |
| `patrol/latest.json` | 最近的巡检汇总（L8） |
| `query/` | 查询报告 |
| `sources/` | 指定来源及版本的回源材料 |
| `source-read/<read_id>/` | 独立提取的临时阅读材料，读完使用 `source release` 按 ID 释放 |

来源身份与进度见[来源登记](../governance/AGENTS.md)。本目录只提交本说明，独立迁移时核对目标仓忽略规则。各类回执单独更新，核对本轮结果时请确认批次和时间。

维护进行中或发布中断时，保留本目录、`.build/` 和 `.scratch/knowledge-workflow/`，先按[续办步骤](../docs-llm-wiki/HiMate知识库详细设计.md#63-命令分派与工作流续办)核实状态。任务结束且正式数据、原件齐全时可重新生成索引和解析缓存。[使用统计](../docs-llm-wiki/HiMate知识库架构设计.md#8-使用统计与团队汇总)不能从知识卡重建，清理缓存时保留统计文件，按需单独备份。
