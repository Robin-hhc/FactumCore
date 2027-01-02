# Knowledge 统计接收器

本程序独立提供统计接收服务、团队看板和 CSV 导出。运行只需要 Python 标准库，无需安装 Knowledge CLI、MCP、Node.js 或绑定知识根。

| 运行位置 | 职责 |
| --- | --- |
| 用户的实际执行端 | CLI 记录检索、读取与引用统计，按已配置的每日任务批量上报。MCP 可调用同一 CLI 手动补传 |
| 内网服务器或本机 | 本程序校验并保存统计快照与反馈事件，提供只读团队看板，不执行知识库查询、入库或治理 |

两端通过版本化 HTTP 协议对接，不互相导入 Python 模块，也不直接打开对方的数据库。把执行端可达的内网服务地址（如 `http://192.168.1.20:58980`）和上传凭据通过受控渠道交给客户端维护者。客户端通过 CLI 的 `setup` 和 `doctor` 配置、核验每日任务。

## 独立运行

将整个 `knowledge-collector/` 目录复制到接收端的固定程序目录，保留包目录和网页资源。以下命令在该目录运行。数据另存于本机普通磁盘，避免放进源码仓、知识仓或 Samba 共享目录。

```text
python collector.py init --data-dir "C:/Users/you/AppData/Local/HiMate/UsageCollector/data" --json
```

首次初始化成功返回上传 token，后续 `init` 或 `status` 不再返回已有 token。向客户端提供接收地址和上传凭据。保管好首次回执和数据目录中的私有 `config.json`。初始化不覆盖已有配置和数据库。

```text
python collector.py serve --data-dir "C:/Users/you/AppData/Local/HiMate/UsageCollector/data" --host 0.0.0.0 --port 58980 --json
```

默认只允许在接收机打开 <http://127.0.0.1:58980/>。上面的 `--host 0.0.0.0` 允许其他执行端上传，不开放远程看板。查看和上传使用独立的访问规则。

## 让团队访问看板

建议将服务部署在内网服务器，与 npm 服务使用不同的域名或端口。以下示例让接收器监听本机，外层 HTTPS 反向代理通过原始 Host 转发请求。

```text
python collector.py serve --data-dir /srv/knowledge/analytics --host 127.0.0.1 --port 58980 --dashboard-origin https://knowledge.example.com
```

- 代理应只接受指定域名，保留外部 `Host`（含非标准端口），将根路径和 API 一起转发到接收器。应用不信任 `X-Forwarded-*` 来确定访问来源。
- 如在隔离测试网络中直接提供 HTTP 服务，可改用 `--host 192.168.1.20 --port 58980 --dashboard-origin http://192.168.1.20:58980`。使用实际监听地址。服务地址不含子路径。
- 开启后，能访问该地址的人可以查看知识卡名称、统计数据、用户反馈说明及下载 CSV。上传凭据不能限制读取。使用内网防火墙或代理访问控制限定可访问的团队范围。勿将服务直接暴露到公网。
- 设置 `--dashboard-origin` 不会自动开启 TLS。生产环境用 HTTPS 保护凭据和反馈内容。网页不返回上传凭据，也不加载外部脚本或 CDN。
- 写入端采用 Bearer token，`POST /api/ingest` 写入使用快照，`POST /api/feedback` 写入单条反馈，`POST /api/check` 接受空 JSON 对象 `{}` 并返回 `{"status":"ok"}`，只验证连接和凭据，不产生使用数据。客户端应从实际执行端测试连接。

服务前台持续运行，终端中按 Ctrl+C 停止。可在部署时配置登录任务或已有进程管理器，使用固定 Python 和 `collector.py` 的绝对路径。程序本身不自动安装系统任务。Windows 无窗口登录任务可用同一 Python 安装的 `pythonw.exe`。

可在另一个终端查询本地状态。

```text
python collector.py status --data-dir "C:/Users/you/AppData/Local/HiMate/UsageCollector/data" --json
```

## 按知识仓文件夹汇总

在客户端升级前先升级接收器，保留原数据目录。启动服务会幂等地补齐表和索引，原有上传凭据和日快照继续有效。

- 新版自动部署用知识根的末级文件夹名作为知识库 ID 和显示名，保留大小写和中间空格。例如两份不同项目中的 `himate-knowledge-wifi-mp` 会在同一环境下汇总。文件夹名应保持稳定，独立知识库应使用不同名称。
- 使用统计按环境分开，默认显示生产环境。一次成功上报包含一个副本某天的累计值。看板按库合并副本，同一来源同一天的新修订替换旧值，重传不重复计数。活跃副本只列所选时段有实际计数的来源，同一人使用多份副本会显示为多个来源。旧版空占位日和漏记提示不计入看板或导出。使用统计 CSV 已移除「已知缺口」列，按列号读取的脚本请核对「接收时间」位置。反馈 CSV 不变。
- `POST /api/ingest` 兼容原 `1.0` 和文件夹归集的 `2.0`。由旧团队策略升级时，如原知识库 ID 不同，发送端附带 `previous_knowledge_base_id`。接收器仅在环境、统计库标识、知识根标识都相同且旧归属明确时，一次性把该副本所有日期归入新库。其他副本和环境不变，迟到的旧版快照仍归入该副本的新库。
- 如果同一物理来源已有多个旧归属，或旧 ID 与声明不一致，接收器返回 HTTP 409 并保留原记录。维护者需先核对旧配置和历史归属，不要删库或用新 ID 反复补传。仅修改文件夹名会改变物理来源，不能据此自动合并旧历史。

## 核对知识卡反馈

1. 确认客户端启用统计上报。用户在引用预览或完整卡片中选择「准确」或「有问题」。问题需要单选原因，可补充最多 120 字的说明。说明会原样交给维护者，请勿填写代码、路径或敏感信息。客户端先记录，再由每日任务或手动补传送达。
2. 在团队看板切换到「知识卡反馈」，按知识库、环境和北京时间筛选。按知识库和卡片 ID 汇总，同名副本相加。问题反馈次数多的卡排在前面。展开可查看每次反馈的时间、原因和补充说明。每次主动提交都会留下独立记录，重复投递同一事件不会增加次数。
3. 点击导出可下载当前筛选结果。接收器也会在数据目录自动刷新 `knowledge-feedback.csv`，包含所有环境、所有日期的反馈记录，每条事件一行。手工改动会被覆盖。如果 Excel 锁定文件，请关闭文件，接收器会自动重试。看板始终从数据库读取。

看板和 CSV 共用筛选参数。可选择 `days` 为 1、7、30 或 90，或以 `start` 和 `end` 指定闭区间（YYYY-MM-DD，最长 366 天），并可指定 `knowledge_base_id` 和 `environment`。反馈时间按用户提交时刻计算，离线补传不会被算在收件日。例如：

```text
GET /api/feedback?knowledge_base_id=wifi&start=2026-12-01&end=2026-12-07
GET /api/feedback.csv?knowledge_base_id=wifi&start=2026-12-01&end=2026-12-07
```

反馈协议为 `2.0`，仅接收库、环境、来源、事件 ID、卡片 ID 和标题、反馈时间及评价信息，不接受会话或卡片正文。相同库、环境、物理来源和事件 ID 的重传返回相同确认。事件内容冲突时返回 HTTP 409，不覆盖原记录。反馈与检索、读卡、引用次数独立。

## 使用配置文件

原接收器的 `serve.json` 可以继续使用。

```json
{"action":"serve","data_dir":"C:/Users/you/AppData/Local/HiMate/UsageCollector/data","host":"0.0.0.0","port":58980}
```

```text
python collector.py --input "C:/Users/you/AppData/Local/HiMate/UsageCollector/serve.json" --json
```

需要内网看板时，在配置中增加 `dashboard_origin` 字段，格式同 `--dashboard-origin`。也可将 `action` 设为 `init` 或 `status`。接收端不接受知识根，不读取 CLI 的账户状态目录。显式指定 `data_dir` 可以保持原数据位置。

## 从 CLI 内置接收器迁移

CLI 0.26.26 起，`knowledge usage collector` 仅返回 `USAGE_COLLECTOR_MOVED` 迁移指引，不再运行服务。已有接收程序与登录任务不会因源码拆分被自动替换，请按以下步骤迁移。

1. 记录旧服务使用的 Python、`serve.json`、数据目录和登录任务。安排切换时停止旧服务，确认原进程退出、监听端口释放后，备份该数据目录。
2. 将独立程序放入固定目录。保留原 `data/config.json` 和 `data/collection.sqlite`，连同可能存在的 SQLite 配套文件。不要用空目录替换原数据，也不要重新生成上传 token。
3. 保留 `serve.json` 中原有的绝对 `data_dir`、host 和 port。将接收任务的执行入口从 `knowledge.py usage collector` 改为新 `collector.py --input <原serve.json> --json`。任务工作目录与 Python 使用实际固定路径。
4. 用新入口查询 `status`，再启动服务。检查 `/health`、本机看板、原来源和计数。客户端继续使用原接收地址与 token，首次补传后检查最后接收时间和计数是否连续。

原有 1.0 版快照、摘要和回执继续兼容，无需搬动知识卡。迁移接收端时先保留原数据目录，再更新执行端的 `collector_url` 和配套凭据。统一上报在发送时使用当前地址，不会重传已确认且未变化的历史记录。当日累计值可能已发送到旧地址，不要将两个接收器的快照直接相加。接收电脑关机时客户端保留待传状态，后续每日任务或手动补传再发送，不能保证离线期间的看板实时更新。

数据目录和凭据应仅向接收账户及必要的本机管理员授权。升级只替换程序目录，保留服务配置与数据目录。程序不会修改已部署的登录任务、现有服务或知识库内容。

## 服务文件与验证

- `collector.py`：独立启动入口。
- `himate_knowledge_collector/server.py`：接收、SQLite 汇总及只读看板服务。
- `himate_knowledge_collector/protocol.py`：快照和反馈的协议校验与摘要实现。
- `himate_knowledge_collector/feedback.py`：知识卡反馈去重、汇总与 CSV 自动刷新。
- `himate_knowledge_collector/web/index.html`：看板资源。
- `tests/`：独立入口、HTTP 行为及客户端线协议兼容测试。

协议兼容测试连接原 CLI 发送端与独立接收器，校验摘要、ACK、重传去重和覆盖标记。独立接收器本身不依赖 CLI。仅跨包集成测试需要发送端源码。

服务切换后先核对数据库状态和本机看板，再让客户端执行手动补传。确认最后接收时间更新、重复上传未增加计数，并检查筛选结果和导出的 CSV。离线期间的数据通常在下次每日任务或手动补传后出现。
