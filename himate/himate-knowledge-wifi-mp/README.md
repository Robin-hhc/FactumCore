# HiMate WiFi 知识库

这里是 WiFi 项目的**知识仓**。连接时选本目录。团队用 [config.yml](config.yml) 指向配套代码，维护[原件](docs-raw/index.md)、[知识卡](knowledge/index.md)和[来源登记](governance/AGENTS.md)。宿主加载 Skill 与 Workflow，执行端运行 CLI 与 MCP。各模块可分别部署，见[架构设计](docs-llm-wiki/HiMate知识库架构设计.md#2-组件与调用关系)。

## 第一次使用

1. 按[使用指南](docs-llm-wiki/HiMate知识库使用指南.md)准备能力包，在 OpenFlow 启用知识库，将本目录关联到当前项目。多库项目查询时可覆盖全部授权库，上传和入库时先选定目标库。
2. 在会话里直接问业务问题，例如「LLC 封装的帧格式是什么？」。库中有相关知识时，沿回答里的知识卡引用查看依据、适用条件和原文。
3. 如果这是空库，从「文件上传」保存原件，再点「开始入库」。工作流审阅并发布卡片后，才能从正式知识中查到相应结论。

## 日常任务

| 需要做什么 | 入口 |
|---|---|
| 找卡、读卡、追溯文档和代码 | 会话提问或使用 `hs-knowledge-query`，也可以在「知识」页浏览 |
| 整理对话结论或函数分析 | 用 `hs-knowledge-capture` 生成[分析稿](docs-raw/agent-notes/README.md)，确认后按原件入库 |
| 检查已引用来源的路径及文件是否可用 | 用 `hs-knowledge-maintain` 做只读审计 |
| 处理刚上传的文件 | 在完成弹窗或「上传记录」里点「开始入库」 |
| 处理其他新增、变更、删除或尚未读完的原件 | 运行「知识入库」工作流 `hs-knowledge-ingest` |
| 核对原件和已引用代码的变动 | 运行「知识治理巡检」工作流 `hs-knowledge-lint` |
| 将已发布结果共享到独立知识仓 | 工作流结束后按[业务版本与提交](docs-llm-wiki/HiMate知识库详细设计.md#32-业务版本与提交)核对全仓变更、提交与上传授权 |

## 工作原理

- [架构概览 PPT](docs-llm-wiki/himate-knowledge知识库架构概览.pptx) 展示工具调用、知识卡与文档和代码的关系，以及会话问答示例。
- [架构设计](docs-llm-wiki/HiMate知识库架构设计.md) 说明各组件如何协作。部署时查看[工具运行在哪台机器](docs-llm-wiki/HiMate知识库架构设计.md#3-部署方式与执行端)，搬库时核对[路径和数据](docs-llm-wiki/HiMate知识库架构设计.md#5-知识模型与存储)。
- 排查检索结果差异时，先确认[索引和视图版本](docs-llm-wiki/HiMate知识库架构设计.md#7-索引缓存与并发)。了解本库概览和团队看板的计数范围，见[使用统计与团队汇总](docs-llm-wiki/HiMate知识库架构设计.md#8-使用统计与团队汇总)。
- [详细设计](docs-llm-wiki/HiMate知识库详细设计.md) 说明[任务入口](docs-llm-wiki/HiMate知识库详细设计.md#11-能力包入口与节点)、入库决策、独立审阅、巡检与版本回源。任务中断时先看[命令分派与工作流续办](docs-llm-wiki/HiMate知识库详细设计.md#63-命令分派与工作流续办)。
- [Agent 操作规则](AGENTS.md) 约定知识根、执行端、来源和写入边界。
