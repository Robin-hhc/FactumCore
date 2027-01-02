# FactumCore

FactumCore 把项目原件和代码依据整理成可追溯的知识卡。提问时可以直接用项目里的术语。有匹配资料时，沿回答里的卡片链接查看适用范围、原文和实现。

> 先问「LLC 封装的帧格式是什么？」
> 再追问「这个结论适用于哪个协议版本？对应的实现在哪？」

## 三个模块如何配合

| 模块 | 代码位置 | 职责 |
|---|---|---|
| 知识工具（CLI + MCP） | [himate-tools](himate/himate-tools/README.md) | MCP 把获准的工具提供给宿主，CLI 在数据所在端完成检索、校验和发布 |
| 知识仓 | [himate-knowledge-wifi-mp](himate/himate-knowledge-wifi-mp/README.md) | 随项目保存原件、知识卡和来源登记，通过 `config.yml` 关联配套代码 |
| 能力包（Skill + Workflow） | [himate-skills](himate/himate-skills/README.md) | Skill 指导 Agent 查证与写卡，Workflow 安排入库和巡检的节点、复核与返工 |

OpenFlow 加载能力包并管理项目关联。会话可查询多个授权库，每次写任务只针对一个知识仓。见[组件与调用关系](himate/himate-knowledge-wifi-mp/docs-llm-wiki/HiMate知识库架构设计.md#2-组件与调用关系)。

## 从这里开始

| 想做的事 | 入口 |
|---|---|
| 连接已有知识库，第一次提问 | [使用指南](himate/himate-knowledge-wifi-mp/docs-llm-wiki/HiMate知识库使用指南.md) |
| 从空库开始，上传原件、入库、查看卡片和巡检 | [WiFi 知识库](himate/himate-knowledge-wifi-mp/README.md) |
| 为宿主部署 Skill 和工作流 | [能力包安装](himate/himate-skills/README.md) |
| 安装、更新或排查 CLI 和 MCP | [执行端环境](himate/himate-tools/knowledge-cli/docs/DEPLOY.md) |
| 理解文档、卡片与代码的关系 | [架构概览 PPT](himate/himate-knowledge-wifi-mp/docs-llm-wiki/himate-knowledge知识库架构概览.pptx) · [架构设计](himate/himate-knowledge-wifi-mp/docs-llm-wiki/HiMate知识库架构设计.md) · [工作流详解](himate/himate-knowledge-wifi-mp/docs-llm-wiki/HiMate知识库详细设计.md) |

`main` 提供空库模板。新建知识库时先配置代码范围，再上传原件并完成入库。要复现实例，请从主仓[导出 test 样本](docs/README.md#从-test-导出样本)。

## 开发与维护

从[贡献指南](CONTRIBUTING.md)创建分支并提交 PR。开发环境、研究与历史性能结果见[开发手册](docs/README.md)。维护者可直接进入[验收目录](docs/acceptance/README.md)、[配套发行](docs/release.md)或[周版验收](docs/acceptance/weekly-beta.md)。

本仓的 [MIT 许可证](LICENSE)与 [CLI](himate/himate-tools/knowledge-cli/LICENSE)、[MCP](himate/himate-tools/knowledge-mcp/LICENSE) 包的声明一致。模型包保留原有声明，相关材料见[模型说明](himate/himate-tools/knowledge-cli/distribution/models/README.md)。第三方代码保留[原许可及来源](himate/himate-tools/knowledge-cli/runtime/governance/contracts/code_evidence.LICENSE)。
