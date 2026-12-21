# 开发验收套件

先按本轮要回答的问题选择套件。程序自测、真实操作和内容审阅分别给出结论。

## 选择测试

涉及切换项目、共享知识根、分屏阅读、跨库任务或执行端时，叠加[多库场景矩阵](../proposals/multi-library/validation.md)与[阅读专项用例](../proposals/multi-library/cases.md)。按[阶段清单](../proposals/multi-library/plan.md)标明实页、受控和未验证范围。

| 套件 | 回答的问题 | 入口及报告 |
|---|---|---|
| Beta 周版发布前验收 | 两仓最新 main 叠加指定 PR 后，Linux 本地与 Windows 经 Samba 和 SSH 从零安装、从上周实发版本升级能否完整使用 | [启动与判据](weekly-beta.md)、[环境恢复](../../dev/beta/HOSTS.md)、[用例清单](../../dev/beta/cases.json) |
| 真实资料与万卡性能 | 能否用候选工具检索旧卡和依据，万卡数据是否可重建，索引、检索和图谱是否正常 | [周版必测项](weekly-beta.md#真实样本和万卡基础性能)、[性能夹具与指纹](../../dev/performance/README.md) |
| 全流程稳定性 | 从安装、绑定、上传/Capture、入库、治理到查询和引用，实际用户能否完成操作；故障和恢复是否安全 | [OpenFlow 端到端验收](openflow-e2e.md)、[报告模板](templates/openflow-e2e.md) |
| 入库流程质量 | 原件最终沉淀的知识是否正确完整，主题边界、代码依据、已有卡影响和版本消费是否合理；直接入库与 L2 是否达到同等质量 | [入库质量验收](ingest-quality.md)、[报告模板](templates/ingest-quality.md) |
| 程序与契约自测 | CLI、契约、算法、安装及验收辅助程序是否按接口工作 | `python dev/lab.py run --groups <受影响组>`；选择和层级见[开发指南](../README.md#验证场景) |

入库、治理或组卡指引变化时，选择质量套件中对应的用例，并完成受影响的程序测试。大版本或宿主交互变化时，另走稳定性核心场景。一次真实运行可以提供两套证据，例如稳定性 S05 的产物也能接受内容审阅；须分别列明通过了哪些判据，不能用一套总 PASS 覆盖另一套缺口。

页面、正式宿主 API、独立 CLI、真实解析、实际模型和跨机 SSH/Samba 是执行范围，不是互相替代的测试等级。API 重复矩阵不能报告为页面按钮已验收，小型合成素材也不能报告为业务文档全文质量通过。

## 统一目录和工具

验收程序的子命令、输入和报告见[验收工具说明](../../dev/acceptance/README.md)。周版使用独立的[周版运行器](../../dev/beta/weekly.py)，下方 `acceptance.py` 的 all 只覆盖稳定性与入库质量。

先查看 `git status --short --branch` 和 `python dev/lab.py status`，按[资源复用规则](../README.md#复用资源隔离可写状态)选择已登记解释器、依赖和宿主。默认测试根是 `<主仓>/.lab/`，可设置 `FACTUM_TEST_ROOT` 或给准备工具传 `--root <绝对路径>`。

```text
<开发仓>/
  dev/acceptance.py                 # 用例选择、准备、冻结、快照、机械审计、审阅及报告入口
  dev/acceptance/                   # 小型素材、用例定义及宿主采集工具
  docs/acceptance/README.md                # 本页
  docs/acceptance/openflow-e2e.md              # 稳定性流程
  docs/acceptance/ingest-quality.md            # 质量流程
<主仓>/.lab/
  runs/<run-id>/work/               # 本轮可写状态
    cases/<case>/entries/<entry>/workspace/{library,code}/
  reports/<run-id>/                 # 冻结判据、正常请求、原始证据与独立结论
    cases/<case>/
```

原件、人工历史 seed 和源码只复制必要的小型输入；环境、vendor、OCR 模型及完整仓库不逐用例复制。正式 `main` 的业务原件、卡片和来源登记仍保持空库模板。准备、快照和评分文件不得写进正式知识库。

查看可复用用例和准备质量运行：

```powershell
python dev/acceptance.py list --suite all
$runId = "accept-" + [guid]::NewGuid().ToString("N")
$prepared = python dev/acceptance.py prepare --suite all --run $runId | ConvertFrom-Json
if ($LASTEXITCODE) { throw '准备失败，保留本轮记录并核查' }
$prepared.report
```

`--suite all` 同时准备质量素材和稳定性待填表；只测一类时使用 `--suite quality` 或 `--suite stability`。质量可传 `--cases <case-id> ...` 选择子集，不传即准备全部；稳定性 S/G 选择记录在 `stability-review.json`，不由 `--cases` 参数选择。准备不会启动模型或安装环境。后续按[质量操作顺序](ingest-quality.md#可重复执行的操作顺序)配置实际宿主、冻结输入并执行。稳定性仍由负责人按既有页面操作清单启动；不能为了统一入口而用 API 替代真实用户操作。

两个套件用同一报告根的 `quality-review.json`、`stability-review.json` 分别记录，`report` 生成保留历史的汇总 JSON，不合成一个掩盖缺项的绿色总分。质量评分使用六个机器维度；机械审计产物是独立证据，不能自动填成语义 PASS。

缺证据场景还可在首轮真实暂缓后，复用其实际工作区以 `--round <轮次名>` 新建普通会话验证再次发现；每轮独立冻结和取证，不能重新准备人工 seed 冒充自然再进入。操作见[真实再进入](ingest-quality.md#真实暂缓后的再次进入)。

## 共用的结论约束

- 运行前冻结版本、输入、正常业务请求和独立判据；预期及评分文件置于模型工作区之外。准备脚本、人工 seed、自然模型产物分别标记。
- 执行者只收到普通业务目标；工作流 reviewer 与验收审阅者分开。收集实际原生模型回执，角色配置截图本身不证明使用了该模型。
- 归档各版计划、候选和 review，再验证最终通过 P4 的版本与发布正文相同；被退回的旧稿不要求与正式稿相同，不能只按“碰巧与正式稿 hash 一样”选择最终版本。
- 保留首轮、自然返工及人工恢复的各自结果。恢复成功不覆盖原路径失败，辅助脚本故障也不算产品失败。
- 状态使用 PASS / FAIL / DEFERRED / BLOCKED / NOT_RUN / EXEMPT；未执行、缺证据、待审阅均不得自动计入通过。
- 最终核对业务 `status/phase`、来源完整性、待办、实际卡片和读回视图；机械完整性、组卡决策、内容质量、UI 和权限分别结论。

## 保存和复用

| 资料 | 提交位置 |
|---|---|
| 可复用用例、合成原件、冻结 seed、测试脚本、验收规范和模板 | 作为 `dev/`、`docs/` 等开发资产提交到 `main`，再同步到 `test`；不写入正式领域知识根 |
| 测试知识库实际使用的原件、随文附件、经复核的知识卡和来源登记 | 提交到 `test` 的领域知识根，保留 `main` 的空库模板 |
| 每轮运行目录、数据库、索引、原生会话日志、本机配置和环境 | 保存在标准测试根，不随源码提交；报告按当轮证据保留规则管理 |

版本化套件保存生成素材、正常请求、判据和执行方法。某一轮的会话 ID、端口、安装路径、输出卡数及模型结果是运行记录，不变成下一轮硬编码配置或预填答案。

报告保留完整证据索引及必要的小型原件、前后快照。失败现场保留复现；共享资源、历史目录、正式知识库和宿主数据不自动清理。先确认无活动任务，再按[回收规则](../README.md#回收与证据)处理有所有权登记的状态，不假定任意旧目录都可被 `lab.py clean` 管理。

`prepare` 默认 pin，保管本轮 `$prepared.cleanup_token`，不记录完整准备输出。`report` 只汇总评分。按[质量操作顺序](ingest-quality.md#可重复执行的操作顺序)核实绑定、进程和证据，使用 `acceptance.py finish` 单独收尾。工具冒烟仍将未执行的模型结果记为 NOT_RUN。准备中断且返回 `PREPARATION_FAILED` 时保留现场，如确认放弃，仅可按中止路径收尾。

开发者将新增发现补入对应套件；新用例给出明确输入和允许结果，避免只增加一个“应该拆成几张卡”的断言。历史结果用于比较，不作为下一轮通过证据。
