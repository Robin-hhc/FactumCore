# 恢复每周验收宿主

本页负责从已冻结的两仓源码恢复隔离环境。实际检查以[周验收清单](cases.json)为准。每格单独建目录，串行运行。示例路径、主机别名、端口和盘符需换成已登记且可用的测试资源。

## 1. 核对资源和目录

在两种操作系统上分别核对一次。从 FactumCore 仓库根执行。Python 用 3.12，Node 和 npm 来自同一安装。

```sh
python dev/lab.py status
node --version
npm --version
git --version
```

缺资源时按[开发指南](../../docs/README.md)用 `python dev/lab.py register-python --executable <解释器>` 和 `python dev/lab.py register-node --site <与锁匹配的OpenFlow目录> --executable <node>` 登记。自定义测试根在子命令前传 `--root <绝对目录>`。安装验证仍要用新的执行目录、npm prefix、缓存和工具运行环境。

| 所在端 | 恢复前核对 |
|---|---|
| OpenFlow 宿主 | 本平台 Node、npm、Python、各版 package-lock.json 和 ABI 匹配的 node_modules 实体、DSH CLI 启动文件、可用的 DeepSeek API 认证、Playwright 和 Chromium |
| Linux 执行端 | Git、Node、npm、Python 3.12 和 venv、可用依赖源或已登记的 wheelhouse，独立可写的执行账户和夹具目录 |
| npm 源所在端 | verdaccio@6.11.4 的 bin/verdaccio、两版发布清单与 tgz 摘要、独立回环端口。普通依赖可经 npmjs 上游，@himate 只由隔离源提供 |
| Windows + SSH | 两个获准使用的独立 Linux 测试账户或可单独恢复的测试实例、既有 Samba 共享及其 Linux 路径、SSH 主机和端口、已核验的主机指纹、空闲盘符 |

在本机私有清单保存本轮 ID、机器别名、提交、锁摘要、版本、资源位置、PID、端口、盘符和目录归属。认证只引用本机已授权配置。缺账号、共享、权限或转发条件时记 BLOCKED，不改 sshd、Samba、全局 npm 或系统任务。

| 格 | 宿主端口 | npm 回环端口 | 起始版本 | Linux 夹具根 |
|---|---:|---:|---|---|
| linux-cold | 59181 | 14871 | candidate | /srv/beta/week/linux-cold/fixtures |
| linux-upgrade | 59182 | 14872 | previous | /srv/beta/week/linux-upgrade/fixtures |
| windows-ssh-cold | 59183 | 14873 | candidate | /srv/beta/week/windows-ssh-cold/fixtures |
| windows-ssh-upgrade | 59184 | 14874 | previous | /srv/beta/week/windows-ssh-upgrade/fixtures |

## 2. 部署程序和夹具

使用 [weekly.py](weekly.py) 已冻结的 sources.json。另选空目录导出，校验传输前后 SHA256，切勿复制日常应用数据。

```sh
python dev/beta/weekly.py export --run <周报告目录> --openflow <OpenFlow仓> --out <新导出目录>
```

在宿主私有目录解压。从下例的 candidate 开始冷装。升级格另将 previous 两个压缩包解压到独立的 site-previous 和 dist-previous，首次用 previous。

```sh
python -m zipfile -e openflow-candidate.zip site-candidate
python -m zipfile -e factumcore-candidate.zip dist-candidate
```

直接引用已登记的同平台依赖，Linux 用 `ln -s /登记实体/node_modules site-candidate/node_modules`，Windows 用 `New-Item -ItemType Junction -Path site-candidate/node_modules -Target D:\登记实体\node_modules`。仅在目标不存在、实体已核验时创建。若两版的依赖锁不同，分别准备对应实体。不要在共享目录执行 npm ci。保留各自导出包的 vendor、extensions、config 和 public。

在宿主与 Linux 执行端分别解压控制包。包内带冻结的验收脚本、夹具、宿主启动器和配套工具的安装策略。控制脚本独立于待测版本。夹具只在 Linux 执行端生成，目标目录事先不存在，需提供 findmnt。

两端均核对 `archives.json` 的 `control.zip` 摘要。`sources.json` 的 `controls` 固定控制脚本和依赖摘要，包括 `dev/acceptance/openflow.cjs` 的会话读取逻辑、`dev/beta/operations.py` 的 stdio 客户端与 `dev/beta/mcp_benchmark.py`。只解压一次到空目录，不用旧控制包或单独复制某一个脚本补齐。包内的能力判据跟随准备时选定的两个提交，能力版本以生成的各格配置为准。

```sh
python3.12 -m zipfile -e control.zip control
python3.12 control/dev/beta/fixture.py prepare /srv/beta/week/linux-cold/fixtures
```

A、B 的代码和库分别是 `a/code`、`a/library` 和 `b/code`、`b/library`。Windows 格也在 Linux 对端生成，确保共享覆盖这两份材料。保留 fixture.json 中的提交和摘要。应用状态、报告、账户和认证目录放在共享范围外。

## 3. 同址回环源与 Windows 路由

每格一个[隔离源](registry.py)。冷装用 --packages 发布候选包，升级用 --packages 发布旧包、--next 指向候选包。registry.json 的 status 为 ready 后才启动宿主。使用其中的 registry 地址。推广时在本格源目录创建 promote 文件，等到 promoted。始终保持同一地址和端口。

**Linux 运行 OpenFlow** 时，源也部署到同一 Linux。本机路径直接绑定，无需 SSH MCP。浏览器在另一台机器时，可用已有代理或 `ssh -N -T -o ExitOnForwardFailure=yes -L 127.0.0.1:59181:127.0.0.1:59181 beta-linux`，再访问 `http://127.0.0.1:59181`。这条连接只转发网页。

**Windows 运行 OpenFlow** 时，优先在 Windows 上启动源。两格各用一套已授权的独立端点。

| 格 | Windows 盘符与现有共享 | SSH MCP 对应关系 | SSH 别名 |
|---|---|---|---|
| 冷装 | `V:` → `\\beta-linux\cold-fixtures` | `V:\` → `/srv/beta/week/windows-ssh-cold/fixtures` | beta-cold |
| 升级 | `W:` → `\\beta-linux\upgrade-fixtures` | `W:\` → `/srv/beta/week/windows-ssh-upgrade/fixtures` | beta-upgrade |

在与 OpenFlow 同一用户、同一提权级别的 Windows PowerShell 终端操作。只建本格临时映射。将下例中的共享、SSH 别名、端口和 Linux 目录换成对应资源。末行在专用终端以前台方式持续转发。

```powershell
$Drive = 'V:'
$Share = '\\beta-linux\cold-fixtures'
$Remote = 'beta-cold'
$Port = 14873
if ((Get-PSDrive -Name $Drive[0] -ErrorAction SilentlyContinue) -or
    (Get-SmbMapping -LocalPath $Drive -ErrorAction SilentlyContinue)) { throw '盘符已占用' }
New-SmbMapping -LocalPath $Drive -RemotePath $Share -Persistent $false -ErrorAction Stop
Get-SmbMapping -LocalPath $Drive
Get-FileHash -Algorithm SHA256 -LiteralPath "$Drive\a\code\tx_runtime.c"
ssh.exe $Remote 'id -un; echo "$HOME"; npm prefix -g; npm config get cache; npm config get @himate:registry; sha256sum /srv/beta/week/windows-ssh-cold/fixtures/a/code/tx_runtime.c'
ssh.exe -N -T -o ExitOnForwardFailure=yes -R ('127.0.0.1:{0}:127.0.0.1:{0}' -f $Port) $Remote
```

比对两端同一文件摘要。Linux 执行端的 HOME、npm prefix 和缓存须属于本格隔离账户，冷启前其中无 CLI 和受管 MCP。Windows 宿主的环境变量不会自动改变 SSH 登录账户。用 SSH MCP 实际连接的账号和非交互 shell 核对 PATH，避免仅交互终端可见。

在第二个终端验证 Linux 端只在 127.0.0.1 监听。若产生对外监听，立即关闭本轮隧道。先确认远端 @himate:registry 为空、undefined 或与本轮回环源一致，再用独立探测缓存查版本与 integrity，对照 registry.json。下例的远端 HOME 须在本轮已登记的 work 内。若隔离账户位于外部，改用本轮 work 的绝对路径存放探测缓存。

```powershell
ssh.exe beta-cold 'ss -lnt | grep 14873; curl --noproxy "*" -fsS http://127.0.0.1:14873/-/ping'
ssh.exe beta-cold 'npm view @himate/knowledge-cli version dist.integrity --json --registry=http://127.0.0.1:14873 --prefer-online --cache="$HOME/beta-probe-cache"'
ssh.exe beta-cold 'npm view @himate/knowledge-mcp version dist.integrity --json --registry=http://127.0.0.1:14873 --prefer-online --cache="$HOME/beta-probe-cache"'
```

## 4. 私有 launch.json 与能力包

在宿主本格目录保存 launch.json。使用[统一启动器](../openflow_host.cjs)。以下是 Linux 冷装示例，每次启动使用新的状态文件和停止标记。

临时宿主的 home 放在本端已登记的 `runs/<id>/work` 下。启动器将临时目录和 npm、pip 缓存放在本轮宿主的 `platform-data`，已指定在同一 work 内的私有缓存沿用原路径。常驻宿主保持既有缓存配置。收尾令牌不传给宿主。

```json
{
  "schemaVersion": 1,
  "host": "127.0.0.1",
  "port": 59181,
  "site": "/srv/beta/week/linux-cold/site-candidate",
  "home": "/srv/beta/week/linux-cold/app",
  "data": "/srv/beta/week/linux-cold/app/data",
  "executionHome": "/srv/beta/week/linux-cold/account",
  "toolkit": "/srv/beta/week/linux-cold/account/.himate/knowledge",
  "npmBin": "/srv/beta/week/linux-cold/account/npm/bin",
  "python": "/opt/beta/python312/bin/python",
  "dshLauncher": "/opt/beta/bin/dsh",
  "allowMissingKnowledgeTools": true,
  "stateFile": "/srv/beta/week/linux-cold/state-01.json",
  "stopFile": "/srv/beta/week/linux-cold/stop-01"
}
```

Windows 把路径都换成**宿主本机**绝对路径，例如 `D:/beta/week/windows-ssh-cold`。Windows 的 npmBin 填 `D:/beta/week/windows-ssh-cold/account/npm`，Linux 才以 /bin 结尾。Windows 的 toolkit 和 python 描述宿主，Linux 对端有自己的执行环境。程序、应用状态和执行账户分离，控制文件与 launch.json 同级，可写目录不要用链接。不要设置 legacyKnowledgeOverride、legacyRoot 或复制日常会话库。

从对应版本部署全部 hs-knowledge-* Skill 和工作流，保留子目录、脚本及引用。以下命令在宿主本格目录执行，目标为全新能力包目录。升级格首次把 dist-candidate 换成 dist-previous，并令 launch.json 的 site 指向 site-previous。

```sh
python -c "from pathlib import Path; import shutil; src=Path('dist-candidate/himate/himate-skills'); pairs=[('skills','skills'),('workflows','workflow-templates')]; files=[(d,Path('app/config')/out/d.name) for kind,out in pairs for d in (src/kind).glob('hs-knowledge-*') if d.is_dir()]; assert files and not any(dst.exists() for _,dst in files); [shutil.copytree(d,dst) for d,dst in files]"
```

## 5. 设置安装源和启动

启动器会清空继承的 OPENFLOW_*，包括旧名 OPENFLOW_KNOWLEDGE_NPM_REGISTRY，并按 npmBin 重建 NPM_CONFIG_PREFIX。**统一入口使用 HIMATE_KNOWLEDGE_NPM_REGISTRY**，启动器保留这一变量。只在验收终端设置。支持统一配置的 OpenFlow 会向远端检查和安装任务提供该变量。直接给 npm 加 --registry 不能代替宿主配置。核对安装任务的来源参数、Linux npm 实际请求和受管 MCP active.json 的 registry 字段，勿把完整配置写入报告。

在本格目录的专用 Linux 终端执行。冷启前用 `command -v knowledge` 和 `command -v knowledge-mcp` 排查旧安装。已有工具时只在验收终端排除相应 PATH 目录，不卸载真实安装。

```sh
export HIMATE_KNOWLEDGE_NPM_REGISTRY=http://127.0.0.1:14871
export NPM_CONFIG_USERCONFIG="$PWD/account/user.npmrc"
export NPM_CONFIG_GLOBALCONFIG="$PWD/account/global.npmrc"
export NPM_CONFIG_CACHE="$PWD/account/npm-cache"
mkdir -p account/npm/bin
```

Windows 使用对应 PowerShell 环境。升级格换为本格的端口。

```powershell
$env:HIMATE_KNOWLEDGE_NPM_REGISTRY = 'http://127.0.0.1:14873'
$env:NPM_CONFIG_USERCONFIG = Join-Path $PWD 'account/user.npmrc'
$env:NPM_CONFIG_GLOBALCONFIG = Join-Path $PWD 'account/global.npmrc'
$env:NPM_CONFIG_CACHE = Join-Path $PWD 'account/npm-cache'
New-Item -ItemType Directory -Path account/npm -Force | Out-Null
if (Get-Command knowledge,knowledge-mcp -ErrorAction SilentlyContinue) { throw '验收 PATH 仍可看到旧工具' }
```

### 旧版本的源兼容

首次启动前，分别检查当前 site 的 scripts/knowledge-cli-update.cjs、src/services/knowledge-service.js 和已部署的 hs-knowledge-setup/scripts/setup.cjs 是否读取 HIMATE_KNOWLEDGE_NPM_REGISTRY。新版本支持时跳过这段。只对确实不支持的上周版本做以下适配，记录前后摘要。若候选未支持统一源或检测不到预期替换点，暂停并记录原因，不能回退到正式源。

**旧宿主仅读取 OPENFLOW_KNOWLEDGE_NPM_REGISTRY** 时，单纯在外部设置旧变量会被清除。用本轮私有启动器副本在 environment(config) 之后把已确认的同一回环源传入 resolved。下面一行只创建副本。在旧宿主的启动和 --check 命令中使用 historical-launcher.cjs，切到候选时恢复标准启动器。

```sh
python -c "from pathlib import Path; p=Path('control/dev/openflow_host.cjs'); s=p.read_text(encoding='utf-8'); k='const resolved = environment(config);'; assert s.count(k)==1; Path('historical-launcher.cjs').open('x',encoding='utf-8').write(s.replace(k,k+' resolved.OPENFLOW_KNOWLEDGE_NPM_REGISTRY = process.env.HIMATE_KNOWLEDGE_NPM_REGISTRY;'))"
```

**旧 Skill 固定源** 时，先确认实际加载路径。只在宿主本格目录运行以下 Python 片段，替换隔离部署副本的旧常量，保留原始导出和仓库源码。若历史版还从其他副本加载安装器，同样核对来源后再继续。

```python
import hashlib, os, re
from pathlib import Path
url = os.environ["HIMATE_KNOWLEDGE_NPM_REGISTRY"]
assert re.fullmatch(r"http://127\.0\.0\.1:[0-9]+", url)
p = Path("app/config/skills/hs-knowledge-setup/scripts/setup.cjs")
assert p.resolve() == p.absolute()
data = p.read_bytes()
assert b"HIMATE_KNOWLEDGE_NPM_REGISTRY" not in data
changed, count = re.subn(rb'(?m)^const REGISTRY = "[^"]+";', b'const REGISTRY = "' + url.encode() + b'";', data)
assert count == 1
Path("old-setup.original").open("xb").write(data)
p.write_bytes(changed)
print(hashlib.sha256(data).hexdigest(), hashlib.sha256(changed).hexdigest())
```

### 启动宿主

使用本格目录中的配置。先运行第一条，确认返回 valid，再执行第二条。检查命令只验证配置和路径。等状态文件显示 running，再访问回环 URL。

```sh
node control/dev/openflow_host.cjs launch.json --check
node control/dev/openflow_host.cjs launch.json
```

1. 按 [DSH 测试配置](../../docs/README.md#dsh-测试配置)在本格配置原有 coder、reviewer 和压缩角色，默认使用 DSH CLI 与 `deepseek-flash`。在每个宿主单独验证短答，记录实际模型调用和工具执行回执。Windows 使用该宿主的 `dsh.cmd`。若旧版尚不支持 DSH，单列旧版适配器，升级后重新核对角色和调用。
2. Windows 格按周验收顺序，在 MCP Hub 的 SSH MCP 启用本格连接，配置对应 SSH 地址、端口、账户和主机指纹，增加上表的 Windows 前缀与 Linux 前缀。测试连接、保存。若实际规范路径使用 UNC，再为同一共享添加对应 UNC 前缀。会话可使用本地空工作区，由 Agent 经 SSH MCP 读取远端真实 code 文件。记录该选择和执行端路径，禁止在映射盘执行 CLI。
3. 项目版在 P、Q、R 三个不同的可写工作区分别创建空会话，保留宿主实际记录的绝对路径。Windows 可选三个独立的本地空目录，代码和知识根仍在 Linux。直接使用共享目录时先验证创建会话成功。旧全局版升级时保留 P 的原会话，缺少的 Q、R 在候选宿主补建。旧宿主可能不保存创建请求里的工作区，需在会话配置中设置并重新打开核对。脚本准备空会话时可用 `POST /api/conversations/:id/workspace` 写入 `workspacePath`，回读该会话确认。恢复副本单独创建 P。不要预写项目配置或绑定。
4. 交给 [browser.cjs](browser.cjs) 或实际页面。Windows 格的 root、otherRoot 使用映射盘或 UNC，remoteRoot、otherRemoteRoot 填实际 Linux 路径，Linux 格直接用本机绝对路径。按[周验收](../../docs/acceptance/weekly-beta.md)填写各工作区并完成重启及三项目检查。只运行一套业务宿主和一个模型流程。
5. `linkedLibraries` 为真时，通过「管理关联」添加候选并保存勾选的库。先完成单库换绑和候选预览，再由 `project-smoke.cjs` 为 P 同时关联 A、B。Q 关联 B，R 关联 A。保留 P 的双库状态用于三轮提问，原单库问题在 R 执行。两库执行根都要在相应 Linux 账户中可访问，逐库比对映射、授权和实读结果。不要把 Windows 路径直接发给 Linux MCP。`nativeRequests` 为真时，业务工具逐次传 `knowledge_root`。为假时，模型默认一次无根搜索，按命中项的 `library_id` 读卡和回源。底层 MCP 进程数不能代替模型调用证据。

### Windows 会话的证据检查

首轮问答后，打开命令详情确认中文 Skill 正文可读。部分无窗口 PowerShell 会将非 ASCII 文本输出为问号，文件名和调用状态仍然正常。检查该测试角色的文件读取方式，改用明确输出 UTF-8 的读取方式（如 Node 的 `fs.readFileSync(file, 'utf8')`），新开会话重测。记录调整，保留原回执。采集器要求冻结正文匹配，不接受仅出现 Skill 名称的结果。

检索和读卡成功后，另核查回源工具能否读取文件。若 SSH 工具被宿主审批策略拒绝，保留拒绝信息并单列未核验的来源。通过知识卡页面打开源码或下载原件可以验证用户通路，不能据此认定模型读过原件。不要为通过测试关闭审批。

## 6. 保留现场、升级和收尾

B15、B17、B18 会在各自工作目录的 `bin/node` 临时链接指定的 Node，正常退出或抛出异常时自动断开。强制终止后若仍有链接，先核对该轮进程已退出、路径归属和目标。无法确认或链接已被替换时保留现场，勿删除共享的 Node 程序。

1. 在另一终端创建当前 stopFile，例如 Linux 的 `touch stop-01` 或 PowerShell 的 `New-Item -ItemType File -Path stop-01`。等到 stateFile 为 stopped，确认对应 PID 退出且端口释放。保留旧记录，新建 launch-02.json 并改用 state-02.json 和 stop-02。
2. 升级格第一次重启只把 site 切换到候选程序，使用标准启动器。保留 home、data、executionHome、npmBin、SSH 配置、原账户、源地址、历史会话和旧能力包。不要提前更换旧 Skill、手动更新工具或重建会话。
3. 到同步新版能力包时再停机。逐一核对并备份本轮部署在 app/config 下的旧 hs-knowledge-* 目录到程序和扫描范围外，按第 4 节部署候选 Skill 和工作流。其他配置不变。再次更换状态文件并启动，核对能力包版本、历史对话和绑定。
4. 保存脱敏证据和两库状态。停止宿主，在本格源目录写入 stop 文件，等待 registry.json 为 stopped。关闭本轮前台 SSH 转发，核对转发端口已释放。仅在当前 LocalPath 和 RemotePath 均与本轮记录匹配、无打开文件时，用 `Remove-SmbMapping -LocalPath $Drive` 回收本次映射。退出专用终端。保留失败现场，不改既有映射、公共机器或持久凭据。
5. 按[周版空间登记与收尾](../../docs/acceptance/weekly-beta.md)回收本轮工作目录。先确认没有进程或后续组仍引用这些路径，验收报告、可复用材料和失败现场已单独保留。对第 2 节创建的依赖链接核对目标，只断开本轮创建的链接本身。Linux 的 `bin`、`.bin` 内指向本轮 work 内普通文件的相对软链接可随目录回收。发现其他链接、挂载点、共享资源、旧目录、保留标记或唯一资料时停止，记录具体路径和原因。不要递归清空测试根或扫描历史目录删除。
