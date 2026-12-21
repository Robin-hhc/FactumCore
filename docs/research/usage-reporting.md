# 统计与汇总设计沿革

| 时间 | 研究时基线 | 当时要解决的问题 |
|---|---|---|
| 2026-12-02 | FactumCore `624563ff`、OpenFlow `9363f0b2` | 多个宿主会访问同一知识库，如何识别真实使用 |
| 2026-12-06 | FactumCore `cc9afeb8`、OpenFlow `ff1092b8` | 如何把各端历史计数可靠地汇总到一台电脑 |

归档于 `76f4cb87`　[知识库使用统计与内部汇总调研](https://github.com/Robin-hhc/FactumCore/blob/76f4cb8730967c159be0fafefa834a36151d0264/docs/research/KNOWLEDGE_USAGE_ANALYTICS.md) · [团队知识库统计集中收集调研](https://github.com/Robin-hhc/FactumCore/blob/76f4cb8730967c159be0fafefa834a36151d0264/docs/research/KNOWLEDGE_USAGE_COLLECTION_RESEARCH.md)

部署和排障请直接看[客户端上报说明](../../himate/himate-tools/knowledge-cli/docs/USAGE-COLLECTION.md)和[接收器手册](../../himate/himate-tools/knowledge-collector/README.md)。

## 哪次操作算一次使用

统计的难点在于预取、展示和模型使用会经过不同路径。例如回答前预取五张卡，工具只取了其中一张，最终答案两次提到这张卡。此时新增 **一次读取和一次引用**。即使正文来自缓存也要记这一次读取，另外四张未用的卡不参与排行。

| 指标 | 计数条件 | 容易误读的地方 |
|---|---|---|
| 检索 | 一次成功执行的检索 | 一次问答可能包含多次检索 |
| 空检索 | 成功检索且结果为空 | 已包含在检索总量里。请求失败另看错误 |
| 读卡 | 工具成功收到卡片正文 | 搜索列表、后台预取和人工预览均排除 |
| 最终引用 | 已完成回答中可识别的知识卡引用，每份回答按卡去重 | 未接入引用采集的宿主可能只贡献检索和读卡 |

知识库概览可以按日展示四项趋势，另列热门读取、热门引用。已发布卡片数描述存量，热门榜描述使用。只收榜单会遗漏长尾卡，只抓最近三十天会遗漏长期离线期间的历史。

## 两次同步的职责

1. **宿主补记到执行端。** 各宿主调用 CLI 产生的正常检索和读取由 CLI 直接记账。宿主只补报缓存命中等未记读卡和最终引用，使用稳定事件 ID 和内容摘要去重。`usage sync` 消费宿主已有的事件，收到对应确认后才能清除。漏采标记也要确认，即使没有事件也要显示覆盖不完整。
2. **执行端上报接收器。** 最初按执行账户共用 `state/usage.sqlite`，现按实际知识根拆为各库的 `artifacts/usage.sqlite`，避免并发访问不同库时争用同一写锁。Windows 经 Samba 选目录、SSH 执行时，权威统计留在 Linux。多个宿主共用同一存储只按一份统计源计算。每日任务读取一致快照，在序列化和传输前释放活动数据库连接。

[本地存储](https://github.com/Robin-hhc/FactumCore/blob/cc9afeb88edc46b7eec64cc393ffe9fbde25c516/himate/himate-tools/runtime/himate_knowledge/usage.py#L29)、[日表与逐卡计数](https://github.com/Robin-hhc/FactumCore/blob/cc9afeb88edc46b7eec64cc393ffe9fbde25c516/himate/himate-tools/runtime/himate_knowledge/usage.py#L71)、[事件去重](https://github.com/Robin-hhc/FactumCore/blob/cc9afeb88edc46b7eec64cc393ffe9fbde25c516/himate/himate-tools/runtime/himate_knowledge/usage.py#L159)以及[汇总输出](https://github.com/Robin-hhc/FactumCore/blob/cc9afeb88edc46b7eec64cc393ffe9fbde25c516/himate/himate-tools/runtime/himate_knowledge/usage.py#L255)保留了当时实现。已有计数直接落入聚合表，无法重建完整原始事件流，因此首版选择按日覆盖累计值。

## 怎样补传和去重

| 情形 | 取舍 |
|---|---|
| 同库有多个克隆 | 用稳定的逻辑知识库 ID 汇总，`store_id` 与 `root_key` 识别独立来源。路径摘要不能识别不同电脑上的同一逻辑库 |
| 首次发送或断网恢复 | 遍历完整历史，按已确认的日期内容摘要筛出变化，允许迟到引用修订旧日。只在接收确认后推进已发送状态 |
| 请求成功但响应丢失 | 相同来源、日期、版本与内容的重试返回原确认。新版本替换旧值，旧版本不得覆盖新值，同版异内容报告冲突 |
| 数据库恢复后版本回退 | 明确拒绝，避免自动更换身份造成重复累计 |
| 统计范围不完整 | 展示采集和接收时间及覆盖状态。只能观察到缺口时，保留零计数和不完整标记 |
| 接收电脑离线 | 本地继续记账，待连接恢复补传。上报只传计数和必要标识，排除问题、回答、文档和源码正文、绝对路径及 SSH 凭据 |

例如同一来源先传 10 次检索，再传 15 次并重传后一份，接收器保留 15 次。另一独立来源传来 8 次，团队总量就是 **23 次**。

## 实施与验证边界

- 当时的配套版本为 CLI `0.26.22`、Knowledge MCP `0.4.1`。初期设想让宿主或下次 CLI 调用触发上报，首版改用 Windows 任务计划程序和 Linux 账户 crontab，以便无人使用宿主时也能执行。后续接收服务与网页迁入独立的 `knowledge-collector`，沿用既有数据、配置和接收地址。旧服务命令仅提供迁移说明。
- 本地统计曾在 PR #55 组合上核对页面、MCP 与宿主读卡。两种 Windows 场景有 Terra 问答证据，Linux 因无模型认证跳过模型链。历史万卡冒烟记录从新页面至统计就绪约 7.25 秒，包含启动准备。原报告位于测试根 `reports/knowledge-usage-pr55-acceptance-20261202/`。
- 每日任务、离线补传、重试去重和升级保留状态有 Windows 本地与 Samba／SSH 证据。跨公网的 SSH 场景使用临时反向转发，次日条件受控触发。公司网段直达和自然等待 24 小时未由这些试验证实。测试根 `reports/usage-collection-20261206/` 保存原始失败、最终包摘要及验收边界。

## 怎样解读收益

可据此报告观察窗口内的检索量、空检索比例、哪些卡被读取和引用。计算引用覆盖率还要有独立标注的“需要知识依据的已完成回答”作分母。链接可打开只说明能追溯，答案正确性仍需审阅。

要衡量是否节约工时，固定任务、原件、代码、模型与预算，让一组直接查源，另一组使用知识库并按需回源。逐题核对正确性、证据、耗时和 Token，另计转换、入库、复核与治理成本。见[独立评估方案](developer-impact.md)。

## 调研依据

- 本地工具观测、模型费用与检索反馈分别见 [OpenKnowledge 工具观测源码](https://github.com/inkeep/open-knowledge/blob/c5cac31982b9044ddbafa9babdecca4a0ffe4387/packages/server/src/mcp/tool-telemetry.ts#L14-L55) · [OTel 初始化与导出](https://github.com/inkeep/open-knowledge/blob/c5cac31982b9044ddbafa9babdecca4a0ffe4387/packages/server/src/telemetry.ts#L43-L114) · [Crow usage](https://github.com/crow-hq/llm-wiki-v2/blob/3333c71485bf271a89544090647a91abe25c70ca/src/llmw2/models/usage.py#L140-L189) · [网页 API](https://github.com/crow-hq/llm-wiki-v2/blob/3333c71485bf271a89544090647a91abe25c70ca/src/llmw2/server.py#L454-L456) · [OpenWiki 运行事件](https://github.com/langchain-ai/openwiki/blob/c6cac5edfcd9193e3525f469d24bd4ac33d74c85/src/telemetry/senders.ts#L74-L165) · [另一 OpenKnowledge 的私有 usage 与反馈](https://github.com/openknowledge-sh/openknowledge/blob/99b05e27ce328db3ae4d31cd0e30f178ead6de30/Wiki/features/commands/runtime.md#L436-L509)。
- 用量、诊断、审计和逐题比较的分工见 [Dify Dashboard](https://docs.dify.ai/en/cloud/use-dify/monitor/analysis) · [Logs](https://docs.dify.ai/en/cloud/use-dify/monitor/logs) · [OTel](https://docs.dify.ai/en/cloud/use-dify/monitor/integrations/integrate-opentelemetry) · [Onyx 固定版本分析文档](https://github.com/onyx-dot-app/onyx/blob/2ef7da528af7e39cec1bcd6ea872a2389e9a0a67/documentation/admins/analytics/overview.mdx) · [企业审计](https://github.com/onyx-dot-app/onyx/blob/2ef7da528af7e39cec1bcd6ea872a2389e9a0a67/documentation/admins/auditing/audit_logs.mdx) · [AnythingLLM Chat Logs](https://docs.anythingllm.com/features/chat-logs) · [telemetry.js](https://github.com/Mintplex-Labs/anything-llm/blob/master/server/models/telemetry.js) · [Langfuse 实验对比](https://langfuse.com/docs/evaluation/experiments/compare-experiments)。对照实验另见 [Langfuse 的逐题实验比较](https://langfuse.com/docs/evaluation/experiments/compare-experiments)。
- 热门文章、计数和趋势展示参考 [Help Scout Docs 官方报表](https://docs.helpscout.com/article/387-reports-docs) · [官方产品图](https://d33v4339jhl8k0.cloudfront.net/docs/assets/524448053e3e9bd67a3dc68a/images/6aeca1e3301e8ad3f6ee9bc3/image.png) · [API 定义](https://developer.helpscout.com/mailbox-api/endpoints/reports/docs/reports-docs-overall/) · [BookStack 热门排序](https://github.com/BookStackApp/BookStack/blob/bf680915b6dbaf93eee5234ec72dc33bc5abafbf/app/Entities/Queries/QueryPopular.php#L22-L41) · [紧凑列表区块](https://github.com/BookStackApp/BookStack/blob/bf680915b6dbaf93eee5234ec72dc33bc5abafbf/resources/views/books/parts/index-sidebar-section-popular.blade.php) · [Typesense 文档计数聚合](https://github.com/typesense/typesense/blob/dd7c62bbf5c8e8af678cf189f248d987a2764544/src/doc_analytics.cpp#L27)。
- 数据归集、队列、重试与重复请求处理参考 [SQLite UPSERT](https://www.sqlite.org/lang_upsert.html) · [Homebrew](https://docs.brew.sh/Analytics) · [OTel 队列、持久化与退避](https://opentelemetry.io/docs/collector/resiliency/) · [Langfuse：排队与批量发送](https://langfuse.com/docs/observability/features/queuing-batching) · [OpenTelemetry Collector：可靠传输](https://opentelemetry.io/docs/collector/resiliency/) · [PostHog：事件去重](https://posthog.com/docs/data/events)。
- 聚合边界和定时执行参考 [Prometheus 标签](https://prometheus.io/docs/practices/naming/) · [分位数聚合](https://prometheus.io/docs/practices/histograms/) · [OTel 数据模型](https://opentelemetry.io/docs/specs/otel/metrics/data-model/) · [Windows 每日执行程序](https://learn.microsoft.com/en-us/windows/win32/taskschd/starting-an-executable-daily) · [systemd timer](https://freedesktop.org/software/systemd/man/latest/systemd.timer.html)。
- 当时的 OpenFlow 链路可查 [概览渲染](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/public/js/knowledge-workspace.js#L660) · [现有刷新](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L1133) · [MCP handler](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/mcp/knowledge-server.js#L56) · [服务执行](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L630) · [预加载](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/public/js/knowledge-citation-prefetch.js#L4) · [缓存返回](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L1213) · [binding tag](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L153) · [最新服务同步](https://github.com/xmkid/OpenFlow/blob/ff1092b8f1a5f80dbecb849a3dfeae1ed1e5b32d/src/services/knowledge-service.js#L1245) · [本地关闭语义](https://github.com/xmkid/OpenFlow/blob/ff1092b8f1a5f80dbecb849a3dfeae1ed1e5b32d/src/services/knowledge-usage-service.js#L248)。
