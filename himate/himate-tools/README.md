# HiMate 知识工具

本目录维护独立发行的知识工具，供本机、SSH 执行端和不同宿主使用。

可选启用[每日统计上报](knowledge-cli/docs/USAGE-COLLECTION.md)：CLI 在实际执行端本地计数、每天批量上报和离线补传；接收电脑单独运行 [Knowledge 统计接收器](knowledge-collector/README.md)，提供团队看板。

| 目录 | 交付 |
|---|---|
| [knowledge-cli/](knowledge-cli/README.md) | `@himate/knowledge-cli`、全局 `knowledge` 命令、治理运行时及独立 OCR 模型包 |
| [knowledge-mcp/](knowledge-mcp/README.md) | `@himate/knowledge-mcp`，将兼容 CLI 的能力接入不同 Agent 宿主 |
| [knowledge-collector/](knowledge-collector/README.md) | Python 标准库独立接收程序、团队统计看板和 CSV 导出，无需 CLI/MCP |

CLI 安装、环境准备和升级见[安装与部署](knowledge-cli/docs/DEPLOY.md)，开发与验证见[开发文档](knowledge-cli/docs/README.md)。Skill、Workflow 和能力安装入口由相邻的 [himate-skills](../himate-skills/README.md) 提供。

```sh
npm install -g @himate/knowledge-cli --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
knowledge --version
knowledge setup
```

CLI 源码归位不改变 npm 包名、命令或账户下的 `~/.himate/knowledge` 安装根。独立 MCP 的开发与交付遵循单独冻结的公开契约。统计接收器通过版本化 HTTP 协议与上报端对接，程序与数据独立部署，不导入 CLI/MCP。维护者发布 CLI、模型包和 MCP 时使用 token 内联的一行命令，见 [npm 发布与安装](knowledge-cli/docs/NPM-PUBLISH.md)。
