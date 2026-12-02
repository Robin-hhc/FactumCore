# 连续阅读缓存证据包

此目录是脱敏、小体积证据归档。主报告为 [OPENFLOW_READING_CACHE.md](../../OPENFLOW_READING_CACHE.md)。**已完成所列范围的验收归档**：434663df 的十五次性能实验、e4fbf6db 的恢复场景，以及 068ee75e 的换库/窄屏/SSH 恢复/本机回归分开记录。结果不外推到未测试的范围；真实退出摘要与收尾回执已归档。

运行 `python docs/performance/2026-12-02-reading-cache/rebuild.py`，即可离线验证归档文件的 SHA256/长度，分别重算 initial/latest 样本的 n/min/median/max、机制断言数量、API 状态分布。每侧仅 15 次观测、5 轮，描述这些样本，不外推生产分位数。不访问网络，不启动宿主，不依赖原临时目录。`--output <文件>` 可保存重算结果。

| 文件 | 范围与边界 |
|---|---|
| `initial-ui-samples.json` | 原文件逐字节保留。旧基线 53cabcda 与旧候选的页面样本，**不是 latest**；候选启动引用为 85a05611，但该 JSON 未固定实际测量树的完整身份。 |
| `latest-ui-samples.json` | 原文件逐字节保留。8ce62c6f / 434663df 的核心页面样本，和 initial 分开；quiet-window 与安全范围以其记录为准。 |
| `latest-*-trace-window.jsonl.gz` | 两侧固定 120 秒窗口的脱敏 trace 行。按操作开始选取；开始前已在途者另列 carry-in，不截摊其字节。gzip 只为减小体积，Python 标准库可离线重算。 |
| `latest-trace-windows.json` | 精确 epoch 边界、来源快照摘要、选行规则及各层字节语义。主表只算 knowledge HTTP，其他宿主轮询/资源加载为旁证。 |
| `latest-api-ssh-reload.json` | 434663df 宿主四次实际 API 调用；同 binding/revision 下 cache identity 改变。不能替代既有 iframe 的身份恢复页面验收。 |
| `process-lifetime-counters.json` | 已取得的真实进程退出计数。与 120 秒窗口成本分开；仅当生命周期覆盖该窗口时，以真实零计数说明窗口内也为零，缺少退出摘要的一侧保留 pending。 |
| `recovery-ui-e4fbf6db.json` | e4 阶段实际页面的五次热路径冒烟和外部 SSH 重载恢复；原样保留六项 pending。不能把这五次冒烟归给后续新提交或合并进 434 的十五次性能实验。 |
| `final-safety-ui.json` | root 根据实际页面观察编写的完整场景记录，逐场景固定 e4/068 来源提交；pending 为空、范围完成。保留工具失败与未测试边界。 |
| `final-served-bytes.json` | 068 workspace 资源的 HTTP 200/SHA256 回执；归档时另算当前检出原始字节摘要，与 served digest 一致。 |
| `scoped-api-receipts.json` | SSH 重载、发布版本/原件摘要变更、A/B 绑定、SSH 暂停恢复和本机切换恢复的脱敏 API 回执；不含提交的设置、路径或认证材料。 |
| `local-phase-split.json` | 用切换回执 `startedAt`/`finishedAt` 划分真实本机知识 CLI 的 0/5/6/0 次启动，附脱敏的 11 条原始完成记录。文件名中的 epoch 是完成时刻，不作开始边界。 |
| `shutdown-summary.json` | 本轮两个宿主正常停止、14 个所属进程收敛为 0，未触碰原演示端口。保留状态/夹具/报告，没有把停止进程说成删除数据。 |
| `mechanism-results.json` | 历史：22 套/598 通过/4 跳过，434 的 27 套/653 通过/4 跳过，e4 delta 的 6 套/284 通过，068 delta 的 6 套/287 通过。最终 068 受影响组复跑为 27 套/660 通过/4 跳过。各组有重叠，不相加，不称整个仓库完整测试。保留所有跳过名称，不能替代真实 SSH/页面验收。 |
| `initial-api-smoke.json` | 旧宿主 48 次真实 API 调用，其中 43 个 HTTP 200，另有预期的 400/403/404/409。旧阶段 SSH health 尚未升级；这不是 latest 宿主验收。 |
| `initial-mcp-read.json` | 初始 MCP 读取回执，保留卡 ID、revision、正文摘要、段落数及耗时；不归档正文或链接身份参数。 |
| `environment-summary.json` | 保留执行方式、版本、依赖状态、语料数量/摘要及 `needs_cli`/`COMMAND_PATH_CONFLICT`。删除机器位置、认证和配置引用。 |
| `safety-fixture-summary.json` | 小库初始冻结版本；卡/文档 ID 与摘要、计数及长卡大小。未复制原件、配置、源码或来源登记内容。 |
| `preparation-and-exclusions.json` | 准备步骤与计时分开；保留错误点击、导出中断、观察失败及尚未验收范围。 |
| `manifest.json` | 归档摘要、原始来源摘要、脱敏方式及代码引用。摘要可验证文件一致性，不证明来源作者身份。 |

`methods/ui-observer-v3.js` 和 `ui-observer-v4.js` 均来自本轮诊断脚本，端口/tag 为占位符。v3 会加入诊断导出按钮，点击后合成下载动作；该动作不属于产品时延样本。v4 移除了下载按钮，保留隐藏指标节点、pending 属性和被动监听/fetch 透传。两者都不是产品资产。双 rAF 只代表绘制机会，不能解释为像素呈现或正式 INP。

`methods/check-observer.cjs` 是 v4 隔离机制检查，fetch 为测试替身，不联网。归档版将原机器依赖路径改为 `require('jsdom')`，并改为示例 loopback 端口和归档文件名；原摘要留在 manifest。运行它需要已登记的 jsdom 依赖，Python 重算不需要 Node 依赖。

完整 HTTP/SSH/SMB trace、完整设置、启动配置、私钥路径、认证材料和大语料不进入本目录。语料总摘要来自冻结 manifest；这里只有摘要，不能据此重新生成或逐字节核验整个语料。initial 与 latest 不能合并计算。`latest-ui-samples.json` 固定到性能候选 SHA，更新记录后需同步更新 manifest 中的摘要。目录 `.gitattributes` 固定 `-text`，避免跨平台 checkout 改变证据原始字节；`cr-at-eol` 仅让空白检查接受原始 CRLF，不改写字节。

trace 中 HTTP 为响应正文 bytes，不含头/TLS；SSH stdout/stderr 与 MCP 文本 bytes 属于不同层，不能相加当作网络流量。SMB 为网络路径上的 fs 操作数，不是 SMB 包/字节；SFTP 是传输 hook 的文件 payload。无 transfer/local-cli 流仅说明对应 hook 没有已记录完成，不能外推为系统/NIC 完全无活动。两侧全宿主都有 143 次非 knowledge 插件接口 503；这与 iframe observer errors、knowledge 接口成功率分开记录。

退出摘要另证实两侧性能宿主的整个生命周期 `localCliStarts=0`、`transfer=0`，覆盖各自 120 秒窗口。恢复宿主的生命周期包含刻意切换到本机执行的阶段，真实 `localCliStarts=11`、`transfer=5`；不能称它为纯 SSH 零本机执行实验。其本机 CLI 启动依次为切换前 0、切换准备期间 5、本机页面阶段 6、恢复期间及之后 0。

SMB 失败按实际 `operation + errorCode` 分组；不能把 `ENOENT` 的缺失路径探测称为权限失败。原 instrumentation 未记录完整路径，因此本归档也不凭该计数推断具体探测对象。

两侧宿主预热程度不同：本窗口 baseline 有 5 次远端 knowledge read，candidate 的 5 次页面读取均使用已热宿主缓存。因此本轮比较的是已发布正文的连续阅读，不做冷 CLI 首读或完全相同后端冷状态的归因。

真实页面验证了 30 张卡回读与 300k 长正文；4MiB 精确预算另由机制测试支持，没有以该页面试验声称进程堆内存/GC 验收。SSH 不可用使用本轮宿主开关模拟，未做物理断网或真实 ACL 撤销；未执行本轮模型回答或入库治理质量验证，也未扩大图谱原有容量限制。
