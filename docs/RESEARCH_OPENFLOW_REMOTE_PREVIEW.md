# OpenFlow 远端浏览优化：成熟实现与适配建议

整体访问架构及SSH延迟解决路线见[高延迟SSH下的知识库访问调研](RESEARCH_SSH_KNOWLEDGE_ACCESS.md)。本文只保留引用、图谱和预览的局部实现参考。

调研日期：2026-12-02。范围限于聊天引用缓存、图谱加载与传输、来源预览，承接[本机与 SSH MCP／Samba 性能报告](PERFORMANCE_10K_LOCAL_VS_SSH.md)。本轮查阅官方文档和上游源码，没有运行新的性能实验，也没有修改产品。

本地核对版本：FactumCore 624563ff36c291135f4df60ad2ec934cd9bcbea1；OpenFlow 9363f0b283e37d798bae75efbf59df1399b3e31c。外部 main／master／current／latest 链接反映访问时资料，不代表本项目安装了这些组件或验证了它们的性能。

## 结论与建议顺序

三类问题都有可借鉴的成熟实现，但处理方式不同：

| 场景 | 最贴近的成熟实现 | 建议借鉴 | 主要改动范围 |
| --- | --- | --- | --- |
| 聊天引用、预取、开卡 | Outline 知识库的文档 store | 已完成结果复用、同 key 的进行中请求合并、统一刷新与失效 | OpenFlow 前端与发布状态管理 |
| 大图浏览 | Neo4j Bloom、Linkurious | 小范围探索、有限邻域展开、全库搜索与画布搜索分离 | 先 OpenFlow 缓存；交互调整涉及 CLI panel 和前端 |
| 远端证据预览 | Sourcegraph、GitHub 文件 API | 指定版本／范围读取，正文与版本元数据同返，小结果内联 | CLI 来源读取、OpenFlow 适配及现有 SSH 小结果通道 |

建议先完成不改变图谱探索方式的结果复用和来源预览改造，再单独设计“小图起步＋全库查找＋邻域展开”。剩余大结果如仍受 SFTP 主导，再对传输策略做单变量实验。以下外部行为都有直接来源；具体改法和优先级是结合本项目的工程判断，不是已验证的收益。

## 1. 聊天引用：预取和打开使用同一份结果

### 已核实的成熟实现

Outline 是实际知识库产品。其 Store.fetch 先查本地模型，存在且未要求 force 时直接返回；缺失请求通过 KeyedCoalescedFetch 按 ID 合并。请求成功会保存数据及 policies，授权或找不到错误会触发本地 remove 流程；部分模型会标记删除并清除关联权限，而非立即从 Map 驱逐。DocumentsStore.prefetchDocument 同样进入文档 store，而不是维护一份只能预取、打开时无法复用的独立结果。[Store.fetch 源码，读取时约445–490行](https://github.com/outline/outline/blob/main/app/stores/base/Store.ts#L445)；[prefetchDocument 源码，读取时约513–529行](https://github.com/outline/outline/blob/main/app/stores/DocumentsStore.ts#L513)。本轮没有追完其所有实时授权失效路径，不能把本地命中当作每次重新授权。

Wikipedia Popups 的官方历史决策采用浏览器 HTTP 缓存；页面预览使用摘要接口，当前网关包含 fetch 路径。这是另一条成熟路线，但公开百科的接口条件与私有、带执行目标校验的知识库不同。[官方架构决策任务，2017年](https://phabricator.wikimedia.org/T167093)；[官方扩展说明](https://www.mediawiki.org/wiki/Extension:Popups)；[当前预览网关源码](https://github.com/wikimedia/mediawiki-extensions-Popups/blob/master/src/gateway/page.js)。

TanStack Query 分开管理结果新鲜期和不活跃结果回收期；SWR 明确要求把影响数据身份的授权上下文纳入缓存 key，否则可能命中其他上下文的结果。它们支持缓存生命周期的设计，不意味着需要为此更换本项目页面框架。[TanStack 生命周期](https://tanstack.com/query/latest/docs/framework/react/guides/important-defaults)；[SWR 复合 key](https://swr.vercel.app/docs/arguments)。

### 我们当前的差距

工作台 readCard 保留最多24个读取结果；聊天引用的 readVersionedCard 只合并进行中请求，完成后删除。宿主命中卡缓存仍会确认发布状态，SSH 情况要访问远端。因此，“已经预取”目前不等于“打开时无需网络”。已有实测中，聊天引用重复打开仍约1秒，而工作台返回已读卡约2毫秒。[OpenFlow 前端源码](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/public/js/knowledge-workspace.js#L1018)；[宿主版本检查](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L1221)；[既有测量](PERFORMANCE_10K_LOCAL_VS_SSH.md#4-页面与聊天引用)。

### 建议适配

- 让预取、聊天弹窗、工作台开卡共享读取入口；分别管理已完成结果、进行中请求和新鲜度。
- 至少按绑定、执行目标／SSH generation、发布 revision、card ID 隔离；存在不同授权上下文时也纳入隔离。缓存同时设数量和字节上限，失败可重试，旧目标的迟到响应不得写回新上下文。
- 应用内换库、连接配置变更、入库／治理发布及强制刷新走统一失效；外部 Git／CLI 更新仍需要通知或检查发现。
- 最新发布版本确认可以合并和集中处理；要求确认当前版本的操作仍须等待验证。不能通过永久保留 Promise 隐式跳过现有版本和目标校验。

缓存的是“某个明确版本的内容”，还是“远端此刻最新内容”，需要在实现前写清。若要求每次都证实远端最新，仍有网络确认成本；若按明确版本快照浏览，可以更充分复用该快照，但不能冒称已经确认最新。

HTTP ETag／304 只是在验证后省去正文；它本身仍有请求往返。真正不会改变的版本化资源才适合不可变缓存策略，不能仅因为请求携带 revision，就把当前版本接口直接标为 immutable。[RFC 9110 条件请求](https://www.rfc-editor.org/rfc/rfc9110.html#name-if-none-match)；[RFC 8246 版本化资源](https://www.rfc-editor.org/rfc/rfc8246.html#section-1)。

## 2. 图谱：减少重复传输，再减少首次必须装载的范围

### 已核实的成熟实现

Neo4j Bloom 的 Scene 展示搜索或探索得到的部分图；选择节点后可展开相邻节点，并按关系类型、方向、邻居类型和数量限制继续探索。[Scene 概览](https://neo4j.com/docs/bloom-user-guide/current/bloom-visual-tour/bloom-overview/)；[邻域展开](https://neo4j.com/docs/bloom-user-guide/current/bloom-visual-tour/bloom-scene-interactions/#_expand_nodes)。

Linkurious 明确区分 ALL 全库搜索与 LOCAL 当前画布搜索；选中搜索结果可将节点加入画布。其 Selective Expand 可筛选邻居类别、边类型和返回数量。[搜索说明](https://doc.linkurious.com/user-manual/latest/search-nodes/)；[展开说明](https://doc.linkurious.com/user-manual/latest/expand/)。这保证了“当前没画出来”不等于“全库找不到”。

Graphistry SDK 通过内容匹配复用已上传数据，避免再次上传。这是版本／内容不变时复用结果的实例，但它是 SDK 上传缓存，不能直接当作浏览器发布版本缓存协议。[官方上传缓存源码](https://github.com/graphistry/pygraphistry/blob/master/graphistry/ArrowFileUploader.py)。

### 我们当前可复用的基础

现有 panel 已有按节点类型、cursor、limit 查询邻域的接口；节点字段本身已较精简，不应假设图响应包含完整卡正文。现有全局图按 ID 排序截断，万卡样例返回4000个卡节点，未包含文档／代码节点；所以当前画布也不等于完整库。相关代码见 [panel 图查询](../himate/himate-tools/runtime/governance/contracts/panel.py#L563)，数据边界见[既有图谱报告](PERFORMANCE_10K_LOCAL_VS_SSH.md#5-图谱覆盖限制)。

### 建议分成两笔

第一笔保留现有交互：按绑定、执行目标、发布 revision 和完整查询参数缓存全局图及邻域结果；返回已浏览图谱时保留数据、选择和坐标。同 revision 的刷新不必丢弃正式图结果，但原件目录仍需独立检查变化。缓存首次未命中仍会下载，不能用它承诺首次大图提速。

第二笔调整探索方式：首次呈现有代表性的卡片、文档、代码关联小图，并显示全库数量、已加载量和未加载状态；搜索走完整节点索引，选中结果再加载有限邻域。高连接度文档也必须分页展开。现有邻域接口可以复用，全库节点查找与初始取样需要补充契约。无需由此更换 SQLite 或 force-graph。

这一步会改变用户初始看到的图，不能把它混作透明的传输优化；具体初始范围和交互应单独对齐。

### 剩余大结果如何处理

既有代表请求中约1.12MB原始JSON触发了SFTP，下载占10.72秒。当前 ssh2 对应版本的官方接口已有并行读取 fastGet，和 createReadStream 是不同读取路径；可以与合理缓冲或应用层压缩分别比较，但没有证据支持直接照搬默认并发参数。[ssh2 v1.17.0 官方接口](https://github.com/mscdex/ssh2/blob/v1.17.0/SFTP.md#sftp-methods)；[当前 OpenFlow 内联／SFTP 分流](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-ssh.js#L128)。

HTTP 压缩作用于 Windows 宿主到浏览器这一段，不能消掉之前 Linux 到 Windows 的 SFTP 下载。传输实验应针对实际瓶颈所在段，并保留输出上限、完整性、超时、私有临时文件和失败清理；如压缩，还需同时限制压缩后和解压后大小。

## 3. 来源预览：同次执行返回所需内容及版本

### 已核实的成熟实现

Sourcegraph 的 read_file 读取接口支持 repo、path、startLine、endLine 和 revision，返回带行号的内容。大文件默认截断并提示，也可按范围读取；仓库权限仍生效。它证明了按版本／范围提供证据预览的产品接口形态，不能据此反推其内部实际网络调用次数。[Sourcegraph 官方 MCP 文档](https://sourcegraph.com/docs/api/mcp#file--repository-operations)。

GitHub Contents API 一次响应返回小文件正文以及 size、sha 等元数据；较大文件使用 raw 读取方式，另有按 blob ID 寻址的接口。Contents 没有行范围参数，不能把网页行号链接当成服务端片段读取；Git blob ID 也不能直接替代我们的原字节 SHA256。[Contents API](https://docs.github.com/en/rest/repos/contents#get-repository-content)；[Git Blob API](https://docs.github.com/en/rest/git/blobs#get-a-blob)。

### 建议适配

当前流程为来源解析、远端路径／大小检查、SFTP读取，182字节代码也有约5秒固定成本。建议在现有来源解析之上提供明确的预览能力，让一次远端执行完成解析、校验和读取，直接返回短片段、实际范围、原字节hash、编码及截断标记。短结果复用现有SSH小结果通道；大原件、二进制与完整下载继续保留文件传输路径。[当前来源下载逻辑](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L1352)。

CLI 负责确定性解析、路径／权限／大小校验及读取，OpenFlow负责交互和缓存；无需AI或新Skill参与每次预览。现有 source extract 是文档转换能力，拒绝代码来源，不能直接把它当成代码范围预览。[当前 CLI 实现](../himate/himate-tools/runtime/governance/contracts/library.py#L250)。

需要保留以下内容语义：

- 精确commit／hash定位的冻结来源，可按目标、来源、精确版本、范围和展示选项复用。
- 当前工作区可能有未提交修改，知识卡发布revision不证明它没变；复用必须依据来源自身版本及变更检测，强制刷新能生效。
- 返回的hash与片段必须对应一致内容；检查后替换、读取中改写、换SSH目标等都不能混用。
- 范围读取降低返回量，但准确全文件hash仍可能要求远端读完整文件；不能承诺只读几行就完成整文件校验。
- 限额按序列化后字节数计算，并明确截断；预览上限不是入库源文档的大小上限。

## 4. 后续实施与验收边界

| 阶段 | 建议内容 | 应验证的结果 |
| --- | --- | --- |
| A | 统一卡结果入口；正式图结果有限缓存；短来源预览同返内容与版本 | 预取后开卡和重复开图减少重复读取；短预览不走SFTP；同输入内容一致 |
| B | 初始代表性小图、全库找节点、有限邻域分页 | 画布外节点仍可找到；三类节点不因排序整体消失；高连接节点可继续加载 |
| C | 必须传输的大结果分别比较读取策略／压缩 | 相同字节与hash交替多轮测量，分开报告各段耗时和错误；保持现有安全边界 |

每个阶段均要覆盖换库同ID、SSH generation变化、发布新revision、外部源码修改、删除、强制刷新、失败重试、迟到响应和缓存回收。来源增加长行、CRLF、多字节、非UTF-8、二进制及读取中修改；图谱增加分页完整性和节点／边版本一致性。

验收仍使用同一份冻结语料、相同参数和真实 Windows→SSH MCP／Samba 拓扑。分别记录首次、重复、新版本首次，以及HTTP／SSH／SFTP次数和传输字节；不要仅以界面变快或单元测试数量证明优化成功。

本轮只完成资料调研与适配分析。上述机制没有在本项目实施，也没有新增提速结果；原性能样本及其限制仍以原报告为准。
