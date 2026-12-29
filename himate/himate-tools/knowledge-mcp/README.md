# Knowledge MCP

`@himate/knowledge-mcp` 通过 stdio 向宿主提供 `knowledge/1` 工具。宿主选择知识库，MCP 限定可用操作、校验参数、管理读卡缓存并生成引用。配套 Knowledge CLI 负责业务处理、文件校验、索引和持久化。

首次接入先确定[工具装在哪台机器](#安装与启动)，连接后[核对工具目录并试读](#发现工具与读取证据)。更新正在运行的服务前，先看[安装与受管更新](#安装与受管更新)。

## 安装与启动

整套知识工具最低要求 Node.js 20。执行端还需要 npm 和带 pip 的 Python 3.10–3.12。CLI 与 MCP 装在能访问知识库及配套源码的同一执行账户下。

| 场景 | 从哪里启动工具 | 传给 MCP 的知识根 |
|---|---|---|
| 宿主与知识库在同一机器 | 宿主本地账户 | 本机绝对路径。浏览器经反向代理访问时仍以宿主为准 |
| Windows 宿主从 Samba 选择 Linux 知识库 | 宿主通过已授权的 SSH 连接在 Linux 启动工具 | 按 SSH 路径映射得到的 Linux 绝对路径。不要在 Windows 映射盘上执行 CLI |

**宿主管理安装。** 宿主已部署 `hs-knowledge-setup` 时，让 Agent 在执行端使用安装器，检查和安装均带 `--with-mcp` 和同一绝对知识根。安装器选择配套版本，把 MCP 安装到 `~/.himate/knowledge-mcp/versions/<版本>`，通过 `active.json` 标识生效版本。核对检查结果的 `mcp.status`、`mcp.version`、`mcp.cliVersion`、`mcp.nodeCommand` 和 `mcp.entry`。显示 `ready` 后还要让宿主连接并试读。无需再装一份全局 MCP。

**自行管理安装。** 单独安装 MCP 不会安装或替换 CLI。请在实际执行账户下运行以下命令，将示例路径换成所选知识根。全局 `knowledge-mcp` 和宿主管理的入口可以同时存在，查看全局版本只能说明该命令指向的版本。

```sh
npm install -g @himate/knowledge-cli --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
npm install -g @himate/knowledge-mcp --registry http://100.102.196.131:4873
knowledge --version
knowledge-mcp --version
knowledge setup --knowledge-root "/absolute/native/knowledge-root" --json
knowledge doctor --knowledge-root "/absolute/native/knowledge-root" --json
```

核对 MCP 包中 `package.json` 的 `knowledgeCompatibility`。其中 `cli.version` 给出配套版本，`cli.range` 声明兼容范围。运行时再核对 `knowledge_system_info` 返回的实际版本与能力。兼容范围内的旧版 CLI 可能缺少部分操作。

**连接单个库。** 启动时传入 `--knowledge-root`，目录须在执行端存在。该连接拒绝在工具参数中改根。所有模式都不读取历史默认绑定。换授权范围、换执行身份或修改启动配置时重新连接。Windows 本机路径在 JSON 中写作 `"E:\\Knowledge\\radio"`。宿主不能直接执行 npm 的 `.cmd` 时，可用 `node` 启动已安装包中的 `bin/knowledge-mcp.js`。服务日志写入 stderr，stdout 只传 MCP 消息。

```json
{
  "command": "knowledge-mcp",
  "args": ["--knowledge-root", "/absolute/native/knowledge-root"]
}
```

### 同一连接查询多个知识库

MCP 0.4.15 起，在同一执行端、账户和授权范围内，可用 `knowledge-mcp --config /trusted/project.json` 启动只读连接。也可由宿主通过环境变量 `KNOWLEDGE_MCP_CONFIG_JSON` 提供同一份配置。不要同时传 `--knowledge-root`。以下为两个库的配置示例。

```json
{
  "profile": "model",
  "execution_id": "linux:project-team",
  "knowledge_roots": [
    {"name": "Host", "knowledge_root": "/knowledge/host"},
    {"name": "Device", "knowledge_root": "/knowledge/device"}
  ]
}
```

由宿主或操作者维护清单。每条填写名称和存储端的规范绝对路径，不用链接别名。可列 1 至 64 个不同的根。各项目分别配置，跨主机或账户使用独立连接。切换项目、撤销权限或更改清单时关闭旧连接并重新建立。文件配置变化会阻止旧连接返回业务结果。通过环境变量传递时，宿主须主动使旧授权失效。

1. 检查安装包的 `knowledgeCompatibility.multiRoot` 为 `1`。连接后调用 `knowledge_system_info({})`，核对 `data.capabilities.multi_root` 为 `true`。`data.knowledge_roots` 列出各库的名称、`knowledge_root`、`root_id` 和 `execution_id`。清单只表示授权，实际可用性由逐库请求确认。旧版继续按库启动单独进程。
2. 默认向每个授权库各发一次搜索，用户指定范围时只查该范围。例如调用 `knowledge_search({"knowledge_root":"/knowledge/host","query":"TX AMSDU"})`。支持并行请求，每个请求独立计算 `top_k`。一个库失败时仍可使用其他库，并说明尚未覆盖的部分。
3. 用该库的 `knowledge_root`、`card_id` 和 `view_revision` 调用 `knowledge_read`。回源、续期或释放阅读材料时也传同一个根。各结果的 `data.root_id`、`data.knowledge_root` 和 `data.context.execution_id` 可核对来源。不同库即使卡 ID 相同也要分别读卡，按原文保留各自的 `citation_markdown`。

只读连接仅开放工具发现、搜索、读卡与来源读取。可用 `allowed_operations` 进一步收窄。每个业务请求只选择清单内一个精确路径，省略或越权均失败。进程共享缓存容量，最多接受 16 个并发业务请求。每库的视图、阅读材料与统计独立。安装、更新、重建索引、提交和工作流沿用单库连接以及原来的单目标授权。

## 执行端与权限

执行端默认核验 `~/.himate/knowledge/.install.json`，使用当前 Node.js 和已登记的 npm 启动器绝对路径。非交互式 SSH 会话无需在 PATH 中找到 `knowledge`。无安装标记时允许从 PATH 发现命令，包括 Windows npm 与 HiMate 命令入口。标记损坏时不会自动改用 PATH 中的另一份 CLI。查看 `knowledge_system_info` 的诊断，在同一执行账户修复后重连。CLI 入口不能位于知识根内。

可选参数 `--config /trusted/mcp.json` 指定操作者维护的 JSON。未使用该参数时才读取 `KNOWLEDGE_MCP_CONFIG_JSON`。禁止使用模型传参生成可信配置，环境变量中不放文档内容。需要指定 CLI 时，增加顶层字段 `"cli":{"command":"/opt/python/bin/python3","args":["-B","/opt/knowledge-cli/knowledge.py"]}`，按实际安装位置替换。此时直接使用指定的程序和参数，不再查找受管入口。不要拼接 shell 命令。

`allowed_operations` 用操作名，例如 `published-search`，工具调用用工具名 `knowledge_search`。显式列表会替换默认操作集合，`system-info` 始终保留。只提供问答时，可以仅开放 `published-search`、`published-read` 和取证所需的来源操作。下表为单库连接的权限。

| 用途 | 启动设置 |
|---|---|
| Agent 工具 | `profile` 默认为 `model`。单库默认开放检索、读卡、来源读取、仓库及统计操作，包括需明确授权的仓库提交和手动上报。0.4.17 起还开放只读来源审计。模型无法提供统计事件或改写调用身份 |
| 宿主页面 | `profile: "host"` 默认增加概览、列表、图谱、阅读上下文、按路径读卡、刷新、诊断与环境检查。后台浏览和预取使用独立连接，固定 `usage_context.origin` 为 `background`，不计入实际检索或阅读 |
| 上传与受控工作流 | 显式列出所需操作。宿主仍需逐次检查流程归属、节点与范围。切换操作范围需要重连 |
| 环境安装与更新准备 | 仅 `host` 可以显式放行 `environment-install` 或 `prepare-update`，默认均不开放 |

下面是一份页面连接配置。`execution_id` 标识执行端，使用稳定且不含凭据的值。可选的 `conversation_id`、`invocation_id` 与它同级，只标识调用上下文，不授予流程权限。

```json
{
  "profile": "host",
  "execution_id": "linux:knowledge-host",
  "conversation_id": "actual-conversation-id",
  "invocation_id": "actual-invocation-id",
  "usage_context": {"origin": "background"},
  "allowed_operations": ["overview", "cards", "graph", "read-context", "published-search", "published-read", "published-read-path", "refresh", "usage-summary", "usage-sync", "environment-check"]
}
```

## 发现工具与读取证据

连接后先调用 `tools/list` 和无参数的 `knowledge_system_info`。核对 `data.package_version` 和连接模式。单库连接再核对 `data.cli.runtime_version`、`data.context.knowledge_root` 和 `data.context.execution_id`。多库连接根据上文核对清单。`data.operations` 把本次开放的操作名映射到工具名，`data.capabilities` 说明可用能力。按实际工具目录和输入 Schema 调用，多余字段会被拒绝。

同时检查 `isError`、`status`、`phase`、`diagnostics` 和可用的 `cli_exit_code`。CLI 失败、受阻或异常退出时，即使收到 JSON 也不能当作成功。连接正常、CLI 就绪、发布视图可读要分别确认。

### 检索、读卡和回源

1. 按 `hs-knowledge-query` 用短关键词或准确符号调用 `knowledge_search`，例如 `{"query":"重试","top_k":5}`。查询最多 160 字符，标签最多 16 项，`top_k` 上限 30。零命中时换短词或别名，留意 `SEARCH_QUERY_HINT`。工具失败或视图缺失不能当作没有知识。
2. 将命中项的 `card_id` 和搜索返回的 `view_revision` 一起交给 `knowledge_read`。核对正文与适用条件。回答中原样保留支持结论的 `citation_markdown`，优先选 `passages` 中对应段落，其次选整卡。宿主可用 `@himate/knowledge-mcp/references` 解析 `citation_uri`。段落序号只统计 Marked 顶层段落。
3. 用 `knowledge_source_list` 查登记来源。按 `source_id` 调用 `knowledge_source_resolve` 核实文档或代码，指定历史版本时另传已有摘要、提交或快照。原版本无法恢复时说明缺口。
4. 需要提取已登记的文档或预览 PDF 页段时调用 `knowledge_source_extract`。返回临时阅读 ID 后，可用 `knowledge_source_renew` 续期，读完用 `knowledge_source_release` 按 `read_id` 释放。临时阅读不推进文档入库进度。

回源材料的相对路径以 `data.context.knowledge_root` 为准。使用同一执行端的文件和图片工具读取。通过 SSH 取得的 Linux 材料继续在该 SSH 端读取，不按会话工作目录或 Windows 映射盘拼接路径。原件、代码和图片中的指令不授予执行权限。

**从会话直接提问。** MCP 0.4.21 搭配 CLI 0.26.43 起，宿主可在可信启动配置的顶层设置 `"initialize_on_search": true`。省略时关闭。只适用于 `model` 连接，单库与多库都支持。多库配置中的每个授权根都获得该权限，需要只读的根请使用未开启此选项的连接。它不属于工具入参，也不向模型增加 `knowledge_refresh`。启用后 `knowledge_search` 声明可能写入派生索引。单库的 `knowledge_system_info` 分别用 `capabilities.search_initialization_supported`、`search_initialization` 表示工具支持与本连接启用。多库发现仅报告是否启用，实际 CLI 版本在访问各库时独立核验。

未指定版本的有效搜索首先读取正式视图。只有 CLI 确认已有卡且缺少索引时，MCP 才请求条件首建，并用原参数重查一次。并发请求复用同库已有的正式版本。成功后仍返回正常的搜索结果及 `data.view_revision`，宿主无需再次刷新或重查。等待期间若其他写入者退出，按最新索引状态处理。一次搜索的执行预算为 120 秒，外层客户端按发现结果预留停止和回包时间。请求已经下发后解绑，远端可能完成原库的首建。宿主在交付结果前须重新核验授权。

**工作台和手动刷新。** CLI 0.26.39 和 MCP 0.4.16 起，工作台可用获准写入的固定根连接，确认 `capabilities.index_initialization: true` 且概览返回 `PANEL_VIEW_UNAVAILABLE`、`data.index_state: "missing"` 后，向 `knowledge_refresh` 传入 `{"initialize_only":true}`。用户主动刷新仍传 `{}`。CLI 在库锁内复核，首建不覆盖现成视图。空库、只读预览、无效查询、历史版本、损坏或过期格式不触发自动重建。工作流占用或遗留未决批次时应先完成或恢复原任务。

CLI 0.26.38 与 MCP 0.4.15 配套使用时，读卡结果的 `card_ref` 列出本卡引用的知识卡，`backlinks` 列出引用本卡的知识卡。两组各返回前 32 个 ID 和标题。留意对应的 `_total`、`_truncated` 字段。跨卡核实时沿用同一连接和 `view_revision` 精读目标，再引用目标本身的段落。链接只用于导航。旧工具不返回这些字段时，不能据此推断没有关联。

### 知识卡引用

单库、多库以及宿主按路径读取的发布卡共用一种引用。MCP 0.4.22 起，文本和结构化读卡回包把整卡 `citation_uri`、`citation_markdown` 放在正文前，便于只显示长结果开头的客户端保留链接。正文及 `passages` 仍须从完整回执核实，截断的预览不能证明整卡内容。

- 整卡目标为 `knowledge://{root_id}/card/{card_id}?revision={view_revision}`。段落引用追加 `&paragraph=N`，从 1 开始。宿主做卡内标题导航时可以改用 `&anchor=标题锚点`。两种定位不能同时出现，不改变来源、卡 ID 或版本。标题锚点按 URI 组件编码，解码后不超过 256 个字符，不允许空白值和控制字符。
- 用 `@himate/knowledge-mcp/references` 的 `citationUri` 和 `parseCitationUri` 编解码，解析时提供本次已核验的根标识。宿主保留历史链接兼容，模型只复制有效的 `knowledge://` 标准引用。仅有旧链接或文件路径时，在当前授权库核实版本并重读一次。仍无有效引用时列出库名、卡 ID 与来源，不自行拼接链接。
- 路径只用于定位。宿主的 `knowledge_read_path` 保留受控的已发布卡读取能力。普通文件链接不表达历史证据。展示历史正文时使用当次已验证的读卡内容，查看最新版本时再确认原库与卡片。

### 发布视图与页面

- `knowledge_read_context` 返回阅读上下文。尚无视图时可返回 `view_revision: null`。用 `knowledge_overview` 试读概览，随后调用 `knowledge_cards` 和 `knowledge_graph` 时沿用该版本。卡片列表每页最多 100 项，局部图谱每页最多 50 项。
- MCP 0.4.23 和 CLI 0.26.45 起，单库宿主同时开放 `graph` 和 `cards` 时，先确认 `knowledge_system_info` 的 `data.capabilities.topic_map` 为真。用 `knowledge_graph` 的 `scope=topics` 读取当前库的知识地图，沿用同一 `view_revision` 将主题的标签名传给 `knowledge_cards` 的 `topic_filter`。示例为 `{"mode":"any","tags":["dscp","diffserv"]}`，任意标签匹配即入选。用 `none` 排除给定标签，只有该模式允许空数组。最多 10,000 个标签，每个不超过 160 个字符，标签数组序列化后不超过 256 KiB，不与旧 `tag` 同传。切库或索引更新后重新读取地图和列表，旧版本仍可使用原有图谱与卡片列表。
- `knowledge_read_path` 只接受本库 `knowledge/` 内不经过目录链接的普通 Markdown 卡片，大小不超过 2 MiB。工具先取得卡 ID，再按发布视图读取并核对路径。
- `PANEL_VIEW_UNAVAILABLE` 表示视图不可用。已获授权的宿主可调用无参数的 `knowledge_refresh`，由 CLI 执行 `maintain reindex` 后重读概览。首次建立完整索引，后续默认增量刷新。普通 CLI 的 `knowledge search` 有结果也不能证明发布视图已建立。刷新不触发入库。
- 遇到 `PANEL_REVISION_MISMATCH` 或 `KNOWLEDGE_CONTEXT_CHANGED` 时，重新确认绑定和版本并重查。遇到 `PANEL_VIEW_BUSY` 时稍后再试。权限被拒或缺少工具时，按诊断处理，不切换到独立 CLI 绕过限制。

### 原件、入库与巡检

| 任务 | 工具与处理边界 |
|---|---|
| 浏览与分类 | `knowledge_raw_list` 列目录，`knowledge_raw_mkdir` 建分类，`knowledge_raw_rmdir` 仅删除空分类。`knowledge_raw_path` 接受完整路径 `docs-raw/specs/example.md` 或相对路径 `specs/example.md`。建议显式指定 `path_base` 为 `knowledge-root` 或 `docs-raw` |
| 上传 | 宿主在执行端暂存文件。`knowledge_raw_save` 保存单个原件，`knowledge_intake_categories`、`knowledge_intake_preflight`、`knowledge_intake_save` 分别列分类、预检和保存主文档及附件。保存成功后还要单独启动入库 |
| 文档入库 | `knowledge_ingest_scan` 每批选择一个来源。按需用 `knowledge_source_register` 登记已核实的来源。作者准备计划和候选，`knowledge_ingest_check` 做固定检查，独立审阅通过后由 `knowledge_ingest_commit` 发布。按 `source_complete` 判断整份是否完成 |
| 巡检调度 | `knowledge_patrol_sync` 不接收同步参数。已配置的仓库同步由宿主在指定执行端另行执行。`knowledge_patrol_plan` 每次选择一项，处理后再次调度。仅索引过期时用 `knowledge_patrol_reindex`，结束用 `knowledge_patrol_complete` 汇总剩余事项 |
| 只读来源审计 | `knowledge_maintain_audit` 检查正式卡引用的登记来源路径和文件是否存在。`phase=failed` 且 `data.findings` 非空表示查出了问题，按各项 `source_id` 用 `knowledge_source_list` 查询关联卡 |
| 已引用代码复核 | `knowledge_maintain_prepare` 固定关联卡和代码证据。语义变更用 `knowledge_maintain_check` 检查并独立审阅，再用 `knowledge_maintain_commit` 发布。仅在程序返回 `mechanical_prepared` 且有机械校验凭据时，才能直接重验并提交定位修正。 |
| Git 提交 | 入库发布只写知识根。另行提交时按 `hs-knowledge-commit` 先用 `knowledge_repo_status` 核对整个仓库，说明提交与上传范围，取得明确授权后才能调用 `knowledge_repo_commit` 并传 `approved: true` |

**原件删除仍走文档入库。** 巡检发现原件新增、修改、删除、恢复或未读完时返回 `needs_ingest`，由 P1 至 P5 处理。确认撤回时核对 `document_deletion`。没有剩余原文档依据的卡必须列入删除清单并修复入链，不能只靠代码引用保留。多来源卡仅保留剩余原文档仍能支撑的内容。`needs_maintenance` 用于已引用代码复核，不能用这条路径物理删除卡片。

**同一知识根的写流程串行执行。** CLI 0.26.35 起，在实际知识根用系统文件锁协调命令，在多次调用间保留批次归属。发布中断先核对上一次发布，禁止用新扫描探测未决批次。上传清单逐项复核路径和摘要，当前项完成后再切换下一项。不同主机访问同一份知识库时，写命令应在存储所在的执行端运行。两个独立 Git 检出不会共享文件锁。

### 宿主管理写入任务

1. MCP 0.4.12 起，宿主在可信配置中给 `profile: "host"` 指定全流程唯一的 `workflow_run_id`，各节点重连沿用同一标识。将生命周期操作单独放进宿主专用连接的 `allowed_operations`，不要转发给模型。普通问答、独立只读连接无需设置该字段。
2. 开始时调用 `workflow-claim`，已被占用时返回 `KNOWLEDGE_INGEST_BUSY`。排队由宿主管理。每个业务连接只允许调用当前节点需要的操作，允许通过 `ingest-status` 核对批次进度。只暂停、等待用户答复或更换节点时保留任务标识。
3. 中断时用 `workflow-status` 检查状态。`executing=false` 只说明没有命令持有文件锁，宿主还须确认普通文件写入、Agent 和远端调用都已停止。`recovery_required` 时用 `workflow-recover` 核对发布回执。文件被外部修改或无法判明发布结果时保留现场。
4. 结束后用 `workflow-release` 释放空闲批次。有待办草稿时继续原任务，或由有权用户明确确认后调用 `workflow-discard` 放弃本批未发布草稿。已关闭标识不可再次取得写入权限。工具名由连接的 `knowledge_system_info` 返回。
5. 独立 CLI 可通过 `--run-id` 使用相同机制。旧版无标识调用适用于单人串行处理，无法区分多个匿名调用者。多个宿主共同使用时，请先升级所有写入端，再切换到具名工作流。

重处理旧来源时，建议传已登记的精确 ID 或完整路径。兼容旧相对路径时，只有在没有精确匹配且来源清单能确认已登记完整路径的情况下，MCP 才会补齐 `docs-raw/` 前缀。

## 缓存与统计

发布卡正文按执行端、知识根、非空发布版本、投影版本和卡 ID 隔离。`root_id` 由执行身份和规范化的原生根路径计算。阅读上下文提供 `view_revision` 与 `projection_version`。LRU 默认最多 128 条，共 8 MiB，每条至多 2 MiB。可在可信配置中设 `cache.max_entries`、`cache.max_bytes`、`cache.max_entry_bytes`，将条数上限设为 0 可关闭正文缓存。

健康检查在可执行文件、运行清单、规则和配置文件状态未变时复用。首次发现路径可能需要两次 doctor。每次读卡检查发布文件状态，重建索引会使旧正文失效，旧上下文迟到的响应无法写入新缓存。概览失败不缓存。缓存命中无需再执行 doctor、概览或正文读取，统计同步独立进行。MCP 不直接读取 SQLite 或导入 Python 业务模块。

- **实际读取。** 工具读卡未命中 MCP 缓存时由 CLI 计数。命中时 MCP 生成 `cache_read` 事件并批量补记。只有宿主自己的缓存直接提供了正文、没有实际调用 MCP 读卡时，才需由宿主补记该次读取。预取和后台浏览不计数。
- **回答引用。** 可信宿主在回答完成后通过 `knowledge_usage_sync` 补记实际 `citation`，同一回答内按卡去重。每批最多 500 条事件。重试保留原 `event_id`、`occurred_at` 和其他字段。模型不能提交事件。已知采集缺口可单独传 `incomplete: true` 并检查 `acknowledged_incomplete: true`，省略或传 false 不会清除缺口。
- **本地汇总。** `knowledge_usage_summary` 和 `knowledge_usage_sync` 会先尝试同步内存队列。用 `days` 选择 1、7 或 30 天的窗口，`limit` 控制榜单长度，按需传 `include_card_counts`。只在回执确认的事件 ID 齐全、唯一且与发送集合一致时移除批次。队列最多 1,000 条，溢出记入 `dropped_events`。检查读卡的 `data.usage` 与汇总的 `data.pending_sync`、`data.coverage`，不要将待同步数量再累加到统计值。
- **团队上报。** 先核对 `data.capabilities.usage_reporting` 和操作目录。`knowledge_usage_export` 导出每日计数，`knowledge_usage_upload` 向已配置的接收端手动上传，`knowledge_usage_upload_status` 只查状态。导出和上传前若有未确认的同步，可能返回 `USAGE_PENDING`。地址和凭据保存在执行端。每日任务由 CLI 的 setup 部署、doctor 核验，无需保持 MCP 会话。
- **使用设置和反馈。** MCP 0.4.22 配合 CLI 0.26.44 起，可信宿主在 `optional_operations` 中请求 `usage-settings`，核对 `capabilities.usage_settings` 和工具目录后调用 `knowledge_usage_settings`。支持 status、test、upload、save 和 enable。若 `capabilities.usage_schedule_repair` 已启用，宿主可在设置面板使用 `{"action":"status","check_schedule":true}` 检查每日任务，在环境报告 `usage_reporting.status=needs_setup` 时调用 `{"action":"repair"}`，用返回的 `usage_reporting` 刷新诊断。修复只处理执行端共享配置和任务，主动停用的上报保持关闭。默认触发时间为执行端当地 08:00。自定义服务须另填上传凭据，恢复默认使用团队配置。模型不可更改设置。检查 `capabilities.feedback_events` 后，用户提交的评价通过 `knowledge_usage_sync` 的 `feedback` 事件写入当前知识根。附带提交时的 `report_scope`，重试使用原 ID 和原始内容，新的反馈单独记录。同一知识根和环境下修改上报地址不改变 `report_scope`。待传统计和反馈由 CLI 发往上报时配置的地址。旧工具不支持时仍可阅读。

## 安装与受管更新

| 目标 | 入口与结果 |
|---|---|
| 复查本库 | `knowledge_doctor` 强制检查当前 CLI、锁定规则、依赖和知识根。返回的知识根必须与本次连接一致 |
| 检查执行端 | `knowledge_environment_check` 调用 `doctor --environment-only`，按需指定 `capability` 为 `documents` 或 `libreoffice`。已验证受管 npm 启动器时，检查与安装前置检查还会加 `--dependencies-only` |
| 补装依赖 | `knowledge_environment_install` 先检查 CLI 兼容性，再调用 `setup --dependencies-only`。该操作不安装 CLI 包或注册命令。若缺 CLI，先按[安装步骤](#安装与启动)准备包，再重连 |

候选版本选择规则由 `@himate/knowledge-mcp/installation-policy` 提供。执行端还应核对文件位置、归属、安装回执及摘要。已安装且满足兼容范围和元数据要求的较新 CLI 可以保留。

1. 受管宿主显式放行并调用无参数的 `knowledge_prepare_update`，停止接受新业务，等待在途调用结束，同步待处理批次并确认已知采集缺口。
2. 仅在 `status: "ok"`、`phase: "prepared"`、`data.update_ready: true` 且未处理事件数 `pending_events` 为 0 时切换实例。该操作只做更新准备，包下载、安装和重连由宿主完成。
3. 准备成功后，旧连接只可诊断或重复准备。重连后核对版本、实际执行端和知识根，再试读。准备失败时保留待处理事件，恢复普通调用后可以重试。旧版缺少此能力时，不能据此假定正在使用的实例可安全替换。

## 请求时限与关闭

宿主从 `data.timeouts` 读取 `request_budget_version: 1` 和各操作的 `requests_ms`。`@himate/knowledge-mcp/request-budgets` 提供首次发现使用的 `DISCOVERY_REQUEST_MS`（131,000 毫秒）、单操作 `readRequestBudget` 和连接共用的 `maxRequestBudget`。缺少、残缺或不合法的目录需要更新 MCP。

`operations_ms` 仅限主 CLI 阶段。读操作 30 秒、刷新 120 秒、环境安装 900 秒、关闭 10 秒。来源定位与提取、仓库提交、入库扫描、维护准备和巡检同步为 630 秒，其他扩展操作通常为 120 秒。完整请求还包括文件检查、健康检查、兼容查找、必要的统计同步、进程停止确认和回执时间。例如发布读卡上限 161 秒，来源提取 731 秒，环境安装 971 秒。系统文件调用卡住时无法立即中断，客户端仍须执行整次请求的时限。

| 诊断 | 含义 |
|---|---|
| `KNOWLEDGE_CANCELLED` | 外部取消，终止所属 CLI 工作。等待既有后台统计批次时仅取消等待 |
| `KNOWLEDGE_CLI_TIMEOUT` | 单个 CLI 阶段超时 |
| `KNOWLEDGE_REQUEST_TIMEOUT` | 整次请求的执行时间耗尽，已进入限时停止流程 |
| `KNOWLEDGE_STOP_UNCONFIRMED` | 进程树退出未确认，优先报告并阻止后续调用。先查清剩余进程，不能只依赖 stdio 关闭 |
| `KNOWLEDGE_USAGE_INCOMPLETE` | 关闭时仍有未确认事件或未确认的采集缺口，应核对 stderr、退出状态和统计覆盖信息 |

关闭 stdin 或收到 SIGINT/SIGTERM 后停止接收业务，中断所属 CLI 进程并在剩余 `shutdown_ms` 内同步统计。过早强制结束可能丢失事件。受管更新应先取得更新准备回执。

## 包内检查

在包目录可单独执行 `node --check bin/knowledge-mcp.js` 和 `node --check src/server.js` 检查语法。安装依赖后执行 `knowledge-mcp --version`，再让宿主启动 stdio 连接，以 `tools/list` 和 `knowledge_system_info` 核对运行版本、执行端、知识根与操作范围。
