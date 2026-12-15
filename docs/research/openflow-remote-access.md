# OpenFlow 远端访问与预览

2026-12-02 的研究基线为 FactumCore `624563ff`、OpenFlow `9363f0b2`。本次研究只分析已有采样和上游实现。后续实测分别见[万卡对照](../performance/knowledge-10k.md)和[阅读缓存报告](../performance/reading-cache.md)。

归档于 `76f4cb87`　[高延迟 SSH 下的知识库访问：整体架构调研](https://github.com/Robin-hhc/FactumCore/blob/76f4cb8730967c159be0fafefa834a36151d0264/docs/RESEARCH_SSH_KNOWLEDGE_ACCESS.md) · [OpenFlow 远端浏览优化：成熟实现与适配建议](https://github.com/Robin-hhc/FactumCore/blob/76f4cb8730967c159be0fafefa834a36151d0264/docs/RESEARCH_OPENFLOW_REMOTE_PREVIEW.md)

**当时的选择是先让读过的内容可以立即重开。** 在已有部署中，复用同版本正文、合并请求、保留页面状态，能直接针对来回查证的等待。全新搜索、第一次下载和图谱首次加载仍需单独定位。下列收益和验收目标均为研究时的假设。

## 实测里时间花在哪里

当时 Windows 宿主用 Samba 核对目录映射，经 SSH MCP 在 Linux 启动 CLI，访问执行端本地的知识索引和原件。小结果内联返回，大结果或原件另经 SFTP 传输。MCP 子进程与 SSH 连接已复用，正式采样未发现连接池排队。实现见[发布视图](https://github.com/Robin-hhc/FactumCore/blob/624563ff36c291135f4df60ad2ec934cd9bcbea1/himate/himate-tools/runtime/governance/contracts/panel.py#L85)、[读取接口](https://github.com/Robin-hhc/FactumCore/blob/624563ff36c291135f4df60ad2ec934cd9bcbea1/himate/himate-tools/runtime/governance/contracts/panel.py#L628)与 [当前宿主目标解析](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L815)。

| 代表请求 | 总耗时 | 同一次请求里的成本 |
|---|---:|---|
| 概览 | 3.27 秒 | SMB 检查约 0.81 秒，远端执行封装约 2.46 秒 |
| 宿主命中卡片缓存 | 0.73 秒 | SMB 检查约 0.46 秒，远端版本确认约 0.27 秒 |
| 全局图 | 13.81 秒 | 约 1.12 MB 原始 JSON 触发 SFTP，下载约 10.72 秒 |
| 182 字节的代码片段 | 约 5 秒 | 来源解析、路径和大小检查、SFTP 读取构成多次往返 |

表中数字来自选定请求，不能用作各阶段的独立中位数。尤其要区分浏览器已持有正文和宿主命中缓存。前者可以就地渲染，后者仍可能需要跨网确认版本。

## 执行路由的选择

| 候选 | 在哪里完成读取 | 需要单独验证的代价 |
|---|---|---|
| 保留 Windows 宿主，合并请求 | 将一次操作的检查和读取放到同一批远端请求，先优化可预期的重复访问 | 首次启动、目录检查和大结果传输仍会发生 |
| 会话级远端读取服务 | Linux 后端持有读取上下文，Windows 发业务请求 | 进程生命周期、权限复核、断线恢复和协议兼容 |
| Windows 只读镜像 | 同步完整发布视图，读卡走本地，写入和工作区原件仍走 Linux | 首次同步、更新与删除、版本切换及回退。需要一致快照，直接复制活动数据库有风险 |
| 宿主随知识根部署到 Linux | Windows 只在浏览器访问远端页面 | 重新核对访问控制、会话、模型、工具和文件选择是否符合原工作方式 |

VS Code、JetBrains 让与工作区有关的计算靠近文件。Sourcegraph 和 Wiki.js 可供研究服务端同步，Joplin 适合对照离线副本，rclone 则分别处理目录、属性和文件缓存。上游资料见 [VS Code Remote SSH](https://code.visualstudio.com/docs/remote/ssh#_common-questions) · [工作区扩展架构](https://code.visualstudio.com/api/advanced-topics/remote-extensions#architecture-and-extension-kinds) · [JetBrains Split Mode](https://plugins.jetbrains.com/docs/intellij/split-mode-and-remote-development.html) · [Sourcegraph整体架构与仓库同步](https://sourcegraph.com/docs/admin/architecture#repository-syncing) · [Wiki.js Git存储与定期同步](https://docs.requarks.io/s/en/storage/git) · [Joplin应用架构](https://joplinapp.org/help/dev/spec/architecture/) · [同步过程](https://joplinapp.org/help/dev/spec/sync/) · [rclone目录缓存](https://rclone.org/commands/rclone_mount/#vfs-directory-cache) · [属性缓存](https://rclone.org/commands/rclone_mount/#attribute-caching) · [文件缓存](https://rclone.org/commands/rclone_mount/#vfs-file-caching)。

数据复制与传输的可选机制见 [固定版本MCP传输规范](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) · [官方远端复制](https://sqlite.org/rsync.html) · [Backup API](https://sqlite.org/backup.html) · [DVC fetch](https://doc.dvc.org/command-reference/fetch) · [缓存结构](https://doc.dvc.org/user-guide/project-structure/internal-files#structure-of-the-cache-directory) · [SMB小文件说明](https://learn.microsoft.com/en-us/troubleshoot/windows-server/networking/slow-smb-file-transfer#slow-transfer-when-using-small-files) · [SFTP手册](https://man.openbsd.org/sftp.1#R)。这些材料提供实现依据，没有给出本项目的提速比例。

## 缓存和预取

当时工作台可保留 24 个读卡结果，聊天引用只合并进行中的请求。引用重复打开仍约 1 秒，工作台返回已读卡约 2 毫秒。对应实现见 [OpenFlow 前端源码](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/public/js/knowledge-workspace.js#L1018) · [宿主版本检查](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L1221)。

- 引用、关联卡、搜索结果和预取优先复用同一份已完成正文，段落定位由前端完成。缓存按知识库绑定、执行目标、连接代次、授权、发布版本和卡片 ID 隔离，同时限制条数和字节数。
- 保留搜索条件、页码、滚动和选中项，迟到的旧响应不得覆盖新结果。同一请求合并，失败允许重试。可见回答先取两张、最多五张是当时引用预取的参数，列表需另按可见性和实际命中率调整。
- 点击优先于尚未执行的后台任务。换绑、连接变化、发布或强制刷新触发失效，外部 Git 或 CLI 更新仍须探测。读特定快照能复用正文，承诺“远端最新”还需确认新鲜度。条件请求也有一次网络往返。

参考实现包括 Outline 的文档存储、MediaWiki 的页面预览、TanStack 与 SWR 的缓存键。见 [Store.fetch 源码，读取时约445–490行](https://github.com/outline/outline/blob/main/app/stores/base/Store.ts#L445) · [prefetchDocument 源码，读取时约513–529行](https://github.com/outline/outline/blob/main/app/stores/DocumentsStore.ts#L513) · [官方架构决策任务，2017年](https://phabricator.wikimedia.org/T167093) · [官方扩展说明](https://www.mediawiki.org/wiki/Extension:Popups) · [当前预览网关源码](https://github.com/wikimedia/mediawiki-extensions-Popups/blob/master/src/gateway/page.js) · [TanStack 生命周期](https://tanstack.com/query/latest/docs/framework/react/guides/important-defaults) · [SWR 复合 key](https://swr.vercel.app/docs/arguments) · [TanStack官方预取指南](https://tanstack.com/query/latest/docs/framework/react/guides/prefetching) · [RFC 9110 条件请求](https://www.rfc-editor.org/rfc/rfc9110.html#name-if-none-match) · [RFC 8246 版本化资源](https://www.rfc-editor.org/rfc/rfc8246.html#section-1)。

## 来源预览

建议由一次远端执行完成来源解析、权限与大小校验、范围读取。短片段内联返回，并携带对应的原字节摘要、实际范围、编码和截断标记。大原件、二进制和完整下载保留单独的文件传输。研究时的 [source extract](https://github.com/Robin-hhc/FactumCore/blob/624563ff36c291135f4df60ad2ec934cd9bcbea1/himate/himate-tools/runtime/governance/contracts/library.py#L250) 仅做文档转换，拒绝代码来源。

冻结来源可按版本和范围复用。工作区源码还可能有未提交修改，卡片发布版本无法代表源码新鲜度。读取中发生替换时应确保返回的内容与摘要一致。准确计算整个文件的摘要可能仍需读取全文。预览限额按序列化后的字节计算，与可入库文档大小分开。

范围和版本的返回方式参考 [Sourcegraph 官方 MCP 文档](https://sourcegraph.com/docs/api/mcp#file--repository-operations) · [Contents API](https://docs.github.com/en/rest/repos/contents#get-repository-content) · [Git Blob API](https://docs.github.com/en/rest/git/blobs#get-a-blob)。基线实现见 [当前来源下载逻辑](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-service.js#L1352)。

## 图谱

当时万卡样例按 ID 截断，返回的 4,000 个节点全是卡片，未包含文档和代码。全库检索需保持原有语义。先复用已经加载的节点和画布状态，再单独评估是否改变首屏范围，按需补充邻域。现有[图查询](https://github.com/Robin-hhc/FactumCore/blob/624563ff36c291135f4df60ad2ec934cd9bcbea1/himate/himate-tools/runtime/governance/contracts/panel.py#L563)已有类型、游标和数量参数。Neo4j Bloom 和 Linkurious 区分当前画布与完整图库，Graphistry 用内容匹配复用已上传的数据。见 [Scene 概览](https://neo4j.com/docs/bloom-user-guide/current/bloom-visual-tour/bloom-overview/) · [邻域展开](https://neo4j.com/docs/bloom-user-guide/current/bloom-visual-tour/bloom-scene-interactions/#_expand_nodes) · [搜索说明](https://doc.linkurious.com/user-manual/latest/search-nodes/) · [展开说明](https://doc.linkurious.com/user-manual/latest/expand/) · [官方上传缓存源码](https://github.com/graphistry/pygraphistry/blob/master/graphistry/ArrowFileUploader.py)。

大结果应在 Linux 到 Windows 这一段比较流式读取、并发和压缩。仅压缩宿主到浏览器的 HTTP 响应无法缩短之前的 SFTP 下载。实验需保留完整性校验、超时、临时文件清理及压缩前后的大小上限。见 [ssh2 v1.17.0 官方接口](https://github.com/mscdex/ssh2/blob/v1.17.0/SFTP.md#sftp-methods) · [当前 OpenFlow 内联／SFTP 分流](https://github.com/xmkid/OpenFlow/blob/9363f0b283e37d798bae75efbf59df1399b3e31c/src/services/knowledge-ssh.js#L128)。

## 怎样复测

1. 依次打开回答引用 A、B、A，再切换同一卡的引用段落。搜索后打开前几张卡，查看关联卡和证据，返回列表。图谱选择节点、打开预览、返回画布。
2. 分别记录冷读、预取未完成、预取命中和已读重开的表现。统计跨网次数、传输字节、首次反馈和正文可读时间。普通卡缓存命中后 200 毫秒内可读是当时拟定目标。[INP优化指南](https://web.dev/articles/optimize-inp)衡量下一次绘制，不直接代表正文已可读。
3. 复测外部发布、未提交源码变化、同 ID 换绑、权限变化、重连和断网恢复。切换候选架构时，加测首次同步、小批更新、删除、全量重建、失败回退及工具调用。
