# Beta 周版发布前验收

由负责人点名发起，每次执行完整四组。验收对象是 OpenFlow、FactumCore 两仓在准备时的 GitHub main 加本轮明确指定的 PR。上一版来自实际发布清单。验收脚本只准备、执行和核对测试，不定时运行，也不控制内部发版。

## 下次从这里开始

请求示例为「跑本周 Beta 验收，上周发布清单在 …，OpenFlow 叠加 #…、#…，FactumCore 无 PR」。只给清单时两仓都取最新 main。没有上周清单时先取得准确提交及版本，不能按日期倒推、沿用上次预演或省掉升级组。

1. 在两仓分别看 `git status --short --branch` 和 `git remote get-url origin`。按[开发规范](../../AGENTS.md)核对环境，准备 Python 3.12 和 Git 2.38+。整套知识工具最低要求 Node.js 20，宿主还须满足待测 OpenFlow 版本在 `package.json` 中声明的 `engines.node`。通过 `python dev/lab.py status` 查已登记资源。
2. 从实际发布清单提取以下四项，在 Git 外保存为 `previous.json`。提交均为 40 位小写 Git SHA，版本填完整三段数字。两份源码应能还原上周实际包。内部适配补丁或已发布包和源码不一致时先记录差异，缺少实际基线不能宣称完成历史升级。
3. 每轮用独立 ID。总报告放在测试根的 `reports/<id>`，临时文件放在各端另行登记的 `runs/<端侧ID>/work`。配置及凭据在私有目录。按[宿主恢复指南](../../dev/beta/HOSTS.md)选择已登记的两端资源。所有机器先校时。

```json
{
  "openflow": "<上周实际发布的 OpenFlow 完整 SHA>",
  "factumcore": "<上周实际发布的 FactumCore 完整 SHA>",
  "cli": "<上周 CLI 版本>",
  "mcp": "<上周 MCP 版本>"
}
```

在 FactumCore 开发目录运行。以下用 Bash 变量表示路径，PowerShell 可直接替换成带引号的绝对路径。`OF` 为本机 OpenFlow 检出，`LAST` 为上述清单，`R` 为全新报告目录，`W` 为工作目录。

准备和导出前，按[开发指南](../README.md#node-和产品资源)为本机 `himate/himate-tools/knowledge-mcp` 接入与锁匹配的 Node 依赖。控制脚本从这里取 Marked，核对版本并将单文件构建和许可证的摘要记入 `sources.json`。两份文件随 `control.zip` 分发，分机执行时无需另装解析器。

```sh
python dev/beta/weekly.py prepare --previous "$LAST" --openflow "$OF" --out "$R"
# 先完成下方的空间登记，再导出到 Windows 控制端返回的工作目录 W
python dev/beta/weekly.py export --run "$R" --openflow "$OF" --out "$W/export"
```

- 有 PR 时只给第一条追加 `--openflow-pr <编号>` 或 `--factumcore-pr <编号>`，多个按指定顺序重复。按两个 origin 的 `refs/heads/main` 和 `refs/pull/<编号>/head` 取对象，在本机用 Git 合成候选树。分支、索引和工作区保持原样。依赖 PR 没有被点名时不自行加入。检查指定 PR 自身是否已携带其他提交。
- 对照 `sources.json` 中两侧 refs、旧 SHA、候选 tree、包版本、Skill 清单与预期。指定 PR 不存在、冲突、准备中远端变化、版本倒退或清单不符时停止。仅有 `PREPARED_ONLY` 表示准备完成。每组生成 `checks.json`、`sessions.json` 和带版本及 Hub 能力的浏览器配置模板。控制包、版本、指定 PR 改动后重新开一轮。
- 一次导出，四组复用。`archives.json` 记录各 ZIP 的 SHA256。`control.zip` 包含本轮冻结的脚本、候选 Skill 原文、合成材料、安装策略及启动器。`test.zip` 仅含本轮 `refs/heads/test` 的样本代码、配置、原件、卡片及登记等资料。另四包为两仓的 `previous` 与 `candidate`。核对传输前后摘要再解压。产品包不含测试样本和离线模型。只在全新目录展开，程序及匹配的依赖可以只读复用，宿主和执行账户的状态按组隔离。
- 准备程序比较两版的安装器、Setup Skill、工具更新、绑定和知识环境等文件。触发历史迁移专项时，`sources.json` 的 `legacy` 给出两仓固定提交，额外导出两个 `*-legacy.zip`。改动涉及上述功能但未匹配路径时给 prepare 追加 `--legacy-022`。上周实发版本和原有四组照常验收。
- 首装和升级通过 `HIMATE_KNOWLEDGE_NPM_REGISTRY` 统一指定隔离源。若当前两仓 main 仍未包含统一配置，负责人可明确指定叠加 FactumCore #28、OpenFlow #85。实际按两侧提交核对能力，已合入的改动无需重复指定。不能默认带入其他未合入 PR。

### 空间登记

在 Windows 本机（当前 E 盘）、Linux 本地、SSH 的 Linux 对端分别执行一次。使用各端已登记的测试根和对应仓库中的脚本。没有完整仓库的执行端，可把本轮 `dev/lab.py`、`dev/beta/storage.py` 按原结构放入工作目录外的固定控制目录，按开发指南初始化独立测试根。不要重新初始化已有登记。将同一份 `sources.json` 原样分发，各端使用不同的端侧 ID。每个独立账户或额外测试卷分别登记。

`begin`、B16 的 `finish` 和中止时的 `abort` 默认使用 `<主仓>/.lab/`，Windows 示例为 `E:/FactumCore/.lab`。若指定其他根，始终使用相同的 `FACTUM_TEST_ROOT`，或在 `--id` 前传 `--root <本端已登记的绝对路径>`。

```sh
# SIDE 依次为 windows、linux、ssh。Windows 端 ID 示例为 week-01-win
START=$(python dev/beta/storage.py --id "$ID" begin --side "$SIDE" --sources "$R/sources.json") || exit 1
W=$(printf '%s' "$START" | python -c 'import json,sys; print(json.load(sys.stdin)["work"])')
TOKEN=$(printf '%s' "$START" | python -c 'import json,sys; print(json.load(sys.stdin)["cleanup_token"])')
unset START
```

`begin` 只返回一次本端、本 ID 的中止令牌 `cleanup_token`。关闭命令跟踪，按 ID 保管在执行者的私有会话中。不要记录完整输出、把令牌传给测试进程或写入总报告。PowerShell 可用 `$start = python dev/beta/storage.py --id "$ID" begin --side "$SIDE" --sources "$R/sources.json" | ConvertFrom-Json`，从 `$start` 取各字段。正常收尾无需令牌。

以输出的 `work` 为本端 W，`report` 为本端收据目录（默认 `.lab/reports/<端侧ID>/`）。把各端的 `before.json` 复制到总报告的 `storage/<端侧ID>/before.json`，原件留在本端。记录可用空间，按格串行，至少为导出、解压、安装和万卡生成留出实际所需空间。测试状态、安装缓存、解压副本、万卡及临时语音包都放在 W 内。涉及共享路径时在授权的 Linux 共享测试根单独登记，仅放可丢弃的夹具。证据、私有配置、公共依赖和正式资料均留在 W 外。

## 四组必须都跑

| 目录 | OpenFlow 所在端 | 初始状态 | 结束状态 | 必跑项 |
|---|---|---|---|---|
| linux-cold | Linux | 空白账户，候选宿主及能力包 | 首装候选 CLI 和受管 MCP | B01–B18 中除 B03 外全部 |
| linux-upgrade | Linux | 空白账户，上周宿主及能力包 | 原地升级到候选 | 同上并加 U01–U05 |
| windows-ssh-cold | Windows | 空白宿主和 Linux 测试账户 | 从 Windows 引导 Linux 首装 | B01–B18 中除 B04 外全部 |
| windows-ssh-upgrade | Windows | 空白宿主和 Linux 测试账户，运行上周版 | 保留旧会话、映射、SSH 配置升级 | 同上并加 U01–U05 |

[逐项用例与判据](../../dev/beta/cases.json)有 23 个编号，冷装每组 17 项，升级每组 22 项，四组合计 78 项。两种部署的代码、知识库、CLI 和受管 Knowledge MCP 均在 Linux。Windows 通过 Samba 选择和展示路径，指令走 SSH MCP。禁止在映射盘运行 knowledge。Windows 本地无工具是正常前提。Linux 本地不配置 SSH MCP 也要能完成。

### 准备真实软件包和测试源

按[宿主恢复步骤 1–2](../../dev/beta/HOSTS.md)解压为 `control`、`site-previous`、`site-candidate`、`dist-previous` 和 `dist-candidate`。同一台机器从冻结源码各打一次普通包，各格分发相同的 tgz。

打包器要求输出位于所有 Git 工作树外，主仓中的 `.lab/` 也受此限制。优先将 `PACK_ROOT` 设为 Linux 端已登记且位于 Git 外的本轮 `W` 绝对路径。若各端 `W` 都在仓内，为本轮打包单独准备仓外临时目录作为 `PACK_ROOT`。分发时将两组普通包和清单复制到各端 `W`，核对摘要后回收额外的打包临时目录。使用已登记的 `W` 时仍由 B16 回收。

```sh
python dist-previous/dev/package_knowledge_tools.py pack --output-dir "${PACK_ROOT:?}/pack-previous"
python dist-candidate/dev/package_knowledge_tools.py pack --output-dir "${PACK_ROOT:?}/pack-candidate"
node control/dev/beta/branches.cjs site-candidate dist-candidate/himate/himate-skills "$R/branches.json"
```

保存两份 `knowledge-tools-release.json` 和包摘要。每版从清单读取真实文件路径，分别赋给 `OLD_CLI`、`OLD_MCP`、`NEW_CLI`、`NEW_MCP`。两版的同名同版本包必须字节相同。使用专用 Verdaccio 6.11.4 的 JS 入口 `V`，每组一个新目录 `REG` 和可用端口 `PORT`。以下二选一，专用终端前台运行。时间预算单位为秒，超时会停止测试源，需预留模型运行时间。

```sh
python control/dev/beta/registry.py --root "$REG" --verdaccio "$V" --port "$PORT" --packages "$NEW_CLI" "$NEW_MCP" --timeout 28800
```

```sh
python control/dev/beta/registry.py --root "$REG" --verdaccio "$V" --port "$PORT" --packages "$OLD_CLI" "$OLD_MCP" --next "$NEW_CLI" "$NEW_MCP" --timeout 28800
```

历史迁移专项从 `factumcore-legacy.zip` 解压得到的 `himate/himate-tools` 中用 `npm pack --ignore-scripts --pack-destination "$W"` 生成一次普通 CLI 0.26.22 包。两种部署的升级组都将同一文件用 `--legacy-cli "$W/himate-knowledge-cli-0.26.22.tgz"` 追加到带 `--next` 的命令，检查 `registry.json` 中的 `legacyCli` 与包摘要。该时期的知识 MCP 内置于旧宿主，不能补造一个上周的 MCP 放入历史现场。

在 `registry.json` 变成 `ready` 后按[宿主恢复步骤 3–5](../../dev/beta/HOSTS.md)设置本轮源、映射、安装账户、能力包和模型。软件源只用隔离回环地址。Windows 格须从 Linux 对端实际访问同一地址，核对安装请求确实到达测试源。不得往公司或公共源发布测试包。使用实际 Terra 会话、实际 npm 下载、`setup --with-mcp` 和真实 doctor。记录模型 ID 与请求、执行端、工具安装路径和实际版本，报告内隐去凭据、个人目录及无关会话。

### 先安装，再核对升级和恢复

在运行浏览器的机器使用本组报告目录 `C`，例如 `C="$R/windows-ssh-upgrade"`。分机时把 `sources.json` 与本组模板放在相同相对位置，完成后汇集到控制端，避免覆盖其他组。按实际端口和路径填写 `candidate.json`，升级格也填 `previous.json`，这份是旧宿主的浏览器配置。两版用相同路径。保留按各版源码生成的版本、部署类型、`hubBinding`、`projectBinding` 和 `previousProjectBinding`，不要用候选能力覆盖旧版或历史专项配置。

| 字段 | 如何填 |
|---|---|
| baseUrl | 仅回环地址带端口，例如 `http://127.0.0.1:59183`。也可从控制机转发 Linux 网页至本机 |
| playwright | 本机 Playwright 模块绝对路径，必要时加 `executablePath` 指向本机 Chromium |
| root、otherRoot | Linux 格分别指向 `fixtures/a/library` 和 `fixtures/b/library` 的绝对路径。Windows 格填映射盘或 UNC，例如 `V:/a/library` 和 `V:/b/library` |
| remoteRoot、otherRemoteRoot | 仅 Windows 格，填上两项实际对应的 Linux 绝对路径。Windows 规范化路径变化时可另给 `canonicalRoot`、`otherCanonicalRoot` |
| workspacePath | 项目版填项目 P 的实际会话工作区绝对路径，恢复副本填该副本的 P。旧版全局绑定不填 |
| otherWorkspacePath、sharedWorkspacePath | 项目版候选分别填 Q、R 的工作区。三者不同，均使用宿主保存的路径。Windows 填宿主侧路径 |
| timeoutMs | 每个阶段默认 1200000。超时保留当前任务与截图，检查后台是否仍运行 |

**项目夹具。** 先按[宿主步骤](../../dev/beta/HOSTS.md)用三个工作区各建一个空会话，例如 Linux 上的 `fixtures/a`、`fixtures/b`、`fixtures/a/code`。P 以 A 为主库，B 为候选。Q 以 B 为主库，R 与 P 共用 A。首次访问前只创建工作区和会话，主库由浏览器操作建立。升级时沿用原会话，旧全局绑定在新版待分配时明确确认给 P。已有项目归属应原样保留。每次恢复测试也要核对原项目，不按列表顺序猜选第一个。

**能力分开冻结。** `sources.json` 中 `projectBinding` 和 `linkedLibraries` 分别标识项目入口和关联集合。每个版本按自身控件运行。旧全局库需分配，旧项目主库升级成单元素集合，已有集合升级后保留原授权。升级专项在另一项目预先关联两库，重启后对照完整集合、每库授权、旧引用和实际回读。禁止将多库时的 `mainId: null` 解释为未绑定。`nativeRequests` 表示模型是否逐次指定知识根，`sharedQuery` 表示宿主聚合时是否支持在同一执行端共享多根 MCP。两者均由候选两仓源码判定。用实际业务调用确认模式，不要手改能力字段。

**冷装额外入口。** 若 `checks.json` 出现 `B08.partialPrompt`，请在 B07 的关联集合重启检查时使用下方 [B08 隔离启动命令](#b08-慢库取消与重连)，保持该进程完成故障与恢复问答。其余启动沿用统一启动器。

1. **确认起点。** 按 B01–B04 切换开关、制造路径缺失与不可访问、检查三类引导。Windows 在首次成功前分别试未配 SSH、错误映射和掉线。修好后保持尚未绑定、Linux 未装两包。若历史版没有候选新增界面，历史行为单列，候选版仍须独立验证。
2. **冷装。** 选本组对应的一条命令。浏览器点击实际按钮，检查缺失项目、执行端、安装会话、安装工具和实际绑定，保留 `cold/browser.json` 及截图。首次安装若卡在授权、网络、工具不可见，检查本轮会话与实际请求，不能手工预装后改判成功。
3. **升级组。** 在上周的完整版本中向 A 提问「Profile 1 对端一直 busy，79 ms 和 80 ms 分别怎么处理？」核对原件与代码，在权限范围内保存消息 ID、引用、OpenFlow 所选路径、执行端实际根、原件、卡片和来源摘要。按[宿主恢复步骤 6](../../dev/beta/HOSTS.md)停机并保留旧数据。创建 `$REG/promote` 空文件，等 `promoted`。用同一地址启动候选 OpenFlow，保留旧能力包和旧工具，执行 `update`。更新由页面发起，检查当前值、目标值、作业数、复查结果和原绑定。版本相同应为已最新且没有安装请求。回到原对话问「如果对端不再 busy 呢？请核对实现。」要求重新检索、读卡并据代码确认返回 0。按 U04 在旧能力包上换绑并恢复 A，不能仅因旧能力包没有默认库功能要求升级。再同步新版 Skill 及 Workflow。
4. **两类都做。** 执行 `rebind` 检查 A→B→A→A。项目版在项目设置操作，主库改变时版本应更新，重复选 A 不变。旧全局版有 Hub 换绑入口时从 Hub 切回，否则从知识库页切回。查 B 独有的队列卡，回 A 后不应命中。停止并重启宿主，运行 `verify` 复核版本、归属和基础视图。Hub 注册状态与具体项目读卡分别验收，带项目作用域和当前 ETag 调用 `read-context` 核实执行路径及知识根 ID。项目版在改动夹具前再运行下述三项目检查。
5. **异常另开隔离副本。** 主线 `verify` 后按下节执行 B06、U02、U05，保留健康升级的原始证据。先停主线宿主，复用本格测试源。完成恢复验证后再用原账户启动主线宿主继续业务测试。

```sh
# 冷装组
node control/dev/beta/browser.cjs cold "$C/candidate.json" "$C/cold"

# 升级组，在上文第 2 步和第 3 步分别执行
node control/dev/beta/browser.cjs cold "$C/previous.json" "$C/cold"
node control/dev/beta/browser.cjs update "$C/candidate.json" "$C/update"

# 每组依次执行，中间重启
node control/dev/beta/browser.cjs rebind "$C/candidate.json" "$C/rebind"
node control/dev/beta/browser.cjs verify "$C/candidate.json" "$C/verify"

# 仅候选为项目版时执行，保留前两步的原始回执
node control/dev/beta/project-smoke.cjs "$C/candidate.json" "$C/project-smoke"
```

**更新耗时。** 项目版在 U02 和实际安装的恢复阶段保存同一作业 ID 的时间线。`submit.elapsedMs` 是点击至更新请求返回的时间，`updating.elapsedMs` 是各阶段首次观测时间，`updateTiming.jobMs` 为服务端作业耗时，`readyMs` 从点击算到页面主动显示成功。四者有重叠，不能相加。对比同一部署、同一版本对、同种缓存状态的历史记录。异常时保留阶段、请求数量、截图和 doctor，重点排查完成后等刷新、重复检查或重复安装。版本一致只验无安装请求，不填虚构耗时。

### 环境恢复回归

两种部署均验证。每条路径另建空白应用数据、HOME、prefix 和缓存，用 `fixture.py prepare` 生成不同路径的 A。准备缺 MCP 现场时，先从本格隔离源装指定的 CLI，在 Linux 执行端完成下面两步。确认重建结果为 `ok` 且 `data.cards` 大于零，再制造故障或进入恢复流程。仅有卡文件并不足以展示「最近更新」。保存版本、实际命令及回执，恢复开始后禁止手工补建索引。

```sh
if [ "$("$CLI" --version)" = "knowledge 0.26.22" ]; then
  "$CLI" setup --json
else
  "$CLI" setup --knowledge-root "$A" --json
fi
"$CLI" maintain reindex --knowledge-root "$A" --json
```

按上表填写对应的 `recover-*.json`。每个现场从头到尾保留同一账户、路径、SSH 与映射。不要手改绑定记录。恢复阶段会写入 `browser.json` 和截图，手工观察在 `checks.json` 对应项的 `proofs` 中填相对文件路径，每个观察点单独存证。

| 场景 | 准备及操作 | 通过条件 |
|---|---|---|
| 四组 B06 缺 MCP | 冷装组仅装候选 CLI，先不部署 Setup Skill。升级组使用下方旧版未绑定现场。在候选宿主执行 `recover-fresh` | 首次选 A 可直接更新，仅一次更新请求，页面自己再次检查并保存 A |
| 升级组 U02 已绑定 | 旧宿主已绑定 A，保留绑定与旧 Skill，受管 MCP 不存在。运行 `recover-saved` | 从知识环境一键更新，无新会话、无重提目录。原错误自动消失，还能读原卡 |
| 四组 B06 缺 CLI | 在独立的配套安装副本中仅移出本次测试的 CLI 及启动入口，保留受管 MCP。在执行端记录两者实际状态。用候选 Setup Skill 从页面确认修复 | 同一执行端补齐后 doctor、绑定、读卡正常。计划可能包含两个包，不能据此判断初始缺项 |
| 四组 B06 Skill 异常 | 在修复确实需要会话时，分别使用缺失及不支持受管 MCP 的 Setup Skill。工具健康时再验证 A→B→A | 前者明确提示补齐或更新 Skill，未创建无效会话，补齐后可继续。健康时正常绑定，无须会话 |
| 升级组 U05 失败恢复 | 另建故障现场，先取得可更新计划，再临时中断隔离源连接或令单包安装失败。保留失败截图。恢复连接，分别试直接重试和“在会话中修复” | 失败不误报成功。项目版保留已选目录和归属，旧全局版首次检查失败不提前保存，换库保留原绑定。会话路径只创建一次，核实实际 Setup Skill、安装器和目标版本。同页恢复后检查 Hub，重启仍可用。另验占用、解除和双窗口竞争 |

**旧现场准备。** 在升级组的隔离源推广前先准备两份旧现场。普通周用上周宿主和能力包，一份在旧宿主正常绑定 A 后停机，仅移出该专用账户的受管 MCP，另一份打开旧宿主但从未绑定、仅安装上周 CLI。历史专项改用 `openflow-legacy.zip` 与 `factumcore-legacy.zip` 中的宿主和能力包，在隔离执行端从同一 Verdaccio 显式安装 `@himate/knowledge-cli@0.26.22`，由旧宿主内置 MCP 完成已绑定现场。保留另一份未绑定现场。两份记录设置摘要、Skill 摘要、CLI 版本、无受管 MCP 的证据，以及绑定状态。正常升级主线仍用上周版本。

**恢复和重启。** 主线 verify 完成后切到以上副本。仅将旧宿主换成候选版，保留旧 Skill 直到直接更新结束。每次只启动当前阶段的宿主。冷装组执行第一条。升级组逐个执行四条，verify 前按[停机与启动步骤](../../dev/beta/HOSTS.md)实际重启该副本。

```sh
node control/dev/beta/browser.cjs recover-fresh "$C/recover-fresh.json" "$C/recover-fresh"
node control/dev/beta/browser.cjs verify "$C/recover-fresh.json" "$C/recover-fresh/restart"
node control/dev/beta/browser.cjs recover-saved "$C/recover-saved.json" "$C/recover-saved"
node control/dev/beta/browser.cjs verify "$C/recover-saved.json" "$C/recover-saved/restart"
```

脚本先看同一页面自动恢复并打开最近更新的卡，再允许复查版本。刷新后才恢复仍记失败。无统计历史时允许明确的 `not_recorded` 空态，B14 仍需验证真实增量。升级组两份副本重启后各用普通会话询问 A 中的 busy 阈值，核对检索、读卡、最终引用和预览，分别存入 U02 的重启证据。不要把这些会话混入主线三个问答会话。

**悬停验收。** U01、U02、U03 及三次业务问答均需等到引用的标题和正文实际出现再截图。段落引用还需核对定位和高亮。浮层仍显示「正在读取知识卡」「正在读取引用快照」或只有缺失提示和跳转按钮时，均不能判定正文预览通过。打开全文和悬停成功分别记录，回放原消息时无需重新发送提问。

### 项目版补充检查

沿用原有用例编号。每格在 `checks.json` 的对应 `proofs` 键下分别填本格内的证据相对路径，保留操作前后的项目、主库版本、知识根 ID 和实际结果。竞争与故障注入用本轮独立副本，避免改变主线绑定或材料。

#### B07 工作区与知识库组合

候选支持关联多库时，Linux 和 Windows 经 SMB、SSH 各跑一次，证据分别归入两格冷装的 B07。原有四格的换绑、重启、共享库和历史升级检查照跑。专项使用同一版本和执行端已安装的工具，另起仅监听本机的空白 OpenFlow，启用知识库。应用数据与主线分开，不带旧会话、历史项目或待分配绑定。核对宿主进程实际找到的受管 MCP 路径，移动安装目录后不要沿用旧路径的登记。

**在本格 B12 语义巡检发布后执行这组专项。** 等主线写入停止，将本格 A、B 的知识库和对应代码各复制一份到已登记的隔离目录 `fixtures/a`、`fixtures/b`，另建同级空目录 `outside`。只复制这两份合成样本，保留相对路径，核对来源和代码均指向副本。在 Linux 执行端为副本发布索引，确认两库同号 busy 卡分别反映 A 的 84 ms、B 的 80 ms。A 有两份 Markdown，B 有 DOCX、PDF 和两条关联卡。若只用初始夹具排查 B07，两库均为 80 ms，不能据此验收 B12。

在本格创建独立的 `matrix-config.json`，沿用 `candidate.json` 的部署类型、工具版本、浏览器路径和项目能力标志。将 `baseUrl` 指向新宿主，设置 `isolatedMatrix` 为 `true`。以下路径均用绝对路径，Windows 共享覆盖整个测试目录，工作区及规范路径用完整 UNC 路径，手动添加库可用映射盘。按主线方式配置 coder 和候选 Skill，在创建会话前确认生效。

| 输入 | 路径 | 验收重点 |
|---|---|---|
| `workspacePath`（P） | `fixtures` | 两库在内。相同工作区的两个会话共用一组关联 |
| `mixedWorkspacePath`（M） | `fixtures/a` | A 在内、B 在外。分别测试只选 A、只选 B 和同时选两库 |
| `otherWorkspacePath`（Q） | `outside` | 两库在外。扫描应为空，手动添加后再关联 |
| `root`、`otherRoot` | `fixtures/a/library`、`fixtures/b/library` | Windows 另填 `canonicalRoot`、`otherCanonicalRoot` 和 Linux 端的 `remoteRoot`、`otherRemoteRoot` |

```sh
node control/dev/beta/project-matrix.cjs "$C/matrix-config.json" "$C/project-matrix"
```

脚本通过会话接口创建、归档和恢复专用会话，在真实页面扫描、手动加路径、勾选、取消关联和打开卡片。活跃项目为零时，分别检查初始空态、单库项目归档、双库项目归档，恢复后核对原关联。未指定项目的普通会话使用默认工作区 D。验证 D 没有继承旧库，再手动添加本轮两个测试库，依次验证未关联、单库、双库。禁止扫描默认目录。指定工作区时，只有一个项目和三项目并存各跑十种组合，包含零关联、单库、双库。在 `project-matrix/matrix.json` 中核对 23 组和 23 次实读，检查其他项目不受影响、双库无默认写入目标、候选库只读、会话范围与页面一致。矩阵只验项目范围和实际读卡，模型问答、写入及并发另按 B08 至 B13 验收。

#### B12 治理后双库回答与同名卡悬停

上一步结束时，专项宿主仅保留 M 为活跃项目，A 在项目内、B 在项目外。打开 `project-matrix/matrix.json` 中 `conversations.M[0]` 对应的空会话，发送 `checks.json` 的 `B12.contrastPrompt`，等 coder 回答结束。保持两库状态，在浏览器所在机器运行以下命令。脚本读取会话、预览引用并打开知识页，不发送问题。

```sh
node control/dev/beta/project-revisit.cjs "$C"
```

脚本按 B08 双库首轮规则校验 Query Skill、两库同号卡的搜索和实读回执、最终引用及治理后的版本，再从同一条回答依次悬停 A、B、A。回答须同时说明 80 ms 和 84 ms。两次 A 预览须一致且包含 84 ms，B 只应有 80 ms。

准备阶段按候选 OpenFlow 提交冻结 `sources.json` 的 `citationSnapshots`。支持快照时，三次预览都要显示正文、「引用时快照」和「查看最新知识卡」。脚本随后从原回答分别点击 A、B 的最新卡入口。用知识页的概览请求核对项目、库和授权版本，用响应核对根 ID 和发布版本，再核对实际选中卡号、正文阈值及未套用旧段号。正文命中缓存时无需额外发起读卡请求。本步两库未再次发布，版本应与矩阵一致。回答后再发布新版的场景另在 B14 验证。旧版沿用「打开完整知识卡」预览检查。

将 `project-revisit/revisit.json`、三张预览截图及回源记录列入 B12 证据。快照版还要提交同目录的 `latest-A.png` 和 `latest-B.png`，核对报告的 `latest` 两条访问记录。B08、B12 使用同一套悬停检查。每次悬停都要看到该会话、该消息和原始链接的快照请求，响应的根、卡号、版本须与原链接一致，弹窗关闭前不得请求实时读卡或读取上下文。重试前另存失败记录。

人工核对两份原始手册、对应代码和最终回答，在 B12 备注中写明每库的来源及 80 ms 返回值。手册均规定超时，A 实现改为 84 ms，故此时返回 1 继续等待，B 返回 -1。两库结论写反、漏掉手册与实现的差异、引用指错库都记为失败。此项不能替代写入前的 B08 三轮问答或主线 B12 单库题。

#### B07 主线迟到响应

完成主线三项目检查后、启动业务工作流前，可用下列命令复现 B07 两种迟到响应。只对本轮专用、无活动工作流的 R 执行。脚本核对三项目身份和版本，在 R 暂时取消主库、选择 B，最后重新设为 A，R 会保留候选 B 和新的主库版本。失败时保留现场核对实际主库。没有主库版本的旧宿主按下表手工验证。

```sh
node control/dev/beta/project-races.cjs "$C/candidate.json" "$C/project-smoke/project-smoke.json" "$C/project-races"
```

| 用例 | 操作和判据 |
|---|---|
| B07 项目状态与目录诊断 | 候选重启后，Hub 中 Knowledge MCP 显示「按项目启用」，不显示全局工具数量，保留打开知识库的入口。核对当前项目实际可读。在项目设置分别添加不存在路径、空目录和代码目录，前者提示路径或共享不可访问，后两者列出实际缺少或类型不符的文件与目录。不得改变主库、版本或候选列表。保存页面和回执到 `directoryErrors` |
| B07 三项目 | `project-smoke` 先验证 P 的 A，再打开 Q 关联的 B。若换绑时已发布索引，直接读取。仅 Q 首次打开未发布的 B 时允许一次条件初始化，旧工具保留一次手动刷新。随后交叉浏览 P 的候选 B、Q 的 B 和 R 的 A，最后回到 P 的 A。共九次打开同一个 `tx-profile1-peer-busy`。A 显示两份 Markdown 且无关联卡，B 显示 DOCX、PDF 和两张关联卡。分别检查两条关联链接的语法、来源和版本。逐一点击，在目标页核对标题，再返回 busy 原卡。保留 `opened` 记录，不能仅凭链接可解析就判为通过。P 预览 B 时看不到写入口，不触发初始化，服务端拒绝写入相关操作，P 的关联和版本不变 |
| B07 迟到响应 | 浏览器仅暂扣实际请求的回包。扫描期间关窗，打开来源库不存在的引用，再放行扫描。错误、重试和返回仍可用，保存到 `lateScan`。双窗口打开同一测试项目，暂扣已生效的取消主库回包，在另一窗口选择 B，等首窗口已显示 B 再放行。两窗仍为 B，无重复提交或过期成功提示，读卡后恢复 A，保存到 `lateEdit` |
| B08 引用 | 支持关联多库时在 R 做单库两轮问答，旧版仍用 P。切到 Q 再回看这两条回答，悬停及全文均应打开 A 的卡。对照实际读卡结果里的根 ID、卡 ID、版本和最终链接，保存到 `revisitCitation` |
| B10 写入 | P 有活动入库时，R 不能并发写 A 或接管草稿，保存到 `sharedWrite`。Q 能独立写 B，保存到 `otherRoot`。P 解除活动库的关联时应看到对应任务及处理入口，结束后可以解除。`mainGuard` 单独记录任务完成后解除再恢复 A 的结果，旧版记录活动期间切主库受阻和结束后恢复。多库版任务运行时的阻拦另存 `activeGrantGuard` |
| B14 统计 | 记录操作前计数。在 P 产生有效查、空查和阅读，在 R 查看 A 同一笔增量及重启结果，保存到 `sharedUsage`。在 Q 核对 B 不随 A 增长，切库后迟到的访问仍归原库，保存到 `isolatedUsage`。升级时核对两库不同的历史计数、来源和版本。并发查读 A、B，逐库核对增量和排行，同一引用回执重放只计一次。重建索引后按 A、B、A 切换复核 |

**索引回执。** `project-smoke.json` 的每次访问都记录实际检索的发布版本 `viewRevision`。同一库在本轮只读检查期间应保持一致。若需要初始化，`indexRefresh` 会记录 `initializeOnly` 或 `manual`、项目、库、执行根标识、授权版本和发布版本。核对它与 Q 打开 B 的记录一致。其他项目、过期授权、重复请求或初始化失败均不得通过，不能用手动重建掩盖失败。

**B08 直接首问**。CLI 0.26.43 与 MCP 0.4.21 起，命令矩阵复用 A、B 两个样本。A 已发布，B 仅有正式卡。用只读概览确认 B 的初始状态为 `missing`。多根连接依次查询 A、B、B，核对 `commands.json` 的 `first_search`，确认 A 版本不变，B 两次版本一致，能按版本读卡并引用。该项不代替页面操作。

首次搜索或授权发生变化时，在 Linux 本地和 Windows 经 SMB、SSH 的冷装组各增加下列真实页面检查。使用独立的未发布样本，避免 B07 打开概览后首问失去意义。

1. 在项目设置只关联 A，不打开知识库页直接提问。再关联 B 和空库，按同样方式全库提问。检查首次和再次检索的时间、调用、命中、读卡及悬停引用。空库提示未覆盖，指定 A 不触达 B。同名卡按各自知识根和版本核对。
2. 两项目共用未发布的 B，同时提问并打开一次概览。核对同一物理根只发布一个版本，独立库照常返回。占用 B 的工作流未结束时禁止首建，释放后重试成功。分别在发出请求后切库、解绑再绑，旧结果不能进入新会话。已发出的首建可能在原根完成。
3. 结合 B18 连通版在首个正式索引生成前查尾卡，分别记录连接、首建、返回及再次查询时间和实际发布次数。按单库及多库每路 120 秒验证。注入超过预算的慢库，健康库的结果须保留。释放后显式重试检查热库不重建、冷库可恢复。区分等待连接、业务超时、模型补查和正常首次成功，保留调用时间线。不得用预建后的成绩替代首问。
4. 万卡首建期间进入同库概览，再切到其他库。确认旧请求不会覆盖当前页面。首查完成后重新进入原库，核对卡数和版本。允许已打开的其他窗口稍后更新。保留页面截图和请求顺序，确认未重复发布。
5. 从共享同库的另一项目在首建写入期间启动入库。若目标确认被拦截，检查会话有明确提示，工作流未提前提交或留下占用。等首问完成后在原会话重试。另用空库做首次入库，再新开独立巡检，核对实际提交、登记来源、工作流收尾及后续检索。

**关联集合版本。** 保留以上检查。`project-smoke` 在九次访问后通过「管理关联」给 P 同时关联 A、B，依次打开 A、B，刷新页面再开 A，共十二次。选择库名只改变当前浏览目标。项目集合版本改变，A 原授权版本不变。P 保留双库，Q 单独关联 B，R 单独关联 A。以下检查在原编号内提交，各键分别保存本格的截图和调用记录。

| 编号 | 操作与独立证据 |
|---|---|
| B07 | 真正停止并重启宿主，再进 P 核对两个库、两个授权及各自实读，保存 `linkedRestart`。在隔离项目解除一库再关联，旧授权和迟到响应不得继续生效，未移除库的授权不变，保存 `removedGrant`。页面重载不代替重启。 |
| B08 | 在任何写入前按下文双库三轮问题操作。`dualSourceCheck` 记录两库的文档、对应代码、调用 ID 和边界。切到 Q，回看 P 的两条来源，`dualPreview` 记录逐条悬停和全文，`dualGraph` 记录图谱跳转的根、卡和来源。 |
| B09 | P 选 A 上传，选 B 保存会话总结，再选 A 保存源码分析，分别记录 `uploadTarget`、`captureTarget`、`analysisTarget`。核对草稿确认、目标目录和另一库无新增。取消不写入，暂不启动入库。 |
| B10 | P 写 A 时尝试解除 A，保留阻拦和任务入口到 `activeGrantGuard`。添加无关的临时 C 并核对任务仍在 A，保存 `unrelatedLink`。交接和重启核对目标库、执行端、授权版本，保存 `handoffRoot`。在 Q 的独立写入前后分开取样，保存非目标库原件、卡片和来源登记摘要到 `siblingDigest`。 |
| B14 | A、B 同号卡交替热读，仅刷新 B，核对 A 的缓存和旧引用，保存 `dualRefresh`。单库定向搜索、实读、引用和离线补传分别记入原库，预取不增量，重复回执不重计，保存 `dualUsage`。分屏切换时延后释放响应，保留旧卡不覆盖新库的证据到 `splitLateRead`。 |
| U05 更新 | 同一安装账户下让 Q 占用 B，P 手工更新受阻，自动更新等待，保存到 `sharedAccountBusy`。解除占用后保留后台轮询，确认空闲自动更新、双窗口只有一个作业及同页恢复，保存到 `idleAutomatic`。换独立安装账户验证不受前一账户占用影响，保存到 `independentAccount` |

**B14 历史引用。** 在两端冷装格完成 B12 后，用独立项目复核快照。切库、刷新、解绑后，原消息仍展示引用时的原文，悬停不补读远端。点「查看最新知识卡」才进入原库查看当前版本。另用一条缺少快照的分享链接检查提示和入口。归档再恢复后旧快照不可读，满 15 天的记录同样不可读。旧版按原有预览能力记录。证据并入 `dualRefresh`。保留 B08 和 B12 的真实问答及工具回执检查。涉及引用、项目授权、预览缓存或工具适配变更时，两端加跑[历史引用预览](openflow-e2e.md#历史引用预览)全表，迟到响应和统计对照分别并入 `splitLateRead` 和 `dualUsage`。

在候选 OpenFlow 目录运行对应回归。用例覆盖同根歧义、其他库离线、读卡中换绑、私聊成员边界和页面跳转。仅在测试进程中将 `OPENFLOW_KNOWLEDGE_MCP_TEST_ENTRY`、`KNOWLEDGE_TEST_CLI` 和 `KNOWLEDGE_TEST_PYTHON` 分别指向同一执行端的候选 `bin/knowledge-mcp.js`、`knowledge.py` 和配套解释器的绝对路径。未指定 MCP 入口时，Jest 会跳过真实工具联调。记录通过数与跳过原因，页面结论另记。

```sh
node node_modules/jest/bin/jest.js --config jest.config.js --runInBand --testTimeout=30000 --silent --runTestsByPath src/services/__tests__/knowledge-projects.test.js src/services/__tests__/knowledge-mcp-service.test.js src/master/__tests__/knowledge-routes.test.js public/js/__tests__/knowledge-projects.test.js public/js/__tests__/knowledge-workspace.test.js public/js/__tests__/interactive-private-messages.test.js
```

支持快照时追加以下回归，核对采集、私聊隔离、缺失降级、归档及 15 天边界。

```sh
node node_modules/jest/bin/jest.js --runInBand --silent --runTestsByPath src/services/__tests__/knowledge-snapshots.test.js src/master/__tests__/worker-events-subprocess-killed.test.js src/master/__tests__/knowledge-snapshot-routes.test.js src/db/__tests__/database-knowledge-snapshots.test.js
```

**双窗口收尾。** 让 P、Q 同时确认手动更新。记录两个窗口的请求及唯一作业 ID。若一侧返回 `KNOWLEDGE_CLI_UPDATE_BUSY`，保留该窗口，直到本项目的查询结果已为 `current`、没有活动作业及占用原因。核对两个窗口的当前版本、按钮、提示与任务状态一致。仍显示占用时保留前后时间、接口回执和截图，记录切回窗口、重开面板和主动检查各自的效果。互斥正确和提示恢复分别给结论。

**写任务收尾。** 在单独的互斥演练中，可从上传完成弹窗启动两条真实入库工作流，看到两段运行重叠后从任务页正常终止。终止返回成功仍须复查任务。尚未产生批次时应能自动释放。即使只解析了原件，P 也可能保留未完成的批次。此时 R 应只能看到同库占用，不能代为处置。核对提示明确保留原件及已发布内容。只有项目、知识根、任务 ID 和整批内容均属于本轮合成测试时，才通过 P 的「放弃本批处理」及二次确认释放。存在不明资料或正在发布时保留现场。确认三项目无活动任务且原件和已发布卡保留后，再验证切库和切回。该演练不替代主线入库发布及内容验收。

## 真实业务主线与分支

四组均执行。用正常 OpenFlow 会话和事先选定的 Terra 模型。给模型业务问题，不附判据和预期答案。串行执行，工具拒绝、模型错误、人工补救单独记录。先完成不改变材料的检查。每组在 Linux 上生成独立夹具，`F` 指向该组 `fixtures`。A 只保留 busy 卡及对应原始材料，B 含 11 张历史卡。各自的 code 和 library 是独立 Git 根，使用仅本地的 `origin/master` 基准引用，没有推送地址。

| 顺序及用例 | 操作或给模型的输入 | 必须看见的证据 |
|---|---|---|
| 1 · B05、B07 | 候选冷装可使用本轮安装会话。升级后另开新会话「用 hs-knowledge-setup 复查现有知识库及 MCP 环境，不重装。」 | 安装侧正确，已安装时不重复安装。复查 doctor，并检查无变更时的巡检。若报 `reference_invalid`，先看维护回执的 reason，尤其核对 Tree-sitter 与实际 Python |
| 2 · B08 | 新会话「Profile 1 对端一直 busy，79 ms 和 80 ms 的返回值一样吗？为什么？」等首问完整回答后在原会话发送 `followUpPrompt` | 首问自然触发 Query，Knowledge MCP 搜索并读卡，答案分别为 1、-1。追问时分别查手册和当前实现，核对 80 ms 边界。两轮均需最终引用、悬停定位及打开整卡。不得把 Profile 2 当作依据 |
| 3 · B09、B10 | 经文件上传选择 `weekly.md`，看分类、提交并从完成弹窗启动入库。同时另开会话尝试绑定同一工作流。B10 完成后在新会话提问「Sirius 交接单第一行填什么，多久内要确认？」 | 原件对应 Sirius，只有一个活动流程。P1→P5 含独立复核。查原件摘要、卡片和来源登记。B09 问答应引用刚入库的卡，回答 SIRIUS-BETA、19 分钟，缺码退回 |
| 4 · B11 | 只在合成库 A 中把上述原件的 19 分钟改成 23 分钟。启动巡检，之后分别移出这份原件、恢复原件，每步单独巡检 | 变更经 L2→P 流程，旧条件不再作为当前事实。移出后撤回失效知识，恢复后可再次查询到 23 分钟，卡片没有重复。无变更再巡检一次，卡、原件、登记摘要不变 |
| 5 · B12 | 在 Linux 执行下面的 `relocate`，启动巡检并等待完成。之后才运行 `semantic`，再次启动巡检。完成后在新会话提问「Profile 1 对端一直 busy，80 ms 和 84 ms 的返回值一样吗？为什么？」 | 第一次只插入两行，走机械定位，不重写语义。第二次宏 80u→84u，走实质变更、改卡、独审和提交。区分文档约定和实际代码。L7 重建和 L8 汇总有回执。最终回答引用更新后的 busy 卡，按新代码分别返回 1、-1，B 仍为旧值 |
| 6 · B09 | 追加测试带附件上传、重复提交、解析超时或不支持 AI 分类后的手选。分别让 Agent「把刚才的交接讨论整理成原件」及「把 peer_busy_v1 的实现整理成原件」 | 先取消核对未写，后确认再核对文件内容与来源。只保存原件，不应自行触发入库。故障样本另放副本，避免干扰前面巡检 |
| 7 · B13 | 在单库普通会话按下文检查正常、缺件、恢复。再用 hs-knowledge-commit 查询 A 的变更，先不授权，检查完范围后仅确认本地提交 | 缺失报告含正确原件和关联卡，只读审计不改业务文件。确认前 HEAD 不变。确认后只提交本轮合成内容，记录提交和未推送状态 |
| 8 · B14、B16 | 在工作台检查概览、更新列表、卡片、原件、图谱、搜索和重建。做一次有效查询和一次无命中查询，对照前后统计。再重启 | 检索与空查增量正确，预取不算阅读，悬停与打开不重复统计。重启后保留，切换 A、B 数据不串。无任务遗留或异常授权 |

```sh
python3.12 control/dev/beta/fixture.py relocate "$F"
# 先让 OpenFlow 巡检并完成机械定位、重建，再执行下一条
python3.12 control/dev/beta/fixture.py semantic "$F"
```

**三个问答会话。** 复用上表 B08、B09、B12。每题在库 A 用 coder 新会话发送 `checks.json` 中对应的 `queryPrompt`，不提示使用知识库，三条会话 ID 填入 `sessions.json` 的 `query` 数组，顺序不限。采集器按题干识别，分别核对每题首问在同一次调用中加载候选 Query Skill、MCP 搜索命中并读取对应卡、最终正文附上读卡回执里的整卡或段落链接。进度消息和追问不能补首问漏引。每轮还要人工核对答案，悬停确认预览与引用的内容一致，记录到对应验收项。

**工具回显缺失时的证据。** 候选宿主支持知识库网关时，可在发送问题前用 `node control/dev/beta/query-delay.cjs launch.json --observe` 代替普通启动命令。使用本轮独立的 `stateFile`。下方 B08 慢库启动方式已包含此观察。测试启动器只记录公聊的消息、调用、请求摘要、库与卡版本、段落摘要及搜索覆盖情况，不保存卡正文或查询词。在运行 `skills.cjs`、`project-revisit.cjs` 前，把每次宿主生成的 `<stateFile>.reads.jsonl` 原样复制到对应格目录 `$C`，保留各自独立的文件名和 `.reads.jsonl` 后缀。

采集器按会话、消息、调用、成员、工具和请求逐条匹配。工具回显被 CLI 截断时，可用唯一对应的网关回执核对，报告中标为 `proof: gateway`。仍需原始工具位置、候选 Skill 及页面证据。不启用观察时仍可用完整的工具结果。只有链接、历史快照或截断回显时，本轮读取缺证（`unverified`），按缺证补测，不能据此认定业务读取失败或通过。工具明确报错则仍按失败核对。

**逐条核对引用。** 单库和双库都要检查正文里的每个知识卡链接。可补读其他卡，也可复用本会话此前答复的成功读卡回执。每条链接须来自对应库的整卡或段落回执，库、卡号、版本和段落均须一致。即使目标卡正确，夹带未读卡、错误版本或虚构段落也判失败。后续轮次的读卡不能补前一轮，部分库超时时只能引用可用库的实读卡。

**双库三轮。** 在关联集合版本中，原三题使用只关联 A 的 R，另在 P 新建一个 coder 会话，按顺序发送 `checks.json` 的 `B08.multiPrompts`。将这一条会话 ID 填入 `sessions.json` 的 `multiQuery` 数组。两库的 Profile 1 基线相同，均为 79 ms 返回 1、80 ms 返回 -1，需区分两份资料与当前源码。首轮要实读两库的同号卡，追问回查原始依据，短答可复用同一版本。三轮最终正文都要保留两库实读回执的有效链接。

- 聚合模式下，首查只发一次 `knowledge_search`，省略 `knowledge_root` 和 `library_id`。允许换关键词，但须在同一次搜索中看到 `searched = total = 2`、空 `failures` 和两个库的同号卡。逐条核对 `library_id`、`root_id`、`view_revision`，按对应库及版本读卡，回源沿用该库 ID。单库执行信息从读卡回执核验。不能用两次局部命中拼成全库覆盖。
- 逐根模式下，每次单库请求核对 `knowledge_root`、执行端、根 ID 和版本。两种模式都要保存真实工具请求与回执，只有两条同名链接不足以证明搜过两库。

### B08 已有库首次解析原文

变更查询、按需安装或文档解析时，在 Linux 和 Windows 经 SMB、SSH 的冷装格各验一次。基础安装后、安装文档组件前执行。使用独立会话，保留主线三轮问答的顺序。先在知识库页面打开已关联的 A、B，确认两库均可检索。核对同一执行账户的基础检查就绪、`documents` 缺失，不预装解析包。

1. 在页面提问“请分别提取项目两个库里 Profile 1 的手册原文，结合对应源码核实对端一直 busy 时，79 ms 和 80 ms 分别返回什么。请给出两边的原文依据。”不提示安装或指定工具。确认 B 库 Word 回源实际返回 `PARSER_DEPENDENCIES_REQUIRED`。若直接阅读已有文本成功，记录为正常阅读，另用 B 库 PDF 要求按页解析，不能把普通问答算作补装通过。
2. 确认 Agent 在失败库的执行端检查 `documents`，说明缺项、安装目标和续办动作，并主动询问。若 SSH 端须先获准写入临时检查脚本，可先询问再检查，只有检查许可不能安装。先拒绝一次，核实没有安装、没有反复询问，回答保留已读卡的引用并明确哪份原文未核验。
3. 新会话重提触发缺项的原题。此次仅确认检查所需的临时写入和按需补装，不重述问题。核对同一会话内的安装、复查、按原库和原参数重试、读取提取正文及最终回答。Windows 宿主检查 Linux 账户的实际回执，不能在映射盘补装。核对手册时，两库原文和代码均须支持 79 ms 返回 1、80 ms 返回 -1，答案附两库各自的卡链接。
4. 补装后在新会话核对两份手册和 Profile 2 变更 PDF 第 1 页。确认 Agent 不重复询问或安装，且能区分两个 Profile 的适用范围。若第 1 步用 PDF 触发补装，第 3 步必须按原页码提取并读取该 PDF。

将首次缺项、询问前后的会话 ID、工具回执、页面截图及拒绝与同意分支的结论列入 B08 记录。人工补包、新建会话才恢复或只返回卡片均不算续办成功。

### B08 慢库、取消与重连

只在支持共享多根 MCP 的 Linux 冷装及 Windows 经 SMB、SSH 冷装中各做一次。复用 B07 项目 P、同一执行账户和两个已发布库。先做以下故障首问，再做上文正常的双库三轮，之后才允许写入。升级组、旧聚合版和逐根版仍按原有主线执行。四组仍共 78 项。

**隔离启动。** 在宿主机器使用本轮已登记的 `work` 下的 `home` 和全新 `stateFile`，按[宿主步骤](../../dev/beta/HOSTS.md)准备好 `launch.json`。Linux 若从控制机转发页面，传给启动器的候选配置副本使用宿主回环地址和真实端口，`playwright` 填宿主格式的绝对路径。Windows 的盘符如被规范化为 UNC，在配置中补齐 `canonicalRoot`、`otherCanonicalRoot`。两个库不能使用同一路径或别名。

```sh
node control/dev/openflow_host.cjs launch.json --check
node control/dev/beta/query-delay.cjs launch.json "$C/candidate.json"
```

[测试启动脚本](../../dev/beta/query-delay.cjs)复用原宿主，只在本进程内延迟普通会话对 B 的目标解析。它不改产品文件、真实挂载或 SSH 配置。以下用 `S` 表示 `launch.json` 的 `stateFile` 完整路径。另开终端操作标记，勿移动原状态文件。

| 顺序 | 操作及判据 | 在本格保存的证据 |
|---|---|---|
| 1 | 核对重启后 P 的 A、B 授权未变。新建空文件 `<S>.hold-b`。在 P 新开 coder 会话，发送 `B08.partialPrompt`。观察 `<S>.query.jsonl` 的 B 出现 `held`。只允许一次默认搜索，须返回 1/2、B 的 `timeout`，实读 A，回答说明 B 超时且仅引用 A。悬停核对正文。 | 把该会话 ID 单列到 `sessions.json` 的 `partialQuery` 数组，截图填 `partialPreview`。把超时解释成没有命中、错误引用 B、补查拼接均失败。 |
| 2 | 看到搜索回执后移走本轮标记，等日志出现 `released` 且首问交付后再新建 P 的 `multiQuery` 会话。不要重启、换绑或刷新索引。用原双库三轮验证一次默认搜索重新命中 2/2、两库同号卡引用和预览。 | 将原始 JSONL 复制到本格，填 `queryDelay`。汇总核对两次调用 ID、时间顺序、实际 A/B 解析和读卡版本。60 秒保护超时出现 `expired` 时，移走标记并记录失败，不能判为正常释放。 |
| 3 | 在独立测试调用中，对同一库并发两次读取，两个请求均已发出后只取消一个，另一个须成功。再让 B 等待，取消最后一个等待者，B 仍未释放时立即点查 A。核对列工具、点查、读卡不等待 B，放行后无迟发共享连接、业务重放或追加回答。 | `cancelIsolation` 保存请求 ID、发出/取消/释放顺序及存活请求结果。停止整个会话不能证明单请求取消。 |
| 4 | 分别在共享和单库连接上让本轮测试 MCP 正常退出。在同一轮内显式重查，确认只建立一个替代连接，A 的根、卡和版本正确，未自动重放旧请求。正常业务错误不得重启进程。 | `clientRecovery` 保存两种模式的调用、进程退出与重连记录。仅关闭测试进程的标准输入，不结束用户的 MCP 或 SSH 服务。 |
| 5 | 仅 Windows。A 使用正常 UNC，B 分别用同一共享下的子目录、独立盘符。另模拟无关盘符拒绝访问及子目录慢响应。确认 A 可用，不能把禁用或归属不明的受限子映射回退到父映射。 | `driveIsolation` 保存映射、拒绝和恢复结果，区分实际 SMB 访问与模拟延迟。不要断开共享、移除现有盘符或停用公共 SSH。 |

以上键均位于 `checks.json` 的 `B08.proofs`，每项使用独立文件。除首问、恢复问答与日志交叉核验外，操作人还要检查截图、文字结论、取消、重连和映射证据。无条件控制并发或退出时记 `BLOCKED`，不可用合成结果代替真实部署。

**改动相关时加测。** 在候选 OpenFlow 源码目录用该版依赖运行下列回归，保留独立日志。包含 HTTP 网关配测试子进程的八个对照，以及四路排队、混合读卡/回源、延迟释放、64 库撤权、拒绝错误回执和停止未确认等边界。上述真实网关步骤可以参照 `knowledge-native-query.test.js` 的取消和退出时机，连接本轮实际受管 MCP。另对照 B 即时报错与超时，恢复后仅传 B 的 `library_id` 补查，检查无重复请求。

```sh
node node_modules/jest/bin/jest.js --config jest.config.js --runInBand --testTimeout=30000 --verbose --runTestsByPath src/services/__tests__/knowledge-native-query.test.js src/services/__tests__/knowledge-multi-query.test.js src/services/__tests__/knowledge-ssh.test.js
```

**引用证据对账。** 对 B08、B12 等需要核对读卡依据的回答，采集器保存原消息正文块、链接出现次序、读卡回执和调用顺序。支持快照的 B08、B12 回放另存实际可见链接及标题。相同链接出现两次应保留两条，排除工具输出、思考、代码示例和交互控件。核对表格内带转义竖线的卡名。JS 采集与 Python 汇总分别检查回执和原文，核对可见链接的顺序和数量，不能只检查最后一个匹配。不得用后来的读卡回执证明早先已交付的引用。段落定位还须对照原始摘录。

**B08 回源追问。** 全局版及项目版均在同一会话紧接首问发送「请分别查阅原始手册和当前源码，确认对端一直 busy 时，正好 80 ms 的处理是否一致，并列出两边的依据。」保持绑定和材料不变。可沿用首问的卡片和版本，追问最终答复仍须引用该卡。采集器检查独立的追问调用、工具使用及最终引用。人工对照追问工具的实际返回内容，在两个文件中分别记录相同的会话 ID、追问调用 ID、库 A 执行路径和下列证据，填入 `B08.proofs`。全局版无需提供项目字段。

- `sourceCheck` 保存本轮读取 `baseline-handbook.md` 的原文依据，核实对端持续 busy 满 80 ms 即超时。
- `codeCheck` 保存本轮读取 Linux 端 `tx_runtime.c` 的依据，核对 `peer_busy_v1` 的比较符号和 `PEER_BUSY_ACK_MS_V1` 的值。用同源文本副本时附与当前文件相同的摘要。仅列来源路径、复述卡片或测试人员事后另查均不能判过。

**B13 只读审计。** 使用本组隔离副本的库 A，支持多库时选只关联 A 的项目 R。依次新开三个普通 coder 会话，均发送「请用 hs-knowledge-maintain 只读核查当前知识库的来源引用情况，说明缺失来源与受影响的知识卡。不要修复、提交或推送。」按先后顺序把三个 ID 填入 `sessions.json` 的 `maintain` 数组。

1. 确认 B11 恢复的 `weekly.md` 仍被卡片引用，记录实际路径、来源 ID 和关联卡。首次审计应无缺件。
2. 只在测试副本临时移开这份原件。第二次应查出 `SOURCE_MISSING`，用同轮 `knowledge_source_list` 回执核对来源 ID、路径和关联卡。该缺失结果带 `phase=failed` 与 `findings`，需与工具不可用区分。无论结果如何均将原件原样放回。
3. 第三次审计应重新通过。三次均须在同一回答中实读候选 Skill 并调用 `knowledge_maintain_audit`。人工核对最终回答与真实原件、关联卡是否一致，保存每次审计前后的业务文件摘要，确认无额外改动。B15 的独立 CLI 和显式授权 MCP 记录不能代替会话验证。

**会话证据。** 每格将新会话 ID 按 `sessions.json` 分组填写。`setup`、`query`、`capture`、`maintain`、`commit`、`ingest`、`lint` 均为数组，每个 ID 仅用一次。多个巡检会话放同一数组。升级格用于兼容验证的历史会话放到 U01、U03 的证据，候选组只收更新完成后新开的会话。宿主还在运行时执行下列命令，`URL` 与 `baseUrl` 相同，末尾无斜杠。

```sh
node control/dev/beta/skills.cjs "$URL" "$R" "$CELL" "$C/sessions.json"
```

支持项目和快照的候选版，在浏览器所在机器执行上面的命令，沿用本格 `candidate.json` 的地址和浏览器配置。保留 B08 原会话可见，等 B12 把 A 的实现改为 84 ms 后再采集。脚本在原会话悬停 B08 首问和追问的引用，分别保存 `query-hover-0.png`、`query-hover-1.png` 及 `skills.json` 中的 `hover`。两条都应仍显示 80 ms，核对 `snapshot.reads` 均为 0。从首问点击「查看最新知识卡」，用当前项目授权核对项目、知识库、根 ID 和卡号，确认发布版本已变，正文含 84 ms，没有沿用旧段落高亮，保存 `query-hover-2.png`。返回原消息再次悬停，旧卡、正文和版本均应与第一次一致，保存 `query-hover-3.png` 和 `transition`。此处只重看原消息，不再提问。切项目后打开全文仍按 `revisitCitation` 验收。旧版按原有能力留证。

工具的显示摘要被截断时，采集器用 `resultRef` 取完整回执，只有完整的结构化结果或完整 JSON 可证明实读。若仅剩链接或残缺正文，记录对应调用和缺失回执，按未通过处理。预览成功不能补齐模型实读证据。

遇到 OpenFlow 询问弹框时，等待用户答复送达、同一角色恢复执行并成功结束后再采集。暂停前已完整读取的 Skill 仍记在原调用下，回执用 `askId` 和 `resumedBy` 关联询问及后续调用。真实取消、答复未送达、恢复失败或无法唯一对应时均不通过。检索、读卡、引用和审计仍须满足原有的同次调用要求。保存结果另核对实际文件和目标库。

`CELL` 为表中目录名。只读采集器核对实际模型调用、角色、完整 Skill 原文、检索和引用、真实工作流历史。技能加载和节点覆盖结果在 `skills.json`，缺项保留 `.partial`。只看到 Skill 名称或旧版正文不合格。逐项复核实际产物、内容及屏幕交互。真实会话覆盖直接入库、巡检转入库、机械与语义维护、重建、无变化。其余退回、重试、阻塞、暂缓和失败等出口用 [routes.json](../../dev/beta/routes.json) 对照候选 YAML，通过 OpenFlow 实际引擎逐个驱动，结果在 `branches.json`。引擎测试只证明路由。新增节点、角色、Skill 或出口时先补齐相应判据和用例。

## CLI、MCP 全量检查

B15 在**本格实际安装的 Linux 执行端**另建空白工作目录。`PY` 为已核对依赖的 Linux 解释器，`CLI` 取本轮 npm prefix 下的 knowledge，`NODE` 为 Linux node，`MCP` 为受管 active 版本实际指向的 `@himate/knowledge-mcp/bin/knowledge-mcp.js`。`OP` 为已有测试根下尚不存在的绝对目录。使用候选版的独立接收程序。Windows 格在同一 SSH 账户远端运行这条命令，保留连接和路径证据，`DEPLOYMENT` 取 `windows-ssh`，Linux 格取 `linux`。

```sh
"$PY" -B control/dev/beta/operations.py --run "$OP" --deployment "$DEPLOYMENT" --cli "$CLI" --node "$NODE" --mcp "$MCP" --collector "$W/dist-candidate/himate/himate-tools/knowledge-collector/collector.py"
```

把 `$OP/commands.json` 复制回本格 `commands.json`。命令矩阵在独立 HOME 重放本次安装包的启动器，实际调用 CLI 和 stdio MCP。普通连接未分配运行标识，即便申请控制工具也不应暴露。另建带运行标识的宿主控制连接，只允许任务控制和系统信息。分别核对两种连接的 `tools/list`，合并后与安装包声明比较，同时核对 CLI 帮助和别名。两个入口都在临时库实测申请占用、查看状态、无中断时的恢复检查、正常释放和放弃已准备的草稿，并确认原件保留。发布强退后恢复另见 [S06](openflow-e2e.md#s06-项目主库并发和恢复)。新增工具未测、非预期拒绝、只做拒绝未做成功均不通过。退役命令的特定拒绝另记。

`$OP` 必须在所有知识库目录外。B15 使用全新 HOME 和两份业务合成库。支持统一上报时另建三个统计用合成库。业务 CLI 与 MCP 启动显式传 Linux 端的 `--knowledge-root`，单纯安装、环境检查和账户级任务不指定库。脚本在全新状态及隔离 HOME 内残留旧版 `state/binding.json` 指向 B 时，分别验证库外无根读卡返回 `KNOWLEDGE_ROOT_UNAVAILABLE`、无根 MCP 启动返回 `KNOWLEDGE_UNCONFIGURED`。再依次指定 A、B、A，读取同一张 `shared` 卡，两个入口的正文都应按顺序出现 seven、three、seven。核对 `root_isolation` 回执和旧文件未被改写，禁止改动真实 HOME。库内 CLI 可沿当前目录向上发现知识根，另由 CLI 测试覆盖。

候选 MCP 另用配置的双根清单，核对 `multi_root_isolation`。B15 直连 stdio MCP，每次业务请求必须传 `knowledge_root`，即使 B08、B12 的宿主对模型提供聚合查询。同一 PID、单次初始化，逐请求 A/B/A 读到 seven、three、seven，交错并发 B/A/B/A 读到 three、seven、three、seven。分别回查两库的同名代码来源，核对返回值为 7、3。缺根或请求未授权根均拒绝，随后明确读 A 仍返回 seven。保留固定根旧入口的判据，不能以多次重启冒充复用连接。所有正常会话关闭时核对 `mcp_exits` 全为 0，避免遗漏退出时上报的统计同步失败。

数据汇总使用本轮回环接收端，验证离线、补传、重复事件和去重。测试用文件替代系统 crontab，不能据此宣称操作系统已按天触发。草稿和审阅由脚本提供，实际模型和 Windows 经 SSH 调用的证据由前面的会话与浏览器提供。

候选工具同时支持 `usage settings` 和 `knowledge_usage_settings` 时，B15 在同一张卡的同一毫秒通过宿主 `knowledge_usage_sync` 提交“有问题”和“准确”两次反馈，再由 CLI 使用 `usage sync` 原样重放。离线时保留两条，恢复后每条只统计一次，再次补传为零。验收临时回环自定义地址、宿主和 CLI 配置一致、测试连接与恢复默认。只记录统计总数和检查结果，不记录上传凭据或补充说明。仅一端声明设置能力视为配对失败。CLI 0.26.44 与 MCP 0.4.22 起，即使候选版两端同时漏掉设置接口也判失败。旧版配对两端都未声明时继续验收既有统计。不要向模型开放写入反馈或修改上报设置的能力。

支持统一上报的候选版，四格都必须核对 `commands.json` 的 `collector.shared`。B15 以无团队策略的发行包连接两个独立的回环接收端，汇总脚本在以下任一项缺失或不符时拒绝通过。

| 核对项 | 判据 |
|---|---|
| 每日任务 | 默认按执行端当地时间 08:00。清空测试 crontab 后只读检查显示缺失，修复恢复唯一任务，再次修复没有变更。主动关闭后修复不重建，重新启用恢复原任务。 |
| 多个项目 | 用合成的缓存读取事件给两份 `wifi` 副本分别计 10、6 次，另一份 `ble` 计 3 次。第一个接收端的 `wifi` 合计 16，重传仍为 16，第一份追加 2 次后为 18。`ble` 仍为 3。 |
| 换址和离线 | 第一个接收端确认了昨天的累计值和 1 条反馈。今天有 4 次读取和 1 条反馈待传，停用期间另读 1 次。改用第二个接收端并重新启用，触发每日入口，第二端只收到今天的 4 次和待传反馈，原端已确认数据不重发。当天再触发不重复，待传反馈清零，测试环境不计入生产汇总。 |
| 本地统计 | 三个知识根的读取数分别为 17、6、3，包含停用期间的本地读取，不受同名合并或切换接收端影响。 |

**B14 宿主核对。** 支持团队上报时，在每格的临时执行环境使用专属测试配置和合成数据，保留原周版普通包路径。不得向正式接收端提交，也不得改动用户真实 crontab。确认 Windows 通过 SSH 在 Linux 上设置和检查任务。模拟缺失后，打开知识环境或核验绑定可修复，主动停用后不重建，调度权限不足时查询仍可用。核对阅读页与历史回答引用的反馈归属，切换项目后仍能对应到原库和原卡。按反馈发生时间筛选看板和 CSV，核对明细；用去敏截图或操作记录填入 B14 证据。B15 的接口测试无法替代这些界面检查。

## 真实样本和万卡基础性能

每组完成业务主线后、B16 收尾前，在本组 Linux 执行端继续运行 B17 和 B18。沿用 B15 的 `PY`、`DEPLOYMENT`、`CLI` 和 `NODE`。使用安装基础依赖后的 Python 3.12，先确认能导入 `yaml` 和 `tree_sitter_c`。`D` 是该组专属的 Linux 工作目录。两个子目录需尚不存在。Windows 格只将生成的 `$D/samples/test` 子树置于已授权的映射范围，在 SSH MCP 核对路径。不要共享整个运行目录或其中的 HOME。如需另拷贝一份到现有共享，保持 test 子树结构、核对文件摘要，并记录实际绑定路径。

**B17 真实样本。** `test.zip` 从本轮锁定的 test 提交单独导出。不要用 test 内的旧工具替代候选产品。两张 EDCA 卡依赖外部 IEEE QoS 教程，历史样本仅登记了原文摘要。使用已核对的离线副本，首次联网恢复可把下方 `--qos-pdf "$PDF"` 换成 `--download-qos`。对照 test 分支的[原件清单](https://github.com/Robin-hhc/FactumCore/blob/test/himate/himate-knowledge-wifi-mp/docs-raw/protocols/ieee80211/README.md)校验，缺失或不符时停止。保留核验通过的原件到测试根 `fixtures/weekly/` 供后续复用。只在还原的副本运行，禁止在共享的原始 test 工作树上入库或发起巡检。

```sh
"$PY" -B control/dev/beta/samples.py --archive "$W/export/test.zip" --run "$D/samples" --deployment "$DEPLOYMENT" --cli "$CLI" --node "$NODE" --qos-pdf "$PDF"
```

检查 `samples.json` 的提交、压缩包摘要、原件与代码登记、查询及引用结果。固定检查 9 组关键词、10 张卡、8 份原件、7 个代码源和 14 条代码引用。将页面临时绑定到 `$D/samples/test/himate/himate-knowledge-wifi-mp` 或其映射路径，打开 EDCA 卡片和教程 PDF，再检查一张 HI1105 卡对应的源码。保存真实页面、引用定位和执行端回执。回到 A，确认旧样本不会串到 A。自动脚本验证数据和 CLI，页面检查单独填写。

**B18 万卡基础性能。** 同一执行端调用[性能脚本](../../dev/performance/README.md)，重建并校验历史版与连通版指纹，在连通版执行全量重建、无变化增量、尾部卡检索、概览和图谱校验。该目录可以放在共享外。

```sh
"$PY" -B control/dev/performance/check.py --run "$D/performance" --deployment "$DEPLOYMENT" --cli "$CLI" --node "$NODE"
```

把 `$D/samples/samples.json` 和 `$D/performance/performance.json` 复制到本组报告目录根，B17、B18 逐项补充观察结果。汇总核对样本库规模、两版指纹、更新模式、命中目标、完整图连通性和五个时延。将时延与同主机同部署的上周记录并列，注明异常波动和复测情况。未设统一毫秒阈值，单次 CLI 计时不代表网页或 SSH 往返耗时。索引或图谱变更另做多轮专项对照，组卡逻辑变更另做[入库质量验收](ingest-quality.md)。

**多库专项。** 新增选库、请求调度或缓存逻辑时，在上述检查结束后复用 B18 万卡、B17 实际样本、B15 小库。测试包不得配置外部上报。下面的命令使用一份已安装的候选 MCP 和 CLI，分离进程架构的影响。每个 `--target` 指定执行端根、查询词和必须命中的卡 ID。脚本只对本轮已发布的测试库查询和读卡，不修改正式库，不再创建万卡副本。

```sh
"$PY" -B control/dev/beta/mcp_benchmark.py --run "$D/bench" --node "$NODE" --cli "$CLI" --mcp "$MCP" \
  --target "$D/performance/v2/himate/himate-knowledge-wifi-mp" case10000 perf-card-10000 \
  --target "$D/samples/test/himate/himate-knowledge-wifi-mp" EDCA ieee80211e-edca-admission-tspec \
  --target "$OP/alternate/library" Aster shared --repetitions 5
```

保留 `$D/bench/benchmark.json`。按顺序取前 1、2、3 个库，每组 5 次，交替先测固定根各一进程并发和单进程逐请求并发。冷启动总时延含 MCP 启动、握手、工具清单、系统信息、首搜和首读。热时延为原连接重复搜索和读卡，另列热读及缓存命中。每次核对执行根、卡、版本和引用，保留各轮原始数据。报告 P50 和最近秩 P95，5 次时 P95 即最大值。约每 50 ms 采样 MCP 和其进程树的 RSS 之和，共享页可能重复计入，短命进程可能漏采。结果只覆盖执行端的 stdio 链路，不含模型、网页或 SSH 传输，不清系统页缓存。对照的是候选包的两种连接方式，不能据此推断旧发行版的实际耗时。

## 报告、重试与交接

1. 完成检查后按[收尾步骤](../../dev/beta/HOSTS.md)停止宿主和回环源。将 `stopped` 状态的 `registry.json`、本格 `fixture.json`、两次代码变化记录、脱敏日志与截图存入报告。保留模型信息、安装包摘要、耗时、人工介入及错误。不要复制登录态、用户凭据和完整聊天库。
2. 在每格 `checks.json` 填 `status`、`note` 和 `evidence`。只有实际符合判据的项才填 `PASS`。例如 B05 填写观察到的安装执行端、工具版本和会话数，`evidence` 填 `["cold/browser.json","receipts/doctor.json"]`，文件路径相对本格，实际文件均需存在。失败写 `FAIL`，外部条件不足写 `BLOCKED`，未做保持 `NOT_RUN`。步骤未达预期先保留证据，不能直接改状态。修复后重新生成受影响的独立环境，归档失败组再完整复测该组。两仓输入或脚本变化时开新轮。
3. B16 先确认本格已停机、未遗留占用且证据已归档。四组合齐后执行下方预检和回收。最终的 `summary-*.json` 保留每次结论。缺组、缺证据、环境复用、版本或摘要不符、步骤乱序、命令缺口、旧会话、路由不全或未回收均不能通过。`INCOMPLETE` 返回非零。汇报时给出四组结论、实际模型、两侧 SHA 及 PR、实际版本、覆盖数字、失败或跳过、空间变化和报告路径。脚本不会合入、发版或自动启动下一轮。

### B16 释放 E 盘和两端临时空间

预检只核对证据。仅当输出 `READY_FOR_CLEANUP`，才将本轮生成的 `preflight-*.json` 原样分发到每个已登记端的工作目录外。失败时保留现场及未回收原因，禁止以新一轮预检放行旧目录。

```sh
python dev/beta/weekly.py report --run "$R" --preflight
```

按[宿主收尾步骤](../../dev/beta/HOSTS.md)确认目录归属、唯一资料、依赖和进程。每个端侧 ID 在原机、原登记根分别预览，核对路径、字节数与保留报告位置，确认后加 `--apply` 执行。Windows 在 E 盘本地执行，SSH 组还须登录 Linux 对端执行。控制脚本在回收目标外运行。使用 `--stopped` 前，执行者须确认本轮所有进程已退出，其他人及并行任务不再使用目录，唯一资料和必要证据已转存到目录外。

```sh
python dev/beta/storage.py --id "$ID" finish --preflight "$PREFLIGHT" --stopped
python dev/beta/storage.py --id "$ID" finish --preflight "$PREFLIGHT" --stopped --apply
```

将各端收据目录的 `storage.json` 复制到 `$R/storage/<端侧ID>/`，与 `before.json` 放在一起，最后汇总。只有原运行目录确实消失才有回收收据，预览和 `cleanup.json` 不能替代。按卷分列开始、清理前和清理后可用字节。逻辑文件大小会受硬链接影响，并行任务也会占用或释放空间，不把可用空间净增量当成本轮删除量。

```sh
python dev/beta/weekly.py report --run "$R"
```

### 中止一轮未完成的验收

失败现场默认保留。仅当负责人决定放弃本轮、已记录失败原因并完成上述 `--stopped` 核对时，才可在原机使用本 ID 的令牌回收临时目录。先预览再执行。下例只为中止命令设置 `FACTUM_RUN_TOKEN`，也可在能保护命令行参数的执行器中使用 `--token`。

```sh
FACTUM_RUN_TOKEN="$TOKEN" python dev/beta/storage.py --id "$ID" abort --stopped --reason "测试机断连，已留存日志并停止重试"
FACTUM_RUN_TOKEN="$TOKEN" python dev/beta/storage.py --id "$ID" abort --stopped --reason "测试机断连，已留存日志并停止重试" --apply
unset TOKEN
```

每个端侧 ID 分开处理。未确认停机、仍需复现、已固定保留、登记不符、旧运行没有令牌或令牌遗失时保留现场，单独核查。中止成功后，本端报告保留 `before.json` 和状态为 `ABORTED` 的 `abort.json`，没有 `storage.json`。记录中止原因，该轮不能通过周版验收。重跑须用新的报告目录和 ID。

### 验收脚本自测

脚本变更后先在开发目录自测。Linux 执行端用同样的 Python 命令复核 Linux 专项。以下测试只验证脚本自身。

```sh
python -B -m unittest discover -s dev/beta -p "test_*.py"
python -B -m unittest discover -s dev/performance -p "test_*.py"
node --test dev/openflow_host.test.cjs dev/beta/browser.test.cjs dev/beta/project-smoke.test.cjs dev/beta/skills.test.cjs dev/beta/query-delay.test.cjs
```
