# 知识库使用统计与内部汇总调研

调研日期：2026-12-02。本文记录调研与方案收敛过程；本地后端与随后授权的横版UI、每日使用趋势候选已实现，对外上报及实际收益评估尚未开发。最新实现范围见 `.scratch/sdd/knowledge-usage-local-v1/implementation.md`，最新基线叠PR55的集成/真实部署验收位于测试根 `reports/knowledge-usage-pr55-acceptance-20261202/README.md`；此前四折线、柱图与横版证据保存在对应的 `knowledge-usage-lines-20261202`、`knowledge-usage-trend-20261202`、`knowledge-usage-ui-20261202` 报告目录。

最新自检修复了PR55恢复SSH身份后漏通知统计上下文的一处接线，该兼容修复随统计PR提交。三类宿主/MCP/页面及两种Windows场景的真实Terra问答/复读统计对账通过；Linux无模型认证未跑模型。另发现并独立修复原有SSH回源通道缺口：来源成功回执补充实际执行根和SSH读取指引，Query Skill明确Samba拒绝后的恢复步骤。6.1 Terra自然提问、真实失败会话续跑及实际错误日志重放均成功通过SSH读取代码和文档；Samba权限保持原样。该修复与统计分开提交，详细证据位于测试根 `reports/knowledge-source-route-20261202/README.md`。万卡有界冒烟功能通过，但新页面到usage ready约7.25秒含bootstrap、未做A/B，不能宣称冷加载性能问题已全部解决。

最新范围：首版实现本地保存、统计后端与已对齐的 OpenFlow 横版概览；下文定期上传、个人电脑接收及团队汇总留待后续，本版只保留数据可导出的条件。

实施时用户进一步收敛：先做后端，再按Demo落实横向双榜概览；“最近更新”保留并显示已发布卡片文件修改日期。所有真实工具调用统一由CLI执行端保存，OpenFlow仅补充缓存/最终引用事件、去重并暂存待同步；下文两份长期计数相加的草案已被此方案覆盖。

最终页面顺序：知识存量 → 原有知识类型/最近更新 → 独立热门读取/引用双榜 → 使用情况（四项指标、每日四条使用折线）。CLI 0.26.19的同一统计响应包含1/7/30天四项逐日数据；开始记录前显示未采集而非零，未观测引用不画成0线，图表无独立请求。下文“页面建议”保留为调研历史，布局与实现状态以本段和最新验收报告为准。

## 当前收敛方案：几十人团队的本地计数与个人电脑汇总

用户进一步明确：只需要自动记录日常使用数据，OpenFlow 内可视化，按天或周汇总到负责人电脑。下面是当前建议范围；后文竞品与收益评估是背景资料，不作为本轮开发需求。

建议首期保留检索次数、无结果次数、各卡成功读取次数、被读取的不同卡数；OpenFlow 额外记录已完成回答的卡片引用次数。读取定义为成功交付卡片正文，搜索结果中出现的卡不是一次读取；同一回答重复出现同一张卡，引用次数按一份回答一次计。

推荐链路：各执行端自动记本地计数 → OpenFlow 看本机/当前执行端统计 → 每日上传小型累计报表 → 负责人电脑的接收服务合并 → OpenFlow 切换查看团队汇总和每周趋势。无需部署整套分析平台，也不要求成员每次手工导出。

- 本地使用单独的小型 SQLite，按库、日期、动作、卡片归集，计数存放于实际 CLI 执行账号的本地磁盘，不进业务 Git、不放 Samba。若 OpenFlow 运行在 Windows、CLI 运行在 SSH 端，权威计数仍在 Linux；需要读取或补报时仍使用已授权 SSH 链路。
- 所有 harness 的真实 CLI 工具检索/读卡由 CLI 计数；OpenFlow 仅保存归因回执与缓存读卡、最终引用的待同步事件，按稳定事件 ID 批量补报到 CLI。只展示 CLI 确认的统计，避免丢失响应后的重复相加。后台预取及人工预览不计工具读卡，沿用同一读取命令，由宿主内部标记 background。
- CLI 提供 `usage summary` / `usage sync`；Knowledge MCP 提供只读的 `knowledge_usage_summary` 与仅补报宿主已有队列的 `knowledge_usage_sync`。模型不能构造次数或事件，普通工具的自动记录无需额外调用。
- 接收地址、团队库编号及接入凭据在部署时配置一次。每个独立统计存储有自己的实例身份，不将路径或 SSH 账户当真实人员。统计文件不随源码克隆分发。
- 向负责人电脑上传按日累计快照，包含库/实例/日期、检索和各卡计数、快照版本。重传相同快照只覆盖本实例对应日期，不重复累加；旧版本不能覆盖新版本。接收端可以使用 SQLite 唯一键与条件更新实现这一规则。[SQLite UPSERT](https://www.sqlite.org/lang_upsert.html)
- 有 OpenFlow 时，由运行中的后台任务到期发送；纯 CLI 默认在下次使用时检查并补报。若要求无人运行软件也按点发送，则另配置系统调度，而不是每次 CLI 建立常驻进程。
- 电脑关机、休眠或网络不通时继续本地保留，接收端恢复后补传。传输确认后记录成功游标，补传期间的新计数不提前标为已送达。界面显示最后成功上报时间及未接通的实例，避免误读为零使用。
- 可视化首期只需今日/近七天/近三十天、检索趋势、热门卡排行、被读取/引用卡数和上报状态；负责人视角提供团队总计及按知识库筛选。周报可由相同日数据汇总并导出。

上报只需要计数、时间和库/卡标识，不需要上传问题、回答或资料正文。快照协议、恢复后的实例身份以及窗口时区仍需在实施设计时确认。本地接收服务需要内网可达；负责人电脑若不可达，应先存到一台固定服务器，再由负责人查看或下载。当前尚未选择或启用接收端，也未创建任何自动任务。

## 概览页面适配建议

已在本地 OpenFlow 实际页面确认：现有名称是“最近更新”；上方有知识卡、引用文档、引用代码三个存量指标，下方左侧是知识类型，右侧是最近更新。用户最新要求保留“最近更新”，并考虑显示日期；热门榜与使用指标的具体布局仍待对齐。本轮没有修改页面或绑定。

建议保留现有概览骨架：

1. 保留三个知识存量指标。
2. 下方增加独立的使用统计区域，统一选“今日 / 近七天 / 近三十天”，默认近七天；显示“检索次数、无结果检索、读取次数、引用次数”。存量不随统计期改变，使用指标和榜单一起改变。
3. 保留知识类型和“最近更新”；热门知识卡可提供“热门读取 / 热门引用”两个页签，每次显示前五项。每行是排名、卡片标题、次数，点击复用已有读卡入口。新增区域位置与最近更新的日期展示需先对齐。
4. 读取榜先以 Agent 成功取得正文计，预加载与看榜获取标题不计入；引用按“已完成回答 × 不同卡”计，同一回答重复链接去重。用户点击榜单查看正文可单独标为人工查看，不混进 Agent 排行。
5. 无结果检索只表示成功检索但返回零张卡，超时、失败或 blocked 不算；没有检索时无结果率应显示无数据。未接通采集与本期真实零次分别展示。
6. 保持 OpenFlow 字体、颜色变量、普通列表及 hover/focus 风格，不用新配色或奖牌。长标题保持可辨认、次数右对齐，空榜用现有弱化说明。

可借鉴的实际实现：

- [Help Scout Docs 官方报表](https://docs.helpscout.com/article/387-reports-docs) 在同一统计期展示概览、热门搜索、失败搜索和热门文章；本轮已查看其[官方产品图](https://d33v4339jhl8k0.cloudfront.net/docs/assets/524448053e3e9bd67a3dc68a/images/6aeca1e3301e8ad3f6ee9bc3/image.png)。借鉴指标与紧凑榜单的组合，不沿用其 API 的 `failedResult`：该字段是未浏览文章就离开的比例，不能当零结果数。[API 定义](https://developer.helpscout.com/mailbox-api/endpoints/reports/docs/reports-docs-overall/)
- [BookStack 热门排序](https://github.com/BookStackApp/BookStack/blob/bf680915b6dbaf93eee5234ec72dc33bc5abafbf/app/Entities/Queries/QueryPopular.php#L22-L41) 和[紧凑列表区块](https://github.com/BookStackApp/BookStack/blob/bf680915b6dbaf93eee5234ec72dc33bc5abafbf/resources/views/books/parts/index-sidebar-section-popular.blade.php) 展示如何复用既有列表显示 Popular；它是累计人类浏览，不是我们的 Agent 读取或引用。
- [Typesense 文档计数聚合](https://github.com/typesense/typesense/blob/dd7c62bbf5c8e8af678cf189f248d987a2764544/src/doc_analytics.cpp#L27) 按文档 ID 处理交互增量，可借鉴为按卡 ID、日期、read/cite 类型计数。查询总量另存，不能从有限的热门榜反推总量；团队榜须先合并各端完整计数再取前五名，不能只上报各端前五名。

热门引用的事件含义由本项目定义，不能将竞品的返回次数、点击数或人类浏览数直接改名使用。历史卡已退役时保留明确标记；数据缺失时不拿最近更新列表伪装热门。

统计查询独立于已发布内容概览加载。现有 OpenFlow 的主“刷新”会先 reindex，因此使用数字/榜单的刷新应走独立轻量 summary，不触发重建、不改变知识发布 revision、不阻塞卡片和图谱。查看榜单只取标题等元数据，不逐卡读取正文，避免自身增加使用量。[概览渲染](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/public/js/knowledge-workspace.js#L660)、[现有刷新](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L1133)

上述为调研后的页面建议，尚未开发或完成新 UI 验收；本地计数候选的机制与宿主验证另存测试报告。

## 目标与结论

用户确认：数据主要供开发者定位优化方向，并在汇报时展示知识库收益；各知识库的数据汇总到公司内部平台。

相近项目已经有可参考的实现，但观测对象不同：工具调用、模型消耗、知识消费、评估结果分别采集。建议采用“统一记录执行事实 + 宿主补充消费事实 + 定期内部汇总”，并把日常使用数据与对照实验得出的收益放在不同区域。

CLI 调用次数适合衡量工作量、失败和性能，不能单独证明用户数、答案正确率或节省工时。统计首先服务于定位问题；收益结论应能回查原始评估和对照条件。

## 第一方实现对照

### 贴近 LLM Wiki 的项目

| 项目 | 已核实的实现 | 对本项目的意义及边界 |
|---|---|---|
| OpenKnowledge，`inkeep/open-knowledge`，`c5cac319…` | MCP 工具共用 wrapper，记录 duration histogram 和错误；显式启用后通过 OTLP 定期导出到配置的端点 | 最接近统一观测工具请求的需求；所读路径证明 MCP wrapper，不代表已覆盖所有 CLI；工具耗时与错误不是知识收益 |
| Crow LLM Wiki 1.0.5，`crow-hq/llm-wiki-v2` | 模型调用可追加本地 JSONL，记录操作、模型、Token、缓存、耗时和可得费用；网页通过 `/usage` 读取 | 可参考成本和运行量的本地存储、网页展示；它统计的是模型调用，不是所有 CLI 启动，也不是最终答案引用 |
| OpenWiki 0.9.0，`langchain-ai/openwiki` | init/update 的运行遥测使用 `openwiki_run`，记录运行结果等有限元数据，可关闭 | 可参考每次运行结束记录及配置方式；默认目的为项目维护者的产品遥测，且发送仍有等待成本，不能直接当公司的持久汇总链路 |
| 另一个同名项目 OpenKnowledge 0.14.0，`openknowledge-sh/openknowledge` | 私有检索 usage、无证据/拒绝原因与选中证据分开记录，反馈关联原事件，支持聚合知识缺口 | 可以参考“查不到什么、哪些反馈需要维护”的闭环；它与 inkeep 不是同一仓，选中证据也不等于最终引用 |

来源：[OpenKnowledge 工具观测源码](https://github.com/inkeep/open-knowledge/blob/c5cac31982b9044ddbafa9babdecca4a0ffe4387/packages/server/src/mcp/tool-telemetry.ts#L14-L55)、[OTel 初始化与导出](https://github.com/inkeep/open-knowledge/blob/c5cac31982b9044ddbafa9babdecca4a0ffe4387/packages/server/src/telemetry.ts#L43-L114)；[Crow usage](https://github.com/crow-hq/llm-wiki-v2/blob/3333c71485bf271a89544090647a91abe25c70ca/src/llmw2/models/usage.py#L140-L189)、[网页 API](https://github.com/crow-hq/llm-wiki-v2/blob/3333c71485bf271a89544090647a91abe25c70ca/src/llmw2/server.py#L454-L456)；[OpenWiki 运行事件](https://github.com/langchain-ai/openwiki/blob/c6cac5edfcd9193e3525f469d24bd4ac33d74c85/src/telemetry/senders.ts#L74-L165)；[另一 OpenKnowledge 的私有 usage 与反馈](https://github.com/openknowledge-sh/openknowledge/blob/99b05e27ce328db3ae4d31cd0e30f178ead6de30/Wiki/features/commands/runtime.md#L436-L509)。本表为源码核对，不声称已在本地运行或证明生产成熟度。

Crow 对部分缺失费用的调用在总计中累加零，不能直接拿总计宣称零成本；应结合原始记录展示费用覆盖率。另一个 OpenKnowledge 的查询指纹使用本地 HMAC key，跨实例不能直接用它合并相同问题。

### 成熟知识库与可观测产品

| 项目 | 已核实的实现 | 适合借鉴的部分 |
|---|---|---|
| Dify | 使用看板、运行/节点日志、外部 Tracing 分层；可通过 OTel 发到配置的后端 | 从一次提问下钻到检索和工具步骤；使用趋势与诊断明细分开 |
| Onyx | 按日期查看查询、用户与反馈，后台生成 PDF/CSV；企业审计日志可转发 | 面向内部汇报的期间报表、后台生成和状态展示；Usage/Analytics/Query History 有套餐限制，审计要求自托管 Enterprise，不能当成开源版全部现成可用 |
| AnythingLLM | 本地聊天/事件日志与厂商 PostHog 遥测独立；遥测对聊天和工具调用去抖 1800 秒 | 精确内部用量应来自业务记录；不能拿经过采样或去抖的产品遥测充当每次调用的完整统计 |
| Langfuse | 用版本化数据集比较实验，查看评分、成本、延迟和逐题差异 | 给收益报告保留同题、同评价规则的对照依据，避免平均值掩盖关键失败 |

来源：[Dify Dashboard](https://docs.dify.ai/en/cloud/use-dify/monitor/analysis)、[Logs](https://docs.dify.ai/en/cloud/use-dify/monitor/logs)、[OTel](https://docs.dify.ai/en/cloud/use-dify/monitor/integrations/integrate-opentelemetry)；[Onyx 固定版本分析文档](https://github.com/onyx-dot-app/onyx/blob/2ef7da528af7e39cec1bcd6ea872a2389e9a0a67/documentation/admins/analytics/overview.mdx)、[企业审计](https://github.com/onyx-dot-app/onyx/blob/2ef7da528af7e39cec1bcd6ea872a2389e9a0a67/documentation/admins/auditing/audit_logs.mdx)；[AnythingLLM Chat Logs](https://docs.anythingllm.com/features/chat-logs)、[telemetry.js](https://github.com/Mintplex-Labs/anything-llm/blob/master/server/models/telemetry.js)；[Langfuse 实验对比](https://langfuse.com/docs/evaluation/experiments/compare-experiments)。Dify 所引页面属于 Cloud 文档，其套餐和公网接入要求不能直接套用到内网自托管。

这些实现无需整体接入本项目。可先采用它们的统计分层和数据口径；公司已有可观测平台时再提供相应适配。

## 当前项目的接入条件

源码核对基线：FactumCore `624563ff36c291135f4df60ad2ec934cd9bcbea1`；本机 OpenFlow main `9363f0b283e37d798bae75efbf59df1399b3e31c`。OpenFlow 是本地快照，未声明它等于最新远端。

- CLI 有共同的命令路由，但环境安装、doctor、帮助和参数错误另有入口分支；只包业务 `execute()` 会遗漏一部分启动。[CLI](../../himate/himate-tools/runtime/himate_knowledge/cli.py)
- OpenFlow 的 MCP 与界面共用 Knowledge Service，后者在本机或 SSH 端执行 CLI。独立 harness 的终端调用不经过 OpenFlow。[MCP handler](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/mcp/knowledge-server.js#L56)、[服务执行](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L630)
- 引用预加载最多五卡；读卡又可能由服务端缓存直接满足。`read` 的实际执行次数、用户打开预览次数、模型阅读次数和最终引用次数必须分别定义。[预加载](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/public/js/knowledge-citation-prefetch.js#L4)、[缓存返回](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L1213)
- 现有概览提供已发布卡片和被引用文档/代码的存量，不能当成所有 raw 文档或全部代码数量。`artifacts/knowledge.sqlite` 属于可重建内容索引，不宜兼任不可重建的使用历史。[面板](../../himate/himate-tools/runtime/governance/contracts/panel.py)、[索引](../../himate/himate-tools/runtime/governance/contracts/catalog.py)
- CLI 不运行回答模型，也没有可信的自然提问/人员身份上下文；Token、回答成本和任务是否解决不能由 CLI 推算。[CLI 路由](../../himate/himate-tools/runtime/himate_knowledge/cli.py)

## 建议采集和展示什么

以下均为待对齐建议，不是已实现功能。

| 方向 | 指标与口径 | 作用 |
|---|---|---|
| 执行与性能 | 各命令尝试/完成次数、业务状态、错误码、耗时分布；区分执行端与版本 | 找出高频、慢、失败和重复调用的环节；SSH 全程与远端 CLI 时间分别看 |
| 检索 | 逻辑检索次数、无结果率、候选卡数、后续实际读卡/回源 | 找知识缺口或搜索后没有有效消费的情况；有结果不代表相关或正确 |
| 回答消费 | 观察范围内的回答是否使用知识检索、是否包含有效知识卡引用、涉及哪些卡及源码/原件 | 说明知识实际进入回答的覆盖情况；引用有效与内容支撑正确仍是不同检查 |
| 卡片触达 | 期间被阅读、被引用的不同卡数及热门卡；后台预取另列 | 看哪些知识被触达、复用，哪些长期未触达；计数时区分事件总数与不同卡数 |
| 入库治理 | 本轮发布的新增/更新/合并/退役、评审返工、来源漂移处理、阻断原因 | 显示维护活动与质量成本；计划拟定或工作流到 End 不等于正式发布成功 |
| 运行覆盖 | 已接入实例、最后收到事件时间、积压/丢弃、最后上报结果 | 避免把未接通、采集失败或离线当成“没有使用” |
| 收益评估 | 固定题集上正确性、证据支撑、完成时间、实际 Token/成本的对照 | 为“更快、更准、更省”提供独立证据，不能从调用次数直接换算 |

`--help`、`--version`、doctor、索引轮询、UI 预取、自动重试和人工业务操作分组。一个问题的多次 search/read 不算多个人的问题；host 请求与其 CLI 子调用也不相加成为两次逻辑使用。测试、演示和生产用量分开。

首期不以 CLI 推断活跃人数。以后有公司可信身份再加人员/团队维度；远端 SSH 账户和安装实例不等于实际用户。其他 harness 没有提供最终消息时，回答引用覆盖显示“未观测”，不能填成零。

## 建议的通用链路

```mermaid
flowchart LR
    CLI[CLI 执行事实] --> Local[执行端本地事件与汇总]
    Host[宿主的提问 / 缓存 / 最终引用] --> HostLocal[宿主本地事件与汇总]
    UI[实际显示预览 / 点击] --> HostLocal
    Local --> Batch[批量上报与去重]
    HostLocal --> Batch
    Batch --> Internal[公司内部统计平台]
    Local --> View[OpenFlow 单库统计页]
    HostLocal --> View
    Eval[冻结题集的独立对照评估] --> Internal
```

1. **CLI 统一记录执行事实。** MCP 和终端均能覆盖；使用有限字段与有上限的本地写入，不在每次命令结束时等网络。业务成功依 `status/phase/diagnostics`，不能只看进程退出码。启动前失败、进程被杀等不完整情况需单独定义，不能默认所有调用都有结束记录。
2. **宿主补充上下文。** 用关联 ID 区分一次提问、逻辑工具请求、实际 CLI 尝试。缓存命中也有逻辑操作，但没有 CLI 执行。最终引用从实际完成的回答解析；收到 citation 字段还不算最终引用。
3. **存储在真实执行端的本地磁盘。** 使用历史不写入业务 Git，不与可重建索引混用；Windows 绑定 Samba 时仍在 Linux 端执行和记录 CLI，不在 Samba 上新建统计 SQLite。宿主 UI 事件留在宿主，再关联汇总。
4. **内部平台按稳定知识库 ID 汇总。** 同一知识库的多个 clone 可以映射到同一 ID，再以实例、分支和环境区分。现有模板 `workspace_id` 需确认内部唯一性；路径型 binding tag 不可直接当跨机器 ID。[配置](../../himate/himate-knowledge-wifi-mp/config.yml)、[binding tag](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L153)
5. **批量发送，失败可补报。** 上报带批次/事件身份，接收端幂等；区分网络重传与业务重试。可从按小时上传、按日/周汇总起步，频率尚待选择。OpenFlow 运行时可承担后台发送；只有短命令 CLI 的机器需要已有调度器或显式 collector。仅在下次调用时补发，不能宣称无人使用时也按点上报。
6. **发送有限数据。** 基础字段为时间、知识库/实例、命令或动作、来源、状态、错误类别、耗时及数量；内部热门卡可用卡 ID。默认不需要问题原文、回答正文、源码或绝对路径。Token 和费用仅在宿主/模型确实提供时记录，缺失显示未知。

可参考 [Homebrew](https://docs.brew.sh/Analytics) 只发送命令及选项名称、剔除参数值和不阻断主操作的原则；我们不需要沿用其默认接收端或逐命令启动后台进程。可靠批量发送可借鉴 [OTel 队列、持久化与退避](https://opentelemetry.io/docs/collector/resiliency/)，但首期是否采用完整 Collector 取决于公司已有设施。

卡片 ID、问题文本、用户 ID 不宜全部变成时序指标标签；明细和排行使用事件/分析存储。跨实例汇总耗时应合并直方图等可聚合数据，不能平均各端 P95。[Prometheus 标签](https://prometheus.io/docs/practices/naming/)、[分位数聚合](https://prometheus.io/docs/practices/histograms/)。累计或增量上报需明确窗口和唯一写入身份。[OTel 数据模型](https://opentelemetry.io/docs/specs/otel/metrics/data-model/)

统计失败不应使知识操作失败；同时要能显示漏采、积压和延迟，不能静默丢失后仍声称精确计数。第一版应是开发优化和运营分析，不充当计费或审计级完整账本。

## 如何用数据展示收益

### 日常数据可以直接证明的部分

期间有多少观察到的研发问答使用了知识检索，多少回答带有效卡片引用，哪些卡被复用，回源了哪些文档/代码，知识库更新和治理解决了多少明确待办，以及这些操作的延迟/失败趋势。页面和汇报注明时间范围、版本、数据覆盖及分母。

引用覆盖率可以定义为“观察范围内带有效知识卡引用的已完成回答 / 同范围内需知识依据的已完成回答”；是否“需知识依据”若无独立标签，先展示引用回答数，不自动假设所有聊天都应该查知识库。有效链接只能证明可以追溯，结论是否受原文支持需抽样审阅。

### 节省与质量需要的对照

选定一批真实研发问题，固定原件/代码快照、模型、预算、版本和评分规则。A 组直接阅读同一批源文档/代码；B 组可使用知识库，并在需要时回源。两组保留相同授权与任务要求，比较独立审阅的正确性、证据支撑、完成时间和实际 Token；不能用不同模型、难度或较差答案换取“更省”。多轮重复与逐题结果同时报告。

该对照衡量单次问答的收益。汇报整体成本时，还需单列资料转换、入库、评审和治理的投入及摊销范围，不能只呈现查询端的节省。

已有 [验收入口](../ACCEPTANCE.md) 的冻结、独立判据、质量审阅与报告可以复用为基础；现有入库质量用例本身不等于新的问答收益对照。参考 [Langfuse 的逐题实验比较](https://langfuse.com/docs/evaluation/experiments/compare-experiments)，保留基线身份、失败和缺失用例，报告差值与样本范围。没有真实工时基线时，不将回答数乘以臆定分钟数作为节省工时。

## 建议分期与后续对齐

第一期建立数据口径、CLI 执行统计、OpenFlow 消费关联、单库看板与公司内部汇总；优先解决“哪里慢、哪里失败、哪些知识实际被用到”。第二期用固定问答集做有库/无库或版本对照，形成可复查的收益报告。完整全量 Trace、问题明文、人员排行、付费产品整套接入不作为首期默认范围。

实施前还需对齐：公司接收平台是否已有 API/OTel、知识库身份登记方式、上报频率与保留期、是否要长期保存每卡明细、第一批收益评估问题及评分者。本轮已足以支持这些讨论，不将尚未选定的配置写成现有产品承诺。

## 调研与验证边界

本轮使用官方文档和源码，并对本项目执行路径做只读检查。未运行竞争产品、采集真实员工使用数据、连接公司上报端、安装分析服务或测量统计开销。产品版本、套餐及接口在正式选型时应再次核对。没有任何实测收益数字可在此时发布。
