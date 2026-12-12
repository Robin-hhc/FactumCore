# 安装与部署

在宿主部署 Skills 和 Workflows，在实际运行 `knowledge` 的机器上准备 CLI 和基础 Python 依赖。文档解析工具和模型可在使用前按需补齐。[HiMate 知识库使用指南](../../../himate-knowledge-wifi-mp/docs-llm-wiki/HiMate知识库使用指南.md)

能力包已经安装时，可以让 Agent 使用 [`hs-knowledge-setup`](../../../himate-skills/skills/hs-knowledge-setup/README.md) 检查指定知识库的环境，按诊断补齐缺项并复查。查询、入库或巡检的自检发现缺少工具时，也会加载该 Skill。终端安装命令如下。

## 安装基础环境

执行机器需要 Node.js 18 或更新版本，以及带 pip 的 Python 3.10–3.12。本地知识库使用 OpenFlow 启动账户。Windows 宿主通过 Samba 绑定共享目录时，使用现有 SSH MCP 所连接的 Linux 账户，在 Linux 对端执行以下命令。

```sh
npm install -g @himate/knowledge-cli --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
knowledge --version
knowledge setup
```

npm 注册全局 `knowledge` 命令。`knowledge setup` 用选定的 Python 安装并复查基础锁定依赖。该解释器应有可用的 pip，安装位置应允许写入。此环境支持绑定、原件浏览和上传、查询、索引及 Markdown/TXT 入库。 [npm 发布与安装](NPM-PUBLISH.md#3-安装)

直接在终端使用时，在实际执行端运行 `knowledge bind "<知识根绝对路径>"`，这份 `knowledge` 安装就记住该目录。用 `knowledge bind --show --json` 核对。之后直接运行 `knowledge doctor --json` 或其他业务命令即可。指定 `--knowledge-root` 可覆盖一次调用，`doctor --environment-only` 和基础安装仍可在绑定前运行。

内部发行已携带团队策略时，用户继续使用原有 Setup Skill 或工具更新流程，统一 `knowledge setup` 根据实际知识根自动配置上报和每日任务，无须另填地址或凭据。维护者的配置与配套发布见[内部配套发行](NPM-PUBLISH.md#内部配套发行)。普通发行仍可将私有配置交给 Setup Skill，或运行 `knowledge setup --knowledge-root "<实际知识根>" --input "<私有 setup.json>" --json`。随后用 `knowledge doctor --knowledge-root "<同一知识根>" --json` 复查；已有配置的任务丢失或升级后入口变化也通过 setup 修复。[每日统计上报](USAGE-COLLECTION.md)

## 按需准备文档解析

需要转换 PDF、Word、Excel 等来源时，让 Agent 根据缺项调用 Setup Skill，在同一执行端准备后继续原任务。也可通过以下命令预装。

```sh
knowledge setup --capability documents
# 准备默认离线 OCR 模型
npm install -g @himate/knowledge-models --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-models
# 需要后备渲染 Office 矢量图时
knowledge setup --capability libreoffice
```

`documents` 选择包含 Docling 的锁定 Python 依赖。`libreoffice` 同时核对用于后备渲染的 LibreOffice，优先读取 `DOCLING_LIBREOFFICE_CMD`，未配置时从 PATH 查找。在 Ubuntu 和 Debian 上，缺失时可通过 apt 安装 `libreoffice-writer-nogui` 并复查。安装需要 root 或非交互式 sudo。其他平台或安装权限不足时，由执行端管理员安装后复查。

## 安装 Skills 与 Workflows

能力安装器由 `himate-skills` 维护。进入该目录，Windows 运行 `.\deploy.ps1`，Linux 运行 `sh ./deploy.sh`，按提示选择宿主的能力目录。脚本从自身的 `skills/` 和 `workflows/` 安装包，安装完成后输出各目标的数量。

自定义目标目录、无人值守安装和安装测试见[能力仓安装说明](../../../himate-skills/README.md)。

## 启动 OpenFlow

普通启动和聊天无需先安装知识工具。首次启用知识功能时，先按上文部署 Skills 与 Workflows，再在知识库页或 MCP Hub 的 Knowledge MCP 中选择含 `config.yml`、`docs-raw/` 和 `knowledge/` 的目录。验证通过后，程序让实际执行端安装的 CLI 记住该绑定。非默认能力安装目录需与宿主实际加载的目录一致。

OpenFlow 的「知识环境」显示当前执行位置、总体状态和主要操作；版本、安装路径、依赖及手动命令收在详细信息中。已就绪的环境直接复用。缺少 CLI、配套 MCP 或基础前置条件时，核对所选目录、执行账户与缺项，点击「准备环境」，由原 setup Skill 会话补齐并自动复查、完成绑定。默认只准备核心环境，不默认下载完整文档解析和 OCR 模型。能力包尚未部署时，先按面板指引部署，不启动依赖该 Skill 的修复会话。

已有环境异常时，在同一面板检查原因和修复计划，点击「开始修复」进入原修复会话，无需返回目录编辑或再次确认同一计划。安装和修复可在后台继续，完成后以自动复查结果确认是否可用；中断或结果不明时先检查原任务，不重复安装。

知识工具更新由程序执行，不需要新开 Skill 会话。OpenFlow 运行时默认每日检查兼容新版，发现后提示，用户点击「更新」才安装。程序核对实际账户、CLI/MCP 配对和进行中的调用，安装后验证、切换入口并重新连接；只有确认实际运行版本后才显示已生效。宿主能力包（Skills/Workflows）、OpenFlow 自身和知识库 Git 内容仍按各自部署、更新流程维护。

Windows 上选择 Samba 映射盘或共享路径时，在现有 SSH MCP 设置中确认连接并添加 Windows 到 Linux 的路径映射。CLI、MCP、模型和依赖均在该 Linux 账户准备，面板显示实际执行位置。连接或映射错误使用原 SSH 配置入口修复；路径错误重新选择目录；自定义 MCP 由其操作者维护。Linux 原生部署使用宿主本地路径，浏览器通过反代访问时执行端仍是 Linux 宿主。知识根的 `config.yml` 和 `AGENTS.md` 由项目负责人维护。

## 检查与排查

```sh
knowledge doctor --environment-only
knowledge doctor --knowledge-root "<知识根绝对路径>" --json
```

环境结果中，`ready` 表示所查范围的依赖和命令就绪，`needs_install` 表示依赖缺失或版本不匹配，`needs_cli` 表示命令待注册或修复。检查文档解析或 LibreOffice 时，在 `doctor` 后加对应的 `--capability`。安装日志保存在 `~/.himate/knowledge/logs/`。

需要选择 Python 时，将 `HIMATE_KNOWLEDGE_PYTHON` 设为解释器绝对路径。终端和 OpenFlow 使用同一个设置。宿主也可通过 `OPENFLOW_KNOWLEDGE_PYTHON` 单独选择解释器，变更后重启。

Linux 的 npm 全局目录需要允许当前账户写入，并将其 `bin/` 加入 PATH。Windows 安装后使用新终端检查命令。PowerShell 提示 npm 脚本执行策略受限时，可用 `npm.cmd` 执行相同安装命令。

## 模型位置

`@himate/knowledge-models` 把完整模型集安装到当前账户的 `~/.himate/knowledge/tools/deploy/models/docling-cpu/`，安装时校验文件、合并分片。CLI 升级会保留模型。使用 `standard` OCR 且未指定模型位置时，解析器使用这套本机模型。

已有知识库显式配置 `artifacts/models/` 下的模型目录时，解析器使用该配置。日常用户按上述 npm 安装流程准备模型即可。模型来源与文件清单见[模型说明](../distribution/models/README.md)。
