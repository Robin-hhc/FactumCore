# 面板 CLI 契约

终端、Agent 和 OpenFlow 使用同一套 `knowledge` 命令与结果。宿主保存用户选择的知识根。启动 MCP 和调用 CLI 业务命令时传入实际执行端的 `--knowledge-root` 绝对路径，JSON 请求通过 stdin 传递。Windows 选择 Samba 映射目录时，通过 SSH 在 Linux 执行端使用对应的 Linux 路径。仅检查环境或安装基础依赖可在选择知识库前完成。可用 `HIMATE_KNOWLEDGE_PYTHON` 或宿主的 `OPENFLOW_KNOWLEDGE_PYTHON` 指定解释器。仍从源码部署的宿主可显式设置 `OPENFLOW_KNOWLEDGE_TOOLKIT_ROOT`。

```sh
printf '%s' '{"limit":20}' | knowledge library cards --knowledge-root /absolute/knowledge/root --input - --json
```

成功读取 `status: "ok"` 和 `data`。失败读取 `diagnostics[].code` 和 `message`。卡、来源、路径等 ID 相对已绑定知识根解释。

带 `--json` 的业务命令在成功和失败时都将单条 JSON 结果写入 stdout。命令启动后的纯文本错误写入 stderr。帮助和版本查询不需要知识根，可执行 `knowledge`、`knowledge --help`、`knowledge help library` 或 `knowledge library --help`。总帮助也接受 `-h`、`-help` 和 `help`。`knowledge --version` 显示工具包版本。

## 本地使用统计

从 CLI 0.26.23 起，执行端可用 `setup --knowledge-root ROOT --input setup.json` 部署统计上报。输入仅接受 `{"usage_reporting":{...}}`，内层沿用下述上报配置契约。带知识根的 `doctor` 可传同一输入做只读预期配置检查，普通 doctor 检查已保存配置。environment-only 检查账户共享每日任务。回执新增 `usage_reporting`，含 `status`、`required`、`configured`、诊断和安全任务摘要，不返回 token。未配置时为可选 `not_configured`，本地缺项通过 setup 修复。doctor 不访问接收端。环境专用回执继续使用 `ready/needs_cli/needs_install`，`environment_status` 保留基础依赖/launcher状态，避免统计任务缺失触发无关 pip 安装。安装后首次上传失败时 `initial_upload.status=deferred`，本地就绪状态保留。详见[每日统计上报](USAGE-COLLECTION.md)。

CLI 在实际执行端自动统计成功的检索和读卡。`search`、`read`、`query` 及 `library/panel search/read` 沿用同一口径。每次成功检索计一次，成功返回零张卡另计一次无结果。失败、超时和参数错误不算无结果。统计不改变原业务响应，也不需要 Skill 增加操作。

| 动作 | 请求 | 成功结果 |
| --- | --- | --- |
| `usage summary` | `{days?,limit?,include_card_counts?}` | `phase: "listed"`。只读本地统计 |
| `usage sync` | `{days?,limit?,include_card_counts?,events:[event],incomplete?}` | `phase: "synced"`。原子补记缓存读取、最终引用或用户反馈，返回统计及 `acknowledged_event_ids` |
| `usage settings` | `{action:status\|save\|enable\|test\|upload}` | 可信宿主管理执行端统一配置。保存时传 `mode`，自定义地址需同时填写 `collector_url` 和 `token`。响应包含当前配置和运行状态，凭据只返回是否已配置。 |

`days` 可选 1、7、30，默认 7，按北京时间自然日计算，包含今日。`limit` 为 1 至 100，默认 5。`include_card_counts` 为布尔值，默认 `false`。统计结果 `data` 包含下列字段。

- `schema_version: "1.0"`、`state: "ready" | "not_recorded"`、`timezone: "+08:00"` 和包含端点的 `window: {start_date,end_date}`。
- `totals: {searches,empty_searches,reads,citations}`，以及 `rankings: {reads,citations}`。每条卡为 `{card_id,title,reads,citations}`。榜单按对应次数倒序、同分按卡ID稳定排序，零次项不进入该榜。
- `daily` 按日期升序覆盖完整窗口，每个 `+08:00` 自然日一项 `{date:"YYYY-MM-DD",searches,empty_searches,reads,citations}`，长度恰为 1、7 或 30。知识根未开始记录，或日期早于 `recorded_since` 转换到 `+08:00` 后的开始日时，四项为 `null`，表示未采集。开始日及之后无行补 `0`，但 `coverage.citations: "unobserved"` 时，引用列仍整列为 `null`，不能画成已确认的零线。每列有值项均为非负整数，过滤 `null` 后分别求和等于窗口 `totals` 的对应列。未观测引用的空和为 0，保留原总数契约，不代表已确认没有引用。已有 `coverage.incomplete` 仍标识已知采集缺口，不额外推断每天完整性。
- 显式选择时返回完整窗口 `card_counts`，不截断为排行榜前几项。`sources` 提供 `{store_id,root_key,kind,revision,recorded_since}`，支持后续识别同一来源的累计快照。`recorded_since` 为该根真实操作和已接收补报事件的最早发生时间。后到的历史补报可将它前移。
- `coverage.citations` 为 `unobserved`，直到实际接收到该知识根的引用补报后为 `observed`。这是该根曾观测到引用的全局标记，不随统计窗口变化，也不证明历史或逐日完整性。已观测引用即使在窗口外，窗口内的引用量仍可为 0。`coverage.incomplete` 标记已知采集缺口，不能把缺失统计解释成零使用。

每个补报事件只接受 `{event_id,type,card_id,title?,occurred_at}`。`event_id` 为1至160个 ASCII 字母、数字或 `_.:-`。`type` 为 `cache_read` 或 `citation`。`card_id` 为非空且无控制字符的字符串，最长256。标题最长512。`occurred_at` 为 UTC Unix毫秒整数，日计数归入实际发生日。一次最多500项，整批参数及事件先验证，再在同一事务内去重和累加。同一知识根中相同ID和内容重传不增加计数，相同ID不同内容报 `USAGE_EVENT_CONFLICT` 并回滚整批。只有提交成功才返回 ACK。响应丢失可原样重试。

宿主将实际缓存命中补为 `cache_read`，将完成回答的实际知识卡引用补为 `citation`。按消息和卡去重后使用稳定事件ID。真实执行的 CLI 读卡已自动记录，不再补一条缓存读取。宿主内部预取、人工预览等后台读操作使用 `--usage-origin background` 排除工具使用计数。实际 Agent 工具调用沿用默认 `tool`。这按操作性质区分，不按使用哪种 harness 排除。

概览按当前知识根读取 `artifacts/usage.sqlite`，与检索索引 `artifacts/knowledge.sqlite` 分开。多个项目访问同一路径时共享计数，不同库中同名卡的计数和事件去重相互独立。旧版历史按根[首次访问时迁移](USAGE-COLLECTION.md)。Windows 绑定 Samba 时，通过既有 SSH 链路在 Linux 执行并读写统计，不从 Windows 打开 Samba 上的统计库。统计未启用过时 `summary` 不创建目录或索引。存储不可用时显式报 `USAGE_UNAVAILABLE`，不返回伪零。直接检索和读卡记账的 SQLite 锁等待超时设置为 150 毫秒。自动计数写入失败仅向 stderr 给出 `USAGE_RECORD_FAILED`，不影响知识查询结果。可保存时会留下保守的缺口标记。

`usage sync` 可接收可信宿主提交的 `type=feedback` 事件。字段为 `event_id`、`card_id`、`title`、`occurred_at`（毫秒）、`verdict`、`reason` 和 `note`。使用统一上报设置的宿主应带上 `usage settings` 在当前根返回的 `report_scope`，该标识只区分知识根和上报环境。同一环境内换址时，延迟送达的反馈仍可同步，上传时使用当前地址和凭据。`issue` 要求原因 `wrong`、`outdated`、`missing_condition`、`evidence` 或 `other`，可带 120 字以内的说明。`accurate` 的原因和说明都传空串。用户每次主动提交使用独立 ID，重试保持原 ID 和内容。详见[知识卡反馈](USAGE-COLLECTION.md#知识卡反馈)。

`usage summary` 和 `usage sync` 只在本机或 SSH 执行端读写统计，不连接汇总平台，不保存查询文本、回答正文或源码内容。`usage settings` 在 `test` 和 `upload` 时连接接收服务，变更配置时可调整系统任务。

`usage settings` 的普通 `status` 返回配置和 `schedule` 开关。设置面板可传 `{"action":"status","check_schedule":true}` 读取任务实际状态 `schedule_status` 和首个错误码 `schedule_error`。当环境诊断返回 `usage_reporting.status=needs_setup` 时，可信宿主可用 `{"action":"repair"}` 修复共享配置和每日任务，结果带有更新后的 `usage_reporting`。已关闭或仅手动上报的设置保持原状。调度失败时保留诊断，基础环境状态独立。

### 显式团队上报（CLI 0.26.22）

`sync` 可选 `incomplete` 必须是布尔值。`true` 将宿主已知漏采单调保存在同一 CLI 来源，事件为空也可补报。持久成功才返回 `acknowledged_incomplete: true`。`false` 不清除历史缺口。宿主只在收到该确认后停止当前执行目标的空队列缺口重报，重启或目标变化可幂等续办。

如果尚未留存任何成功操作，首次缺口通知会创建零计数、`revision: 0` 且 `incomplete: true` 的来源/当日快照，使中心能展示“未完整采集”。这不增加检索、读取或引用次数。此时 `recorded_since` 为最早已收到的缺口通知时间，后续真实操作或历史事件仍可将它前移。

`usage configure/export/upload/upload-status` 使用同一实际知识根。`usage run/schedule` 为账户级命令，不接受知识根。普通包默认关闭上报。含团队策略的版本通过 `setup` 配置执行端每日任务。接收服务与看板由独立的 `knowledge-collector` 提供。旧 `usage collector` 仅返回 `USAGE_COLLECTOR_MOVED` 迁移指引。完整请求、部署和离线/幂等语义见[每日统计上报](USAGE-COLLECTION.md)。

导出请求为 `{knowledge_base_id,knowledge_base_name?,environment?}`，返回所有已记录日期的完整累计快照。不会仅返回前几张卡。配置请求支持 `{collector_url,token,knowledge_base_id,knowledge_base_name?,environment?,enabled?,schedule?,time?}`。首次必须给地址、token 和稳定库 ID，之后可只传变更字段。`upload` 和 `upload-status` 接受空请求。上传失败返回非零退出及 `failed` 回执，已确认日期保留，未确认日期下次补传。`run` 遵守每库每日尝试一次，手动 upload 可立即补传。

接收端对每来源/日期的累计值做版本覆盖，不直接累加上传次数。引用覆盖和采集缺口一同上传，上传不包含查询/回答/卡片正文、源码或本地绝对知识根。用户端及接收端状态均与 `artifacts/knowledge.sqlite` 分开。

## 知识仓 Git 上库

`knowledge repo status` 和 `knowledge repo commit` 操作 `--knowledge-root` 指定的独立 Git 仓根，接受 `--input <JSON文件或-> --json`。该根必须是实际 Git 仓根，不能借用父仓。固定以本地 `origin/master..HEAD` 计数。命令不拉取远端或切换分支。

| 动作 | 请求 | 成功结果 |
| --- | --- | --- |
| `repo status` | `{}` | `phase: "ready"`。`data` 含 `knowledge_root`、`branch`、`pending_commits`、`latest_commit: {sha,subject,message,change_id}`、`dts` 和 `changes` |
| `repo commit` | `{approved:true,message?,dts?,upload?}` | `phase: "committed"` 或 `"uploaded"`。`data` 含 `knowledge_root`、`commit_sha`、`mode`、`pending_commits`、`change_id`、`uploaded` 和 `commands`，识别到上传链接时含 `cr_url` |

`status` 只读。`changes` 保留 `git status --short` 原文，`dts` 无本地记录时为 `null`。`commit` 必须显式提供 `approved: true`。`message` 和 `dts` 传入时须为非空白字符串，保留原文。`upload` 为布尔值，默认 `false`。不接受自定义 Git 参数、仓根覆盖或额外字段。

`commit` 先确保实际知识仓的 `.scratch/` 被忽略，必要时补写 `.gitignore`，然后执行 `git add .`。`.scratch` 已有被 Git 跟踪的文件时停止，避免将本地记录上库。没有未合入提交时，必须传入完整 `message` 并原样创建提交。已有未合入提交时，仅执行 `git commit --amend --no-edit`，沿用最新一笔的正文和 Change-Id，传入的新 `message` 不替换原文。Git 对 amend 正文末尾换行的处理遵循该固定命令。

提交成功后，若提供了 `dts`，将其作为不解释格式的用户值记录到 `.scratch/hs-knowledge-commit/dts.json`。`upload: true` 随后执行固定的 `git mm upload . -y`，CR 链接按既有 helper 的规则识别。模板、摘要、Team 和 DTS 业务交互由调用方负责。

`commands` 中每项记录 `argv`、`stdout`、`stderr`、`returncode`。失败返回既有 JSON 错误结果，保留 `data.completed_phase`、`data.failed_phase`、命令记录和已取得的本地 `commit_sha`。停止后续动作且不自动重试。状态操作共享 30 秒预算，上库操作共享 110 秒预算，各 Git 子命令使用剩余时间。预算耗尽返回 `REPO_COMMAND_TIMEOUT`，该命令的 `returncode` 为 `null`。

## 巡检文档变化

`patrol plan` 对文档新增、修改、删除、恢复或同版续办返回 `needs_ingest`，`data.next_file.task_type` 为 `document_ingest`。已引用代码复核返回 `needs_maintenance` 和 `card_maintenance`。调用方沿用实际 `change` 和来源 ID。没有内容待办、仅索引过期时返回 `needs_reindex`。各批完成后重新调用 `patrol plan`，单个来源无待办不代表全库无待办。

已登记文档删除后，`ingest scan` 返回 `prepared`，其中 `source.change: deleted`、`source.exists: false`、`source.hash: null`。不存在的原件没有解析稿或阅读覆盖。任务的 `document_deletion` 固定原卡、剩余文档及入链范围。沿用 `ingest check/commit` 检查并发布候选和删除清单，代码维护仍不允许删卡。没有剩余原文档来源的卡必须删除，多源候选只能使用固定的剩余来源。内容取舍由作者及独立 reviewer 核对。

删除清单也是实际变更，纯删除不属于零修改。发布回执的 `deleted` 列出实际删除路径，来源登记保留身份并记为 `processed_exists: false`。已处理且没有残留引用的删除不重复产生待办。文档恢复后重新进入文档入库。已审输入或候选变化时拒绝旧凭据，部分发布按同批恢复，不先登记完成。

文档的 `ingest check` 在独立内容审阅之前运行。已引用代码由 `maintain prepare` 分流，`prepared` 需要语义复核、`maintain check` 和独立审阅，`mechanical_prepared` 可直接交给 `maintain commit` 重验受限的定位变更。恢复前先查看 `ingest status` 与实际落位结果，详见[处理记录](../runtime/governance/specs/records.md#中断与恢复)。

## 环境检查和安装

环境入口可在首次绑定前执行。`knowledge doctor --environment-only --json` 返回一行 JSON，包含 `status`、`tool_root`、`toolkit_version`、`python`、`python_version`、`dependencies`、`diagnostics` 和 `command`。`python` 和 `python_version` 给出实际执行检查和安装的解释器路径及版本。`dependencies` 每项包含 `name`、`expected`、`actual` 和 `status`（`ready`、`missing` 或 `mismatch`）。每条诊断包含 `code` 和 `message`。生成有效检查报告时退出码为 0，就绪情况以 `status` 为准。

| `status` | 含义 |
| --- | --- |
| `needs_install` | 依赖或所选能力未就绪，也可能是统计部署需要补齐。先看 `environment_status` 和 `usage_reporting`，仅上报任务缺失时无需重装 Python 依赖 |
| `needs_cli` | 依赖齐全，命令待注册、修复或启动验证失败 |
| `ready` | 依赖与启动入口检查通过，当前检查范围内没有待处理的统计部署缺项。此项不验证特定知识根或 MCP 连接 |

带知识根的 `knowledge doctor --knowledge-root "<绝对路径>" --json` 使用业务回执。成功时读取 `status: ok`、`phase: ready` 和 `data.knowledge_root`、`data.runtime_version`。配套 MCP 的安装与可用性还要通过[受管安装检查](DEPLOY.md#核对受管安装)和宿主实际连接分别确认。

检查只读。需要补装依赖且所选 Python 缺少 pip 时，在 `needs_install` 报告的 `diagnostics` 中返回 `DEPENDENCY_PIP_MISSING`。无法加载工具包或依赖清单时，返回非零退出码和 `status: "unavailable"` 的诊断。`command` 为 `null` 或 `{path,bin_dir,dispatcher,installed,path_registered,on_path,shadowed_by}`。`installed` 表示启动文件与所选工具及 Python 匹配，并符合默认目录的注册要求。`path_registered` 表示 Windows 当前账户的用户 `PATH` 已登记该目录。`on_path` 表示当前进程的 `PATH` 实际优先解析到该命令，`shadowed_by` 记录优先匹配到的其他命令。Linux 上 `ready` 可以与 `on_path: false` 同时出现。

`doctor --environment-only` 和 `doctor --knowledge-root <目录>` 默认检查基础依赖。`--capability documents` 选择完整文档解析锁。`--capability libreoffice` 再验证后备渲染程序，`LIBREOFFICE_MISSING` 表示缺少命令，`LIBREOFFICE_COMMAND_UNAVAILABLE` 表示无法运行选中的命令。指定知识根时，`doctor` 也会校验规则和知识库配置，缺项时返回 `blocked`，退出码为 3。文档业务命令按需报告 `PARSER_DEPENDENCIES_REQUIRED`、`PARSER_MODELS_REQUIRED` 或 `LIBREOFFICE_MISSING`。缺项补齐后可以重试同一个来源。

指定知识根的检查在 `data.configuration.status: "verified"` 时提供 `data.configuration.code_root`，值为按该知识根实际配置解析的执行端绝对源码目录。它使用与业务命令相同的配置路径基准，不要求源码目录已经检出，也不读取源码或知识卡。配置未验证时不返回该字段。宿主发起本机源码分析时可先用该目录设置会话工作区。SSH 执行端返回的路径属于远端，不能据此设置本机工作区。

`knowledge setup --jsonl` 发出 `checking`、按需的 `installing` 和 `registering`，以及 `verifying`，最后发送一条结果。`installing` 阶段按缺项安装锁定的 Python 依赖。显式选择 `--capability libreoffice` 时，在 Ubuntu、Debian 上可通过 apt 安装缺失的 LibreOffice Writer。成功时最终状态为 `ready`，退出码为 0，`python` 指向通过复查的解释器。失败结果带 `phase`、`code`、`message` 和 `diagnostics` 并退出非零，可用的本机日志路径由 `log_path` 给出。只需要最终一条结果时使用 `setup --json`。重复执行会跳过已完成的安装阶段，复用 npm 启动器或按需准备手动安装的启动器。

OpenFlow 通过 `POST /api/knowledge/environment/check` 和空 JSON 对象检查工具环境。选择知识根后，宿主按以下顺序处理绑定与修复。

| 步骤 | 请求 | 处理 |
|---|---|---|
| 检查所选目录 | `POST /api/knowledge/binding/check`，只传 `{knowledgeRoot}` | 无效目录由用户重选，SSH 异常回连接配置，环境缺项进入准备或修复流程 |
| 启动安装会话 | `POST /api/knowledge/binding/setup`，只传检查返回的 `{checkId}` | 由 Setup Skill 在实际执行端补齐缺项，返回 `setupId` 和会话信息 |
| 查询进度 | `GET /api/knowledge/binding/setup/:setupId` | 完成后复查环境、绑定结果与所选目录 |

Windows 通过 Samba 选择 Linux 知识库时，检查和安装都在同一 SSH 账户执行。兼容接口 `POST /api/knowledge/environment/install` 接受 `{}`，`POST /api/knowledge/environment/install-cli` 接受 `{"approved":true}`，`GET /api/knowledge/environment/install` 查询后台安装任务。

## 面板操作

以下是推荐公开命令。旧 `panel` 动作继续接受相同请求并返回相同结果。

| 动作 | 请求 | `data` |
| --- | --- | --- |
| `library overview` | `{view_revision?}` | `{view_revision,card_count,document_count,code_count,types,recent_cards}` |
| `library cards` | `{view_revision?,query?,type?,tag?,topic_filter?,cursor?,limit?}` | `{view_revision,items:[{id,title,type,tags,summary}],next_cursor}` |
| `library search` | `{view_revision?,query,tags?,top_k?}` | `{view_revision,matches,truncated}`，候选沿用整卡检索字段和权重 |
| `library read` | `{view_revision?,card_id}` | 完整读卡结果与 `view_revision` |
| `library graph` | `{view_revision?,card_id,kinds?,cursor?,limit?}` | `{view_revision,nodes:[{id,title,kind,ref_id?}],edges:[{source,target,kind}],next_cursor}` |
| `library graph` | `{scope:"global",view_revision?}` | `{view_revision,nodes,edges,node_count,edge_count,truncated}` |
| `library graph` | `{scope:"neighbors",node_id,view_revision?,kinds?,cursor?,limit?}` | `{view_revision,nodes,edges,next_cursor}` |
| `library graph` | `{scope:"topics",view_revision?}` | `{view_revision,scope,total,ungrouped,untagged,tags,topics,edges}` |
| `raw list` | `{path?,cursor?,limit?}` | `{path,items:[{name,path,kind,size,category?,empty?}],next_cursor}` |
| `raw path` | `{path,path_base?}` | `{name,path,kind,size,absolute_path}`，供可信文件服务使用 |
| `raw save` | `{path,staged_path,expected_size?,expected_sha256?}` | `{name,path,kind,size,sha256}` |
| `raw mkdir` | `{path}` | `{path}`，阶段 `created` |
| `raw rmdir` | `{path}` | `{path}`，阶段 `removed` |
| `raw categories` | `{}` | `{categories:[{id,label,description}]}` |
| `raw preflight` | `{files:[{path,staged_path,size,sha256,sample?}]}` | `{categories,items,ignored}` |
| `raw save-package` | `{category,document_path,files:[{path,staged_path,expected_size,expected_sha256}]}` | `{name,path,kind,size,sha256}` |

OpenFlow 的绑定响应使用 `ETag` 标识所选知识库。浏览器后续以 `If-Match` 传回该值，宿主对旧绑定的请求返回 `KNOWLEDGE_BINDING_CHANGED`。它与 CLI 的 `view_revision` 分别标识库绑定和发布版本。首次校验通过 `doctor` 检查配置和规则，再试读原件根目录。依赖缺失阻止校验时，宿主返回 `KNOWLEDGE_BINDING_DEPENDENCIES_REQUIRED`，界面引导先安装环境再校验。保存绑定后，打开具体知识库时读取 `overview`。发布视图缺失时按[首次发布条件](#已绑定知识库的首次发布)处理。

`/api/knowledge/operation` 只接受已列入宿主允许列表的操作及参数。发布卡片的路径深链由宿主先查出卡 ID，再调用 `library read`，并核对返回的卡 ID 和路径。CLI 的 `library read` 接收 `card_id` 和可选的 `view_revision`。

普通 `read` 和发布视图的 `library read` 使用相同的阅读输出规则。顶层 `code_ref` 与 `metadata.code_ref` 不返回程序管理的 `evidence_version`。正文、来源 ID、行号、符号及历史快照定位等字段保持原有语义，无需增加治理或图谱模式参数。原始卡片及内部治理读取保留完整指纹，用于代码变化判断、核验和发布。阅读结果不作为完整卡头回写。过滤在返回时执行，已有发布索引无需为此重建。宿主升级后应清除旧读卡响应缓存或重启。

`overview` 的文档和代码数量分别去重统计被正式卡引用的来源。类型项为 `{type,count}`，最近卡片为 `{id,title,type,updated_at}`，按已发布输入的文件修改时间纳秒值倒序、同值按 ID 排序，取至多 10 张。`updated_at` 来自 `panel_card_inputs.mtime_ns`，返回 UTC ISO8601，截断到秒，例如 `2026-12-01T23:59:59Z`。该字段表示知识卡文件修改时间。OpenFlow 概览取前 6 张，按 `Asia/Shanghai` 显示文件更新日期。同索引版本的旧 overview JSON 缺少该字段时，读取会从现有已发布输入元数据补齐，不逐卡打开文件、不写索引、不触发重建、不改变 `view_revision`。类型由目录映射，旧 draft 不进入面板，其他旧卡仍可浏览。卡片列表按 ID 排序，查询可按正文词项、卡片类型和单个标签过滤。标题、摘要和标签只显示列表所需的短值，完整内容可用 `read` 取得。

`library search` 与普通 `query/search` 采用相同的归一化词项和标题、标签、正文权重（8、5、1）。查询经 NFKC 和 casefold，忽略大小写及多余分隔空白，同一卡须命中全部词组。同一词项在同一卡的同一字段只计一次，仅切换大小写不影响分数、排序和截断。`library cards.tag`、`library search.tags` 和普通搜索的 `tags` 都将比较双方经 NFKC、首尾去空白和 casefold 后按完整值比较。多个标签为 AND。展示值保持原样，标签内部空白和标点仍参与比较。

成功搜索为空且查询具有较多词项和明显问句/请求语气时，普通 `search/query`、`library search` 和 `panel search` 在顶层 `diagnostics` 附 `severity: warning`、`code: SEARCH_QUERY_HINT`，提示改用少量关键词重试。它是保守启发式，不能识别所有自然语言问句。长标识符、纯路径或普通关键词列表不因字符较长就提示。回执仍为 `status: ok`、`phase: searched`、退出码 0，命中、筛选、排序及统计不变，不自动改写查询或重试。空结果不代表库内不存在相关知识。

普通 `knowledge search` 按需更新词项索引，不生成面板发布视图。即使终端检索有结果，初次使用或快照不兼容时 `library search` 仍可返回 `PANEL_VIEW_UNAVAILABLE`。宿主刷新后重读概览，再用取得的 `view_revision` 查询。后续输入未变的刷新保持该发布版本。

### 已绑定知识库的首次发布

从 CLI 0.26.39 起，`library overview` 和 `panel overview` 只读检查发布视图。遇到 `PANEL_VIEW_UNAVAILABLE` 时，调用方按错误回执的 `data.index_state` 区分以下情况。

| 状态 | 判断依据 | 宿主操作 |
|---|---|---|
| `missing` | 有正式卡路径，且无数据库，或仅有完整、兼容的工作目录索引和可选的检索索引 | 仅对当前已关联且可写的目标库尝试一次首次发布 |
| `empty` | 未发布，正式卡目录下没有候选卡 | 提示入库，保留空库 |
| `unavailable` 或缺失 | 无法安全确认，例如数据库损坏、发布表残缺、格式不兼容、执行端过旧 | 保留现场，按诊断处理或由用户明确刷新 |

卡路径沿用入库扫描规则，递归检查 `knowledge/` 下的 Markdown 文件，忽略 `AGENTS.md`、`index.md`、`README.md` 和暂存区。初步检查不逐卡解析，实际发布仍要通过卡片与来源校验。其他错误如 `PANEL_VIEW_BUSY` 和权限错误不能触发自动发布。

从 CLI 0.26.43 起，未指定 `view_revision` 的有效 `library search` 请求在缺少视图时也返回上述状态。搜索命令本身不建索引。候选库预览保持只读。每个库独立判断，宿主须核实对目标库的授权。

- 会话检索默认只读。MCP 0.4.21 起，宿主可为单库或多库模型连接在可信启动配置中设置 `initialize_on_search` 为 `true`。只有首次搜索确认 `missing` 时，MCP 才可请求该库条件首建，成功后按原参数重查一次。不要把手动刷新权限交给模型。
- 工作台沿用固定到目标库的连接。仅在该连接声明 `capabilities.index_initialization` 且索引状态为 `missing` 时，才可自动调用 `knowledge_refresh` 并传 `{"initialize_only":true}`。

两条路径复用同一个条件首建命令。

```sh
printf '%s' '{"initialize_only":true}' | knowledge maintain reindex --knowledge-root /absolute/knowledge/root --input - --json
```

该参数与 `full` 互斥。命令沿用该知识根的工作流写锁，在 SQLite 写事务内复核发布状态。已有可用版本时返回 `mode: unchanged`，即使工作区卡片有变动也不更新该版本。空库、不兼容或损坏的索引均不执行首次发布。工作流占用时保留原有忙碌诊断。宿主不得因首次发布失败而自动改用普通刷新或强制重建。

## 知识地图

CLI 0.26.45 起，宿主可在当前选中知识根调用 `library graph`，传入 `{"scope":"topics","view_revision":"…"}`。按同一发布版本的完整标签计算，排除草稿和已退役的卡。CLI 读取后释放 SQLite 读事务，计算完再核对版本。版本变化时返回 `PANEL_REVISION_MISMATCH`。这个请求不读取原件，不写索引，也不影响原图谱和检索统计。

- `total` 为有效卡数。`ungrouped` 为没有任何标签入组的卡数，包含 `untagged` 的无标签卡。标签词表 `tags` 包含归一化标签名 `name` 和覆盖卡数 `count`，包括未入组的词。
- `topics` 中每个组包含 `id`、代表标签 `name`、去重卡数 `count`、词表下标数组 `tags` 和二级主题数组 `children`。同一卡允许跨组显示。按标签共现次数加权，用 Louvain 分组，代表标签按覆盖卡数乘以组内权重占比选取。主题无法成立时仍可按标签和未归组卡浏览。连线 `edges` 取最多 300 条同级组之间的共享卡关系，`source` 和 `target` 是组 ID，`count` 是共享卡数。
- 取组内卡用 `library cards` 的 `topic_filter`，如 `{"mode":"any","tags":["dscp","diffserv"]}`。用 `none` 传入全部已入组标签可取未归组卡。仅 `none` 允许空数组，此时返回全部有效卡。不得与 `tag` 同传。翻页保持筛选、页大小和发布版本不变。普通列表的旧卡可见性和检索的多标签 AND 行为不变。
- 标签数组最多 10,000 项，每个标签最多 160 个字符，紧凑 JSON 最多 256 KiB。标签词表、共现计算量或地图回执超限时返回 `PANEL_TOPICS_LIMIT_EXCEEDED`，可改用常规列表。缺少 NetworkX 时按 `PANEL_TOPICS_DEPENDENCIES_REQUIRED` 提示在执行端修复基础环境。

## 图谱

`global` 与 `neighbors` 请求共享由发布事务生成的图。节点包括正式卡、被这些卡引用的原件及代码文件，保留没有关系的正式卡。节点字段为 `{id,kind,ref_id,title,path}`。图 ID 按类型固定为 `card/<ref_id>`、`document/<ref_id>` 或 `code/<ref_id>`。读卡或查来源时传原始 `ref_id`。路径与对应卡片或来源登记一致。边为 `{source,target,kind}`，两端使用图 ID。边类型是 `doc_ref`、`code_ref`、`card_ref`、`card_link`、`related_to`。同卡同来源的多个定位聚为一条边。具体引用定位通过读卡获得。

- `global` 提供全库轻量拓扑。响应包含全库节点与关系总数，画布可按类型筛选。最多返回 4,000 个节点、15,000 条边，并限制单次 JSON 为 4 MiB。超过任一上限时稳定地返回部分数据并标记 `truncated: true`，每条已返回的边两端都在节点列表中。
- `neighbors` 从任意图节点读取传入和传出关系，包括来源到引用卡的反向浏览。逐点调用可继续沿图展开。中心始终返回，`kinds` 只筛选另一端。每页默认 30 条边，最多 50 条边和 51 个节点。下一页使用原节点、筛选条件、同一 `view_revision` 和原样传回的 `next_cursor`。最后一页游标为 `null`。
- 不传 `scope` 时沿用按 `card_id` 读取一跳的旧接口和节点 ID。历史面板版本可继续用于旧接口。首次使用新图谱时，若发布视图缺少图索引，执行 `maintain reindex` 构建新版本。

其他列表每页最多 100 项，默认每页 30 项。实时原件目录使用名称排序，原件增删会在之后的请求中反映。

## 知识卡间引用

`card_ref` 边表示同一知识根内从引用卡到目标卡的有向引用。声明只存入引用卡的 `metadata.card_ref`，每项仅包含 `card_id`。同一方向的卡对在图中只展示一次，优先顺序为 `card_ref`、`card_link`、`related_to`。正文的有效段落锚点仍在 `card_links` 中。相反方向的独立声明不会互相覆盖。

读卡结果顶层的 `card_ref` 和 `backlinks` 分别列出可读的结构化出链和入链，每项为 `{card_id,title}`，按卡 ID 排序，各取前 32 项。总数和是否截断见 `card_ref_total`、`card_ref_truncated`、`backlinks_total`、`backlinks_truncated`。读卡回执里的 `metadata.card_ref` 同样最多展示 32 项。更多关系可用同一版本的图谱邻居分页获取，修订卡片时须读取原始卡文件以保留全部声明。无版本直读以当前知识根的卡片为准，发布读仅返回该 `view_revision` 的数据。卡片引用不进入文档与代码的来源登记。

## 正式知识版本

执行 `maintain reindex --json` 更新已发布索引。索引缺失或索引格式需要升级时构建完整版本，包括空知识库。已有可用索引时只更新变化的卡片、搜索词项、来源引用和相应图谱关系。无变化时保留当前 `view_revision` 和游标。显式重建使用 `maintain reindex --full --json`。命令成功返回 `reindexed`，`data.mode` 为 `full`、`incremental` 或 `unchanged`，`data.updated_cards` 统计参与视图更新的卡片，包括删除和关联变更。

成功的 P5 和变更后的索引更新在 SQLite 写事务内发布一致的读视图。更新失败保留上次成功版本。OpenFlow 页头「刷新」通过带绑定 `If-Match` 的 `POST /api/knowledge/refresh` 触发该命令，完成后返回当前发布版本的概览。面板查询直接读取发布表，返回轻量分页数据。用户明确绑定或维护时可执行一次重建。SQLite 锁争用导致读取暂时失败时返回 `PANEL_VIEW_BUSY`，客户端稍后重试同一读请求。版本已换时，客户端收到 `PANEL_REVISION_MISMATCH` 后可重新读取概览。筛选不匹配的游标返回 `PANEL_CURSOR_INVALID`。P5 在发布成功后更新本机最新回执。回执写入失败时，P5 仍返回 `completed`，并在 `data.receipt_warning` 报告文件错误。自动化应使用本次命令返回的结果。

Agent 可用 `library search` 获取候选与版本，将该版本传给 `library read` 读取同一发布版本。`read --input - --json` 同样接受 `{card_id,view_revision}`。已有无版本的 `read`、`search` 与 `source list` 保持各自的查询语义。版本化详情通过 `card_links: [{target,card_id,anchor?}]` 给出可生成深链的相对链接。 `target` 含正文中的原始片段，`anchor` 是已核对的解码后锚点。导航、原件、外部链接、图片、代码示例和不存在的锚点不进入这个映射。`heading_anchors: [{anchor,line}]` 提供治理解析器支持的正文标题锚点，行号从 `body` 的第一行起算。客户端应按源行设置这些锚点。旧投影可在下一次发布或重建后补出这些字段。

P4 校验本批固定材料、计划和候选，P5 核对审阅范围后发布正式卡，并更新来源登记、处理摘要和索引。成功后清理 `.build/`。普通引用返回 `source_version: current`，按来源登记读取当前原件，原件 SHA-256 用于发现变化。

客户端打开普通引用时，通过 `source resolve` 发送 `{source_id}`。CLI 读取该来源登记路径下的当前原件，返回实际摘要及 `artifacts/sources/` 下可再生的预览副本。宿主核对来源 ID、路径和实际字节摘要后交给浏览器。每次读取都从原件重新取得内容。

从 CLI 0.26.46 起，成功提取源码时，回执的可选字段 `encoding` 标明 `original_ref` 原始字节的编码（`utf-8` 或 `gb18030`）。指定快照时优先采用快照的提取器，否则按当前登记选择。宿主可在校验原件摘要后按此编码预览。旧版 CLI、非源码或提取失败的回执可能没有该字段。原件、摘要、失败时的 `gap` 和 UTF-8 文本副本 `text_ref` 的语义不变。

已有卡片显式声明 `snapshot_id` 时，`source_version` 为 `bound` 或 `unavailable`。客户端可发送 `{source_id,snapshot_id,hash?}` 读取指定旧版本，显式 hash 或 commit 请求也沿用历史读取及摘要校验。普通引用标注「当前原件」，预览沿用卡片中的定位，文本显示原始行号和高亮，PDF 打开定位页。来源或显式旧版本缺失时给出对应错误。

## 实时原件

`path` 相对 `docs-raw/`，空串表示目录根。目录项 `kind` 为 `directory` 时 `size` 为 `null`，普通文件为 `file`。目录浏览读取物理文件，可显示尚未登记的文件。链接、隐藏项和本机 dbox 映射配置不参与浏览。保存目标必须是已有普通目录下支持入库的文件名，原件投递限于仓内目录。

目录项的 `category` 表示可作为归档分类的普通目录，`empty` 表示该分类物理为空。即使目录里只有隐藏文件，也不能通过 `raw-rmdir` 删除，命令返回 `RAW_DIRECTORY_NOT_EMPTY`。用 `raw-mkdir` 在根或已有分类下创建一个子目录，遇到同名或大小写冲突时返回 `RAW_TARGET_EXISTS`。`docs-raw` 是保留目录名，不区分大小写，各级分类均不可使用。已有此类目录保留浏览和原件读取，也可删除其中的空目录，但不再接受新建分类或文件投递。普通原件名如 `docs-raw.md` 不受影响。特殊目录 `sources/`、资料包及其子目录不参与分类或目录变更。删除空目录不改动已有来源记录。

OpenFlow 先在服务端完整接收上传，再将可信的绝对暂存文件名传给 `raw-save`。浏览器只提供业务相对路径和字节，由宿主构造 `staged_path`。CLI 流式校验并写到目标目录的临时文件，同目录原子提交完整字节。目标已存在或与同目录的名称只差大小写时，返回 `RAW_TARGET_EXISTS`。文件大小或 hash 对不上返回 `RAW_STAGE_MISMATCH`。暂存文件由宿主清理，返回文件相对路径与 SHA-256 即可确认保存。上传批次全部归档后，用户可点「开始入库」。OpenFlow 使用该批次已保存的回执启动知识入库工作流，由工作流登记来源与发布正式知识。

OpenFlow 批量上传使用 `intake-preflight`。CLI 从暂存文件读取有限的样本，返回当前原件目录的分类、标题和短摘录，以及每个 Markdown 本地图片的匹配结果。分类来源是绑定库中实际存在的普通目录，支持诸如 `protocols/2026` 的多级路径。分类 ID 和显示名均使用该相对路径。`intake-categories` 可单独读取最新分类。图片按文档相对路径匹配上传文件。外部图片链接显示提示，内嵌位图随 Markdown 原文保存。

CLI 0.26.29 为每个 `items[]` 增加 `sampling: {status,message,dependency?}`。`sampled` 表示取得了可用于分类的文字，`no_text` 表示未取得可用正文（例如图片、扫描件或取样范围内无正文），`missing_dependency` 明确缺少的基础解析包，`unreadable` 表示已知的加密或解析错误。`message` 是对应中文说明，`dependency` 仅在缺依赖时给出包名。PDF、DOCX、XLSX、PPTX 使用基础依赖做有限采样，DOCX/PPTX 包括少量表格。该过程不运行 Docling、OCR 或完整转换。普通图片可独立归档并手动分类。GIF 仅可作为配套附件。未支持的独立原件在 `ignored` 中说明格式及另存建议。

CLI 0.26.30 支持逐文件可选布尔值 `sample:false`，供人工分类或宿主前置正文检查超时后跳过可选取样。该项返回 `sampling.status: skipped`、空 `excerpt`，不会加载 PDF/Office 正文解析包。Markdown 仍按原规则读取并检查随文图片。路径、大小、摘要和最终保存校验保持。该值不能表示格式有效或附件齐全，宿主仍应处理真实校验结果。MCP 的既有 intake-preflight 工具透传此字段。不支持该能力的 CLI 返回更新提示。

采样错误按文件返回，其他正常文档继续处理。路径、权限、大小和暂存完整性校验仍按原边界拒绝。宿主保留采样说明，仅将 `sampled` 行送入内容分类模型，正文不足时直接引导手动分类，缺依赖时转已有环境检查/修复入口。已知不可读行需解密或更换文件，不参与宿主确认保存。现有 MCP `knowledge_intake_preflight` 透传这些可选输出字段，不增加工具或输入参数。P1 入库继续承担完整文档转换。

用户为整批指定分类时，预检通过后宿主直接归档。分类失效或本地配图缺失时留在待处理状态。默认 AI 建议由宿主调用模型，用户可逐份修改并确认后归档。每份文档及其配图通过一次 `intake-save` 保存，CLI 复核分类目录、字节和附件关系，并按原相对路径提交资料包。并发提交时，CLI 在库的原件写入锁内复核分类目录和目标。相同目标和字节的重试返回原有回执，同名异内容返回冲突。宿主逐份保留成功回执，批内个别归档失败可重试未完成项。P1 只登记资料包的主文档，从清单校验并解析配图。需要修订图片时按新资料版本归档。

`raw-path` 可直接使用上传清单或 `ingest scan` 的完整路径，显式传 `{"path":"docs-raw/agent-notes/example.md","path_base":"knowledge-root"}`。`path_base` 缺省为 `docs-raw`，保留旧相对路径含义，包括历史遗留的 `docs-raw` 子目录。不凭前缀猜测路径基准。结果的 `path` 仍相对 `docs-raw/`，`absolute_path` 返回已校验普通文件的真实路径，供可信服务按文件权限提供下载或预览。浏览器只接收相对引用和内容。找不到路径返回 `RAW_NOT_FOUND`。原件目录读取与投递不触发入库扫描、卡片更新或索引重建。
