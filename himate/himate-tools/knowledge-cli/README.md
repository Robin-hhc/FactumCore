# HiMate Knowledge CLI

`@himate/knowledge-cli` 提供 `knowledge` 命令，用于检查环境、检索知识卡、管理文档入库和巡检。每次业务调用显式指定知识库。CLI 不保存默认知识库。

## 快速开始

整套知识工具要求 Node.js 20 或更高版本。请在执行端准备 Node.js 和带 pip 的 Python 3.10–3.12。Windows 宿主通过 Samba 绑定 Linux 知识库时，使用 SSH 在 Linux 上执行。

```sh
npm install -g @himate/knowledge-cli --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
knowledge --version
knowledge setup
knowledge doctor --knowledge-root "/absolute/path/to/library" --json
```

最后一条命令请使用实际知识根绝对路径。确认检查通过后，用 `knowledge --help` 查看命令。若已部署 `hs-knowledge-setup`，也可以让 Agent 在同一执行端检查环境、补齐缺项并复查。

## 随包文档

- [安装与部署](docs/DEPLOY.md)介绍宿主接入、手工安装、按需解析、更新和排障。
- [每日统计上报](docs/USAGE-COLLECTION.md)说明自动部署、手工配置、补传与去重。
- [npm 发布](docs/NPM-PUBLISH.md)供维护者核对发行顺序与兼容版本。
