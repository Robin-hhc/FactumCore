# 开发与验证

首次参与请先读[贡献指南](../CONTRIBUTING.md)。本页说明如何在完整仓库里准备开发环境、验证修改、交付版本。日常使用请从[项目首页](../README.md)进入。

| 现在要做的事 | 从这里开始 |
|---|---|
| 介绍 HiMate 研发知识库 | [15 分钟互动演示](presentations/himate-knowledge.html) · [讲者手册与调研依据](presentations/himate-knowledge.md)（下载 HTML 后用浏览器离线放映） |
| 准备开发环境 | [标准目录](#标准目录) · [复用资源](#复用资源隔离可写状态) · [工具开发](../himate/himate-tools/knowledge-cli/docs/README.md) |
| 核对宿主接口 | [面板 CLI 契约](../himate/himate-tools/knowledge-cli/docs/面板CLI契约.md) · [场景清单](../himate/himate-tools/knowledge-cli/evals/SCENARIOS.md) · [运行验证](../himate/himate-tools/knowledge-cli/evals/README.md) |
| 验证一次改动 | [按影响选择测试](#验证场景) · [文档维护](#文档维护) · [验收工具](../dev/acceptance/README.md) |
| 运行真实验收 | [选择套件](acceptance/README.md) · [稳定性](acceptance/openflow-e2e.md) · [入库质量](acceptance/ingest-quality.md) |
| 给存量知识卡补引用 | [开发用工作流与脚本放置说明](../dev/card-ref-backfill/README.md) |
| 准备周版 | [配套发行与复测](release.md) · [四组验收](acceptance/weekly-beta.md) · [恢复宿主](../dev/beta/HOSTS.md) |
| 复现性能问题 | [构造万卡样本](../dev/performance/README.md) · [本机与 SSH 性能实测](performance/knowledge-10k.md) · [连续阅读缓存](performance/reading-cache.md) |

## 提案、调研与历史记录

- **多项目、多知识库**　[总体设计](proposals/multi-library/README.md) · [三阶段交付清单](proposals/multi-library/plan.md) · [场景索引](proposals/multi-library/cases.md)

现行操作以各包的使用手册为准。提案描述计划中的能力，研究记录注明当时的版本和证据范围。

- **待评审的产品方案**　[存量文档提交检查](proposals/document-submission-review.md)
- **知识组织与收益**　[LLM Wiki 实现](research/wiki-survey.md) · [OKL 对比](research/okl-comparison.md) · [开发效率评估设计](research/developer-impact.md)
- **部署与宿主**　[部署更新方案](research/deployment-update-2026-12-07.md) · [远端访问与预览](research/openflow-remote-access.md) · [MCP 问题基线](research/mcp-baseline-2026-12-05.md) · [统计与汇总](research/usage-reporting.md)
- **旧版本回归**　[Windows 0.24.2 问题与复测记录](history/windows-cli-0.24.2.md)

## 文档维护

主仓 README 只做任务分流。知识根放业务使用方法和设计，能力包放部署和执行说明，工具文档维护命令契约。开发流程、测试数据、GitHub 协作、发布凭据管理和历史研究留在外层。独立交付的目录不能通过相对链接或操作步骤要求用户访问外层目录。

行为变更时从[知识库入口](../himate/himate-knowledge-wifi-mp/README.md#工作原理)核对对应手册。宿主按钮、安装与恢复步骤对照使用指南，执行端、数据归属和读写边界对照架构设计，工作流出口、命令回执和续办条件对照详细设计与随包治理规范。调用关系或演示变化时同步核对概览 PPT。链接检查只能验证引用目标，流程图还需实际渲染并与当前模板逐项比对。

开发环境使用依赖锁中的 `markdown-it-py`。第一条命令检查仓内相对链接、标题锚点、行号范围和独立交付目录边界。第二条还需要 Node.js 与 npm，检查验收手册入口，并用 `npm pack --dry-run` 核对 CLI 与 MCP 随包文档和许可。两项检查都不访问外链。

```sh
python dev/check_docs.py
python -B -m unittest discover -s dev -p "test_check_docs.py"
```

更改路径时一并核对生成报告的脚本、模板、固定行号及独立包。已冻结的性能证据和验收 seed 保持原字节。更新上层说明后，按报告中的命令验证归档。

## 标准目录

主仓默认在 `.lab/` 集中管理环境、测试状态和报告。例如主仓在 `E:/FactumCore`，测试根就是 `E:/FactumCore/.lab`。该目录由 Git 忽略。打包、同步源码时排除它，清理工作树时也不要清空它。

```text
<主仓>/
  .scratch/sdd/               # 设计、任务状态和必要说明
  .lab/                       # 默认测试根
    lab.json                  # 本机资源登记，不含凭据
    envs/                     # 平台、版本、依赖锁对应的可复用资源
    fixtures/                 # 有来源与摘要的基准原件、附件和最小源码样本
    hosts/dev/                # 日常联调配置及可写 OpenFlow 数据
    hosts/cold/               # 用户体验配置及可写 OpenFlow 数据，默认保留
    runs/<run-id>/            # 本轮清单及独立 work 临时状态
    reports/<run-id>/         # JUnit、日志、summary 和必要验收证据
```

工作树通过 Git common-dir 找到主仓，共用同一个测试根。首次初始化只建立目录和登记文件，不下载依赖、不重置宿主、不处理历史目录。

```text
python dev/lab.py init
python dev/lab.py status
```

需要单独指定测试根时，给当前测试进程设置 `FACTUM_TEST_ROOT`，或像下面这样传入优先级更高的 `--root`。两者都使用绝对路径。

```text
python dev/lab.py --root <测试根> init
python dev/lab.py --root <测试根> status
```

`lab.json` 和宿主 `launch.json` 属于本机配置。共享文档、提交消息和报告不记录 API key、OAuth 内容、密码或访问令牌。[配套打包](release.md#内部配套发行)的私有策略和输出目录必须位于 Git 工作树外，不能放入主仓的 `.lab/`。

### 从 test 导出样本

验收工具和 Skill 取本轮候选版本，源码样本、原件、卡片和来源登记取同一个 `test` 提交。周版直接复用[周版运行器](acceptance/weekly-beta.md)冻结并导出的 `test.zip`。手工验收可以在主仓执行下例，`$Work` 指向本轮新建的 `runs/<run-id>/work` 绝对路径，保留输出的提交号到报告中。

```powershell
git fetch origin refs/heads/test:refs/remotes/origin/test
if ($LASTEXITCODE) { throw '无法更新 test' }
$TestCommit = git rev-parse --verify 'origin/test^{commit}'
if ($LASTEXITCODE) { throw '无法确认 test 提交' }
$Library = 'himate/himate-knowledge-wifi-mp'
$Archive = Join-Path $Work 'test.zip'
if (Test-Path -LiteralPath $Archive) { throw '请使用本轮新目录' }
git -c core.autocrlf=false archive --format=zip --output="$Archive" $TestCommit -- main "$Library/config.yml" "$Library/AGENTS.md" "$Library/docs-raw" "$Library/knowledge" "$Library/governance"
if ($LASTEXITCODE) { throw '样本导出失败' }
$TestCommit
```

按[真实样本验收](acceptance/weekly-beta.md#真实样本和万卡基础性能)解压并校验外部原件，保留目录结构。只向 OpenFlow 绑定独立副本中的知识根。导出的副本没有 `.git`，测试提交功能前应单独初始化测试仓，并用 `git rev-parse --show-toplevel` 确认指向该测试仓，避免 Git 向上找到开发仓。

## 复用资源，隔离可写状态

普通验证复用已校验的解释器、Node 依赖、CLI 和 OCR 模型。每轮独立的内容包括：知识根、原件修改副本、卡片、来源登记、SQLite、索引、解析缓存、OpenFlow 设置/会话、端口和安装测试目标。

资源相容性由平台、版本和锁摘要确认。只读使用活动资源，依赖变化时准备新一代；不在其他运行正在使用的环境中执行 pip 升级、npm ci 或模型替换。安装测试使用新的安装目标，不能借用已装依赖来证明安装完整。

### Python

日常使用 Python 3.12；兼容性与发行验证按影响覆盖 3.10、3.11、3.12。每个平台和依赖锁各保留必要解释器，避免每个测试案例建立一套环境。安装依赖使用 [runtime/requirements.lock.txt](../himate/himate-tools/knowledge-cli/runtime/requirements.lock.txt)。

准备好解释器后登记：

```text
python dev/lab.py register-python --executable <Python绝对路径> --default
```

登记会校验真实版本、平台，并按当前依赖锁核对已安装的生效依赖，同时记录解释器前缀与依赖路径。统一入口 `run` 再次复查，拒绝锁、依赖或路径已变化的资源，并清除会污染目标解释器的继承 Python 路径设置。虚拟环境在新固定路径重建，不直接搬走旧 venv 后假定其绝对引用仍有效。

### Node 和产品资源

整套知识工具最低要求 Node.js 20。运行 OpenFlow 时还要核对所选版本的 `engines.node`、依赖锁和 Node ABI。登记依赖后，工作树直接引用一份固定实体，避免串联多级目录链接。

```text
python dev/lab.py register-node --site <OpenFlow检出绝对路径> --executable <node绝对路径> --default
```

源码以固定 Git SHA 定位。Git worktree 共用对象库，但仍会展开 tracked vendor 和模型文件，不能无限创建。机制测试直接使用当前源码和小夹具；真实整包验收才使用完整发布物。不要每轮复制完整 OpenFlow、文档、vendor 或模型分发包。

OCR 模型按实际测试执行账户安装一次。普通宿主使用固定执行账户 `HOME`/`USERPROFILE`；各宿主独立使用 `OPENFLOW_HOME`、`DATA_DIR` 和平台状态目录，避免位置记录或运行 claim 互相覆盖。当前模型安装契约拒绝模型目录链接，不能用 junction 冒充已支持的模型共享。真实 OCR 机制用例可按[验收说明](../himate/himate-tools/knowledge-cli/evals/README.md#文档转换样本)使用模型输入。

## 验证场景

| 场景 | 资源和状态 | 完成证据 |
|---|---|---|
| 日常算法、CLI、契约 | 当前候选源码、已登记 Python、独立小知识根；选受影响测试组 | 实际选择、JUnit、summary、必要公共接口回归 |
| 文档、Agent 指引、Skill | 核对链接和命令；Skill 使用其 eval，行为变化追加对应真实执行 | 命令契约一致；Skill 触发、决策与输出满足预期 |
| Python 兼容性 | 每版本/平台独立的匹配依赖；各自 tmp 与报告 | 逐项写明 3.10/3.11/3.12 实际执行和跳过情况 |
| CLI、依赖或模型安装/升级 | 新 HOME、prefix、venv；固定包 SHA，可复用下载缓存 | 正式安装链、版本、doctor、升级保全与失败回滚 |
| PDF、MD 配图、OCR | 从 fixtures 选择样本，复用解析依赖和模型，隔离解析产物 | 原件/附件 SHA、定位、缺口、页数、必要图页及阅读结果 |
| 真实模型 ingest/lint | 同版本 CLI/Skills/Workflow，独立知识根与会话，作者和独立 reviewer | 自然节点推进、计划/审阅、最终卡片与来源摘要、索引结果 |
| OpenFlow 页面和冷启动 | 少量固定程序实例与 Node 依赖；dev/cold 各自设置、数据库和端口 | 实际页面交互、后台状态、追问、恢复、引用和浏览器错误 |
| Linux、SSH、Samba | 固定 Linux 执行环境，独立远端 run 根及已核实的映射/权限 | 实际执行端、传输、目录映射、凭据归属与权限结果 |

页面冷启动与安装冷启动分开选择：前者是空应用状态，后者是干净安装目标。不要为了每次首次引导验证都复制全部依赖和模型。

大版本或核心流程改动请从[验收目录](acceptance/README.md)选择套件。页面稳定性和知识内容质量分别取证，保留人工恢复记录。

### 日常统一入口

从开发仓根运行，使用登记为默认的 Python；需要指定另一资源时传 `--python <resource-id>`。选择 `--groups` 时传当前测试职责目录名。

```text
python dev/lab.py run --groups ingest query
python dev/lab.py run --groups tooling --profile quick
python dev/lab.py run --groups deploy --jobs 1
```

`quick` 是每组的局部冒烟，`--groups` 是局部范围，均不能报告为全套验收。默认 full 收集所选组的完整测试；跨功能或发行确需全量时再不指定 groups 执行。通过后仅在新增改动、失败或疑点仍未解决时扩大或重复测试。

`--run <id>` 可指定安全的单段运行名，必须尚不存在；省略时自动生成。`--baseline <summary.json>` 只作同环境、同选择的性能比较。能力源码不在工具旁时传 `--capabilities-root <绝对路径>`。

统一入口调用 `run_acceptance.py`，成功后默认自动回收该轮 `work`。若运行目录只剩已归档的清单，连同空壳目录一并回收。结果和环境记录保留在 `reports/<run-id>/`，检查 `summary.json` 和 `environment.json` 确认收尾情况。失败、超时或进程退出未确认时保留现场。启动前需要保留整份现场时使用 `--keep-temp`。已结束的失败或保留运行可以设置 pin。

```text
python dev/lab.py run --groups ingest --keep-temp
python dev/lab.py pin --run <run-id>
```

运行中不能更改 pin；不要等到成功回收后才尝试保留已经删除的临时数据。

### 直接调用底层 runner

适用于调试 runner、仅有工具包或调用方已负责环境登记的场景。使用准备好的 Python，报告和临时根都传本次尚不存在的绝对目录：

```text
python himate/himate-tools/knowledge-cli/evals/run_acceptance.py --groups query --output-dir <新报告目录> --temp-dir <新临时目录> --cleanup-temp on-success
```

`--cleanup-temp` 默认为 `never`，兼容原有取证调用。启用 `on-success` 必须显式传 `--temp-dir`。JUnit、stdout/stderr、summary 保留在 output；pytest basetemp/cache/unittest tmp 写入 temp。失败、超时或退出未确认时保留临时根。查看 `summary.storage` 中的路径、策略和回收结果，不能将测试通过等同于磁盘回收成功。

### Verdaccio 验收

正式内网源固定为 `http://100.102.196.131:4873`。每轮安装、修复和更新验收都先启动隔离的 Verdaccio，使用独立存储、测试凭据、执行端 HOME、npm prefix 和缓存。确认 `@himate` 没有转发到外部源，检查测试账户的 `@himate:registry` 没有指向其他地址。不要修改源码、用户 npmrc 或系统环境变量。单元测试可以使用夹具。

在专用测试终端中设置一次地址，随后从该终端启动安装器或 [OpenFlow 宿主](#openflow-固定宿主)。示例地址只适用于执行端本机有测试源或端口转发的情况。

```powershell
$env:HIMATE_KNOWLEDGE_NPM_REGISTRY = 'http://127.0.0.1:14873'
```

```sh
export HIMATE_KNOWLEDGE_NPM_REGISTRY=http://127.0.0.1:14873
```

1. 核对发布目标确为本轮测试源，再用下列 Linux 命令发布已打包的配套版本。自定义变量由知识工具读取，直接使用 npm 时必须显式指定 `--registry`。只使用隔离的发布账户，勿把凭据放入地址或报告。

   ```sh
   : "${HIMATE_KNOWLEDGE_NPM_REGISTRY:?请先指定隔离的 Verdaccio 测试源}"
   npm publish "<CLI 包绝对路径.tgz>" --registry "$HIMATE_KNOWLEDGE_NPM_REGISTRY"
   npm publish "<MCP 包绝对路径.tgz>" --registry "$HIMATE_KNOWLEDGE_NPM_REGISTRY"
   npm view @himate/knowledge-cli version dist.integrity --registry "$HIMATE_KNOWLEDGE_NPM_REGISTRY"
   npm view @himate/knowledge-mcp version dist.integrity --registry "$HIMATE_KNOWLEDGE_NPM_REGISTRY"
   ```

2. 从同一检出部署 `hs-knowledge-setup`。在实际执行端按顺序运行 `setup.cjs check`、`install`、`check`，均带 `--knowledge-root "<验收知识根>" --with-mcp --json`。通过安装器激活受管 MCP。Windows 绑定 Samba 时，宿主将安装参数传给 SSH 对端，地址必须从 Linux 可达。`127.0.0.1` 此时指 Linux。单独通过 SSH 运行安装器时，在远端进程也传入同一地址。
3. 验证升级时先只发布旧版配对，完成冷装、绑定和检索，再在同一源增发新版并点击「更新知识工具」。从冷装到复查保持同一地址，避免已激活 MCP 的来源校验失败。分别验证 Linux 本地、Windows 经 Samba 和 SSH，确认 doctor、激活版本、MCP 自动探测、手动复查、检索和读卡。
4. 单独验证已有用户升级。分别选择仍内置 MCP 的旧版和已经独立部署 MCP 的近期版本，记录两个仓库的提交、实际 CLI 和 MCP 版本。用对应的旧 OpenFlow 和旧能力包完成绑定，在真实会话中检索、读卡。保留宿主数据、安装目录、绑定和会话，只升级 OpenFlow，再从知识环境更新工具，核对原会话追问和新会话检索。旧安装器写死地址时，仅在隔离副本替换为本轮测试源并记录差异。若旧版还没有独立 MCP，就使用当时的内置实现。
5. 两种部署分别验证会话占用、双窗口同时更新、单组件缺失、安装中断后重试、更新后页面及工作流。Windows 额外验证本机与远端版本不一致、SSH 断线再恢复。核对 npm 请求和包完整性，单独记录脚本、页面和模型验证范围。关闭本轮宿主、转发及测试源，退出专用测试终端。正常启动不设置覆盖变量。

### OpenFlow 固定宿主

宿主启动配置存于测试根对应 `hosts/<name>/launch.json`，使用 [dev/openflow_host.cjs](../dev/openflow_host.cjs)。先校验，再启动：

```text
node dev/openflow_host.cjs <launch.json绝对路径> --check
node dev/openflow_host.cjs <launch.json绝对路径>
```

配置格式 `schemaVersion: 1`，明确绝对路径 `site`、`home`、`data`、`executionHome`、`python`、`toolkit`、`npmBin`、`dshLauncher`、`stateFile`、`stopFile`，还包括 `port`、仅本机地址 `host: 127.0.0.1`。不要把密钥写入配置。

默认宿主通过执行账户的 `HOME`/`USERPROFILE`、`npmBin` 优先的 `PATH` 和 `HIMATE_KNOWLEDGE_PYTHON` 使用实际安装的 CLI/MCP。`toolkit`、`python` 仍须通过文件校验并纳入本轮版本冻结，但默认不导出旧的 `OPENFLOW_KNOWLEDGE_TOOLKIT_ROOT`、`OPENFLOW_KNOWLEDGE_PYTHON`。专门验证旧 CLI-only 或显式工具路径覆盖时，才设置布尔值 `legacyKnowledgeOverride: true` 以导出这两个旧变量；省略或 `false` 使用常规通路，字符串等其他类型拒绝。旧覆盖场景与默认 MCP 接入分别记录结果。

`npmBin` 指所选执行账户的实际全局命令目录：Windows 为 npm prefix 本身，Linux 为 `<prefix>/bin`，其他布局明确拒绝。启动器由此冻结 `npmPrefix`，仅向宿主子进程导出 `NPM_CONFIG_PREFIX`，覆盖继承环境中所有大小写变体；不写用户 npmrc 或 registry。这样 `APPDATA` 仍按宿主隔离，npm 的全局安装归属检查仍指向同一执行账户，避免环境就绪但更新区无法核实版本。

程序检出中存在历史 `data/` 时，启动器会保留现场并拒绝“无旧数据”的默认声明。隔离验收可显式设置绝对 `legacyRoot`，指向本轮准备的独立迁移来源；它必须与程序、执行账户及宿主数据目录分离。使用仅含程序入口标记的空来源可启动新宿主，原检出的历史数据保持原位。

验证知识工具从零安装时，可在本轮独立账户配置显式设置 `allowMissingKnowledgeTools: true`，允许 `toolkit/knowledge.py` 尚不存在。该模式仍校验程序、Node、Python、所选模型启动文件与目录隔离，不能与 `legacyKnowledgeOverride: true` 同用。普通验证省略此选项，继续要求冻结的工具已准备好。安装完成后应以实际 setup/MCP 回执记录新工具。

`home`/`data` 决定独立 OpenFlow 数据；`executionHome` 决定共享测试账户已安装的 CLI/模型。启动器保留共享执行账户的 `HOME`/`USERPROFILE`，同时按宿主设置以下独立目录：

| 环境项 | 本宿主路径 |
|---|---|
| `OPENFLOW_HOME` | 配置的 `home` |
| `DATA_DIR` | 配置的 `data`，位于本宿主 `home` 内 |
| `LOCALAPPDATA` | `<home>/platform-data/local` |
| `APPDATA` | `<home>/platform-data/roaming` |
| `XDG_STATE_HOME` | `<home>/platform-data/state` |

只隔离 `DATA_DIR` 不够：同一执行账户内的 per-install 位置记录和运行 claim 也需隔离。不要手动把多个宿主的平台状态目录指回共享 `executionHome`。

启动器不重置数据或绑定。创建配置中的 `stopFile` 可请求正常关闭，核对原进程已退出后再换用新的控制文件。需要后台启动时使用对应执行端的隐藏后台方式，并记录 PID、端口和状态文件。

### DSH 测试配置

1. 在 **OpenFlow 宿主** 确认 `dsh --version`。Windows 用 `(Get-Command dsh.cmd -ErrorAction Stop).Source`，Linux 用 `command -v dsh` 查找实际文件。将绝对路径填入 `launch.json` 的 `dshLauncher`。Windows 加 SMB、SSH 时仍填 Windows 的文件路径。启动器给本轮进程设置 `DSH_CLI_PATH`，把发现模型使用的 `DSH_HOME` 隔离到 `<home>/platform-data/dsh`。角色另有自定义启动路径时先核对其优先级。宿主启动后才安装 DSH 或修改 PATH 时，等待队列空闲并按上节重启，保留原 home 和 data。
2. 在「设置 → AI 角色」选择 DSH CLI、API Key、DeepSeek 和 `deepseek-flash`。普通试验选专用角色，工作流沿用 `coder`、`reviewer` 等原角色 ID，压缩角色 `system_compression_agent` 也核对。启动器只指定可执行文件，不替换角色。模型 ID 使用[官方接口名](https://api-docs.deepseek.com/zh-cn/)，避免把展示名称当成模型 ID。
3. 在测试角色里保存[开放平台](https://platform.deepseek.com/api_keys)创建时显示的完整 API Key，或由凭据管理器仅向受信任的测试宿主进程提供 `DEEPSEEK_API_KEY`，角色选择对应环境变量。新建隔离 home 需要重新提供凭据。不要依赖桌面登录、复制个人目录、导出角色密钥或把密钥写进命令、报告、截图。提示密钥无效时先检查该角色的认证来源，更新已保存的密钥后新开会话验证。仅变更进程环境变量需要重启。
4. 用目标角色新建会话，请它“仅回复 DSH_OK 和 802.11n 中 MCS 的英文全称”。确认答案包含 Modulation and Coding Scheme。根据本轮调用 ID 核对宿主 `logs/agent-performance-*.jsonl` 中 `adapter=dsh-cli`、`model=deepseek-flash`、`status=ok`，另记实际 CLI 版本。需要工具的场景再验证一次目标工具真实执行和返回。短答成功只证明连通性。原生入库分类读取压缩角色的模型配置直接请求服务，单独核查分类结果。

旧版本或指定 Codex 对照使用 `codexLauncher` 和可选的 `codexHome` 替代 `dshLauncher`。两种配置互斥。旧快照和历史试验的模型归属保持原样。

宿主预备 CLI 与能力包沿用[正式安装与部署](../himate/himate-tools/knowledge-cli/docs/DEPLOY.md)。按 [Verdaccio 验收](#verdaccio-验收)从本次检出打包并发布到独立测试源，CLI、MCP、Skills、Workflow 使用同一版来源。检查 `knowledge --version`、实际知识根 doctor 及宿主环境检查，分别记录源码和安装结果。

`hosts/cold` 用户体验数据默认保留。准备新体验时新建或采用已确认的数据根，不直接清空旧数据库。普通会话、上传入库工作流和环境面板的行为分别验证。

## 回收与证据

每个任务在每台执行机登记新 ID。不同 Agent 可以共用已登记的只读依赖，不能共用可写目录、宿主状态、端口或临时 Git 工作树。并行执行器可在本轮进程设置稳定且互不相同的 `FACTUM_AGENT_ID`。未设置时尝试使用 Codex 线程或会话标识。已有归属的运行不能换身份回收。无身份信息时仍要核对实际使用者，不凭目录名认领。

| 场景 | 登记与保留 | 收尾 |
| --- | --- | --- |
| 日常回归 | `lab.py run`，复现时加 `--keep-temp` | 成功自动回收。失败、超时、进程未确认或额外文件留场，查看报告与提示 |
| 临时联调、宿主、手工导出 | `lab.py begin`，仅使用返回的 `work` | `lab.py finish` 校验本轮令牌、停用确认和留存证据 |
| [质量验收](acceptance/ingest-quality.md) | `acceptance.py prepare` 默认固定保留 | 报告归档、核实工作流和绑定后用 `acceptance.py finish` |
| [周 Beta](acceptance/weekly-beta.md#b16-释放-e-盘和两端临时空间) | 各机分别 `beta/storage.py begin`，SSH 端在 Linux 登记 | 保持 B16 的预检和 `finish`。明确放弃时用专用 `abort`，不能生成通过凭据 |

每轮记录提交、资源引用、执行机、任务负责人、运行 ID、PID、pin 与报告位置。将可再生成的源码、安装目标、测试账户、数据库、模型输出、临时缓存和大压缩包放在本轮 `work`。报告留结果、失败/跳过、环境、人工介入、未验证范围、必要截图及复现所需的摘要和唯一材料。先转存、核实引用可读，再停用并回收。不要把整份工作区复制到报告、宿主或 `.scratch` 留底。

### 手工试验

`lab.py begin` 默认生成唯一 ID，显式传入的 `--run` 也必须未被使用。以下 PowerShell 示例分别在开工、试验结束后执行，令牌留在控制会话内。不要将完整返回值写入日志、报告或命令历史。

```powershell
$session = python dev/lab.py begin | ConvertFrom-Json
if ($LASTEXITCODE) { throw '运行登记失败' }
$Work = $session.work
$Report = $session.report
# 只在 $Work 下创建试验副本，将真实验证结果另存为 $Report/result.json
```

确认工作流、宿主、测试源、安装进程和本轮端口转发已停止，共享使用方已退出。解除本轮的绑定、临时挂载和目录链接，不操作链接目标。回收命令从工作区外的开发仓执行。以下片段先只预览，核对返回的绝对路径、字节数与证据摘要后，给同一条 `finish` 命令追加 `--apply` 再运行。

```powershell
$prior = $env:FACTUM_RUN_TOKEN
try {
    $env:FACTUM_RUN_TOKEN = $session.cleanup_token
    python dev/lab.py finish --run $session.run_id --stopped --evidence result.json
    if ($LASTEXITCODE) { throw '保留现场，请核对本轮使用者与报告' }
} finally {
    $env:FACTUM_RUN_TOKEN = $prior
}
```

`--evidence` 必须是本轮报告内非空的独立文件。若已决定放弃且失败证据转存完毕，用 `--reason "中止原因"` 替换它。`--stopped` 是执行人的确认，命令不会代停服务。启动时指定的 `--keep-temp` 需要显式 `--release-pin`，后加的人工 pin 仍须由原执行者另行解除。令牌丢失、身份不符、仍需体验或无法核实唯一资料时保留并记录。命令成功后检查 `reports/<id>/cleanup.json` 和运行目录实际状态。

### 日常回归及遗留盘点

单独运行 Knowledge MCP 的 Node 测试时，将 `KNOWLEDGE_TEST_PYTHON` 指向已登记的 Python 解释器，将 `KNOWLEDGE_MCP_TEST_ROOT` 指向本轮新建的隔离目录。不要传入整个 `.lab/` 或正式知识根。独立运行的测试由调用者保存日志，确认子进程退出后只回收本轮临时目录。

```text
python dev/lab.py clean --run <run-id>
python dev/lab.py clean --run <run-id> --apply
```

第一条仅预览。第二条只处理已登记、已结束、确认进程退出且未 pin 的日常运行。手工、质量、周版分别走对应入口。清理和 pin 更改共用登记锁，锁忙时等待后重试，不代删锁文件。解除人工保留前先核对用途，再用 `pin --run <run-id> --release`，带令牌的运行须提供同一令牌。

日常测试自动回收和 `clean` 重试使用同一套检查。Windows 支持深层解析缓存路径和测试 Git 仓的独占只读文件。校验本轮目录身份、报告与归属标记一致后，回收时只移除测试创建的链接本身。共享只读硬链接、挂载点、实际 Git 工作树及归属不明的目录保留检查。手工、质量和周版的链接限制继续生效。

若测试已通过但 `summary.json` 中的 `storage.cleanup_status` 为 `failed`，先看 `cleanup_error`。文件被占用时先结束本轮占用进程，再按上面步骤预览同一 ID 并回收。不要补造或删除归属标记，也不要修改原报告。成功重试的结果单独保存在 `cleanup.json`。

`status` 仅列登记、剩余空间和保留情况。查看 `retention.check_interrupted` 复核记录仍在运行但 PID 已消失的任务，`review_only` 也列出保留满七天的运行。需要盘点时加 `--usage`，读取各区域及运行的逻辑字节数、跳过项、工作树和未被默认配置或运行直接引用的资源。逻辑大小含重复硬链接，不能当作实际可释放容量。共享宿主、外部工作树也可能在使用这些资源。盘点不会自动删除，时间和容量都不能作为删除依据。

收尾时分开报告业务结果和空间回收结果。未回收时注明运行 ID、路径、占用、责任人、保留原因与下一次复查节点。失败复现按需留存，问题关闭后核对。未登记目录、历史备份、用户体验环境、共享资源及未提交资料需单独核实和授权。临时工作树先核对 `git worktree list`、状态与提交去向，确认本轮已用完后按精确路径正常移除。

常驻资源先按 15–25 GiB、临时运行总量约 10 GiB 规划，业务语料和旧归档另算。这是容量目标，迁移后按卷可用空间复核；不是越过 pin 或删除失败证据的阈值。新建完整安装或大语料压力验证前先看 `status`，确认空间、环境复用和回收安排。

## 历史环境采纳与迁移

从旧同级测试根迁移时，先保全未提交的工作、宿主数据、旧备份和依赖。初始化不会自动搬迁。旧 `Test.ps1` 和 `environment.py` 依赖独立的 `repo` 检出，日常测试改用 `dev/lab.py`，真实验收按冻结提交导出样本，无需长期保留第二份克隆。

1. 核对 Git 状态、运行进程、绑定、目录链接和业务文件集合；保存唯一资料、未提交补丁和必要会话备份。
2. 准备并验证新固定资源。旧 Python venv 在新位置重建；Node 引用核对后直接指向固定实体，原目标有引用时保留。
3. 核对 `FACTUM_TEST_ROOT`、资源登记、宿主启动配置、服务启动项和 Git 工作树引用。切换到新路径后验证默认解释器、Node 依赖、宿主就绪和一次测试运行，确认旧路径不再被依赖后才回收。
4. 历史源码快照只有在代码可由 Git SHA/补丁恢复、输入和证据完整后才回收。旧开发 archive 先提取唯一资料，不按目录名称或时间整删。

## 发布与完成

维护者按[发布手册](release.md)准备候选包，按[仓库规则](../AGENTS.md#开发与验收流程)发布获准的提交并单向同步测试分支。跨仓改动分别列出仓库、分支、版本和验证范围。

报告保留验证条件、完成项、失败与跳过项、人工介入和现场保留原因。结束前检查 Git 状态和知识库资料的边界。
