# HiMate 知识工具

在知识库所在的执行端准备 CLI，再按使用场景选择 MCP、文档模型或团队统计接收器。宿主上的 Skill 和 Workflow 独立部署。

| 任务 | 工具与入口 | 执行位置 |
|---|---|---|
| 准备环境、更新或排障 | [CLI 安装与部署](knowledge-cli/docs/DEPLOY.md) | 知识库所在机器的实际运行账户 |
| 从终端查询或治理知识 | [Knowledge CLI](knowledge-cli/README.md) | 同一执行端 |
| 将知识工具接入 Agent | [Knowledge MCP](knowledge-mcp/README.md) | 与配套 CLI 同一执行端 |
| 为文档转换准备离线模型 | [OCR 模型包](knowledge-cli/distribution/models/README.md) | 解析文档的执行账户 |
| 配置每日上报与离线补传 | [客户端上报](knowledge-cli/docs/USAGE-COLLECTION.md) | 记录检索和读卡的 CLI 账户 |
| 接收团队统计、查看看板 | [统计接收器](knowledge-collector/README.md) | 单独的接收电脑，只需 Python |

Windows 通过 Samba 选择 Linux 知识库时，宿主通过已配置的 SSH 连接在 Linux 上执行命令。仅使用浏览器访问 Linux 宿主时，浏览器所在电脑无需安装工具。

多库检索按宿主提供的工具参数调用。OpenFlow 的项目聚合接口默认一次 `knowledge_search` 覆盖当前项目的授权库，按命中项的 `library_id` 读卡、回源。直接接入多根 MCP 时，调用方逐次传入已授权的 `knowledge_root`，各库可并行搜索。CLI 逐库使用 `--knowledge-root`。

维护者可查阅 [CLI 文档目录](knowledge-cli/docs/README.md)和 [npm 发布步骤](knowledge-cli/docs/NPM-PUBLISH.md)。
