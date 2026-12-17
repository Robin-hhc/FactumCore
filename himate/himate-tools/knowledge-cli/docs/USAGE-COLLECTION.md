# 每日统计上报

CLI 在执行端记录检索、读取和已采集的回答引用。日常操作只写本地统计。已启用的每日任务向独立的 Knowledge 统计接收器上报，接收端离线时保留待传数据，下次任务再试，也可[手动补传](#手动补传与停用)。

| 需要做什么 | 入口 |
|---|---|
| 查看本地检索、读取和引用 | [统计与去重口径](#统计与去重口径)，无需启用上报 |
| 已使用携带团队策略的 CLI | [内部发行自动部署](#内部发行自动部署)，无需另填接收地址 |
| 首次手工配置接收地址 | [用户执行端启用](#用户执行端启用) |
| 检查上报结果、立即补传或暂停 | [手动补传与停用](#手动补传与停用) |

接收端维护者提供执行端可达的内网地址和上传凭据。地址填写服务根地址，客户端经带 Bearer token 的 `POST /api/ingest` 提交统计快照。团队看板只在接收电脑本机查看。接收程序的安装、服务迁移与数据备份见其自带说明。

## 用户执行端启用

内部团队发行使用[自动部署](#内部发行自动部署)，用户继续走已有 Setup Skill 或工具更新流程。下面的私有 `setup.json` 入口保留给普通发行和显式手工配置。

每个逻辑知识库统一约定 `knowledge_base_id`，同一库的各用户使用同值。`environment` 可设为 `production`、`test` 或 `development`。使用同一执行账户、工具状态目录和实际知识根的 CLI、Knowledge MCP 及其他宿主共用该统计源。

使用 `hs-knowledge-setup` 时，只向 Agent 提供私有配置文件在执行端的绝对路径，由同一安装流程检查、安装和复查。Windows/Samba 场景通过已授权 SSH 通道将文件传到 Linux 私有目录。不要把凭据贴到聊天中、传入命令行参数或写入业务 `config.yml`、原件及卡片。

终端部署时，将下列配置写入知识仓外的本机私有 `setup.json`，替换接收地址和 token。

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

`setup` 先补齐基础依赖，再保存上报配置并注册账户/工具状态目录所属的每日任务。Windows 使用任务计划程序与同一 Python 安装的 pythonw.exe。Linux 使用当前账户 crontab。时间为执行端系统当地时间。任务使用当前工具的绝对入口，凭据不放在任务命令行中。注册失败会明确报错，不将未启用的 profile 当成已经启用。Linux 缺少 crontab 时按诊断补齐系统调度能力。

首次配置或实际修复后，setup 尝试上传已有统计。接收端离线时 `initial_upload` 明确返回 `deferred`，保留本地部署及每日补传。没有实际使用数据时返回 `no_data`，不制造计数，也不宣称接收端的网络或凭据已经验证。健康配置重复 setup 不重复注册任务。

带知识根的 `doctor` 返回 `data.usage_reporting`。环境专用检查和 `setup` 在顶层返回 `usage_reporting`。检查只核对本地配置和已登记任务的归属、每日触发、启用状态、时间及实际入口，不能确认接收端可达。接收电脑离线不阻塞日常知识任务。

| `usage_reporting.status` | 含义 |
|---|---|
| `not_configured`、`disabled` | 分别表示当前未配置或已明确停用 |
| `manual` | 已配置，只手动上传 |
| `ready` | 已启用自动调度，当前检查通过。实际上传结果另看 `upload-status` |
| `needs_setup` | 配置待安装、需要更新或任务需修复，按同一知识根运行 `setup` |
| `blocked`、`not_checked` | 按诊断修复阻塞项或先核对知识根配置，再重新检查 |

已有配置后，`knowledge setup --knowledge-root "<知识根>" --json` 修复该库。不带知识根的 `knowledge setup --json` 修复当前账户已启用的上报部署。`knowledge doctor --environment-only --json` 检查当前账户的配置和共享每日任务。可以给指定知识根的 doctor 传同一 `--input setup.json`，只读判断预期配置是否已部署。`--dependencies-only` 保留不修改 launcher/PATH 的含义，上报部署仍会处理。

同一工具状态目录内的多个库共用一份每日任务。手工更改调度时间会影响该共享任务。系统按执行端当地时间触发，CLI 按 UTC+8 自然日逐库判断当天是否已经尝试。自动上传失败后，当天再次运行任务会跳过该库。Windows 错过触发时间可由系统在用户登录可用后补执行，Linux cron 在下一个计划时间执行。

Windows/Samba 知识库应通过既有、已授权 SSH 工具在 Linux 执行上述配置和上传，不在共享盘执行 CLI 或直接打开共享 SQLite。多个 OpenFlow 连接同一 Linux 统计源时只配置一份账户任务，不按宿主重复创建。

## 内部发行自动部署

维护者可通过[内部配套打包与发布](NPM-PUBLISH.md#内部配套发行)将一份团队策略随 CLI 部署。实际 JSON 位于 `runtime/deployment/team-usage-policy.json`，受到运行清单摘要保护。普通源码和普通包没有该文件。Knowledge MCP 只跟随版本配对，接收地址和凭据始终以实际 CLI 执行端这一份为准。

通过 Setup Skill 安装或宿主更新 CLI/MCP 时，由安装流程调用 `knowledge setup`。若手工安装 CLI，首次选库后在同一执行端运行 `knowledge setup --knowledge-root "<知识根绝对路径>" --json`。匹配知识根 `workspace_id` 的策略自动保存上报配置并准备同账户每日任务。npm postinstall 仅复制并校验文件，不创建任务。`doctor` 只读检查部署状态，不联网、建库或注册任务。检索路径也不会新增上报检查。

以团队策略为准。例如将 `himate-wifi-v1` 映射到 `wifi-mp`，显示名为“WiFi 知识库”，每日当地时间 `16:00` 运行。查看 `usage_reporting.deployment` 的 `status`、`applied` 和 `effective_time`。若已有其他策略或手工配置共用每日任务，实际触发时间可能沿用原设置，`time_source` 会注明来源。未匹配的知识根返回 `not_applicable`。无知识根且没有已存配置时为 `awaiting_knowledge_root`。不带根的 setup 只处理已有、能核对策略映射的知识根。

重复 setup 幂等。较新 `revision` 只更新该策略自己拥有的配置和任务。同 revision 内容发生变化、旧 revision 回退均明确拒绝。原有手工配置和其他策略拥有的配置保留，并返回 `manual_preserved` 或 `foreign_preserved`。显式手工配置接管后，后续策略升级不会抢回归属。本地统计库、来源身份、历史计数和上传 ACK 不因策略升级删除。

接收端离线时仍保留配置和待传数据，首次尝试返回 `deferred`，之后按原每日补传与去重协议执行。Windows/Samba 场景仍通过既有 SSH 通道在 Linux 执行安装、setup 和每日任务。OpenFlow 无须保存另一份策略，也不新增用户配置步骤。

## 手动补传与停用

```text
knowledge usage upload --knowledge-root "<知识根>" --json
knowledge usage upload-status --knowledge-root "<知识根>" --json
knowledge usage run --json
```

`upload` 手动补传，不受当天已经尝试过的限制。查看 `data.uploaded_days` 和 `data.skipped_days`，已确认且未变化的日期会跳过。`upload-status` 输出配置、`last_attempt_at`、`last_success_at` 和 `last_error`，不返回 token。若出现 `USAGE_UPLOAD_UNREACHABLE`，先从实际执行端核对接收地址和网络。`run` 不传知识根，按每日一次的规则检查该账户下所有已启用自动调度的库。

修改单库配置时只传变更字段，例如 `{"usage_reporting":{"schedule":false}}` 改为仅手动上传，`{"usage_reporting":{"enabled":false}}` 停用该库上报，仍使用 `setup --knowledge-root ... --input ... --json`。最后一个自动 profile 停用时移除本工具登记的每日任务。本地统计继续保留。已有 `usage configure` 低层接口继续兼容，常规部署统一使用 setup。账户级检查或移除系统任务使用以下命令。

```text
knowledge usage schedule --input schedule-status.json --json
```

其中请求为 `{"action":"status"}`、`{"action":"install","time":"16:00"}` 或 `{"action":"remove"}`。remove 只处理当前工具有归属登记的任务，移除任务不删除统计、配置或历史接收数据。

配套 Knowledge MCP 可按宿主授权提供 `knowledge_usage_export`、`knowledge_usage_upload`、`knowledge_usage_upload_status` 手动入口。定时任务不依赖 MCP 会话存活。业务 Skill 无需在每次查询后追加上报步骤。

## 知识卡反馈

CLI 0.26.36 和 MCP 0.4.13 起，支持反馈的宿主可记录用户对知识卡内容的判断。请选择已启用团队上报的知识库。反馈与使用统计共用执行账户、接收器地址和凭据。无需额外配置上报任务。接收器也须升级到支持 `POST /api/feedback` 的版本。

- 选「准确」会记录当前版本。选「有问题」时选择原因，可补充最多 120 字。不要填写代码、路径或敏感信息。反馈不会自动附加问答、卡片正文或源码，也不改变检索、读取或引用次数。
- 同一份评价改票后仅保留最新判断，撤销后不计票。接收器按知识库、环境、卡 ID 和卡片内容版本区分记录。不同来源的票数不能推算独立人数或客观准确率。
- 宿主确认已记录后，执行端按原每日任务上报。仅手动模式下用 `knowledge usage upload` 补传。即使没有新的用量统计也可上传反馈。接收电脑在其本机看板展示实际收到的评价。
- 在实际知识根查看 `knowledge usage upload-status`。其中 `pending_feedback` 为当前目标待传数，`held_feedback` 为其他目标暂存的数量，`feedback_error` 为待传记录的错误码。切换接收器地址、逻辑库或环境后，原记录不会改投。确认原配置后再补传。
- 执行端 `state/usage-reporting.sqlite` 单独保存反馈待传记录。只有接收器确认反馈 ID、修订号与摘要后，才释放对应版本的待传正文。网络异常、旧接收器不支持或回执不符时保留待传记录。已确认的日统计和反馈各自去重。

## 统计与去重口径

在实际执行端查看本库统计，无需接收端在线。

```sh
knowledge usage summary --knowledge-root "/absolute/path/to/library" --json
```

默认查看含今天在内的近 7 个自然日及各榜前 5 张卡。可用 `--input` 指定仅含统计选项的 JSON 文件，例如 `{"days":30,"limit":10}`。`days` 支持 1、7、30，`limit` 支持 1 到 100。

| 字段 | 计数口径 |
|---|---|
| `searches` | 成功完成的检索次数，含零命中 |
| `empty_searches` | 成功检索中返回零张卡的次数，参数错误、超时和执行失败不计入 |
| `reads` | 实际工具读卡次数，包括补记的缓存命中。预取和后台浏览不计入 |
| `citations` | 宿主确认的最终回答引用。OpenFlow 在同一回答内按卡去重。若 `coverage.citations` 为 `unobserved`，表示尚未观测到引用，不能据此判断无人引用 |

客户端首次导出所有已记录历史，按 UTC+8 自然日上传完整卡片计数。快照包含库标识、来源标识、日期、采集状态、汇总值和卡片 ID、标题、次数，不包含提问原文或卡片正文。随后只传内容变化的日期，包含迟到引用对旧日的修正，不受概览的日期范围或热门榜单条数限制。每个请求最大 16 MiB，超限明确报错并保留待传状态，不截断数据。

服务端按“库 ID＋环境＋统计 store_id/root_key＋日期”保存累计快照，较新版本替换旧值，同一版本计数冲突会拒绝。同一来源10次后变为15次，中心保存15次。重复上传仍是15次，不变成25或30。不同独立来源才相加。只有事务提交并返回匹配来源、日期、版本和摘要的 ACK 后，客户端才保存已上传状态。ACK 丢失时可原样重传。

本地数据库恢复到旧版本时保留中心较新统计并明确提示检查来源，不自动制造新来源重复计算。引用未观测显示未知，部分来源已观测时明确标为部分引用。已知采集缺口保留，不能把未采集等同零使用。同一人可能使用多个统计源，不能据来源数推算独立用户数。

OpenFlow 的缓存读取和最终引用由宿主持久队列先后台批量补到 CLI，再进入相同上报链。概览只展示已确认数据，不将待补队列再次累加。其他 harness 的成功检索/读卡仍由同一 CLI 自动记账。预取与背景读操作继续排除。

执行端 `state/usage.sqlite` 保存本地计数，`state/usage-reporting.sqlite` 保存上报配置和上传确认，`state/usage-schedule.json` 保存每日任务的登记信息。它们独立于业务索引，重建索引或入库不会删除这些记录。源码 CLI 默认使用 `~/.himate/knowledge/state/`，npm 安装使用实际工具状态目录。统计按实际知识根路径区分，移动知识库后先核对统计范围和上报配置。迁移或备份时保护好含有上传凭据的数据库。
