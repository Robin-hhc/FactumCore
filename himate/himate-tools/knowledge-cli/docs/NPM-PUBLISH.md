# npm 发布与安装

CLI 和模型使用两个独立 npm 包。

面向团队自动启用统计上报时，使用下方[内部配套发行](#内部配套发行)入口，统一产出 CLI 与 Knowledge MCP；普通源码和普通包不携带团队策略。

| 包 | 目录 | 内容 |
|---|---|---|
| `@himate/knowledge-cli` | `himate/himate-tools/knowledge-cli/` | 全局命令和运行代码 |
| `@himate/knowledge-models` | `distribution/models/` | 本机 OCR 模型 |

## 1. Verdaccio 准备

模型包需要较大的请求体上限。Verdaccio 配置如下。

```yaml
# config.yaml
max_body_size: 1gb
```

发布使用 token，向维护者获取后**内联到命令里**，不写入 `~/.npmrc`，也不提交到仓库。先验证 token 有效：

```bash
npm whoami --registry http://100.102.196.131:4873/ --//100.102.196.131:4873/:_authToken=<TOKEN>
```

返回账号名即有效；返回 401 说明 token 失效。

## 2. 发布

三个包都发布到同一个内网源。发布前先确认目标版本不存在：

```bash
REG=http://100.102.196.131:4873/
npm view @himate/knowledge-cli version --registry $REG
npm view @himate/knowledge-mcp version --registry $REG
```

### 2.1 CLI

`publishConfig.access` 已设为 `public`，`prepublishOnly` 发布守卫会在从目录发布时自动执行。

```bash
cd <himate-tools>/knowledge-cli && npm publish --registry http://100.102.196.131:4873/ --//100.102.196.131:4873/:_authToken=<TOKEN>
```

### 2.2 模型包

```bash
cd <himate-tools>/knowledge-cli/distribution/models && npm publish --registry http://100.102.196.131:4873/ --access public --//100.102.196.131:4873/:_authToken=<TOKEN>
```

### 2.3 MCP

MCP 未配置 `publishConfig`，需显式加 `--access public`。发布前先跑 `check`：

```bash
cd <himate-tools>/knowledge-mcp && npm run check && npm publish --registry http://100.102.196.131:4873/ --access public --//100.102.196.131:4873/:_authToken=<TOKEN>
```

先发 CLI、再发 MCP。MCP 的 `knowledgeCompatibility.cli` 声明兼容的 CLI 版本与范围，两包版本需同步更新，避免宿主装上不兼容组合。

> 需要携带团队统计策略的内部配套包，不要用上述直接发布命令，走下方[内部配套发行](#内部配套发行)入口。

> token 内联会进入 shell history / 进程列表，敏感机器上用完执行 `history -c`。

## 3. 安装

Windows 和 Linux 使用相同的命令。npm 11 默认执行安装脚本，可以直接安装。

```bash
npm i -g @himate/knowledge-cli --registry http://100.102.196.131:4873
knowledge --version
knowledge setup
```

npm 12 默认拦截未授权的安装脚本。全局安装时为各包授权执行其安装脚本。

```bash
npm i -g @himate/knowledge-cli --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
knowledge --version
knowledge setup
```

CLI 包注册 `knowledge`，`knowledge --version` 检查命令能否启动，`knowledge setup` 安装并复查基础 Python 依赖。Docling 和 OCR 模型可随首次转换准备，也可提前安装。随后从 `himate-skills` 目录运行 deploy 脚本安装 Skills 和 Workflows，再启动 OpenFlow。 [按需准备文档解析](DEPLOY.md#按需准备文档解析) · [能力安装步骤](../../../himate-skills/README.md)

安装后的内容位于当前账户的工具目录。

```
~/.himate/knowledge/
├── knowledge.py         工具包内部入口
├── logs/
├── runtime/             CLI、依赖锁和 governance/
├── distribution/source/
├── docs/DEPLOY.md
└── tools/deploy/models/  模型包校验并合并的完整本机模型
```

包内脚本处理命令和模型的安装。

- npm 只注册 `knowledge` 命令。Windows 的 `knowledge.cmd`、`knowledge.ps1` 和 Linux 的 `knowledge` 软链由 npm 生成，位于 npm 的全局命令目录。
- CLI 的 `postinstall` 用 `process.platform` 区分路径分隔符与可执行权限。
- 模型包的 `postinstall` 校验完整清单与分片，合并并校验最终文件，再安装到本机模型目录。standard OCR 默认读取该目录。
- 启动器从系统查找 Python 3.10–3.12。`knowledge setup` 用选定的解释器执行 `python -m pip install -r`，在其安装位置补齐工具包锁定的依赖。
- 在实际执行端核验安装。OpenFlow 通过 Setup 确认受管工具入口，旧版宿主或安装器可能仍需把 npm 命令目录加入执行端 PATH。使用 Samba 时请在 Linux 执行端完成检查。 [启动 OpenFlow](DEPLOY.md#启动-openflow)

Linux 全局安装若提示权限不足，可把 npm 全局目录指到当前用户目录。运行 npm 安装与使用 `knowledge` 采用同一账户。

```bash
npm config set prefix ~/.npm-global
export PATH="$HOME/.npm-global/bin:$PATH"
```

## 4. 使用

```bash
knowledge --version
knowledge -h
knowledge help ingest
knowledge doctor --environment-only --json
knowledge doctor --knowledge-root /path/to/kb --json
knowledge ingest status --knowledge-root /path/to/kb
```

可用 `HIMATE_KNOWLEDGE_PYTHON` 指定解释器的绝对路径。已有虚拟环境可通过指定其中的 Python 来使用。

```bash
export HIMATE_KNOWLEDGE_PYTHON=/usr/bin/python3.11
```

## 5. 更新

更新 CLI 的命令也按 npm 的脚本策略选择。npm 12 安装时使用带授权参数的命令。

```bash
# npm 11 默认策略
npm i -g @himate/knowledge-cli@latest --registry http://100.102.196.131:4873
# npm 12
npm i -g @himate/knowledge-cli@latest --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
```

CLI 安装脚本保留 `logs/` 和 `tools/deploy/models/`。需要继续使用旧版本创建的 `.venv` 时，通过 `HIMATE_KNOWLEDGE_PYTHON` 显式指定其中的解释器。更新后运行 `knowledge doctor --environment-only`，如有新的依赖缺口再运行 `knowledge setup`。

升级到 0.23.0 时，将自动化脚本中的旧命令名 `himate-knowledge` 改为 `knowledge`。

## 6. 注意事项

- 安装时不要加 `--ignore-scripts`，否则文件不会复制到 `~/.himate/knowledge`
- 部分 npm 11 版本会提醒用户检查安装脚本。内网另有脚本策略时，按该策略和客户端支持的参数选择命令
- 模型包安装时会按 `manifest.json` 校验每个分片的字节数与 SHA-256，校验失败会中止安装
- 两个包的安装顺序不限：先装 CLI 或先装模型都可以
- 本机需要可用的 Node.js 和 Python 3.10–3.12。补装依赖时，选定的 Python 需要可用的 pip，且 pip 的安装位置需要允许写入。系统发行版管理 Python 时，按该发行版的策略选择允许安装依赖的解释器。 [检查与排查](DEPLOY.md#检查与排查)
- 安装失败可按提示检查本机 `~/.himate/knowledge/logs/` 下的日志。命令输出包含错误原因，便于 OpenFlow 显示处理提示。
- `knowledge setup` 复用 npm 启动器。需要诊断环境时可运行 `knowledge doctor --environment-only --json`，无需选择知识库。

## 内部配套发行

维护者先部署[独立统计接收端](../../knowledge-collector/README.md)，将[策略模板](../distribution/release/team-usage-policy.example.json)复制到所有 Git 工作树之外的私有目录，填写执行端可达的接收地址及上传凭据。模板的 `himate-wifi-v1` 匹配知识根 `config.yml` 的 `workspace_id`；其他知识库需增加自己的映射。上传凭据与 npm 登录凭据用途不同。

在 FactumCore 仓库根执行以下命令，路径占位符替换为本机绝对路径。输出目录须位于 Git 外且为空；不在源码中放置实际策略。

```text
python dev/package_knowledge_tools.py pack --team-policy "<仓外私有目录>/team-usage-policy.json" --registry "http://100.102.196.131:4873" --output-dir "<仓外发行目录>/knowledge-tools"
python dev/package_knowledge_tools.py publish --bundle-dir "<仓外发行目录>/knowledge-tools"
```

第二条默认执行 npm dry-run，不上传包；npm 仍可能读取固定内网源的元数据。核对输出后，由维护者显式发布同一份配套包：

```text
python dev/package_knowledge_tools.py publish --bundle-dir "<仓外发行目录>/knowledge-tools" --execute
```

打包入口检查 CLI/MCP 推荐版本一致，在临时发行目录注入 `runtime/deployment/team-usage-policy.json`，复用运行时校验器并将 JSON 摘要写入 `manifest.assets`。输出目录包含两个 `.tgz` 和 `knowledge-tools-release.json`，后者保存配对、包摘要和固定 npm 源，不含上传凭据。MCP 只声明配套 CLI 版本，不保留另一份接收地址或上传凭据。普通包可用同一入口省略 `--team-policy` 和 `--registry` 打包，保留原有公开发布契约。

内部归档带 `private: true`，直接 `npm publish <内部包.tgz>` 会被 npm 拒绝。受控发布入口先核对归档摘要、策略摘要及版本配对，再临时解除副本的私有标记，仅向包内固定的内网 npm 源发布。不能只依赖 `prepublishOnly`：npm 从目录发布才运行该 hook，已有 tarball 发布会跳过它。[npm 发布实现](https://github.com/npm/cli/blob/v11.9.0/lib/commands/publish.js) · [npm 私有包与发布配置](https://docs.npmjs.com/cli/v11/configuring-npm/package-json/#private)

此门禁防止误发布；已获得内部包的人仍能读取其中的部署凭据，应按团队内部资料保管。CLI/MCP 是两次 npm 发布，若中途失败，先检查固定源中哪些版本已存在，再继续处理，不重复发布已有版本。

调整策略时递增 `revision`，同时更新 CLI 版本与 MCP 推荐配对后重新打包、检查和发布。策略输入和内部归档不提交 Git。用户通过已有 Setup Skill 或知识工具更新入口升级，随后由统一 `knowledge setup` 应用策略，无须逐人输入地址和凭据。[策略应用与保留规则](USAGE-COLLECTION.md#内部发行自动部署)
- 模型 npm 包提供工具侧离线模型，供当前账户操作的知识库复用。知识库显式配置本地模型时，继续读取该配置。 [模型位置](DEPLOY.md#模型位置)
