# HiMate Knowledge CLI

`@himate/knowledge-cli` 提供 `knowledge` 命令，用于检查环境、检索知识卡、管理文档入库和巡检。每次业务调用用 `--knowledge-root` 指定知识根的绝对路径。CLI 不保存默认知识库。

## 快速开始

**通过 OpenFlow 使用**时，先[连接已有知识库](docs/DEPLOY.md#启动-openflow)。需要准备环境时，让 Agent 使用 `hs-knowledge-setup` 检查并安装配套的 CLI 与 Knowledge MCP。Windows 宿主选择 Linux 的 Samba 映射目录时，通过 SSH 在 Linux 上安装和执行两者，使用对应的 Linux 绝对路径。

**单独使用终端**时，整套知识工具最低要求 Node.js 20。请在执行端准备 Node.js、npm 和带 pip 的 Python 3.10–3.12。将下例中的 `/absolute/path/to/library` 换成包含 `config.yml`、`docs-raw/` 和 `knowledge/` 的目录。

```sh
npm install -g @himate/knowledge-cli --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
knowledge --version
knowledge setup --knowledge-root "/absolute/path/to/library" --json
knowledge doctor --knowledge-root "/absolute/path/to/library" --json
knowledge search "重试" --knowledge-root "/absolute/path/to/library" --json
```

逐条执行。等 `setup` 返回 `status: ready`，再用带知识根的 `doctor` 确认 `phase: ready`，核对 `data.knowledge_root` 和 `data.runtime_version`。最后一条在正式卡中检索示例关键词，空库可以返回空列表。其他命令见 `knowledge --help`。

## 随包文档

- [安装与部署](docs/DEPLOY.md)介绍宿主接入、手工安装、按需解析、更新和排障。
- [每日统计上报](docs/USAGE-COLLECTION.md)说明自动部署、手工配置、补传与去重。
- [治理规则](runtime/governance/index.md)说明来源登记、卡片引用、审阅与发布条件。
- [npm 发布](docs/NPM-PUBLISH.md)供维护者核对发行顺序与兼容版本。
