# 功能归属与改造清单

[总体架构](README.md) · [验收设计](validation.md)

“保留”指已有边界合理，纳入回归。“收窄”指应缩小影响或复用范围。“补齐”指缺失来源、身份、生命周期或处理规则。“待证”指存在可构造的风险，需要先复现。“另项”指与多库架构无直接依赖。依据标明“实测”的条目来自前两份报告。“源码”表示本轮只读核对，不能据此断言发生过误读或误写。

## 1　入口、授权和项目

| 编号 | 用户功能 | 应归属 | 判断和依据 | 建议 |
|---|---|---|---|---|
| 01 | 设置和知识页的总开关、工具中心联动 | 宿主用户 | 保留 · 源码。统一开关和准入已有 | 关闭阻止新调用，按现有在途写入保护收尾，清可访问的临时内容。保留绑定和历史。独立 CLI 仍由自己的宿主授权 |
| 02 | 项目发现、扫描、手工加库、别名、旧全局绑定迁移 | 项目与库的关系 | 保留 · 实测。旧配置可指派，候选与主库分开 | 主库关系变更和候选列表变更分开。只改别名或扫描不重置已打开的卡 |
| 03 | 设主库、取消主库、工作区移动、项目切换 | 项目 | 补齐 · 源码。已有 expectedMain 和部分活动保护 | 增加主库关系变更序号，核对会话项目。旧确认在切走再切回后仍需复核 |
| 04 | 知识页进入主库与浏览候选 | 项目授权和页面 | 保留 · 实测。只读候选可进入，工具不能自选库 | 首页选择只控制浏览。候选禁管理上传、安装、发起写工作流和 Git 操作，后端继续校验 |
| 05 | 首页各项目概览、最近更新、搜索过滤 | 库数据和项目展示 | 收窄 · 实测。成功可去重，失败保留至重进，全文跳转还会读所有主库 | 仅展示列表时加载可见摘要，按等价权限与实体库合并，失败单库重试，深链接直达 |
| 06 | 工具中心 MCP 可用性、内置工具、Skill 注册和指引 | 宿主能力和按项目状态 | 待证 · 源码。Hub 通过单个 getKnowledgeBindingTag 判断是否配置，无项目上下文可能为空 | 总览显示“按项目启用”和配置数。进入项目才检查就绪。保留用户级指引偏好和一份通用 Skill |

定位　[项目模型与请求](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-projects.js#L48-L268) · [路由授权](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/master/routes/knowledge-routes.js#L71-L130) · [项目首页](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-projects.js#L82-L96) · [工具中心](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/master/routes/mcp-routes.js#L362-L393) · [指引](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-guide.js#L13-L51)

## 2　会话、问答和阅读

| 编号 | 用户功能 | 应归属 | 判断和依据 | 建议 |
|---|---|---|---|---|
| 07 | 普通会话、私聊、协作、任务、压缩后继续对话 | 会话及本轮调用 | 保留 · 源码。会话项目派发和当前主库预热已有 | 按请求冻结来源。恢复后重新解析当前项目，历史文字、聊天摘要和候选浏览不得替代授权 |
| 08 | 文件白名单、SSH 文件权限、模型 MCP 与受控工作流工具 | 项目主库与调用角色 | 补齐 · 源码。已有绑定根授权与托管操作范围 | 切主库、迁移会话、撤权时复核同一目标，预览不增写权。已有显式文件授权另计，不能把应用开关等同于操作系统权限 |
| 09 | 关键词搜索、卡片列表、过滤、分页、排序、跨卡链接 | 库和发布版本，筛选条件归窗格 | 保留 · 实测。标准双库搜索正确 | 同一轮结果与精读绑定同版。只在明确需要时缓存搜索结果，键含全部查询条件。禁止无命中就自动查另一个库 |
| 10 | Agent 主动查库、追问与短答引用、无 MCP 兜底 | 本轮、库和正式版本 | 保留 · 源码。Query Skill 已区分发布视图与裸 CLI | UI 可点击引用沿用 library search/read 的版本。裸 search/read 可核对未发布文件，不能伪装成已发布引用 |
| 11 | 分屏预览、在途请求去重、预取和读卡缓存 | 权限等价的库访问与版本 | 补齐 · 实测 R04–R11。独立有效请求互相撤销 | 分库保留上下文、在途表、代次。窗口共用总量限制，前台优先。取消某窗格不影响其他订阅者 |
| 12 | 原会话接收新版引用，旧版引用继续阅读 | 库与正式版本 | 补齐 · 实测。合法新链接会被旧缓存拒绝 | 同根版本不一致先合并一次强制复核。以确认为准，真正的旧版提示重新查询，不自动替换历史结论 |
| 13 | 首次悬停、快速移出、点击固定、关闭、回答重绘 | 窗格与消息 | 补齐 · 实测。SSH 下第一次悬停可能不补开 | 指针还在、同一引用仍在、用户未关闭时补开。按消息及引用恢复锚点，取消优先，不能靠延长定时器 |
| 14 | 完整卡、历史 URI、旧格式链接、复制链接 | 原项目、根、卡、版本和段落 | 补齐 · 受控复现。缺来源时可能选另一项目的同一库 | 消息旁保留来源元数据，URI 保持跨宿主。来源不存在或含糊时提示，不能用全局第一个匹配 |
| 15 | 卡片正文、滚动位置、锚点、返回键与预览大小 | 正文归库，个人界面归窗格或用户 | 保留 · 源码 | 同一份正文可共用，选中状态、滚动和弹窗分别保留。尺寸和主题保持个人偏好 |
| 16 | 全局图、局部图、搜索节点、邻居、预览与全文 | 库和版本，图谱位置归页面 | 保留 · 实测。图谱复用正确正文 | 跨库或发布后重验分页与节点，卡、文档、代码 ID 均受库约束。高亮和布局不跨窗格同步 |
| 17 | 文档与代码回源、下载、图片、原文预览 | 库、来源 ID、内容版本和执行端 | 补齐 · 源码 | 记录原库与请求范围，先核实际权限，再打开相对路径。同名文件、别名、远端路径不做跨库补救 |
| 18 | 段落引用、空锚点与 Markdown 高亮 | 发布内容协议 | 另项 · 边界样本已复现 | 对齐 MCP 与页面的段落计算，单独验收，不能靠更改缓存键修复 |
| 19 | 错误和重试 | 当前动作与目标 | 补齐 · 实测。SSH 离线或目录缺失可误报未绑定 | 解析失败、未绑定、无权限、SSH 不可用、缺目录、无索引与旧版本分开处理，重试仍核原目标 |

定位　[派发](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-projects.js#L234-L267) · [自动授权](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/master/master.js#L566-L575) · [共享状态](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-reading-state.js#L4-L110) · [正文复核](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-workspace.js#L2084-L2174) · [悬停与跳转](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-workspace.js#L2770-L2844) · [历史定位](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-projects.js#L294-L318) · [图谱](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-graph-controller.js#L32-L54) · [查询 Skill](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-skills/skills/hs-knowledge-query/SKILL.md#L22-L51) · [MCP 引用](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-mcp/src/references.js#L38-L50)

## 3　资料、生成和交接

| 编号 | 用户功能 | 应归属 | 判断和依据 | 建议 |
|---|---|---|---|---|
| 20 | 原件树、分类、子分类、空目录增删、外部刷新 | 实际知识根 | 保留 · 源码。分类来自 docs-raw | 变更只通知同库原件树和分类选项。原件数量和正式卡数量分开，空目录不改变正文版本 |
| 21 | 上传选择、临时预览、文件传输、断点及重选 | 原项目、批次和目标库 | 待证 · 源码。临时预览和作业主要通过 tag 判归属 | 先明示目标，校验项目和批次。未传完的文件句柄归页面，切库保留可恢复状态或明确提示需重选 |
| 22 | AI 预检、分类建议、追问、图片缺失、补传与确认 | 原项目的任务 | 补齐 · 源码。同根可共用 tag，恢复按主库去重，存在来源丢失风险 | 列表、确认、补图、恢复和转入库都核原项目与库。跨项目可见性另行授权。单个后台处理器可按库公平调度并保留总限额 |
| 23 | Markdown 和附件归档、重名冲突、版本恢复 | 实际库的原件包 | 保留 · 源码。原件短锁和包校验已有 | 归档后共享正文和图片。对入队快照校验主文档及所需附件，冲突提示重新选，禁止同名覆盖 |
| 24 | 上传记录、待办、完成通知、一键入库 | 任务归原项目，正式原件归库 | 补齐 · 源码。离开页面断开上传上下文并清理通知 | 展示项目和库，点击回原任务。切页面不能导致重定向或误恢复。已保存的同库原件可由另一项目重新发起任务 |
| 25 | 会话总结、确认及保存 agent-notes | 来源会话、草稿和原目标 | 待证 · 源码。启动核对和 Skill 跨轮规则已有 | 保留按钮和 Skill，保存前核对原目标、同名冲突与摘要。原会话仅保留自己的确认 |
| 26 | 源码自分析、创建分析会话、生成文档 | 项目工作区与选定主库 | 补齐 · 源码 | 明确分析哪个工作区、模块和版本。项目代码与登记证据不同时标注适用范围，禁止自动替换正式基线 |
| 27 | Capture 保存后的入库建议、重试和延后启动 | 原稿回执与用户同意 | 待证 · 源码。通用工作流建议缺少原目标和原稿的完整约束 | 不增加总结专用 CLI。知识类建议携带可验证的保存回执或在接受前重新确认原库原件。旧按钮不能向新主库发任务 |

定位　[上传前端](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-upload.js#L152-L185) · [上传后台](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-intake-service.js#L280-L356) · [绑定标签](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-service.js#L87-L92) · [归档实现](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-cli/runtime/governance/contracts/intake.py#L370-L430) · [总结和自分析](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-capture.js#L54-L220) · [跨轮确认](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-skills/skills/hs-knowledge-capture/SKILL.md#L17-L21) · [工作流建议](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/master/worker-events.js#L2839-L2852)

## 4　证据、入库、巡检、协作写入

| 编号 | 用户功能 | 应归属 | 判断和依据 | 建议 |
|---|---|---|---|---|
| 28 | 工具解析 PDF、Office、图片和 OCR、临时阅读材料 | 工具依赖归安装，材料归库和读取任务 | 保留 · 源码 | 原件、解析产物和来源记录留在原根。临时提取按 root、read_id 续期和释放，不能用同名路径跨库复用。解析缓存若复用还需内容摘要与解析参数 |
| 29 | 本地原件、dbox、外部快照和历史证据 | 逻辑来源归库，绝对挂载归执行端 | 待证 · 源码。dbox.local.yml 保存单一机器映射 | 同一执行端只保留现状。多执行端挂载确有差异时按库与端保存映射，变更先复核，不放宽目录和摘要校验 |
| 30 | 代码根、模块、芯片、侧别、文档和代码引用指纹 | 库的正式源码映射 | 保留 · 源码。一个库配置给出一套正式映射 | 卡片、来源登记、图谱、巡检与回源一致。另设工作区对照语义，不把个人代码目录写入共享卡 |
| 31 | 入库 P1 至 P5，新增、修改、删除、恢复、多来源卡 | 库与运行批次 | 保留 · 源码 | 原件选择、规划、草拟、独立复核和发布只在同一根进行。已发布卡与来源登记一起变更，不复制项目专属流程 |
| 32 | 巡检同步、分流、行号漂移、证据变化、复审和收尾 | 库与运行批次 | 保留 · 源码 | 原件线复用 P 流程，代码线仅处理已有证据。同步只按授权的正式源码目标，不对当前聊天工作区做隐式同步 |
| 33 | 只读审计、维护、索引刷新与增量重建 | 库与发布版本 | 保留 · 源码 | 区分查看、重建索引和入库巡检。实际正式版本变化才驱逐对应正文；只读路径审计不宣称语义正确 |
| 34 | 同库并发、跨库并行、排队和状态恢复 | 库负责排他，项目负责任务 | 保留 · 源码。宿主队列与根内写锁已有 | 沿用现有机制。跨宿主保证互斥，不承诺跨机器统一 FIFO。恢复核原端、原根、run_id 和发布状态 |
| 35 | 运行中切主库、切工作区、取消、删除会话和失联 | 项目关系和原任务 | 补齐 · 源码。当前已有部分阻止和恢复 | 启动中、运行中或恢复未决保留原绑定约束。纯排队需撤销或重新确认。其他项目只看获准的占用摘要，不能越权终止 |
| 36 | Git 提交和上传 | 用户手工操作 | 排除 · 不属于三阶段 | 不触发、不扩展自动提交能力，保留编号以免后续重复立项 |
| 37 | 原件落盘、Capture 保存和发布交错 | 库内不同写资源 | 待证 · 源码。原件短锁和工作流锁不同 | 统一受控落盘的原子写规则与锁次序，发布前核输入，保留外部编辑冲突检测 |

定位　[读取租约](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-cli/runtime/governance/contracts/source_read.py#L42-L120) · [外部来源](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-cli/runtime/governance/contracts/source_resources.py#L6-L81) · [配置选择](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-cli/runtime/governance/contracts/workspace_config.py#L128-L175) · [入库模板](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-skills/workflows/hs-knowledge-ingest/workflow.yaml#L17-L19) · [巡检模板](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-skills/workflows/hs-knowledge-lint/workflow.yaml#L17-L19) · [原件锁](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-cli/runtime/governance/contracts/raw_materials.py#L117-L153) · [工作流锁](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-cli/runtime/governance/contracts/workflow.py#L185-L219) · [Git 执行](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-cli/runtime/himate_knowledge/repository.py#L135-L173) · [宿主队列](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-workflow-queue.js#L145-L170) · [切换保护](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-ingest-coordinator.js#L253-L315) · [恢复](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-run-lifecycle.js#L131-L154)

## 5　安装、运行和故障隔离

| 编号 | 用户功能 | 应归属 | 判断和依据 | 建议 |
|---|---|---|---|---|
| 38 | 普通宿主冷启动、启用知识、未配主库、setup 与修复会话 | 宿主开关、安装环境与发起项目 | 保留 · 源码 | 无库或无工具不阻断普通聊天。原项目发起修复，完成只复核受影响库，不替其他项目选库 |
| 39 | 知识环境检查、依赖状态、安装记录和红点 | 安装与库分别检查 | 待证 · 源码。旧安装任务槽为单个，页面可能看到其他目标回执 | 一份工具版本和依赖状态，逐库检查根、配置、可读写、来源和发布。安装回执限定实际安装，通知返回发起项目 |
| 40 | 自动检查、更新、等待空闲、失败隔离、回滚 | 同一工具安装 | 收窄 · 源码。偏好全局、提示按标签、部分忙闲与安装仍全局 | 同安装合并探测与排空，包含所有共享工具的会话和库，不同端独立。更新后相关库逐一重验。无法确认共用情况先保守阻止 |
| 41 | SSH 切换、SMB 路径、盘符和本地 Linux 映射 | 连接、执行账户、实际根 | 待证 · 模拟同主机名、同路径及同版可发生身份碰撞 | 显示路径与原生根分开。执行端替换改变访问代次，不沿用旧连接授权；多路径确认为同一写目标后共用根级互斥 |
| 42 | MCP 进程、模型工具、宿主只读工具、工作流连接 | 实际根、执行目标与授权角色 | 保留 · 源码。通用 MCP 已固定根及调用范围 | 只复用等价角色、端、根和配置的连接。断开一端只恢复所需会话，不把用户选择的最后一库当作默认库 |
| 43 | MCP 健康检查、正文缓存和失效 | 进程、实际根与版本 | 收窄 · 源码。写类操作统一清缓存，健康检查包含祖先配置 | 非发布动作按影响区分原件与卡片。先核实兼容注册，再缩小配置依赖。保留索引文件替换、权限和安装变化的失效保护 |
| 44 | 使用指引、预览尺寸、主题、通知和重试 | 用户偏好与原动作 | 补齐 · 源码 | 偏好可共用，指引高亮和操作归当前界面；通知键和回跳包含对象及任务，不能用当前页面状态替代发起目标 |

定位　[环境入口](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/public/js/knowledge-environment.js#L482-L507) · [更新计划](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-cli-update-service.js#L52-L89) · [排空](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-mcp-service.js#L1249-L1272) · [执行端身份](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-mcp-service.js#L246-L250) · [MCP 连接](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-mcp-service.js#L192-L202) · [根身份](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-mcp/src/cli.js#L99-L129) · [本地缓存](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-mcp/src/cache.js#L69-L106) · [失效名单](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-mcp/src/operations.js#L51) · [写后失效](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-mcp/src/server.js#L287-L305)

## 6　统计、上报与可选反馈

| 编号 | 用户功能 | 应归属 | 判断和依据 | 建议 |
|---|---|---|---|---|
| 45 | 搜索、空查、阅读、引用、排行和趋势 | 账户内实际根与事件 | 保留 · 实测。工具计数隔离正常 | 预取不刷量，使用实际命中的根。项目归因按需附加，不按共享项目数复制计数。模型真实阅读和页面阅读分开 |
| 46 | 引用完成时记账、离线待发、确认回执和缺口 | 原事件所属根和执行环境 | 补齐 · 源码。事件和 ACK 已按根，待发检查全局、遍历当前主库 | 有待发的授权根单独重试。失去授权保留并暂停，恢复原目标后再发。单根故障隔离，全局数据库故障另报 |
| 47 | 每日上报、接收器、团队看板及发布策略 | 账户调度、逐根配置、逻辑业务库归集 | 保留 · 源码 | 一个账户下共享定时任务，副本独立记账。团队以明确业务库与环境合并，快照保留原发送源身份。凭据不进业务库 |
| 48 | 问答反馈、看板查看和重试 | 原回答及实际引用来源 | 另项 · 草稿功能，未算入 main 现有能力 | 保留原消息和当时使用的库。切库后不按当前页面重新归因。草稿恢复时用同一规则，不要求先合入 |

定位　[宿主事件账本](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-usage-service.js#L79-L92) · [待发检查](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-usage-service.js#L235-L270) · [后台同步](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-usage-sync.js#L18-L50) · [主库遍历](https://github.com/xmkid/OpenFlow/blob/a814420a901d167c9bae2039156ec46d1648699a/src/services/knowledge-projects.js#L212-L221) · [CLI 统计](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage.py#L24-L45) · [上报策略](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-cli/runtime/himate_knowledge/usage_deployment.py#L96-L108) · [接收端](https://github.com/Robin-hhc/FactumCore/blob/fca2496448c31f7a8c85315f6e32269c56b834ad/himate/himate-tools/knowledge-collector/himate_knowledge_collector/server.py#L82-L90)

## 阅读证据

[第一阶段验收索引](cases.md)包含缓存、知识卡引用和项目路由的原始用例编号。报告按开发指南保存，文档不依赖本机证据路径。

不同报告存在重叠场景，不对总数相加。代码链接固定在审计提交。这里的分组服务于架构评审，不等于 48 个产品缺陷或 48 个独立开发任务。
