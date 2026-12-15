# HiMate WiFi 知识库

这里是项目的知识根。OpenFlow 连接时请选择本目录，目录里能看到 [config.yml](config.yml)、[原始资料](docs-raw/index.md)和[知识卡](knowledge/index.md)。

## 第一次使用

1. 按[使用指南](docs-llm-wiki/HiMate知识库使用指南.md)准备能力包，在 OpenFlow 启用知识库，选择目录并点「检查并连接」。
2. 在会话里直接问业务问题，例如「LLC 封装的帧格式是什么？」。库中有相关知识时，沿回答里的知识卡引用查看依据、适用条件和原文。
3. 如果这是空库，从「文件上传」保存原件，再点「开始入库」。工作流审阅并发布卡片后，才能从正式知识中查到相应结论。

## 日常任务

| 需要做什么 | 入口 |
|---|---|
| 找卡、读卡、追溯文档和代码 | 会话提问或使用 `hs-knowledge-query`，也可以在「知识」页浏览 |
| 整理对话结论或函数分析 | 用 `hs-knowledge-capture` 生成[分析稿](docs-raw/agent-notes/README.md)，确认后按原件入库 |
| 处理刚上传的文件 | 在完成弹窗或「上传记录」里点「开始入库」 |
| 处理其他新增、变更、删除或尚未读完的原件 | 运行「知识入库」工作流 `hs-knowledge-ingest` |
| 核对原件和已引用代码的变动 | 运行「知识治理巡检」工作流 `hs-knowledge-lint` |

## 工作原理

- [架构概览 PPT](docs-llm-wiki/himate-knowledge知识库架构概览.pptx) 展示知识生产、文档与代码关联、查询和回答。
- [架构设计](docs-llm-wiki/HiMate知识库架构设计.md) 说明组件如何协作、如何配置代码范围、哪些数据需要保留。
- [详细设计](docs-llm-wiki/HiMate知识库详细设计.md) 说明入库决策、独立审阅、巡检、版本回源和中断续办。
- [Agent 操作规则](AGENTS.md) 约定知识根、执行端、来源和写入边界。
