# 每日统计上报与团队看板

CLI 0.26.23 在统一 `setup` 中部署团队上报，由 `doctor` 检查。日常检索仍只在实际执行端本地记账，查询不等待上传网络。用户电脑或 Linux 执行端每天尝试一次；接收电脑不在线时，下一次每日任务补传积压，也可手动触发。

## 接收电脑

接收电脑独立部署同级目录中的 [Knowledge 统计接收器](../../knowledge-collector/README.md)，只需 Python 标准库，不需要安装 CLI/MCP 或绑定知识根。复制整个 `knowledge-collector/` 程序目录，选择本机普通磁盘上的独立数据目录。接收数据、上传凭据与知识仓 Git 无关，不放入 docs-raw、knowledge、artifacts 或 Samba 共享数据库。以下命令在接收程序目录运行。

以本机绝对目录填写 `receiver-init.json`：

```json
{"action":"init","data_dir":"C:/Users/you/AppData/Local/HiMate/UsageCollector/data"}
```

```text
python collector.py --input receiver-init.json --json
```

首次成功返回上传 token；之后 init/status 不再返回已有 token。妥善保存此首次回执或数据目录中的私有 config.json，不提交凭据。初始化不会覆盖已有数据库。

创建 `receiver-serve.json`：

```json
{"action":"serve","data_dir":"C:/Users/you/AppData/Local/HiMate/UsageCollector/data","host":"0.0.0.0","port":58980}
```

```text
python collector.py --input receiver-serve.json --json
```

在接收电脑打开 `http://127.0.0.1:58980/`。网页支持知识库/环境/时间筛选、检索/空检索/读取/引用趋势、热门卡、来源最后接收时间和 CSV 导出。团队其他机器只访问带 Bearer token 的 POST `/api/ingest`；网页与读取接口限接收电脑本机访问。上传凭据不经 HTTP 查询返回，没有外部脚本或 CDN。

为团队提供执行端可达的内网主机名或地址，例如 `http://192.168.1.20:58980`。接收程序可由本机登录任务以无窗口进程启动；须使用固定 Python、独立 `collector.py` 的绝对路径和上述服务配置文件。接收电脑关机期间没有最新数据，到达时间取决于下次每日任务或手动补传。

CLI 0.26.26 起，旧 `knowledge usage collector` 不再运行接收服务，只返回 `USAGE_COLLECTOR_MOVED` 指引。原 `serve.json`、`data/config.json` 和 `data/collection.sqlite` 可沿用，协议和 token 不变；停旧服务、保全数据后更新接收任务入口，具体步骤见[接收器迁移说明](../../knowledge-collector/README.md#从-cli-内置接收器迁移)。源码拆分不会自动切换已有接收服务或登录任务。

## 用户执行端启用

内部团队发行使用[自动部署](#内部发行自动部署)，用户继续走已有 Setup Skill 或工具更新流程。下面的私有 `setup.json` 入口保留给普通发行和显式手工配置。

每个逻辑知识库统一约定 `knowledge_base_id`；同一库的各用户使用同值，正式/测试/开发使用环境字段区分。配置在实际 CLI 执行账户中保存，独立 CLI、Knowledge MCP 及不同 harness 共用该统计源。

使用已安装的 `hs-knowledge-setup` 时，将团队私有配置文件交给 Agent，由同一安装流程检查、安装和复查。配置文件须在实际执行端可读；Windows/Samba 场景通过已授权 SSH 通道传到 Linux 私有目录。工具不会从原件或卡片中寻找凭据，也不将其写入业务 `config.yml`。

终端部署时，将下列配置写入知识仓外的本机私有 `setup.json`，替换接收地址和 token：

```json
{
  "usage_reporting": {
    "collector_url":"http://192.168.1.20:58980",
    "token":"<接收电脑生成的上传凭据>",
    "knowledge_base_id":"wifi-prod",
    "knowledge_base_name":"WiFi 知识库",
    "environment":"production",
    "schedule":true,
    "time":"16:00"
  }
}
```

```text
knowledge setup --knowledge-root "<本机或Linux实际知识根>" --input setup.json --json
knowledge doctor --knowledge-root "<同一知识根>" --json
```

`setup` 先补齐基础依赖，再保存上报配置并注册账户/工具状态目录所属的每日任务：Windows 使用任务计划程序与同一 Python 安装的 pythonw.exe；Linux 使用当前账户 crontab。时间为执行端系统当地时间。任务使用当前工具的绝对入口，凭据不放在任务命令行中。注册失败会明确报错，不将未启用的 profile 当成已经启用；Linux 缺少 crontab 时按诊断补齐系统调度能力。

首次配置或实际修复后，setup 尝试上传已有统计；接收端离线时 `initial_upload` 明确返回 `deferred`，保留本地部署及每日补传。没有实际使用数据时返回 `no_data`，不制造计数，也不宣称接收端的网络或凭据已经验证。健康配置重复 setup 不重复注册任务。

`doctor` 的 `usage_reporting` 区分未配置、停用、仅手动、就绪及需修复，并检查已登记任务的归属、每日触发、启用状态、时间及实际入口。它只做本地检查，不联系接收电脑，也不创建数据库或任务。未启用上报时明确显示 `not_configured`；接收电脑离线不阻塞日常知识任务。

已有配置后，`knowledge setup --knowledge-root "<知识根>" --json` 修复该库；不带知识根的 `knowledge setup --json` 修复当前账户已启用的上报部署。`doctor --environment-only --json` 检查当前账户的配置和共享每日任务。可以给指定知识根的 doctor 传同一 `--input setup.json`，只读判断预期配置是否已部署。`--dependencies-only` 保留不修改 launcher/PATH 的含义，上报部署仍会处理。

同一执行账户多个库共用一份每日任务，后一次配置的调度时间作用于该任务。每个库独立检查当天是否已经尝试，失败也不会在当天自动反复重试。正常任务运行后退出。Windows 错过触发时间可由系统在用户登录可用后补执行；Linux cron 在下一个计划时间执行。

Windows/Samba 知识库应通过既有、已授权 SSH 工具在 Linux 执行上述配置和上传，不在共享盘执行 CLI 或直接打开共享 SQLite。多个 OpenFlow 连接同一 Linux 统计源时只配置一份账户任务，不按宿主重复创建。

发送端必须能访问接收端口。跨公网 SSH 的验收可使用受控的临时反向转发；这不代表公司内网路由已经开通，也不是产品自动建立的连接。正式部署应使用实际可达的内网端点或已有运维网络通道。

## 内部发行自动部署

CLI 0.26.27 起，维护者可通过[内部配套打包与发布](NPM-PUBLISH.md#内部配套发行)将一份团队策略随 CLI 部署。实际 JSON 位于 `runtime/deployment/team-usage-policy.json`，受到运行清单摘要保护；普通源码和普通包没有该文件。Knowledge MCP 只跟随版本配对，接收地址和凭据始终以实际 CLI 执行端这一份为准。

用户按现有流程安装或更新 CLI/MCP 后，Setup Skill 调用统一 `knowledge setup`。匹配知识根 `workspace_id` 的策略自动保存上报配置并准备同账户每日任务；npm postinstall 仅复制并校验文件，不创建任务。`doctor` 只读检查部署状态，不联网、建库或注册任务；检索路径也不会新增上报检查。自动部署信息位于原 `usage_reporting` 回执的 `deployment` 字段中。

模板默认将 `himate-wifi-v1` 映射到 `wifi-mp`，显示名为“WiFi 知识库”，每日当地时间 `16:00` 运行。未匹配的知识根返回 `not_applicable`，不会套用其他库身份；无知识根且没有已存 profile 时为 `awaiting_knowledge_root`。不带根的 setup 只处理账户中已有、能够核对策略映射的知识根。

重复 setup 幂等；较新 `revision` 只更新该策略自己拥有的配置和任务。同 revision 内容发生变化、旧 revision 回退均明确拒绝。原有手工配置和其他策略拥有的配置保留，并返回 `manual_preserved` 或 `foreign_preserved`。显式手工配置接管后，后续策略升级不会抢回归属。本地统计库、来源身份、历史计数和上传 ACK 不因策略升级删除。

接收端离线时仍保留配置和待传数据，首次尝试返回 `deferred`，之后按原每日补传与去重协议执行。Windows/Samba 场景仍通过既有 SSH 通道在 Linux 执行安装、setup 和每日任务；OpenFlow 无须保存另一份策略，也不新增用户配置步骤。

## 手动补传与停用

```text
knowledge usage upload --knowledge-root "<知识根>" --json
knowledge usage upload-status --knowledge-root "<知识根>" --json
knowledge usage run --json
```

`upload` 手动补传，不受当天已经尝试过的限制；`run` 执行账户内启用每日调度的 profile，并遵循每日一次。`upload-status` 输出配置、最后尝试/成功时间和失败代码，不返回 token。

修改单库配置时只传变更字段，例如 `{"usage_reporting":{"schedule":false}}` 改为仅手动上传，`{"usage_reporting":{"enabled":false}}` 停用该库上报，仍使用 `setup --knowledge-root ... --input ... --json`。最后一个自动 profile 停用时移除本工具登记的每日任务；本地统计继续保留。已有 `usage configure` 低层接口继续兼容，常规部署统一使用 setup。账户级检查或移除系统任务可使用：

```text
knowledge usage schedule --input schedule-status.json --json
```

其中请求为 `{"action":"status"}`、`{"action":"install","time":"16:00"}` 或 `{"action":"remove"}`。remove 只处理当前工具有归属登记的任务，移除任务不删除统计、配置或历史接收数据。

通用 Knowledge MCP 0.4.1 配合 CLI 0.26.22 提供 `knowledge_usage_export`、`knowledge_usage_upload`、`knowledge_usage_upload_status` 手动入口；定时任务不依赖 MCP 会话存活。业务 Skill 不需要在每次查询后追加上报步骤。

## 统计与去重口径

客户端首次导出所有已记录历史，按日期上传完整卡片计数；随后只传内容变化的日期，包含迟到引用对旧日的修正，不受最近30天或热门榜单条数限制。每个请求最大16 MiB，超限明确报错并保留待传状态，不截断数据。

服务端按“库 ID＋环境＋统计 store_id/root_key＋日期”保存累计快照，较新版本替换旧值，同一版本计数冲突会拒绝。同一来源10次后变为15次，中心保存15次；重复上传仍是15次，不变成25或30。不同独立来源才相加。只有事务提交并返回匹配来源、日期、版本和摘要的 ACK 后，客户端才保存已上传状态；ACK 丢失时可原样重传。

本地数据库恢复到旧版本时保留中心较新统计并明确提示检查来源，不自动制造新来源重复计算。引用未观测显示未知，部分来源已观测时明确标为部分引用；已知采集缺口保留，不能把未采集等同零使用。来源数不是独立用户数。

OpenFlow 的缓存读取和最终引用由宿主持久队列先后台批量补到 CLI，再进入相同上报链；概览只展示已确认数据，不将待补队列再次累加。其他 harness 的成功检索/读卡仍由同一 CLI 自动记账；预取与背景读操作继续排除。

接收数据库与用户端 `state/usage-reporting.sqlite` 均独立于业务索引，reindex、入库或清理知识索引不会删除它们。源码 CLI 的用户状态仍为账户的 `~/.himate/knowledge/state/`，npm 安装使用实际工具状态目录。
