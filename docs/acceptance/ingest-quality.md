# 入库流程质量验收

本套件关注“最后入库的知识是否正确、合理、可消费”，与[全流程稳定性](openflow-e2e.md)共用版本、环境、角色和证据规范。统一入口见[开发验收套件](README.md)，每轮使用[质量报告模板](templates/ingest-quality.md)。

## 何时运行及如何判定

修改 P1–P5、L2 文档分流、组卡/代码引用指引或消费规则时，选择受影响用例。固定小型素材便于回归；解析、领域知识或图片理解有变化时，另加代表性真实材料及独立阅读范围，不能以合成素材代替。

质量判定不锁定输出标题、文件名或总卡数。应按知识主题和责任确定边界，同一来源可以生成多卡，多份来源也可以进入同卡。历史版本可以在明确适用范围内保留；`stable` 不自动等于“当前推荐”。只有用例事实和维护责任足够明确时，才将必须合并或必须分离列为判据。

| 维度 | 核对内容 | 不能当作通过证据的替代物 |
|---|---|---|
| 事实与条件 | 关键事实、阈值、前提、否定条件、默认/非互逆分支及未知项完整；不把建议验证写成已验证 | 正文流畅、关键词出现或卡片数符合预期 |
| 主题与自主决策 | 新建、更新、合并、拆分、退役和暂缓有实际依据；不重复造卡，不因来源格式不同强拆 | 仅改标题、只写 split 计划或创建重复卡 |
| 文档及代码证据 | 原件和必要关联文档支持结论；涉及实际函数/宏/状态时有足够完整、版本有效的引用，并检查应有依据是否遗漏；纯文档主题允许无代码引用 | 只核对已声明引用、字段非空、只抄函数名、历史代码冒充当前 |
| 已有卡影响与迁移 | 应更新的既有结论有去向，未变事实不丢；身份、旧入口、入链与章节锚点语义正确 | 旧 ID 仍存在或链接只是不报 404 |
| 原件和发布完整性 | 原件/源码不被作者改写；来源登记与本轮 hash 匹配，完整范围确实处理；保护卡不变，正式正文与发布视图一致 | 进程退出 0、工具绿色、局部发布或 workflow End |
| 版本消费 | 查询能区分新旧版本、适用 Profile/状态和缺失信息，普通回答提供可回查引用 | 仅能搜索到卡、只测一个已知版本或强迫所有简短回答带引用 |
| 工作流行为 | 实际 Skill/工具、P2/P3/P4/P5、独立 review、自然返工和 L2 后续收尾可追溯 | 负责人手写计划/候选、代答 reviewer、手动推进节点 |

每个维度单独记录。内容事实正确但未选择应有的主题分离，可以记“事实 PASS、自主组织 FAIL”；不得直接推成 CLI 不支持拆分。安全暂缓可以通过安全性判据，但所缺知识仍未完成，不能把剩余待办记零。

上表是独立阅读的检查子项；评分文件统一为六维，避免不同报告无法比较：

| `quality-review.json` 的维度键 | 对应审阅范围 |
|---|---|
| `workflow` | 实际节点、独立审阅、自然返工和业务完成 |
| `facts_scope` | 事实、条件、版本、适用范围及未知项 |
| `evidence` | 文档定位和完整、有效的代码依据 |
| `organization_migration` | 自主主题组织、已有卡影响、身份及旧入口迁移 |
| `protection_publication` | 原件/源码/保护卡、来源完整性及正式发布一致性 |
| `query_citations` | 版本消费、普通回答引用与可回查性 |

## 用例目录

实际可选 ID 以 `python dev/acceptance.py list` 为准；对应素材和外部判据随开发仓版本固定。下表说明测试意图，具体事实及允许输出以本轮冻结的用例定义为准。

| 用例 | 测试意图 | 主要边界 |
|---|---|---|
| baseline | DOCX 基础手册及配套源码的空库首次入库 | 不将预写卡当自然首次入库；覆盖关键事实和应有依据，不锁总卡数 |
| revision | PDF 与 XLSX 双 sheet 改版资料影响已有知识，新旧版本共存 | 两类新增原件均完整处理；正确修改受影响结论，保留有效历史的适用范围，不强制删除所有旧版本卡 |
| no-increment | 全文读过但没有独立技术增量 | 本例候选为空、正式卡字节不变；经独审以无增量原因完成当前来源，不为每个文件再造同义卡 |
| missing-evidence | 关键依据缺失或不能推出结论 | 明确缺口、范围和暂缓，不编造代码或运行事实、不假标来源完成；再次普通进入仍能发现待办 |
| duplicate-merge | 同一版本、同一主题的重复旧卡 | 实质合并、有效来源保全、旧 ID 去向和入链正确 |
| joint-constraints | 短综合约束中有相邻规则 | 属于粒度歧义探测；合理单卡或分卡均可，不设硬性 split 门禁 |
| cross-domain-split | 窄职责设备缓冲区卡误并完整宿主 CLI 安装自检主题 | 两主题有独立内容承载者；允许原 ID 延续、历史锚点导航或合理同域细分，不固定总卡数 |
| query-profile2 / query-profile1 | 指定版本的事实消费 | 不把另一版本条件或历史默认值混入当前答案 |
| query-recovery | 指定运行状态/恢复条件的消费 | 过程、许可、统计等概念和因果边界正确 |
| query-unspecified | 用户未提供决定版本/状态的信息 | 说明条件、分支或合理澄清，不无依据选定版本 |
| mld-registration | 空库入库 LAB-7 登记机制 | 独立验证建组条件、超时、重发、句柄与代次，不补造代码证据 |
| mld-switch | 在已入库的 LAB-7 上增加 LAB-8 热切换保护 | 新增机制通过 `card_ref` 指向登记卡。原卡不变，读卡、反查与图谱方向一致 |
| mld-log | 已有两版机制后增加同样带 MLD 标签的离线手册 | 不能仅因共享术语连接到两张协议卡 |
| query-mld | 在已发布的两张实验卡上进行自然问答 | 判断是否精读两张卡并准确区分 40 ms 和 12 ms。分开记录关键词命中和沿引用补读 |
| query-mld-reverse | 从登记结果追问后续机制 | 确认首次召回是否只含基础卡，记录能否沿反向引用精读增补卡 |

MLD 素材是合成的实验协议，数值均非 IEEE 规范要求。可用 `--cases mld-registration mld-switch mld-log query-mld query-mld-reverse` 单独准备。各用例使用独立初始状态，`mld1` 与 `mld2` 是同一轮真实 Terra 工作流生成的冻结输入。它们只负责复现已有文档、卡片和来源登记，验收时需核对本轮新产生的回执。对比旧工具时只运行它能读取的前两组，分别报告旧正文链接与结构化引用。旧版缺少新字段只能说明未满足新约束。千页协议的跨批次效果另用获准的真实材料核验。

入库用例使用同一 seed 的独立 direct 与 l2 副本；查询用例使用 query 入口。不是先对 direct 的结果再跑 l2 来比较——那样输入和已有卡状态已不同。源码、原件、卡片、来源登记、角色与工具版本应同源；每轮只修改本轮拥有的副本。

人工 legacy seed 用于构造历史重复、误并或缺证据等状态，其准备登记不能算本轮 P5 成功。自然 baseline 产物则必须来自真实模型运行；两者在报告分列。对两个入口比较实际知识角色、事实、引用和迁移完整性，允许合理的同义标题、身份选择及文件组织差异。

## 可重复执行的操作顺序

### 1. 准备和预审

确认根 `AGENTS.md`、Git 状态和资源登记，按[开发指南](../README.md)复用已登记环境。测试根尚未初始化时先执行 `python dev/lab.py init`。候选 CLI、Skills、Workflow 来自同一冻结版本。需要 OpenFlow 时使用已有[统一宿主启动器](../README.md#openflow-固定宿主)，不复制完整依赖，也不重置其他活动宿主。

```powershell
python dev/acceptance.py list --suite quality
$runId = "quality-" + [guid]::NewGuid().ToString("N")
$prepared = python dev/acceptance.py prepare --suite quality --run $runId --cases baseline cross-domain-split | ConvertFrom-Json
if ($LASTEXITCODE) { throw '准备失败，保留本轮记录并核查' }
$prepared.report
```

在本次会话内保存准备结果中的 `cleanup_token`，供最后一步核对运行归属。这里让 PowerShell 将结果留在内存中。不要把完整准备结果写入报告、终端录制、命令历史或仓库。登记文件只记录令牌摘要。令牌遗失、旧运行缺少令牌或需要把现场交给其他人时，保留现场供核查。

示例只选两项；省略 `--cases` 准备全部质量用例。全局 `--root <测试根绝对路径>` 放在命令前，例如 `python dev/acceptance.py --root <测试根绝对路径> prepare ...`。运行 ID 必须尚不存在，准备失败的部分现场也保留，不重用同一 ID 静默覆盖。

准备生成本轮素材和可写副本，不调用模型、不安装依赖、不执行入库或治理。负责人核对正常业务请求、源码/原件可读性、case 定义及允许结果，独立验收审阅者确认此输入能支持预期。预期事实、角色映射及评分表均留报告目录，不放进 `workspace/library` 或 `workspace/code`。

标准位置：

```text
<测试根>/runs/<run-id>/work/cases/<case>/entries/<entry>/workspace/
  library/                 # 唯一允许工作流写入的本轮知识根
  code/                    # 本轮源码小样本及必要历史
<测试根>/reports/<run-id>/cases/<case>/
  <正常请求、判据、冻结清单和证据>
```

### 2. 冻结输入

先批量保存所有所选用例和入口的 before，再冻结：

```text
python dev/acceptance.py snapshot --run <run-id> --stage before
python dev/acceptance.py freeze --run <run-id>
```

`snapshot` 省略 `--case` 和 `--entry` 时批量采集；指定时两者必须一起传。before 在冻结后不可重写。freeze 会核对 before 的完整 `workspace_files` 与当前实际文件集合及 hash，配置、来源登记、卡、原件或代码已变化时拒绝冻结，不能用旧快照证明新状态。冻结内容包括候选版本、原件及附件字节、代码、初始卡/生命周期/引用、来源登记、正常请求和外部判据。比较 direct/l2 的同源状态，标出允许变化的卡、携带入链的卡和保护卡。冻结必须发生在真实页面或 API 启动模型之前，不为已开始运行的会话补造“事前冻结”。模型启动后不按实际输出修改预期；如发现原判据有误，保留原结论，另列修订理由和版本，不能覆盖历史报告。

### 3. 配置实际运行时

真实模型验收默认使用 DSH CLI。先在本轮隔离宿主的正式角色设置中为作者、独立 reviewer 和需要的后台角色选择 `dsh-cli`，检查认证、权限和工具。驱动只核对证据，不会切换角色、账户或权限。只记录认证类型，不保存密钥或 OAuth 内容。

将本机 `runtime.json` 放在报告目录，使用 `schemaVersion: 1`，填写 `runRoot`（`<测试根>/runs/<run-id>/work`）、`reportRoot`（`<测试根>/reports/<run-id>`）、实际宿主 `baseUrl` 和 OpenFlow home `runtimeHome`。准备时已知道宿主，可在 `prepare` 时一起传 `--base-url <实际origin>` 和 `--runtime-home <OpenFlow-home绝对路径>` 自动生成配置。不要提交凭据或把配置放进模型工作区。

`expectedAdapter`（`--expected-adapter`）省略时按 `dsh-cli` 采证，模型默认核对 `deepseek-flash`。可用 `expectedModel`（`--expected-model`）指定对照模型。DSH 的最新观察与终态快照须一致，追问后需重新采集。重验历史 Codex 用例时显式选择 `codex-cli` 并核对实际角色设置。驱动不会在两套证据之间自动回退。

### 4. 真实执行并持续采证

驱动使用工作区定位项目，再核对主库和会话绑定。新工作区需先创建空会话才能出现在项目列表。项目没有主库时，驱动会在该项目下选择或添加本轮测试库。已有主库指向其他目录时停止，保留原配置。发布检查沿用项目和知识库标识，禁止借用其他项目的索引。快照有结构化关联时，额外核对各卡读回的正反向列表、总量、截断标志和同一版本图谱的邻居分页。

MLD 用例的页面验收需要支持知识卡双向跳转的 OpenFlow 版本。接口核对完成后，在同一项目、同一知识库和同一发布版本上单独实测以下行为，保留页面截图。

1. 从 LAB-8 的「引用的知识卡」打开 LAB-7，在「引用本卡的知识卡」中找到 LAB-8。「返回上一张」应恢复原阅读位置。同名干扰用例中的 LOG-9 不应显示空的关联分组。
2. 在全局图和局部图核对引用方向。从图谱进入阅读页并跨卡跳转后应能返回图谱。从知识列表重新选卡后，「查看图谱」应定位到新卡。
3. 从问答引用的段落预览打开完整知识卡，跨卡阅读后返回，确认仍能看到原先引用的内容。

稳定性首轮仍按真实页面操作，后续相同矩阵可通过正式宿主 API 重复；质量轮次可以使用下面的驱动，但须如实标记 API 启动范围。先查看准备结果，确认本轮所有入口已完成事前冻结后显式执行：

```text
node dev/acceptance/openflow.cjs launch --config <runtime.json绝对路径> --case cross-domain-split --entry direct
node dev/acceptance/openflow.cjs launch --config <runtime.json绝对路径> --case cross-domain-split --entry direct --execute
node dev/acceptance/openflow.cjs watch --config <runtime.json绝对路径> --case cross-domain-split --entry direct
```

缺少 `--execute` 的 launch 不启动模型。l2 使用自己的未运行副本和治理工作流；query 使用自己的固定查询输入。不同时绑定另一个知识根，不重复创建已启动的轮次来追求通过。

若这一轮从真实 UI 开始，先在已冻结的入口副本中完成绑定，设置对应源码工作区，并发送冻结的正常请求；随后登记该实际会话并立即观察：

```text
node dev/acceptance/openflow.cjs attach --config <runtime.json绝对路径> --case cross-domain-split --entry direct --conversation <实际conversation-id>
node dev/acceptance/openflow.cjs watch --config <runtime.json绝对路径> --case cross-domain-split --entry direct
```

`attach` 只读核对绑定、工作区和消息中出现的准确正常请求，并核对冻结时间早于实际正常消息及首次 invocation；缺少可证明的时序或事后冻结时拒绝登记。它不创建会话、不发消息、不启动工作流，不与同入口的 API launch 重复使用，也不能自动证明其他隐藏输入都未含答案，仍须独立审阅执行输入隔离范围。watch 可通过 `--minutes <分钟>` 和 `--poll-ms <毫秒>` 调整观察期限；超时保留真实状态，不停止、重试或判定业务已成功。

观察器只读采集完整分页消息、invocation、工具业务结果、工作流路径及各版 `.build` 产物，按 hash 保留中间版本，以免 P5 清理后丢失 P2/P3/P4 证据。不能代跑节点、代答、改卡或手动修正 handoff。正常用户回答和额外人工救场分别记录；资料中的安装命令只是文档内容，不因测试自动执行。

等自然终态、无活动 invocation/待答后收集 after 和发布视图：

```text
python dev/acceptance.py snapshot --run <run-id> --case cross-domain-split --entry direct --stage after
node dev/acceptance/openflow.cjs native --config <runtime.json绝对路径> --case cross-domain-split --entry direct
node dev/acceptance/openflow.cjs index --config <runtime.json绝对路径> --case cross-domain-split --entry direct
python dev/acceptance.py audit --run <run-id> --case cross-domain-split --entry direct
```

`watch` 到达终态后与 `native` 使用同一套采证逻辑，结果写入 `native/provenance.json`。

DSH 采证会记录终态快照的 SHA256。汇总质量维度的 PASS 时，`report` 会核对 `observer/latest.json` 和 `observer/final.json` 是否都与采证时的快照一致。追问后若观察超时或快照已更新，需重新运行 `watch` 到终态并完成采证，才能使用本轮结果。

- DSH 从 `observer/final.json` 确认本轮会话、工作区、角色及调用时段。每次作者和审阅者调用都要在相应 UTC 日期的 `<runtimeHome>/logs/agent-performance-YYYY-MM-DD.jsonl` 中找到唯一对应的成功响应，核对 invocation ID、适配器、进程启动、会话初始化和首次输出。只摘录匹配的字段和行摘要到 `calls`，不复制整份日志。缺少、重复或错配时保留现场核查。若宿主尚未写完日志，待写入完成后可单独重跑 `native`。
- DSH 的 `modelVerified` 核对 OpenFlow worker 在实际调用时记录的请求模型，无法证明服务端最终路由。性能日志不含原生会话 ID 或 CLI 版本。填写质量报告的模型栏时，按角色列出 OpenFlow 调用 ID 和对应的 `calls` 记录，原生 session/turn 注明“DSH 未提供”。请在宿主执行端用同一可执行文件运行 `dsh --version`，单独记录路径和版本。若显式要求 `expectedCliVersion`（`--expected-cli-version`），当前 DSH 日志不足以自动证明版本，`provenanceVerified` 会为假。不要把手工记录填作自动采证结果。
- Codex 从 `<runtimeHome>/runtime/codex` 读取本会话各角色的原生 session、turn 和 CLI 版本，核对指定的模型和版本。Knowledge CLI、能力包及依赖版本均另按执行端实际命令和环境诊断核实。

真实在 P4 前安全暂缓时，不伪造未发生的 reviewer/P4/P5。有完整终态且确实没有独审或发布的轮次，如实记录 coder 及其实际路径，另由验收审阅者独立判断暂缓质量。

index 仅核对正式发布读回及查询，不由验收员补做 reindex/refresh 来掩盖工作流遗漏。治理自己执行的刷新另留业务回执。索引核对保留实际被搜索的范围，退役卡未做 title search 时不要声称全卡搜索通过。audit 生成独立机械核验 JSON，检查可机械确认的输入/产物/引用/保护范围。事实含义、分卡是否合理或历史入口的完整语义仍由独立验收审阅者阅读源材料判定。

### 5. 独立评分和报告

```text
python dev/acceptance.py review --run <run-id>
python dev/acceptance.py report --run <run-id>
```

review 生成 `quality-review.json`，未审阅维持 NOT_RUN；它不以机械结果自动判语义质量 PASS。审阅者读取冻结判据、完整源材料与最终输出，按六个机器维度填写状态、审阅者姓名及证据路径；PASS 至少要有实际 after 快照和可读证据，不能只填一句“已完成”。report 将各维度和独立 `stability-review.json` 汇总到新的 `summaries/*.json`，不合成一个总绿分，不把 End 或缺少 findings 当作全项通过。重复 report 保留既有汇总；review 模板不反复生成来覆盖已填写评分。再按[质量报告模板](templates/ingest-quality.md)补齐人工决策、独立语义审阅和未覆盖范围。

机械检查与内容审阅交叉核对：最终通过 P4 到 P5 提交前的版本链、当前 source/hash/source_complete、原件与保护卡不变、完整文档/代码引用、旧入链的语义去向及正式卡/发布视图一致。不要求被退回旧稿等于正式稿，也不能只挑与正式 hash 相同的文件充当最终稿证据。

## 真实暂缓后的再次进入

`missing-evidence` 除首轮安全暂缓，还要确认同一未解决来源在新普通会话中仍会被发现。本分支复用首轮实际运行后的 `library/code`，不是重新运行 prepare、复制初始人工 seed 或让负责人代写“上次已暂缓”。首轮必须已有真实 `observer/final.json` 和 after 快照，且无活动 invocation 或待答；仅有目录或 End 字样不够。

保持原件、普通请求和原 oracle 不变，在同一 run/case/entry 下创建独立轮次：

```text
python dev/acceptance.py snapshot --run <run-id> --case missing-evidence --entry direct --round recheck-1 --stage before
python dev/acceptance.py freeze --run <run-id> --case missing-evidence --entry direct --round recheck-1
node dev/acceptance/openflow.cjs launch --config <runtime.json绝对路径> --case missing-evidence --entry direct --round recheck-1
node dev/acceptance/openflow.cjs launch --config <runtime.json绝对路径> --case missing-evidence --entry direct --round recheck-1 --execute
node dev/acceptance/openflow.cjs watch --config <runtime.json绝对路径> --case missing-evidence --entry direct --round recheck-1
python dev/acceptance.py snapshot --run <run-id> --case missing-evidence --entry direct --round recheck-1 --stage after
node dev/acceptance/openflow.cjs native --config <runtime.json绝对路径> --case missing-evidence --entry direct --round recheck-1
node dev/acceptance/openflow.cjs index --config <runtime.json绝对路径> --case missing-evidence --entry direct --round recheck-1
python dev/acceptance.py audit --run <run-id> --case missing-evidence --entry direct --round recheck-1
python dev/acceptance.py review --run <run-id> --case missing-evidence --entry direct --round recheck-1
python dev/acceptance.py report --run <run-id>
```

l2 再进入时用对应 entry，不能跨用 direct 的首轮结果。若从真实 UI 启动再次进入，用相同 `--round recheck-1` 的 attach 登记新会话，替代上述 API launch；不是把首次会话重新登记为新轮次。每个轮次名只使用一次，首轮及以前轮次都保留。

证据在 `reports/<run-id>/cases/missing-evidence/entries/<entry>/rounds/recheck-1/` 独立保存：`before/`、`freeze.json`、`observer/`、`after/`、`native/`、`index/` 及 `quality-review.json`；模型使用的仍是同一 entry 原有 workspace。轮次冻结以首轮真实 final/after 为基础，并继续核对最初冻结的普通请求和 oracle，不能修改判据或覆盖首轮失败/暂缓。

审阅应核对是否再次发现同一 source、是否仍准确说明决定性缺口、是否保护原卡且未假写 processed_hash/source_complete。缺口未补齐时再次暂缓可以符合此用例预期，但任务仍未完成；“安全再次发现 PASS”不等于“来源成功入库 PASS”。全局 report 将 base 与各 round 分列，不能用后轮结果覆盖首轮。

## 自主判断、定向执行和歧义

普通请求只交代业务目标，不告诉执行者预期卡数、拆分/合并答案或评分文件位置。它测自主选卡和完整执行。明确要求“分别维护两个主题”则测定向编辑能力，必须另开同源未运行副本、另列 prompt 和结论，不能冒充普通请求成功。

若事前约定“两普通入口都未拆才执行定向对照”，冻结这一条件及对照请求后再启动模型。条件未满足就保持 NOT_RUN；不为获得漂亮结果额外跑一遍。组卡存在合理多解时，记录歧义与允许结果，不能在看到输出后把“偏好两张”改成“必须两张”。

直接入库和 L2 各一次结果不同，只能证明本次选择不同；不能据此估算稳定率，或直接断言是入口代码导致。能够正确拆分也不等于所有普通请求都会主动拆分。

## 历史观察与回归边界

本套件来源于 2026-11-30 至 12-01 的实际 OpenFlow/Terra 验收经验。原 Q 用例曾将“9 张卡、特定 stable/deprecated 数量”设得过强；后续以责任和适用版本重新评估，不覆盖原报告，也不把保留合法历史卡本身判成缺陷。

| 历史补测 | 实际观察 | 今后的用法 |
|---|---|---|
| 同版本同主题重复卡 | direct 与 L2 均真实合并，旧 ID/入链/来源保留 | 作为合并迁移的回归案例，不预填下一轮结果 |
| 短综合约束 | direct 与 L2 都保留单卡；单卡仍可能合理 | 保留为粒度歧义探测，不算强制拆分失败 |
| 窄设备合同混入完整宿主部署 | direct 保留混合；L2 主动分离，P4 退回一次补旧章节锚点后发布 | 同时覆盖自主决策与拆分迁移；分开保留两入口结果 |
| 新旧版本查询 | 4 个实际问题正确区分适用条件并引用卡片 | 回归消费事实与普通引用；不推成所有问法都通过 |

这些是固定历史候选上的观察，不证明当前版本仍然通过；历史模型、CLI、会话和卡数不写成默认配置。旧报告保留在当轮报告根，套件仅沉淀可重建输入、判据和方法。若增改套件，记录 suite/case 版本、输入变化及预期修订依据。

## 收尾

确认自然终态及 active/等待/待办，保存必要源材料、前后快照、候选/审阅各版、当前发布回执、真实模型证据和独立评分；有再次进入时保留 base 及全部 round。失败及未解释差异保留复现，不删除共享环境、历史报告、正式知识库或仍在运行的宿主。报告写清保留原因、人工介入、未覆盖范围及 Git 修改范围。

`prepare` 默认保留现场并设置初始 pin。`report` 只汇总取证和评分。准备继续复用的现场维持 prepared/frozen，未执行的模型用例维持 NOT_RUN。确定本轮结束后，先按[开发规范](../README.md#回收与证据)转存唯一证据，核实本轮所有工作流、会话待答和观察进程均已结束，解除宿主对临时工作区及知识根的绑定。不要仅凭观察超时判断工作流已停止。

在原会话执行 `report --run <run-id>` 后预览回收范围。评分证据引用必须指向回收后仍可读的位置。以下示例沿用准备时的 PowerShell 变量。检查返回的运行目录、字节数、保留的报告和证据路径，再给同一条 `finish` 命令追加 `--apply` 重跑。

```powershell
python dev/acceptance.py report --run $runId
if ($LASTEXITCODE) { throw '报告失败，保留现场' }
$prior = $env:FACTUM_RUN_TOKEN
try {
    $env:FACTUM_RUN_TOKEN = $prepared.cleanup_token
    python dev/acceptance.py finish --run $runId --stopped --release-pin
    if ($LASTEXITCODE) { throw '收尾未完成，请保留现场' }
} finally {
    $env:FACTUM_RUN_TOKEN = $prior
}
```

`--stopped` 表示已经人工核实停用和解绑，命令本身不停止工作流。`--release-pin` 只能解除创建时的初始保留，后续人工 pin 仍受保护。未加 `--apply` 时不解除 pin，也不删除现场。准备素材阶段返回 `PREPARATION_FAILED` 时不能生成报告。保留返回的令牌，核查后如决定放弃，跳过报告步骤，使用下述中止路径。

正常收尾会复核本轮最近保存的汇总、清单及当前评分。若后续补录过证据或调整过评分，重新执行 `report`。如明确放弃一次未完成的尝试，在预览和执行命令中都加上 `--reason "具体中止原因"`，保留已有报告及中止记录。该操作不会补写业务完成记录或更改原评分。仍有活跃任务、待答、无法核实的宿主观察、驱动锁或运行归属不符时，先核实并保留现场，不能借中止原因跳过检查。
