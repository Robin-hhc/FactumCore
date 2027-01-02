# FactumCore 开发规范

本文件是 Agent 进入本仓后的开发入口，适用于开发、验证、环境管理和 Git 发布。按任务读取下级 `AGENTS.md`；环境与场景细节见[开发和验证指南](docs/README.md)，产品安装见 [HiMate 工具文档](himate/himate-tools/knowledge-cli/docs/README.md)。开发规范不随业务 Skill 部署到领域知识库。

## 开始前

1. 用 `git status --short --branch` 确认分支和已有修改，保留其他任务的代码、原件、卡片及来源登记。在 `main` 上执行 `git pull --ff-only origin main`；已有修改阻碍更新时先确认归属，不使用 reset、clean 或 stash 掩盖现场。
2. 用 `python dev/lab.py status` 查看已登记环境，再按下表选择验证范围。所有工作树默认共享 `<主仓>/.lab/`，首次使用执行 `python dev/lab.py init`。测试根由 Git 忽略，不提交、不随源码打包。需要自定义时使用 `FACTUM_TEST_ROOT` 或 `--root <绝对路径>`。
3. 沿用平台、解释器版本及依赖锁匹配的资源。普通验证只新建可写状态，不逐轮复制完整仓库、vendor、OCR 模型或 Python 环境；安装/升级验证才使用干净安装目标。工作树的 Node 依赖直接引用已登记实体，不串联多级目录链接。OpenFlow 使用统一宿主启动器，同时隔离应用数据和每宿主的平台状态目录。
4. 开工时确定本轮资源归属与收尾方式。各 Agent、各执行端分别登记新 ID，独占可写目录、端口和进程。日常、质量和周版各用原入口。其他手工验证先用 `python dev/lab.py begin`，将可重建的样本、临时宿主、安装目录、缓存、导出包放入返回的 `work`，证据存入 `report`。令牌只交给本轮控制进程，禁止写入日志、报告或仓库。[命令与示例](docs/README.md#回收与证据)

## 选择验证场景

凡需真实模型的测试，默认通过 OpenFlow 使用 DSH CLI（`dsh-cli`，DeepSeek `deepseek-flash`）。按[DSH 测试配置](docs/README.md#dsh-测试配置)核对宿主、执行与审阅角色及压缩角色，先发短问题确认实际调用。鉴权失败或工具不可用时单列阻塞，不静默切换到 Codex。仅在明确指定其他 harness、旧版兼容性或跨模型对照时使用相应环境。单元与离线测试保持离线，凭据不写入仓库或报告。

从[验收目录](docs/acceptance/README.md)选择验证范围，最低检查项见[开发手册](docs/README.md#验证场景)。文档调整运行 `python dev/check_docs.py`，涉及 Skill 时运行相应 eval。代码、接口和安装变更按影响执行测试组。按任务分别记录真实模型、样本、页面和跨机执行证据，不用机械检查代替内容审阅。
安装、修复和升级 CLI 或 MCP 时使用干净的 HOME、npm prefix 和隔离的 Python 环境，按[独立 Verdaccio 验收](docs/README.md#verdaccio-验收)验证。

日常用 `python dev/lab.py run --groups <受影响组>`。质量验收先用 `python dev/acceptance.py list` 选择用例，再冻结输入和独立判据。报告分开记录流程完成与内容质量。

收到周版发布前验收请求时按 [Beta 周版验收](docs/acceptance/weekly-beta.md) 手动执行。取 OpenFlow 和 FactumCore 两仓最新 main，只叠加本轮指定的 PR。旧版本取实际发布清单。Linux 本地和 Windows 经 Samba、SSH 各跑冷装与升级，代码和知识根都放在 Linux。每组都要验收真实样本与万卡基础性能，汇总四组证据后再报告结论。

## 分支约定

WiFi 知识根位于 `himate/himate-knowledge-wifi-mp/`。

- `main` 存放开发代码、测试和迁移模板。可复用的测试用例、合成夹具和冻结 seed 属于开发资产，放在 `dev/` 等测试目录，随代码同步到 `test`。领域知识根的 `docs-raw/`、`knowledge/` 保留目录骨架、配套说明和示例配置，来源登记为空。
- `test` 同步 `main` 的开发版本，用于本地及 OpenFlow 验收。源文档和随文附件按目录分类放入 `docs-raw/` 并提交到 `test`。入库复核后，将 `knowledge/` 中的卡片与 `governance/sources.lock.yaml` 一起提交。配套源码样本保存在根目录的 `main/`，对应配置随样本保存。
- 只长期维护 `main` 和 `test`。测试数据单向保留在 `test`，周版按冻结提交导出数据副本，禁止把测试资料反向合并到 `main`。万卡历史数据保留在标签 `perf-10k-v1`，两版[性能夹具](dev/performance/README.md)按需生成。功能分支在 PR 合入后核对最新提交已进入 `main`，确认没有后续工作再清理。
- Git 提交和推送按本轮授权范围执行。按文件暂存，保留其他任务的本地修改。

## 开发与验收流程

### 基于 main 开发和自测

仓库协作者从最新 `main` 创建功能分支，按[贡献指南](CONTRIBUTING.md)提交 PR，获得至少一人批准后合入。仓库管理员保留直接推送权限。下文同步 `test` 的步骤由维护者在改动进入远端 `main` 后执行。

按上述场景完成自测。统一入口将报告放入测试根的 `reports/<run-id>`，临时状态放入 `runs/<run-id>/work`。直接调用底层 runner 时，在本轮两处分别指定新的 `--output-dir` 和 `--temp-dir`，常规验证显式传 `--cleanup-temp on-success`。[验收命令](himate/himate-tools/knowledge-cli/evals/README.md#执行)

自测通过后检查 `git diff --cached` 和 `git diff --cached --check`。开发代码、相关测试、文档及受影响的发行锁随提交更新，确认原件目录、卡片目录和来源登记仍是空库模板。提交、推送和合入均以本轮用户授权为准；获得发布授权后执行对应步骤，不能把自测通过当作发布授权。

### 将 main 同步到远端 test

从最新的远端 `test` 合并已经推送的 `main`，保留样本提交。下面的命令从仓库根逐条执行，使用尚未占用的临时工作树路径 `.worktrees/test-sync`。

```sh
git fetch origin refs/heads/main:refs/remotes/origin/main refs/heads/test:refs/remotes/origin/test
git worktree add --detach .worktrees/test-sync origin/test
git -C .worktrees/test-sync merge --no-edit origin/main
git -C .worktrees/test-sync merge-base --is-ancestor origin/main HEAD
git -C .worktrees/test-sync diff --exit-code origin/main HEAD -- AGENTS.md CONTRIBUTING.md README.md LICENSE .github dev docs himate/himate-tools himate/himate-skills
git -C .worktrees/test-sync diff --name-status origin/test HEAD -- .gitignore himate/himate-knowledge-wifi-mp main
```

确认开发文件已对齐、原有原件、卡片、来源登记和样本配置已保留。合并有冲突时，按 `main` 对齐开发文件并保留测试数据，完成合并提交后复查。检查通过后发布合并，再移除临时工作树。

```sh
git -C .worktrees/test-sync push origin HEAD:refs/heads/test
git worktree remove .worktrees/test-sync
```

推送期间远端 `test` 发生更新时，重新 fetch，从更新后的 `origin/test` 创建临时工作树并复查合并结果。

### 用 test 样本验收

从主仓按[冻结提交导出样本](docs/README.md#从-test-导出样本)，只在本轮 `runs/<run-id>/work` 的副本上操作。周版沿用 `weekly.py` 导出的 `test.zip`。不用切换开发分支或长期保留第二个克隆。提交场景单独建立测试 Git 仓，确认仓库根指向测试副本，避免误操作主仓。

每次实际安装、修复或升级 CLI/MCP 时，按[独立 Verdaccio 验收](docs/README.md#verdaccio-验收)发布真实测试包，使用同一份 `himate-skills`。只在测试进程设置 `HIMATE_KNOWLEDGE_NPM_REGISTRY`，保留默认内网源。禁止将测试包发往公司正式源或公共 npm，也不能用直接安装本地 tarball 代替这项验收。

在实际宿主或 SSH 执行端用 `knowledge --version` 和 `knowledge doctor --knowledge-root "<验收知识根>" --json` 核对实际版本、知识根和依赖。验收 OpenFlow 时重启宿主，绑定本轮样本副本的知识根，运行环境检查并记录宿主版本。[安装与部署](himate/himate-tools/knowledge-cli/docs/DEPLOY.md)

用实际样本验证受影响的场景，记录 `main` 和 `test` 提交、执行端、运行版本、步骤和结果。代码、Skill 或 Workflow 有问题时回 `main` 修复，从自测、推送和同步重新走一轮。环境问题在对应执行端修复后复测同一版本。

## 收尾与本地记录

1. **结束、失败、中断都要核对现场。** 只停止自己启动的任务、浏览器、端口转发、测试源和临时宿主，核对工作流、绑定和使用者。先将必要证据转存并验证可读。失败、仍需体验或归属不清时保留现场，说明责任人、原因和复查节点。
2. **按原入口收尾。** `lab.py run` 成功默认自动回收，保留现场用 `--keep-temp`。手工运行用 `lab.py finish`，质量用 `acceptance.py finish`，周版按 B16 在 Windows 和 Linux 各端分别收尾。显式回收先预览单个 ID，核对路径和字节数后才传 `--apply`。中止不得记为验收通过。[操作手册](docs/README.md#回收与证据)
3. **不得跨任务清理。** 同一账号、同一主仓、目录过旧、PID 已消失均不足以认领资源。不得批量扫删、抢锁、代解 pin 或沿链接删除共享依赖。常驻宿主、正式知识库、历史备份和未登记目录另行核对并获授权。临时 Git 工作树只对本轮已确认无唯一改动、无需继续使用的路径执行 `git worktree remove`，不强制移除。
4. **验证结果和回收结果分开汇报。** 核实运行目录已消失或记录保留位置，检查 `git status --short --branch` 与本轮工作树。大规模验证前后各端查看 `python dev/lab.py status`，按需加 `--usage` 只读盘点。报告写明提交、执行端、依赖与模型版本、结果、跳过/失败、人工介入及未验证范围。

SDD 设计和任务说明放在 `.scratch/sdd/`，其中不保留完整运行环境。可复用资源与验证产物按[标准目录](docs/README.md#标准目录)管理。有 OpenFlow 仓库权限时可查阅[知识库工作台联动记录 PR #29](https://github.com/xmkid/OpenFlow/pull/29)，对应合并提交 `2d952309`。
