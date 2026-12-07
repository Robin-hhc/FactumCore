# 团队知识库统计集中收集调研

日期：2026-12-06。范围：现状核对与方案调研，未修改产品代码、部署接收服务或读取用户业务统计库。

> 以上为设计阶段的冻结范围。用户随后批准实施，当前已交付 CLI 0.26.22、Knowledge MCP 0.4.1 配套能力、每日系统任务和接收网页；实际用法见[部署指南](../../himate/himate-tools/knowledge-cli/docs/USAGE-COLLECTION.md)。下文“当前实现”保留调研时基线，最终取舍见文末。

> 后续目录边界调整：统计接收服务与团队看板拆为同级独立的 [knowledge-collector](../../himate/himate-tools/knowledge-collector/README.md)。CLI/MCP 只保留发送端能力；接收器运行不依赖 CLI/MCP 或知识根。历史调研和原部署验收保持原范围，拆分迁移见文末。

## 结论与本轮约束

用户确认目前只能汇总到开发者自己的电脑。建议在该电脑运行一个轻量接收程序，由各实际 CLI 执行端批量推送已落盘的统计；接收端以本地 SQLite 保存来源快照，提供团队汇总页面和 CSV 导出。电脑关机或网络不可达时，发送端保留待传状态，恢复可达后补传。它不要求开发者电脑全天在线，但不能承诺电脑离线期间仍有最新日报。

这是基于当前聚合表结构的工程建议，尚非性能或部署验收结论。后续迁移到公司平台时，保持客户端上传协议和来源身份不变，更换接收地址/服务端即可。

## 已核实的当前实现

知识仓基线：`cc9afeb88edc46b7eec64cc393ffe9fbde25c516`，已执行 main 的 ff-only 更新检查。OpenFlow 使用最新远端 main `ff1092b8f1a5f80dbecb849a3dfeae1ed1e5b32d`；只更新远端引用，通过 git show 审计，保留主目录旧检出不变。

1. CLI 统计保存在实际执行账户工具状态目录的 `state/usage.sqlite`，与知识库索引分离。Windows/Samba 绑定时，统计仍在 Linux 执行端，不从 Windows 打开共享盘 SQLite。[状态路径](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L29)、[契约](../../himate/himate-tools/knowledge-cli/docs/面板CLI契约.md#L34)。
2. 现有四项是成功检索、空检索、读卡、最终引用。数据库已有按日的 `usage_days`，以及按日/卡片的 `usage_cards`；没有查询文本、回答正文或卡片正文。[表结构](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L71)、[计数](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L93)。
3. CLI 成功查询/读卡直接累加聚合表，不保存完整原始事件。补报去重表仅存 event_id、digest、类型和时间，不能用来重建全部事件。因此首版适合上报累计快照，而非假设已有完整事件日志。[记录路径](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L118)、[补报去重](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L159)。
4. 已有 `store_id`、`root_key`、`revision` 和 `recorded_since`，可用于识别来源及新旧快照。root_key 是实际路径的 hash，不是跨电脑统一的知识库 ID。[来源标识](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L24)、[统计输出](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L255)。
5. 当前只有 `usage summary` / `usage sync`。sync 指宿主补记至 CLI，不指上传公司平台。summary 只支持 1/7/30 天；card_counts 是整个窗口的卡片累计，不是逐日明细。仅定时抓最近30天或前几名榜单会漏掉长期离线历史和长尾卡片。[现有契约](../../himate/himate-tools/knowledge-cli/docs/面板CLI契约.md#L14)、[参数范围](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L185)。
6. **OpenFlow 中还有待补到 CLI 的缓存读取/最终引用。** 目前主要由概览统计请求或显式 usage-sync 触发，一次最多500条；普通聊天完成不自动发起补报。关闭仅排空宿主本地写入队列，不向 CLI 补报。用户从不看概览时，中心只抓 CLI 会少算这两项。[最新服务同步](https://github.com/xmkid/OpenFlow/blob/ff1092b8f1a5f80dbecb849a3dfeae1ed1e5b32d/src/services/knowledge-service.js#L1245)、[本地关闭语义](https://github.com/xmkid/OpenFlow/blob/ff1092b8f1a5f80dbecb849a3dfeae1ed1e5b32d/src/services/knowledge-usage-service.js#L248)。
7. 多个用户共用同一 Linux 账户/知识根时，当前统计已合并，不能还原每人用量。未观测到的引用、未上传与已知缺口也不能解释成零使用。[采集范围](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/cli.py#L369)、[覆盖标记](../../himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L214)。

## 可借鉴的成熟实现

| 官方方案 | 已核实机制 | 本项目可借鉴点 |
| --- | --- | --- |
| [Langfuse：排队与批量发送](https://langfuse.com/docs/observability/features/queuing-batching) | 本地缓冲、按时间/大小批量发送；短生命周期程序退出前需要 flush | 避免把网络传输放到每次检索的关键路径；短命 CLI 不能只依赖内存异步线程 |
| [OpenTelemetry Collector：可靠传输](https://opentelemetry.io/docs/collector/resiliency/) | 发送队列、退避重试、持久队列可在重启后续传；仍需配置容量和重试上限 | 离线持久保存、恢复补传、独立展示发送健康状态；不能把普通内存队列当作不丢数据的保证 |
| [PostHog：事件去重](https://posthog.com/docs/data/events) | 稳定事件身份用于重试去重 | 网络重试必须幂等。现有数据是聚合快照，应按来源/版本覆盖，不能把每次收到的累计值再相加 |

这些是机制参考，不意味着要将当前四项业务统计转换为完整 LLM tracing 系统。接收程序的语言和 UI 技术可在实施设计时选择，首版无需接入外部 SaaS。

## 建议的数据路径

```mermaid
flowchart TD
    A[任意 harness 调用 Knowledge CLI/MCP] --> B[实际执行端的 CLI 统计库]
    C[OpenFlow 缓存读卡和最终引用] --> D[宿主持久补报队列]
    D -->|后台批量补报并等待 ACK| B
    B --> E[累计日快照导出与上传器]
    E -->|内网可达时批量上传| F[开发者电脑上的接收程序]
    E -->|电脑离线或网络失败| G[保留待上传状态并退避重试]
    G --> E
    F --> H[本机 SQLite：按来源和版本保存]
    H --> I[团队趋势、热门卡和 CSV 日周报]
```

上传器对 CLI 事实源取数，中心不分别累加 OpenFlow 与 CLI 两份统计。OpenFlow 的职责是先把待补事件归一到实际执行端。Windows/Samba 场景继续通过既有 SSH MCP 进行这一步；共享目录只用于既有文件访问，不承载统计数据库执行。

## 身份、内容与去重

- **知识库 ID**：为逻辑库配置稳定 `knowledge_base_id`，同一库的不同电脑克隆映射到同一 ID。开发/test/perf 环境应带环境标签，默认团队正式报表排除测试来源。
- **统计源**：复用 `(store_id, root_key)` 标识独立来源，并处理状态库恢复/重建的数据世代，避免 revision 回退或复制数据库后覆盖正常来源。统一库 ID 与统计源 ID 的职责不同。
- **内容**：日期、四项计数、逐日卡片 ID/读取/引用量、来源版本、覆盖状态、采集/接收时间。卡片标题可用于榜单；不上传文档、源码、问题/回答正文、SSH 凭据或绝对本地路径。
- **幂等**：服务端按“库ID＋统计源＋日期＋卡片”保存累计值；同来源较新版本替换旧值，再跨来源求和。版本相同的重试返回原 ACK，旧包不覆盖新包，同版本不同内容显式报冲突。
- **例子**：同一来源今天首次上报10次检索，稍后上报15次，中心保留15次；重复发送15仍是15。另一个独立来源上报8次，团队总量是23次。
- **共享执行端**：多个 OpenFlow 连接同一 Linux CLI 统计源时，不能各自复制同一份累计值并相加；转发也保留原来源身份。
- **历史补传**：首次分批导出全部已记录历史；后续以变更水位导出受影响日期。迟到引用可更新旧日期，所以不能只上传“今天”或仅以最大日期作为水位。当前根 revision 不能定位变更日，需要新增日/卡片的变更版本或等价持久变更登记。
- **原子边界**：固定导出快照版本、分页/批次身份；中心确认已提交后才推进本地成功水位。分批中断、ACK 丢失与乱序重试不能重复计数或漏掉旧日修正。

## 部署到开发者电脑的运行方式

接收程序在电脑登录后以单个无窗口后台进程运行，数据库写本机普通磁盘；浏览器访问本机管理页。为几十人客户端配置固定内网主机名/地址、接收端点及上传凭据，接收端限制授权来源；上传凭据保存在执行账户配置中，不随知识仓提交。

按用户后续确认，初版每天尝试一次批量上传，有变更才传统计正文，日报/周报是对已收到数据的汇总。用户端断网、电脑休眠或接收端关机时保留可恢复状态，下一次每日任务补传全部未确认变更；需要立即补传时保留手动入口。每日一次不保证接收电脑恢复在线后立即到达。独立 CLI 用户由系统计划任务运行上传器，不依赖 OpenFlow 或 AI 会话存活；实际时间和包大小在实施时配置及验证。

### 每日任务的归属

| 部分 | 建议归属 | 职责 |
| --- | --- | --- |
| 上报逻辑与状态 | Knowledge CLI 工具包 | 读取来源快照、上传、去重身份、失败状态、接收确认后的水位推进；初版提供手动 upload/status 等价能力，名称待定 |
| 每天唤起 | 操作系统 | Windows 任务计划程序；Linux systemd timer，必要时 cron；直接调用工具包上传命令，执行完退出 |
| MCP | 原 Knowledge MCP | 对同一能力提供手动上报/查看状态入口，不在 MCP 内另维护定时器 |
| 启用配置 | 工具包配置入口/Setup Skill 引导 | 用户启用汇总时登记地址、凭据并注册可查询、可停用的每日任务，用户无需手写系统任务 |
| 接收与看板 | 开发者电脑独立程序 | 登录后后台运行，接收端口、SQLite、统计查询与网页，不依赖打开 OpenFlow |

系统任务应属于实际 CLI 执行账户；Windows/Samba 使用 Linux 端的任务。同一账户/同一工具状态库注册一份任务，不按每个 OpenFlow 或每个 MCP 实例重复注册。任务直接执行解析后的稳定命令入口，不依赖交互式终端 PATH；CLI 升级和任务更新需纳入验收。

系统原生每日调度能力参考：[Windows 每日执行程序](https://learn.microsoft.com/en-us/windows/win32/taskschd/starting-an-executable-daily)、[systemd timer](https://freedesktop.org/software/systemd/man/latest/systemd.timer.html)。具体任务尚未创建，本轮没有安装或启用后台任务。

必要前提是发送端能访问该电脑的内网端点。若 Linux 执行端不能直达，可让能访问的 Windows OpenFlow 通过既有 SSH 取得只读导出快照并转发，仍使用原 CLI 统计源身份；不直接读取 Samba 上的 SQLite。非 OpenFlow 场景可提供导出包/导入回收作为网络受限兜底。若公司网络完全禁止入站到该电脑，只能先走文件回收或之后的公司内网接收平台，不能靠客户端重试解决路由不通。

## 初版改动与看板范围

1. CLI：增加完整历史/变更快照导出和批量上传能力，保存上传配置、成功水位、失败及重试状态；命令名称待实现设计，不改变当前 usage sync 的本地补报含义。
2. MCP：需要手动导出/上传时提供对应能力入口，后台上传本身不由模型触发。Skill 不应要求每次知识查询后另执行上报。
3. OpenFlow：增加持久 outbox 的后台批量补报和恢复续办，后台任务去重、限批/限时；保持只读 summary 不额外触发补报。远端不可达时保留 outbox，展示 pending/partial，不伪造完整性。
4. 接收程序：接收验证、幂等入库、来源登记、汇总查询、CSV 导出；本地页面展示每个库的四项总量/日趋势、热门读取/引用卡、最后收到时间和采集缺口。现有 OpenFlow 先保留本地概览；团队总览可先由接收程序提供，后续再对齐 OpenFlow UI 接入。

当前能支撑团队各库使用量和卡片复用情况；真实独立用户数需要额外调用者身份设计，使用次数也不直接等同节省工时，首版不据此推算。

## 实施时应验收

- 查询/读卡耗时不受接收端超时拖累；预取与人工预览不计入实际工具读取。
- 只聊天不看概览，缓存读卡和最终引用仍自动补给 CLI，再进入中心；超过500条积压分批续办。
- 开发者电脑离线数日后恢复、用户进程退出/重启、上传中断和 ACK 丢失后重传，最终总量一致。
- 同日10→15的多次累计、乱序旧包、两个不同来源、同一 Linux 源经多个宿主转发均准确。
- 历史超过30天、迟到引用修正旧日、跨北京时间零点、根路径迁移、库 ID 对齐、数据库恢复/来源世代。
- Windows 本地、Linux 本地、Windows/Samba＋SSH 三条实际执行链；执行端不能直达接收端时的只读导出转发。
- 接收端异常不影响知识业务，未上报/未观测/部分采集在报表中可辨认。

## 实施取舍与验证

首版采用完整历史一致快照和本地已确认内容 hash，按变更日期发送；没有为日计数增加复杂增量 Schema。慢序列化前已关闭 live SQLite 连接，避免干扰实时记账。库 ID 与接收地址在执行账户显式配置；数据库版本回退会明确拒绝，不自动生成新来源重复累计。

Windows 每日任务使用原生任务计划程序和 pythonw，原生系统会规范化 URI，因此归属写在 Description 并同时检查 canonical URI；Linux 使用账户 crontab。宿主漏采标记通过通用 MCP 补入 CLI，空事件也需精确 ACK，已确认后不重复空 RPC；首次只有缺口时报告零计数、不完整、revision 0，避免无声遗漏。

Windows 本地、原生每日任务 action、同端点离线补传、去重，以及 Samba/SSH/原生 cron 均有实际验收。跨公网 SSH 测试通过临时反向转发接入测试接收端，不宣称公司内网直达；受控次日资格不等于等待24小时。安装升级保留统计与确认状态。接收电脑独立 AppData 数据与登录任务已部署，浏览器、鉴权和 WSL 至网卡接口已验证；跨公司网段仍由实际网络条件决定。

正式接收服务与本轮测试环境隔离，未导入合成验收数据。开发测试、原始失败、最终包 SHA 和验收边界留存在标准测试根的 `reports/usage-collection-20261206/`。原有研究文档 `KNOWLEDGE_MCP_CLI_ARCHITECTURE.md` 保持不动。

## 接收器独立目录调整

按用户确认，接收服务和网页归入 `himate/himate-tools/knowledge-collector/`，与 `knowledge-cli/`、`knowledge-mcp/` 同级。独立程序使用 Python 标准库，通过 `collector.py` 启动；接收侧校验、SQLite 汇总与网页资源不再导入 CLI 模块。两端按原快照 schema、摘要和 ACK 通过 HTTP 对接，跨包兼容测试约束协议一致性。

CLI 的本地统计、导出、上传和系统每日调度仍保留；MCP 继续适配手动发送端命令。旧 `knowledge usage collector` 不再承载服务，仅返回迁移说明。原数据目录、私有 `config.json`、`collection.sqlite` 与 `serve.json` 可继续使用，客户端接收地址和 token 不因程序目录拆分改变。

源码调整不自动修改原正式服务或登录任务。部署切换需先停止旧服务并保全数据，再将任务入口改为固定 Python 执行独立 `collector.py --input <原serve.json> --json`，按[迁移说明](../../himate/himate-tools/knowledge-collector/README.md#从-cli-内置接收器迁移)验证来源、计数和后续上报连续性。旧 CLI 内置接收器的历史验收不替代独立程序的本轮验证。
