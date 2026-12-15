# Knowledge MCP

`@himate/knowledge-mcp` 通过 stdio 向宿主提供 `knowledge/1` 工具，使用实际执行端的 Knowledge CLI。CLI 负责知识业务、校验与持久化。安装 MCP 不会同时安装或替换 CLI。

## 安装与启动

整套知识工具要求 Node.js 20 或更高版本，CLI 还需要带 pip 的 Python 3.10–3.12。以下命令在知识库所在的执行端运行。Windows 宿主通过 Samba 选择 Linux 知识库时，使用已授权的 SSH 连接在 Linux 上安装、启动和检查，传 Linux 原生路径。

```sh
npm install -g @himate/knowledge-cli --registry http://100.102.196.131:4873 --allow-scripts=@himate/knowledge-cli
npm install -g @himate/knowledge-mcp --registry http://100.102.196.131:4873
knowledge-mcp --version
knowledge setup --knowledge-root /absolute/native/knowledge-root --json
knowledge doctor --knowledge-root /absolute/native/knowledge-root --json
```

将示例绝对路径替换为实际知识根。MCP 的 `package.json` 在 `knowledgeCompatibility` 中声明推荐 CLI 版本、兼容范围、业务契约和支持的更新与超时协议。当前兼容范围为 `>=0.26.21 <0.27.0`，手动上报需要 CLI 0.26.22 或更高的兼容版本。部署时先核对版本配对。

宿主按以下配置启动服务，每个连接固定一个知识根。切换知识库须重新建立连接。Windows 本机路径在 JSON 中写作 `"E:\\Knowledge\\radio"`。宿主不能直接执行 npm 的 `.cmd` 时，可用 `node` 启动已安装包中的 `bin/knowledge-mcp.js`。日志写入 stderr，stdout 只传 MCP 消息。

```json
{
  "command": "knowledge-mcp",
  "args": ["--knowledge-root", "/absolute/native/knowledge-root"]
}
```

## 执行端与权限

执行端默认核验 `~/.himate/knowledge/.install.json`，使用当前 Node.js 和已登记的 npm 启动器绝对路径。非交互式 SSH 会话无需在 PATH 中找到 `knowledge`。无安装标记时允许从 PATH 发现命令，包括 Windows npm 与 HiMate 命令入口。标记损坏、版本不匹配或 CLI 缺失时，查看 `knowledge_system_info` 的诊断。CLI 入口不能位于知识根内。

可选参数 `--config /trusted/mcp.json` 指定操作者维护的 JSON。未使用该参数时才读取 `KNOWLEDGE_MCP_CONFIG_JSON`。禁止使用模型传参生成可信配置，环境变量中不放文档内容。需要指定 CLI 时，增加顶层字段 `"cli":{"command":"/opt/python/bin/python3","args":["-B","/opt/knowledge-cli/knowledge.py"]}`，按实际安装位置替换，避免拼接 shell 字符串。

| 用途 | 启动设置 |
|---|---|
| Agent 工具 | `profile` 默认为 `model`。省略 `allowed_operations` 时提供检索、读卡、来源、仓库和统计。模型无法覆盖统计事件、来源、会话或调用身份 |
| 宿主页面 | 使用 `profile: "host"`。后台浏览和预取可以固定 `usage_context.origin` 为 `background`，使缓存命中和未命中都不计为工具阅读 |
| 受控流程 | 通过 `allowed_operations` 选取所需操作。宿主仍需逐次检查流程归属、节点与范围。切换操作范围需要重连 |
| 环境安装与更新准备 | 仅 `host` 可以显式放行 `environment-install` 或 `prepare-update`，默认均不开放 |

下面是一份页面连接配置。`execution_id` 标识执行端，使用稳定且不含凭据的值。可选的 `conversation_id`、`invocation_id` 与它同级，用于统计归因，不授予流程权限，也不改变计数来源身份。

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

`knowledge_system_info` 始终开放。其 `data.operations` 将操作名映射到工具名，与 `tools/list` 核对后按实际可用目录调用。`data.capabilities` 描述环境检查、更新准备和上报等能力。参数按严格 Schema 验证，额外字段会被拒绝。CLI 的状态、阶段与诊断同时保留在文本和结构化内容中。`blocked`、`failed` 或进程异常退出会设置 `isError`，即使退出前写出过成功 JSON 也要检查退出状态。

1. 按 `hs-knowledge-query` 的检索与取证方法，用少量关键词或精确符号调用 `knowledge_search`，`top_k` 上限为 30。将返回的 `view_revision` 与卡 ID 一起交给 `knowledge_read`。版本不可用时处理版本冲突，避免悄悄改读最新版。
2. 读卡结果提供 `citation_uri`、`citation_markdown` 和 `passages`。引用命中段落或整卡提供的标记。宿主用 `@himate/knowledge-mcp/references` 生成和解析 URI，段落序号只统计 Marked 顶层段落。
3. 来源工具支持列举、定位文档与代码，以及提取文档、续期和释放阅读材料。依据返回的 `data.context`、实际材料路径与租约，在同一端用宿主原生文件、图片或 SSH 工具阅读材料。计划、草稿和审阅文件也按执行端区分。
4. 仓库提交遵循 `hs-knowledge-commit`。先获得用户明确许可，再传 `approved: true` 及原提交信息、上传选项。入库、维护与巡检沿用 CLI 的来源、事务和发布校验。

页面可使用概览、分页、图谱、受控卡片路径、阅读上下文和刷新。图谱分页上限为 50，`knowledge_refresh` 复用 CLI 的派生视图重建。`knowledge_raw_path` 接受 `docs-raw/specs/example.md` 或旧相对路径 `specs/example.md`。必要时显式传 `path_base` 区分路径基准。重处理旧来源时，仅在没有精确 ID 或路径匹配，且 `source list` 找到对应的已登记完整路径时，才补齐 `docs-raw/` 前缀。

## 缓存与统计

发布卡正文按执行端、知识根、非空发布版本和投影版本隔离。`root_id` 包含执行身份和规范化的原生根路径。阅读上下文提供 `view_revision` 与 `projection_version`，以 CLI 的投影为准。LRU 默认最多 128 条，共 8 MiB，每条至多 2 MiB。可在可信配置中设 `cache.max_entries`、`cache.max_bytes`、`cache.max_entry_bytes`，将条数上限设为 0 可关闭正文缓存。

健康检查在可执行文件、运行清单、规则和配置文件状态未变时复用。首次发现路径可能需要两次 doctor。每次读卡检查发布文件状态，重建索引会使旧正文失效，旧上下文迟到的响应无法写入新缓存。概览失败不缓存。缓存命中无需再执行 doctor、概览或正文读取，统计同步独立进行。MCP 不直接读取 SQLite 或导入 Python 业务模块。

- 工具读卡未命中缓存时由 CLI 计数。命中时 MCP 生成 `cache_read` 事件并批量补报。`knowledge_usage_summary` 和普通 `knowledge_usage_sync` 先同步待处理事件，模型不能提供事件。
- 可信宿主可通过 `knowledge_usage_sync` 提交 `cache_read`、`citation`，并传 `days`、`limit` 和 `include_card_counts`。只在回答完成后提交实际引用。预取和工具返回都不算最终引用。
- 仅当 ACK 完整、唯一且与发送 ID 一致时才移除批次。失败或丢失时保留原 ID、时间及完整载荷重试。队列最多 1,000 条。检查 `data.usage`、`pending_sync` 和统计覆盖信息。溢出记录 `dropped_events`，后续同步成功也不会消除已知缺口。
- CLI 0.26.22 起，宿主可单独提交 `incomplete: true` 持久化采集缺口，并检查 `acknowledged_incomplete: true`。省略或传 false 不会清除缺口。仅传事件仍兼容 0.26.21。
- `knowledge_usage_export`、`knowledge_usage_upload` 与 `knowledge_usage_upload_status` 提供手动入口。检查 `data.capabilities.usage_reporting`。上传只使用 CLI 已保存的接收地址和凭据。每日任务由执行端 CLI 的 setup 部署、doctor 核验，无需保持 MCP 会话。

## 安装与受管更新

`knowledge_environment_check` 调用 `doctor --environment-only`。可用 `capability` 指定 `documents` 或 `libreoffice`。已核验受管 npm 启动器时，检查与安装前置检查会加 `--dependencies-only`。`knowledge_environment_install` 调用 `setup --dependencies-only` 准备相关依赖，不安装 CLI 包或注册命令。若缺 CLI，先安装包再重连。

候选版本选择规则由 `@himate/knowledge-mcp/installation-policy` 提供。执行端还应核对文件位置、归属、安装回执及摘要。已安装且满足兼容范围和元数据要求的较新 CLI 可以保留。

1. 受管宿主显式放行并调用无参数的 `knowledge_prepare_update`，停止接受新业务，等待在途调用结束，同步待处理批次并确认已知采集缺口。
2. 仅在 `status: "ok"`、`phase: "prepared"`、`data.update_ready: true` 且未处理事件数 `pending_events` 为 0 时切换实例。该操作只做更新准备，包下载、安装和重连由宿主完成。
3. 准备成功后，旧连接只可诊断或重复准备，后续业务使用新连接。准备失败时保留待处理事件，恢复普通调用后可以重试。旧版缺少此能力时，不能据此假定正在使用的实例可安全替换。

## 请求时限与关闭

宿主从 `data.timeouts` 读取 `request_budget_version: 1` 和各操作的 `requests_ms`。`@himate/knowledge-mcp/request-budgets` 提供首次发现使用的 `DISCOVERY_REQUEST_MS`（131,000 毫秒）、单操作 `readRequestBudget` 和连接共用的 `maxRequestBudget`。缺少、残缺或不合法的目录需要更新 MCP。

`operations_ms` 仅限主 CLI 阶段。读操作 30 秒、刷新 120 秒、环境安装 900 秒、关闭 10 秒。来源定位与提取、仓库提交、入库扫描、维护准备和巡检同步为 630 秒，其他扩展操作通常为 120 秒。完整请求还包括文件检查、健康检查、兼容查找、必要的统计同步、进程停止确认和回执时间。例如发布读卡上限 161 秒，来源提取 731 秒，环境安装 971 秒。系统文件调用卡住时无法立即中断，客户端仍须执行整次请求的时限。

| 诊断 | 含义 |
|---|---|
| `KNOWLEDGE_CANCELLED` | 外部取消，终止所属 CLI 工作。等待既有后台统计批次时仅取消等待 |
| `KNOWLEDGE_CLI_TIMEOUT` | 单个 CLI 阶段超时 |
| `KNOWLEDGE_REQUEST_TIMEOUT` | 整次请求的执行时间耗尽，已进入限时停止流程 |
| `KNOWLEDGE_STOP_UNCONFIRMED` | 进程树退出未确认，优先报告并阻止后续调用。先查清剩余进程，不能只依赖 stdio 关闭 |
| `KNOWLEDGE_USAGE_INCOMPLETE` | 关闭时仍有未确认事件，报告到 stderr 并以非零状态退出 |

关闭 stdin 或收到 SIGINT/SIGTERM 后停止接收业务，中断所属 CLI 进程并在剩余 `shutdown_ms` 内同步统计。过早强制结束可能丢失事件。受管更新应先取得更新准备回执。

## 包内检查

在包目录可单独执行 `node --check bin/knowledge-mcp.js` 和 `node --check src/server.js` 检查语法。安装依赖后执行 `knowledge-mcp --version`，再让宿主启动 stdio 连接，以 `tools/list` 和 `knowledge_system_info` 核对运行版本、执行端、知识根与操作范围。
