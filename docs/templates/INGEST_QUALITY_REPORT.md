# 入库流程质量验收报告：<run-id>

> 流程见[入库质量验收](../INGEST_QUALITY.md)。复制到本轮报告根后，将指南链接改为冻结开发仓中的实际位置。结果默认 NOT_RUN，不因工作流完成而预填 PASS。

## 结论与范围

- 触发、负责人、时间、suite/case 版本：
- 本轮选取用例及理由；未选项和未验证范围：
- 首轮结果、自然返工、人工恢复后结果分别：
- 六维独立结论：`workflow` / `facts_scope` / `evidence` / `organization_migration` / `protection_publication` / `query_citations`：
- 稳定性套件 run/report 及覆盖项（如有）：
- 未解决质量缺口、剩余待办和发布影响：

状态：PASS / FAIL / DEFERRED / BLOCKED / NOT_RUN / EXEMPT。缺证据和未审阅不计通过；安全暂缓与任务未完成分别记录。

## 冻结版本与实际执行端

| 项目 | 值及证据 |
|---|---|
| FactumCore main/test、候选 SHA、未发表差异 | |
| CLI 版本、实际入口、包 SHA、能力包/Skill/Workflow/发行锁摘要 | |
| OpenFlow main/集成 SHA、PR head/base/状态/依赖（如使用） | |
| Python/Node/依赖锁、复用资源、实际执行账户和宿主 | |
| 模型、harness/CLI、作者/reviewer/native session/turn 对应 | 记录认证类型，不含凭据 |
| 应用/安装/会话冷启动范围、doctor/环境检查 | 不执行的范围明确标记 |
| 真实页面/API/CLI/SSH/Samba 的实际覆盖 | 不互相替代 |
| 知识根/代码根/工作区、runRoot/reportRoot、owner | |
| 冻结时间、冻结清单、正常请求/判据 hash | 均早于首个模型业务执行 |

## 输入与期望预审

| case/entry/round（首轮为 base） | 原件/附件/代码/初始卡的来源、SHA及范围 | 人工 seed 或真实自然产物 | 普通请求证据 | 允许结果与保护范围 |
|---|---|---|---|---|

- direct/l2 是否来自同一未运行 seed；同源比较证据：
- 人工历史登记的范围，未冒充本轮 P5 的说明：
- 预期事实、源码符号/文档定位、主题角色、旧入口/锚点：
- 允许修改卡、入链 carrier、保护卡及原件/源码不变要求：
- 有歧义的组卡边界、允许单卡/分卡的理由：
- 输入预审者、预审结论、oracle 置于模型工作区外的证据：
- 判据修订（如有）：原版本/原结果不覆盖，修订原因及后续版本：
- 再进入（如有）：首轮真实 final/after 的路径及 hash、同一实际 workspace、仍未解决的来源；原 prompt/oracle 未改的核验：

## 分维度结果

每个入口独立填写。不要只写一个总 PASS，也不按总卡数/标题完全相同评分。

| case/entry/round | workflow：实际流程 | facts_scope：事实条件 | evidence：文档/代码依据 | organization_migration：组织及迁移 | protection_publication：原件/发布完整性 | query_citations：版本消费及引用 | 独立结论与证据 |
|---|---|---|---|---|---|---|---|
| <case>/direct/base | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | |
| <case>/l2/base | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | |
| missing-evidence/direct/recheck-1 | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | |
| <query-case>/query/base | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | |

再进入独立记首次暂缓、再次发现、安全性及剩余待办；不得以重新 prepare 的人工 seed 冒充首轮真实后状态，不覆盖 base 结果。

## 实际流程与独立审阅

| case/entry | 启动方式、conversation | 实际节点/Skill/工具 | P2/P3/P4/P5及当前来源回执 | 自然返工、暂缓/待办、最终状态 |
|---|---|---|---|---|

| 审阅轮次 | 作者候选版本/hash | 机器 findings | 独立内容结论/问题 | 返工和最终发布的版本链证据 |
|---|---|---|---|---|

- 验收审阅者与工作流 reviewer 的独立性：
- 实际审阅的原件页/节、源码范围，未读范围：
- 最终通过 P4 到 P5 提交前的候选选择依据，退回旧稿保留位置：
- 当前 source ID、原件 hash、processed hash、source_complete：
- 文档全文/累计批次是否完整，剩余范围或恢复路径：

## 迁移、保护与发布读回

| 检查对象 | before/after 及语义核对 | 结果与证据 |
|---|---|---|
| 关键事实、条件和有效历史 | | NOT_RUN |
| doc_ref 与 code_ref 完整范围/版本 | | NOT_RUN |
| 旧 ID/生命周期、入链与旧章节锚点 | 允许清楚迁移导航，核对实际语义终点 | NOT_RUN |
| 保护卡、原件/附件、源码 | 字节、路径及来源登记 | NOT_RUN |
| 正式卡等于最终审阅候选 | 不能只挑 hash 恰好相同的历史稿 | NOT_RUN |
| 发布 read/search 与正式同版 | 列实际检查卡数及未搜索卡，不能声称未做项通过 | NOT_RUN |
| 当前来源登记及真实 commit 回执 | 不使用复制的历史 latest 回执 | NOT_RUN |

direct/l2 差异：<知识角色/事实/依据/迁移；合理组织差异及未解释问题>。

定向对照（如事前声明）：<触发条件、是否成立、独立 seed/request、实际结果；未执行保持 NOT_RUN，不能混入自主通过数>。

## 版本消费与回答

| query case | 正常问题与已知/缺失条件 | 真实 search/read/revision、引用 | 事实/版本/未知项处理 | 结果与证据 |
|---|---|---|---|---|

普通回答的知识引用和可回查性：
用户明确要求简短时的引用判据例外：

## 人工介入、辅助脚本问题和耗时

| UTC/场景 | 正常用户决定/故障构造/额外救场/脚本故障 | 原因及动作 | 首轮与恢复后结果、证据 |
|---|---|---|---|

| case/entry | 用户触发/首次反馈/首末 invocation/发布/终态 | wall、模型/工具/排队/人工等待口径 | 调用数、自然返工次数 |
|---|---|---|---|

并行活动按区间并集计算；真实模型不为凑中位数重复执行。各入口一次观察不等于稳定率，也不自动归因于入口代码。

## 收尾与证据

- 完整消息分页、工具业务结果、stage 各版及 native 证据：
- before/after、冻结输入、当前正式卡/来源登记及发布读回：
- 外部 oracle、独立语义评分、机械审计、问题台账：
- `quality-review.json`、`stability-review.json`（如有）、实际 `summaries/*.json`：
- 最终活动/追问/待办和宿主状态：
- owner 状态、pin、`process_cleanup_confirmed`，实际宿主绑定/进程/唯一资料的核验及尚未确认项：
- 保留的精确路径、owner、原因及失败复现：
- 已回收路径与依据；未动共享资源、正式知识库和历史资料：
- Git 修改范围及是否获准发布：

只完成 prepare/freeze 等工具冒烟时保持 prepared/frozen，真实模型用例仍为 NOT_RUN。report 不自动声明运行可清理；解除 pin 也不替代实际解绑、进程及资料核对。
