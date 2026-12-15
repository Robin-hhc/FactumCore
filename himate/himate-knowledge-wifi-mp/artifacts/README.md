# 本机索引、缓存和报告

| 相对本目录的位置 | 用途 |
|---|---|
| `knowledge.sqlite` | 正式卡的检索索引、关联查询与发布视图 |
| `ingest/parsed/` | 全文转换和阅读缓存 |
| `ingest/latest.json` | 最近的入库回执 |
| `query/`、`patrol/` | 查询产物与巡检汇总 |
| `sources/` | 指定来源及版本的回源材料 |
| `source-read/<read_id>/` | 独立提取的临时阅读材料，读完使用 `source release` 按 ID 释放 |

来源身份与进度见[来源登记](../governance/AGENTS.md)。本目录只提交本说明，独立迁移时核对目标仓忽略规则。任务进行中保留现场，所需报告另行保存。原件和正式数据齐全时可重新生成索引和解析缓存。[使用统计](../docs-llm-wiki/HiMate知识库架构设计.md#8-使用统计与团队汇总)单独保存在执行端的工具状态目录中。
