# HiMate 知识工具

本目录维护独立发行的知识工具，供本机、SSH 执行端和不同宿主使用。

可选启用[每日统计上报与团队看板](knowledge-cli/docs/USAGE-COLLECTION.md)：本地计数、每天批量上报、离线补传，接收电脑独立提供统计网页。

| 目录 | 交付 |
|---|---|
| [knowledge-cli/](knowledge-cli/README.md) | `@himate/knowledge-cli`、全局 `knowledge` 命令、治理运行时及独立 OCR 模型包 |

CLI 安装、环境准备和升级见[安装与部署](knowledge-cli/docs/DEPLOY.md)，开发与验证见[开发文档](knowledge-cli/docs/README.md)。Skill、Workflow 和能力安装入口由相邻的 [himate-skills](../himate-skills/README.md) 提供。

```sh
npm install -g @himate/knowledge-cli --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
knowledge --version
knowledge setup
```

CLI 源码归位不改变 npm 包名、命令或账户下的 `~/.himate/knowledge` 安装根。独立 MCP 的开发与交付遵循单独冻结的公开契约。
