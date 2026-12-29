# 安装与部署

使用宿主时，先[在宿主安装 Skills 与 Workflows](#安装-skills-与-workflows)，再选择知识库。已部署 `hs-knowledge-setup` 时，可让 Agent 检查所选知识库，按诊断安装并复查。只使用终端或需要手工维护工具时，从[安装基础环境](#安装基础环境)开始。

| 场景 | 在哪里安装、运行 CLI 和 Knowledge MCP |
|---|---|
| OpenFlow 与知识库在同一台机器 | 使用启动 OpenFlow 的账户。通过浏览器或反代访问时仍在宿主机器执行 |
| Windows 宿主从 Samba 选择 Linux 知识库 | 先在 SSH MCP 配置连接与 Windows 到 Linux 的路径映射。使用同一 SSH 账户在 Linux 安装、执行和检查，传 Linux 原生路径 |
| 终端或其他宿主 | 在实际执行端使用能访问知识根的账户。直接调用 CLI 无需 MCP |

## 安装 Skills 与 Workflows

在运行宿主的机器上，从能力包 `himate-skills` 的根目录启动安装器，Windows 运行 `.\deploy.ps1`，Linux 运行 `sh ./deploy.sh`。按提示选择宿主实际加载的能力目录。安装后核对输出的 Skill 和 Workflow 数量，再用同一账户重启宿主。自定义目标或无人值守部署参数见该能力包自带的说明。

## 启动 OpenFlow

1. 启用知识库，在知识库页选择已有知识根。目录中应有 `config.yml` 文件以及 `docs-raw/` 和 `knowledge/` 两个目录。路径无效时更正目录，SSH 连接或映射异常时回 SSH MCP 配置并测试。
2. 点「检查并连接」。缺少工具或基础依赖时，点「查看缺失项」，核对执行账户及缺项，点「准备环境」，由 Setup Skill 会话安装、复查并继续绑定。若能力包未部署，先按上节安装。
3. 在「概览」确认连到目标知识库。已绑定的库出现环境异常时，到「知识环境」点「修复环境」，查看诊断与修复计划后点「开始修复」。安装和修复可以在后台继续。中断或结果不明时，先查看原任务，避免重复执行。

普通聊天无需安装知识工具。OpenFlow 保存选择的目录，根据当前路径和 SSH 配置确定实际执行端。更改映射或 SSH 账户后，回到「知识环境」重新检查。知识根的 `config.yml` 和 `AGENTS.md` 由知识库维护者管理。

### 核对受管安装

正常安装会话由 Agent 调用 `hs-knowledge-setup`。排查时，可用该 Skill 目录中的 `scripts/setup.cjs` 检查同一执行端的配套工具。远端使用经授权传输并核对过的同一份安装器，两个路径都换成远端原生绝对路径。

```sh
node "<执行端上的安装器路径>/setup.cjs" check --knowledge-root "/absolute/path/to/library" --with-mcp --json
```

检查返回 `needs_setup` 时先核对 `planned` 和执行目标。获准安装后把 `check` 换为 `install`，保留其余参数。返回 `blocked` 时按 `diagnostics` 排查。就绪时 `status` 和 `mcp.status` 都应为 `ready`，再核对 `knowledge.argv`、`knowledge.version`、`mcp.version`、`mcp.cliVersion` 和 `mcp.entry`。MCP 安装于执行账户的 `~/.himate/knowledge-mcp/versions/<版本>/`，由 `~/.himate/knowledge-mcp/active.json` 记录当前入口。已有全局 MCP 可保留。

`--with-mcp` 属于 Skill 安装器。它确认配套工具可用后，仍需回到宿主复查连接。安装器不会替其他宿主注册 MCP。仅凭终端中另一个全局 `knowledge-mcp` 的版本，无法判断宿主实际启用的入口。

## 安装基础环境

整套知识工具要求 Node.js 20 或更高版本，另核对宿主自身的要求。CLI 还需要带 pip 的 Python 3.10–3.12，依赖安装位置须可写。

以下示例使用内网 npm 源，请将 `/absolute/path/to/library` 换成实际知识根的绝对路径。

```sh
npm install -g @himate/knowledge-cli --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
knowledge --version
knowledge setup --knowledge-root "/absolute/path/to/library" --json
knowledge doctor --knowledge-root "/absolute/path/to/library" --json
```

npm 注册全局 `knowledge` 命令。安装脚本将运行代码、依赖锁、治理规则和本说明复制到 `~/.himate/knowledge/`。其中 `~` 指执行账户的主目录。CLI 和模型包都依赖安装脚本，请勿使用 `--ignore-scripts`。允许脚本的参数按包授权，已默认执行安装脚本且不支持此参数的旧版 npm 可省略该参数。

`knowledge setup` 使用选定的 Python 安装和复查基础依赖，供绑定、原件浏览与上传、检索、索引、知识地图和 Markdown/TXT 入库使用。尚未选库时可先执行 `knowledge setup` 和 `knowledge doctor --environment-only --json`。团队统计策略 2.0 在 setup 时部署执行端共享任务，实际使用时自动登记知识仓。检查结果中的 `usage_reporting` 单独显示统计问题，不阻塞常规业务。

从 CLI 0.26.45 起，知识地图使用基础依赖 NetworkX 3.4.2。OpenFlow 的标准更新会自动检查并补齐基础依赖。若只手动更新 npm 包，执行端缺失该依赖或版本不匹配时，环境检查会拦截常规 MCP 读写。运行 `knowledge setup` 修复基础依赖并重新检查。无需安装文档解析套件。

宿主需要自行注册 MCP 时，在同一执行端安装与 CLI 兼容的版本，按宿主的 stdio 配置方式填写命令及参数。

```sh
npm install -g @himate/knowledge-mcp --registry http://100.102.196.131:4873
```

```json
{
  "command": "knowledge-mcp",
  "args": ["--knowledge-root", "/absolute/path/to/library"]
}
```

直接调用 CLI 时，每条业务命令都传入 `--knowledge-root`。MCP 在启动时指定同一目录，后续工具请求沿用连接上的根。CLI 与 MCP 不依赖旧版 `state/binding.json`。不要在一次工具请求中改指其他知识库。

## 按需准备文档解析

默认使用 `native` 解析。转换 PDF、Word、Excel 等文档时，可让 Agent 根据诊断补装所缺能力。给 Skill 安装器的 `check` 和 `install` 传入同一个能力参数，准备好后继续处理原件。

| 缺项 | Skill 安装器参数 | 直接使用 CLI 时的操作 |
|---|---|---|
| `PARSER_DEPENDENCIES_REQUIRED` | `--capability documents` | 安装文档解析依赖 |
| `PARSER_MODELS_REQUIRED` 且缺少默认模型 | `--capability ocr` | 先准备文档解析依赖，再安装模型包。CLI 的 `setup` 和 `doctor` 不接受 `ocr` 参数 |
| `LIBREOFFICE_MISSING` | `--capability libreoffice` | 准备文档解析依赖和 LibreOffice Writer |

终端手工准备时，按上表选择对应命令。

```sh
# 在基础依赖之上安装包括 Docling 在内的解析依赖
knowledge setup --knowledge-root "/absolute/path/to/library" --capability documents --json
# 准备 standard OCR 所需的默认离线模型
npm install -g @himate/knowledge-models --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-models
# 需要后备渲染 Office 矢量图时再执行
knowledge setup --knowledge-root "/absolute/path/to/library" --capability libreoffice --json
```

LibreOffice 优先读取 `DOCLING_LIBREOFFICE_CMD`，未指定时从 PATH 查找。若返回 `LIBREOFFICE_COMMAND_UNAVAILABLE`，先修正指定的命令或执行账户的 PATH。缺失时，Ubuntu 和 Debian 可使用 apt 安装 `libreoffice-writer-nogui` 并复查，执行账户需有 root 或非交互式 sudo 权限。其他系统或权限不足时，请管理员安装后复查。

## 模型位置

模型包按清单校验分片字节数与 SHA-256，合并并校验最终文件，将完整模型安装到 `~/.himate/knowledge/tools/deploy/models/docling-cpu/`。同一执行账户的多个知识库可共用。`standard` OCR 默认使用这套模型。知识库已显式指定 `artifacts/models/` 下的模型目录时，继续使用其配置。

## 更新

共享知识库启用 `card_ref` 前，先将所有读写该库的执行端升级至 CLI 0.26.36 和配套 MCP 0.4.13 或兼容后续版本，再切换编写新字段的 Skills 和 Workflows。旧卡没有该字段时可直接使用。旧 CLI 会拒绝带新字段的卡，库中已有新卡时请保留能读取该格式的工具。索引重建会解析已声明的引用，历史资料缺少的关联仍需审阅后补写。

OpenFlow 默认每日检查兼容版本，自动检查只提示可用更新。等当前知识任务结束，在「知识环境」点「检查更新」，确认目标版本后点「更新」。宿主核对执行账户、CLI/MCP 配对和在途调用，安装后验证配套工具，切换入口并重新连接。以重新连接后实际运行的版本为准。此过程不启动新的安装会话。自定义 MCP、宿主能力包、OpenFlow 本身及知识库内容分别维护。

手工更新独立 CLI 可执行以下命令。若配套使用 MCP，先核对发行版本对，再将命令中的 `latest` 换为指定版本，并安装匹配的 `@himate/knowledge-mcp@版本号`，重启 MCP 服务。

```sh
npm install -g @himate/knowledge-cli@latest --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
knowledge --version
knowledge doctor --knowledge-root "/absolute/path/to/library" --json
```

CLI 更新保留 `logs/`、`state/` 和模型。依赖缺失、内部统计策略更新或每日任务入口变化时，使用同一知识根执行 setup，再用 doctor 复查。仍调用 `himate-knowledge` 的旧脚本请改用 `knowledge`。

## 检查与排查

| 情况 | 操作 |
|---|---|
| 只检查执行环境 | `knowledge doctor --environment-only --json` 核对基础依赖、启动入口和账户的统计部署。看顶层 `status`。出现 `needs_cli` 时核对命令注册和 PATH。出现 `needs_install` 时先检查基础依赖，统计部署由 `usage_reporting` 单独提示 |
| 核对指定知识库 | `knowledge doctor --knowledge-root "/absolute/path/to/library" --json` 核对依赖、治理规则、配置和本库统计部署。成功时 `status: ok`、`phase: ready`，核对 `data.hostname`、`data.knowledge_root`、`data.python` 与 `data.runtime_version`。受阻时查看 `diagnostics`。本检查不验证卡片内容或宿主的 MCP 连接 |
| 安装会话就绪，宿主仍提示缺工具 | 对照[受管安装回执](#核对受管安装)和宿主的主机、账户、知识根及 MCP 入口。确认工具已启用，再点「重新检查」。Windows 访问 Linux 共享目录时在同一 SSH 账户复查，勿在 Windows 端重复安装 |
| 检查解析能力 | 在 doctor 命令增加 `--capability documents` 或 `--capability libreoffice`。检查默认 OCR 模型时使用 Skill 安装器的 `--capability ocr`。若用了自定义模型目录，核对原配置和实际读取权限 |
| 安装中断或报错 | 先核对原安装结果和 `~/.himate/knowledge/logs/` 中的安装日志，确认已完成的步骤后按原目标复查。业务写入状态不明时，先查回执再决定是否重试 |
| Python 受系统管理或需使用已有虚拟环境 | 将 `HIMATE_KNOWLEDGE_PYTHON` 设为允许安装依赖的解释器绝对路径。OpenFlow 也可通过 `OPENFLOW_KNOWLEDGE_PYTHON` 单独指定，变更后重启 |
| Windows 终端找不到命令 | 重新打开终端，确认 npm 全局命令目录已加入 PATH。PowerShell 限制 npm 脚本时可使用 `npm.cmd` |
| Linux 无权限写入或 SSH 会话找不到命令 | 确认 npm 全局目录可写，且实际运行账户的 PATH 含其 `bin/`。需要切换至个人目录时，可在安装前执行下列命令，并为后续执行环境保留相同 PATH |

```sh
npm config set prefix ~/.npm-global
export PATH="$HOME/.npm-global/bin:$PATH"
```
