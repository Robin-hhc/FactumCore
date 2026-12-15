# Knowledge 部署与更新提案

2026-12-07 的设计与验收记录。归档于 `76f4cb87`　[Knowledge 内部部署与更新计划](https://github.com/Robin-hhc/FactumCore/blob/76f4cb8730967c159be0fafefa834a36151d0264/docs/research/KNOWLEDGE_DEPLOYMENT_UPDATE_PLAN_20261207.md)

## 怎样使用这份提案

| 冻结时的选择 | 实施范围与后续变化 |
|---|---|
| CLI 与 Knowledge MCP 配套更新 | 当轮实现了 `--with-mcp`、配套版本探测、退出前排空和更新后复查。下文的“当前”与“建议”都以当日调研基线为准 |
| 团队统计自动配置 | 当轮未实施。后续由配套发行策略和安装器应用客户端配置，见[现行上报说明](../../himate/himate-tools/knowledge-cli/docs/USAGE-COLLECTION.md) |
| 接收服务与安装包的关系 | 后续将接收服务独立维护，操作见[接收器手册](../../himate/himate-tools/knowledge-collector/README.md) |

安装、升级和排障以[当前部署指南](../../himate/himate-tools/knowledge-cli/docs/DEPLOY.md)为准。这里保留当时的候选方案、风险和验证边界。

## 团队统计自动部署的原方案

内部交付 OpenFlow、skills 与 workflows；CLI、MCP 由维护者通过内部 npm 单独发行。用户沿用 setup skill 安装及环境面板更新，不新增统计配置步骤、会话追问或弹窗。

1. **发布时配置一次。** 内部 CLI npm 包带可选的团队部署配置，包含接收地址、上传凭据、知识库标识、每日时间与配置修订号。通用发行不带此配置时不自动启用团队上报。MCP、Skill 不分别持有另一份统计策略，凭据不由模型读取或在命令行中传递。
2. **首次安装自动启用。** setup skill 安装 CLI 后，`knowledge setup` 在实际执行端、执行账户内读取内置配置，创建该知识根的上报 profile、注册每日任务并自检。首次无数据或接收端离线不伪造成功上报，也不阻断日常知识使用。
3. **正常更新自动同步配置。** 工具更新入口在安装后自动运行 setup 应用新配置，再由 doctor 只读复查。维护者改接收地址后发布 CLI，用户正常更新即可应用；保留既有计数、来源身份与待传事件。仅管理归属于该团队策略的配置，不能覆盖其他部署的手动 profile。
4. **两端走同一部署链。** 本机知识根在本机安装配置 CLI；Windows/Samba 知识根在确认的 Linux 执行账户中通过既有 SSH 通道安装配置 CLI。策略随 npm 包到达实际执行端，不额外要求用户传配置文件，不在 Samba 目录执行 CLI 或读共享 SQLite。

日常查询不联网检查上报设置、不等待上传。上报故障写本地诊断并保留待传数据，按既定周期重试；用户无需为统计部署执行额外操作。接收器继续为与 CLI/MCP 同级的独立应用，不随客户端安装。

## 已对齐：保留执行端 MCP 布局

- 后续用户已确认保留现有部署：MCP与CLI运行在知识根实际执行端。Windows宿主＋Linux知识根时，两包均在Linux，Windows通过既有SSH通道连接。不将MCP迁移到宿主端，不新增远程CLI执行器。
- MCP继续为独立npm包，可使用npm命令安装；首次部署和后续配套更新自动处理，不要求用户逐条执行命令。
- OpenFlow 定期检查并提示更新；用户点击后完成兼容的 CLI/MCP 配套更新，无需用户分别运行命令。OpenFlow 定期发行时仍携带一份可用 MCP。
- 需要设计：已安装 MCP 与 OpenFlow 预装版本的优先级、升级目录与稳定启动入口、配套版本规则、SSH 安装/执行/中止边界、失败恢复，以及升级后的 setup/doctor 自动收敛。
- 本轮要求先明确改动方案；尚未修改运行代码。

## 当前证据入口

- [团队统计现有部署入口](../../himate/himate-tools/knowledge-cli/docs/USAGE-COLLECTION.md)
- [setup Skill](../../himate/himate-skills/skills/hs-knowledge-setup/SKILL.md)
- [独立 MCP 包](../../himate/himate-tools/knowledge-mcp/package.json)
- 独立接收器拆分当时仅在本地，未作为本轮工具更新的发行依赖。

## 调研冻结范围

本轮核对 FactumCore main `5e0971c1d93cf938cb27c4a81d50d7ca16502463` 及现有未提交接收器拆分；MCP 包版本为 0.4.1。OpenFlow 使用三个待合入 PR 的组合工作树 `e32c92cc8be6bb5f66e67c47c560a72c08a76c09`，含 #60 `205af004`、#63 `27bf3d59`、#64 `610744eb`。以下为源码及官方文档调研，未运行新安装、远端或性能验收。

## 已核实的现状

1. MCP 已是独立 npm 包 `@himate/knowledge-mcp`，`bin` 注册 `knowledge-mcp` 命令，可独立 npm 安装；不包含 CLI。setup Skill 当前只安装 CLI/模型，未安装或自动注册 MCP。[包定义](https://github.com/Robin-hhc/FactumCore/blob/5e0971c1d93cf938cb27c4a81d50d7ca16502463/himate/himate-tools/knowledge-mcp/package.json#L7)、[安装器](https://github.com/Robin-hhc/FactumCore/blob/5e0971c1d93cf938cb27c4a81d50d7ca16502463/himate/himate-skills/skills/hs-knowledge-setup/scripts/setup.cjs#L8)。
2. 当前 MCP 和 CLI 需在知识根实际执行端运行：配置解析要求本机原生绝对路径并 `realpath/stat` 知识根，Runner 在本机目录启动 CLI 并按本机 OS 停进程；缓存直接读取索引/manifest 状态，按路径读卡直接读取文件。把 `cli.command` 改成 `ssh` 不足以支持远程知识根。[根与执行器](https://github.com/Robin-hhc/FactumCore/blob/5e0971c1d93cf938cb27c4a81d50d7ca16502463/himate/himate-tools/knowledge-mcp/src/cli.js#L72)、[进程启动/停止](https://github.com/Robin-hhc/FactumCore/blob/5e0971c1d93cf938cb27c4a81d50d7ca16502463/himate/himate-tools/knowledge-mcp/src/cli.js#L116)、[缓存](https://github.com/Robin-hhc/FactumCore/blob/5e0971c1d93cf938cb27c4a81d50d7ca16502463/himate/himate-tools/knowledge-mcp/src/cache.js#L67)、[路径读卡](https://github.com/Robin-hhc/FactumCore/blob/5e0971c1d93cf938cb27c4a81d50d7ca16502463/himate/himate-tools/knowledge-mcp/src/server.js#L54)。
3. OpenFlow 当前本机模式启动预装 MCP；SSH 模式通过本机 helper 转发 stdio，在 Linux 启动 `knowledge-mcp`，由远端 MCP 调用远端 CLI。不能把本机 helper 当作本机 Knowledge MCP。[启动选择](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/src/mcp/knowledge-launch-config.js#L27)、[传输选择](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/src/services/knowledge-mcp-service.js#L171)。这些工作树链接仅作冻结版本证据，后续回收后按上述 SHA 定位。
4. PR64 只实现 CLI 更新，按实际运行 MCP 的 CLI 兼容范围选择版本；没有 CLI/MCP 两包配套安装流程。已有启动检查、每日定时检查、24小时持久缓存、手动强制检查、用户点击安装、调用排空和活动工作流保护可复用。[CLI更新上下文](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/src/services/knowledge-mcp-service.js#L644)、[每日缓存](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/src/services/knowledge-cli-update-service.js#L153)、[定时检查](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/src/services/knowledge-cli-update-service.js#L224)。

MCP 协议区分 stdio 与网络传输，不要求服务端必在浏览器电脑。现有 SSH 转发是本项目部署实现；服务端放哪里由实际启动与执行能力决定。[MCP transport 官方规范](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)。

### 远端 MCP 是何时引入的

2026-12-07 追溯 Git 历史确认，这是 **PR60 独立 MCP 解耦阶段的变化**，不由 PR63（统计补报）、PR64（CLI 更新）或本轮基线适配引入；核对时上述 PR 仍待合入，不能据此宣称纯 main 或内部旧发行已经采用该布局。

- `9def0ef1`（12月3日）只提供通用 SSH stdio launcher。
- `2fee6b19` 的初版公共 MCP 读路径仍按本机启动。
- [`b4a755a0`](https://github.com/xmkid/OpenFlow/commit/b4a755a0a051efaf44e01e7233fb113d7bac2c71)（12月4日）首次在 Knowledge 路径解析 `target.ssh`/远端知识根并通过 `createStdioMcpConfig` 启动远端 MCP，同时移除旧宿主内知识 MCP 桥。
- [`f54a770e`](https://github.com/xmkid/OpenFlow/commit/f54a770e3ce9f7a36886c5fea6230d0c9faefc28) 随后明确本机预装 Node 入口、远端 `knowledge-mcp` 命令及配置传递。

旧路径为“本机 MCP 桥 → OpenFlow 私有 HTTP 接口 → SSH → 远端 CLI”；新路径为“宿主 → SSH stdio → 远端独立 MCP → 远端 CLI”。新布局使通用 MCP 保持对执行端文件和进程的本地语义，避免继续依赖 OpenFlow 私有服务。它是当前包实现的部署选择，不是 MCP 协议强制规定。

成熟度需分层判断：远程 MCP 服务是已有产品采用的部署方式，例如 [GitHub 官方 MCP 说明](https://docs.github.com/en/copilot/concepts/customizations/mcp)明确同时支持本地和远程服务；官方协议明确 stdio 与 Streamable HTTP。本项目的“SSH 转发 stdio”是自有集成，不是该规范提供的第三种内置 SSH transport，也不能用远程 MCP 的普遍性替代本项目的停止确认、代次隔离、大结果及断线恢复验收。当前已有真实 SSH 组合验收，但自动安装和配套更新仍未完成。

## 安装位置：当前事实与用户期望

“harness 端”指 OpenFlow/Codex 等宿主后台运行的机器，不是浏览器所在电脑。

| 宿主后台 | 知识根/CLI执行端 | 当前 Knowledge MCP | 本轮确认布局 |
| --- | --- | --- | --- |
| Windows | Windows本机 | Windows | 不变 |
| Linux，Windows浏览器通过反代访问 | Linux本机 | Linux | 不变，不能装到浏览器电脑 |
| Windows | SSH对应的Linux知识根 | Linux，Windows仅转发 | 保留Linux MCP＋CLI，Windows使用既有SSH通道 |

此前讨论过宿主MCP＋远端CLI：若将来采纳，需要本地/远程执行器、命令与JSON传输、远端上下文和索引版本获取、受控路径读取、资料暂存与回传、超时取消、远端停止确认及SSH代次隔离。不得经Samba读取索引或运行CLI绕过；也不能假设独立MCP自动调用平级SSH MCP。**此迁移提案本轮不采用。**

此迁移还需验证热缓存/万卡性能、失联写围栏及统计ACK。本轮保留共部署，集中完善自动安装与更新。

## 建议：统一 npm 安装与更新管理

以下为建议，未实现。

- 通用安装保留两个独立包/命令。MCP示例：`npm install --global @himate/knowledge-mcp@<精确版本> --registry <内部npm源> --allow-scripts=@himate/knowledge-mcp`。独立命令安装本身已可用，不代表首次setup或更新按钮已自动编排它。
- OpenFlow管理的MCP采用账户可写的独立prefix/版本目录，以绝对Node入口启动，稳定选择器指向已验证版本。不要原位修改OpenFlow发行目录的node_modules，也不要默认覆盖其他harness共用的全局MCP。全局和独立prefix均为npm支持的目录机制。[npm安装文档](https://docs.npmjs.com/cli/v11/commands/npm-install/)、[npm prefix与目录](https://docs.npmjs.com/cli/v11/configuring-npm/folders/)。
- OpenFlow预装包提供可用基线。启动时选择经宿主兼容性校验的用户已安装版本或预装基线；新OpenFlow不能按文件覆盖方式把用户已更新的兼容MCP降级。用户显式外部配置仍由原维护者管理，不自动覆盖。
- 配套发布在npm包的公开元数据中声明经验证的CLI/MCP组合、协议和宿主兼容范围；包版本号不必相同。检查实际可获取的完整组合，不能分别取两包latest后假设兼容。版本发现使用npm registry元数据；无需新增发布服务。[npm view](https://docs.npmjs.com/cli/v11/commands/npm-view/)。
- 检查按“MCP/CLI实际执行端安装身份＋账户＋知识根绑定＋软件源＋发布组合”缓存；复用每日后台检查和手动刷新，同一执行端共用的MCP去重检查。业务查询不检查npm源。离线只标记更新检查暂不可用，不改变原知识环境就绪状态。
- 用户点击一次更新后：解析并准备固定兼容版本 → 检查工作流/排空完整调用 → 安装实际执行端CLI → 自动setup应用团队统计策略 → 在预期位置准备候选MCP → 试启动并核对system-info、doctor、根/账户/协议/版本 → 切换启动选择器、重连并失效正文缓存。为窄兼容窗口先准备桥接版本或拒绝没有安全过渡的组合，不能先装任意新CLI再盲试旧MCP。
- 两台机器不存在npm跨机原子升级。保留旧MCP版本和明确的分阶段结果；失败后保持可证实的兼容组合，不能保证旧MCP可搭配已经升级的新CLI，也不能把安装失败直接恢复为ready。保留CLI自身安装恢复和不确认停止时的围栏。
- setup负责首次安装及配置自动收敛，doctor只读检查版本/配套关系/统计策略和系统任务。正常升级无需加载聊天安装Skill；环境缺失再沿用原修复入口。通用harness仍允许CLI-only，不因没有MCP阻断知识业务。

## 后续验证规划

- 两包npm普通/独立prefix安装；缺CLI、缺MCP、Node/npm缺失、包发布不完整、互不兼容组合。
- Windows本地、Linux本地、Windows＋SSH三种实际后台布局；浏览器反代不改变安装端。
- 预装MCP、已更新MCP、更新OpenFlow、用户外部MCP、多harness共存，确认不覆盖或降级。
- 每日检查合并、手动强刷、离线、知识根换绑和SSH代次变化、并发工作流、更新中退出/重启。
- CLI/MCP分别下载/安装/试启失败；跨机中断后准确报告实际版本并可续办。
- 团队统计首次自动启用、策略换地址、持久队列/ACK/每日任务保留，接收端离线不影响知识功能。
- 不实施宿主端MCP远程CLI迁移；保留当前实际SSH链及停止围栏回归。

## 本轮具体改动建议：基于 PR64 完善 MCP 更新

### 基线与范围

2026-12-07 再次通过GitHub核对：OpenFlow main仍为`3d62dc93`，#60/#63/#64的头仍为`205af004`/`27bf3d59`/`610744eb`；FactumCore main仍为`5e0971c1`且无待合入PR。本机接收器拆分为独立未提交范围，不混入工具更新方案。本轮优先扩展PR64，保留#60的通用MCP与SSH能力、#63的统计补报；组合验收必须带齐三者。

### 组件补丁地图

| 层 | 当前缺口 | 建议改动 |
| --- | --- | --- |
| npm发行信息 | 两包只在运行后报告CLI范围，缺经验证的更新组合 | 在MCP包元数据声明经过验证的精确CLI配套版本及允许范围/协议；检查两份制品均可用，不能分别安装latest |
| 安装探测 | PR64先启动MCP才确定更新上下文；MCP缺失或损坏时不能自助更新 | 复用受信setup/SSH引导，直接探测Node/npm、CLI安装回执、MCP包版本与实际入口，不依赖旧MCP启动或知识业务调用 |
| 初次setup | 仅安装CLI/模型 | 宿主要求Knowledge MCP时自动安装配套MCP；纯CLI harness仍可不装MCP。首次绑定使用同一版本解析/安装规则 |
| 安装器与传输 | `knowledge-cli-update.cjs`只处理一个包 | 扩为工具组合计划，分别报告CLI/MCP安装结果；两包都在确认的实际执行端安装，SSH继续复用已有账户/通道 |
| 启动器 | 本地固定预装路径、远端固定PATH命令 | 选择已验证受管理MCP或预装基线，明确返回实际版本/入口/执行端；安装成功后新连接必须使用新版本 |
| 更新作业 | 只有CLI版本/阶段 | 一个作业记录两组件当前/目标版本及各阶段；沿用现有API路径、自动检查设置、检查凭据绑定和错误恢复 |
| 页面 | 标题/按钮/进度只称CLI | 沿用原字体与主题，改为知识工具更新；同一区域展示CLI/MCP版本和执行端，一次点击，不增加第二个安装向导 |
| MCP生命周期 | 停止前仅报告内存统计未完成，没有完整排空保证 | 在受管停止/更新边界暂停新调用，刷新全部待传批次并确认ACK；无法确认时延后更新，不把丢弃内存计数当保存成功 |

事实出处：PR64更新上下文[先启动MCP](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/src/services/knowledge-mcp-service.js#L644)、[两包尚未覆盖的安装脚本](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/scripts/knowledge-cli-update.cjs#L14)、[现有更新API](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/src/master/routes/knowledge-routes.js#L187)、[页面进度](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/public/js/knowledge-environment.js#L33)、[MCP仅版本查询无需知识根](https://github.com/Robin-hhc/FactumCore/blob/5e0971c1d93cf938cb27c4a81d50d7ca16502463/himate/himate-tools/knowledge-mcp/bin/knowledge-mcp.js#L7)。

### 更新顺序与保护

1. 后台每天查一次兼容组合并缓存；手动检查可强刷。新组合发布不完整、软件源离线或不兼容时保持原环境可用。
2. 用户点击更新，冻结安装计划与执行端身份；先准备候选MCP/制品，不立即替换正在运行的入口。
3. 关闭新知识调用准入。活动入库/治理（含人工等待）按原规则拒绝更新；普通知识问答当前轮结束后再更新。普通不使用Knowledge MCP的会话不受影响。
4. 等宿主完整调用（含usage ACK尾段）与受管原生MCP invocation结束，刷新待停MCP的全部内存统计并确认；未确认停止继续保留原围栏，不能强杀后宣称就绪。
5. 在同一实际执行账户更新CLI；按已确认的团队策略自动setup收敛，再启动候选MCP核对版本、协议、知识根、规则与doctor结果。
6. 验证通过后切换受管理MCP启动选择器，重建页面及后续Agent连接，失效旧上下文缓存。状态落盘，以便更新中宿主退出后重新检查实际完成阶段再续办。
7. 安装或握手失败保留旧MCP和实际版本结果。只有旧组合仍兼容且验证通过才能恢复使用；不能假设npm支持两包原子事务或承诺无条件CLI回滚。

### 源码审阅额外发现的两个保护缺口

- 现有`activeCalls`覆盖宿主页面/完整usageSummary，但原生Agent拿到MCP启动配置后，其后续运行不在宿主`clients`集合内。需要在消息派发与invocation生命周期增加受管知识MCP的准入/活动跟踪；仅在prepare配置时检查一次不足以防止安装窗口竞态。[宿主排空](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/src/services/knowledge-mcp-service.js#L682)、[原生配置派发](https://github.com/xmkid/OpenFlow/blob/610744eb2d2ba3c76f11cf5005eeee08d4a31b88/src/master/message-queue.js#L2631)。这是源码风险检查，未在本轮做失败复现。
- MCP缓存读取事件有独立内存队列，上限1000、单次flush最多500；当前退出先stopUsage/关闭runner，仅诊断未完成，不保证队列已全量落盘。宿主持久outbox不等于这些事件已经保存。受管更新必须补可验证排空或保全机制；不支持安全退出的旧版需要明确过渡/延后策略。[内存队列](https://github.com/Robin-hhc/FactumCore/blob/5e0971c1d93cf938cb27c4a81d50d7ca16502463/himate/himate-tools/knowledge-mcp/src/usage.js#L4)、[退出顺序](https://github.com/Robin-hhc/FactumCore/blob/5e0971c1d93cf938cb27c4a81d50d7ca16502463/himate/himate-tools/knowledge-mcp/bin/knowledge-mcp.js#L18)。同样未将源码风险冒称实测丢失。

### 验收收口

至少覆盖：两包缺失/任一缺失首次安装；预装MCP首次升级与OpenFlow自身升级不降级；外部MCP维护归属；发布不完整/不兼容组合；普通问答、活动或人工等待工作流；宿主ACK尾段与MCP千条待传；换绑/SSH代次变化；软件源离线/坏包；CLI安装失败/MCP试启失败；每阶段退出重启；统计数据库/来源/任务保全。Windows本地、Linux本地及Windows→SSH三种布局分别实测，不在Samba目录执行CLI。

本节是开始实现前冻结的方案；以下记录批准后的实施范围。

## 实施记录

- Knowledge MCP 0.4.2 发布配对元数据，增加受信 host 专用 `knowledge_prepare_update`，并在正常退出前排空统计队列、校验完整 ACK。普通模型不开放该管理工具。
- 通用 setup 安装器增加可选 `--with-mcp`，同一执行端准备固定 CLI/MCP 组合，在独立账户目录验证后发布 `active.json`；CLI-only 安装继续可用，不自动注册 harness。
- OpenFlow 扩展 PR64 的更新器和原面板，保留每日检查、用户点击安装及原字体主题；缺 MCP 时也可独立探测。新默认启动器验证受管包并与预装版本比较，不降级已有兼容版本。
- 原生 MCP 生命周期补实际退出记录、宿主持久跟踪和取消后的进程树确认。账户内切换知识根后仍检查旧调用，避免仅凭回答完成或 worker 空闲就替换工具。
- 两包更新后调用现有公共 setup/doctor，核对候选版本、知识根和默认重连。团队统计策略内置、接收器拆分、npm 正式发布均不在本轮范围。

验收使用冻结的 main、OpenFlow #60/#63/#64 组合和独立账户。报告统一位于测试根 `reports/knowledge-tools-update-20261207/`；真实 npm、宿主 stdio、SSH、页面及机制测试分别记录，不将合成输入或模拟返回当作真实模型工作流验收。
