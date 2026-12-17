# Knowledge 统计接收器

本程序独立提供统计接收服务、团队看板和 CSV 导出。运行只需要 Python 标准库，无需安装 Knowledge CLI、MCP、Node.js 或绑定知识根。

| 运行位置 | 职责 |
| --- | --- |
| 用户的实际执行端 | CLI 记录检索、读取与引用统计，按已配置的每日任务批量上报。MCP 可调用同一 CLI 手动补传 |
| 接收电脑 | 本程序校验并保存统计快照，提供本机团队看板，不执行知识库查询、入库或治理 |

两端通过版本化 HTTP 协议对接，不互相导入 Python 模块，也不直接打开对方的数据库。把执行端可达的内网服务地址（如 `http://192.168.1.20:58980`）和上传凭据通过受控渠道交给客户端维护者。客户端通过 CLI 的 `setup` 和 `doctor` 配置、核验每日任务。

## 独立运行

将整个 `knowledge-collector/` 目录复制到接收电脑的固定程序目录，保留包目录和网页资源。以下命令在该目录运行。数据另存于本机普通磁盘，避免放进源码仓、知识仓或 Samba 共享目录。

```text
python collector.py init --data-dir "C:/Users/you/AppData/Local/HiMate/UsageCollector/data" --json
```

首次初始化成功返回上传 token，后续 `init` 或 `status` 不再返回已有 token。向客户端提供接收地址和上传凭据。保管好首次回执和数据目录中的私有 `config.json`。初始化不覆盖已有配置和数据库。

```text
python collector.py serve --data-dir "C:/Users/you/AppData/Local/HiMate/UsageCollector/data" --host 0.0.0.0 --port 58980 --json
```

在接收电脑打开 <http://127.0.0.1:58980/>。看板提供知识库、环境和时间筛选，检索/空检索/读取/引用趋势、热门卡、来源最后接收时间及 CSV 导出。网页及读取接口仅允许接收电脑本机访问。其他执行端通过带 Bearer token 的 `POST /api/ingest` 上传使用统计，通过 `POST /api/feedback` 逐条同步反馈。两者共用接收地址和凭据。网页不返回上传凭据，也不加载外部脚本或 CDN。

服务前台持续运行，终端中按 Ctrl+C 停止。可在部署时配置登录任务或已有进程管理器，使用固定 Python 和 `collector.py` 的绝对路径。程序本身不自动安装系统任务。Windows 无窗口登录任务可用同一 Python 安装的 `pythonw.exe`。

可在另一个终端查询本地状态。

```text
python collector.py status --data-dir "C:/Users/you/AppData/Local/HiMate/UsageCollector/data" --json
```

## 核对知识卡反馈

1. 确认客户端启用统计上报。用户在引用预览或完整卡片中选择「准确」或「有问题」。问题需要单选原因，可补充最多 120 字的说明。说明会原样交给维护者，请勿填写代码、路径或敏感信息。客户端先记录，再由每日任务或手动补传送达。
2. 在接收电脑切换到「知识卡反馈」，按知识库、环境和北京时间范围筛选。按内容版本分组，异议多的卡排在前面。展开后可查看卡 ID、问题原因、补充说明和反馈时间。每份反馈只计最新选择，改票会替换旧票，撤销后不再显示。重复投递和迟到的旧票都不会增加计数。
3. 点击导出可下载当前筛选结果。接收器也会在数据目录自动刷新 `knowledge-feedback.csv`，包含所有环境、所有日期的有效反馈和完整内容版本。CSV 是生成文件，手动修改会被覆盖。若文件正被 Excel 锁定，关闭文件后接收器会自动重试。此时看板仍从数据库读取最新数据。

本机可用 `GET /api/feedback` 和 `GET /api/feedback.csv` 读取同一份结果，筛选参数为 `days`、`knowledge_base_id` 和 `environment`。反馈接口只接受必要的来源、卡片标识、标题、内容版本、评价与修订信息，不接受会话或卡片正文。每个来源下同一反馈 ID 的同一修订必须有相同摘要，否则返回 HTTP 409。升级接收器时保留原数据目录，首次启动会在原 SQLite 库中创建独立的反馈表，不改写已有统计快照。

## 使用配置文件

原接收器的 `serve.json` 可以继续使用。

```json
{"action":"serve","data_dir":"C:/Users/you/AppData/Local/HiMate/UsageCollector/data","host":"0.0.0.0","port":58980}
```

```text
python collector.py --input "C:/Users/you/AppData/Local/HiMate/UsageCollector/serve.json" --json
```

也可将 `action` 设为 `init` 或 `status`。接收端不接受知识根，不读取 CLI 的账户状态目录。显式指定 `data_dir` 可以保持原数据位置。

## 从 CLI 内置接收器迁移

CLI 0.26.26 起，`knowledge usage collector` 仅返回 `USAGE_COLLECTOR_MOVED` 迁移指引，不再运行服务。已有接收程序与登录任务不会因源码拆分被自动替换，请按以下步骤迁移。

1. 记录旧服务使用的 Python、`serve.json`、数据目录和登录任务。安排切换时停止旧服务，确认原进程退出、监听端口释放后，备份该数据目录。
2. 将独立程序放入固定目录。保留原 `data/config.json` 和 `data/collection.sqlite`，连同可能存在的 SQLite 配套文件。不要用空目录替换原数据，也不要重新生成上传 token。
3. 保留 `serve.json` 中原有的绝对 `data_dir`、host 和 port。将接收任务的执行入口从 `knowledge.py usage collector` 改为新 `collector.py --input <原serve.json> --json`。任务工作目录与 Python 使用实际固定路径。
4. 用新入口查询 `status`，再启动服务。检查 `/health`、本机看板、原来源和计数。客户端继续使用原接收地址与 token，首次补传后检查最后接收时间和计数是否连续。

数据库结构、快照 schema、摘要和 ACK 沿用原协议，不需要搬动知识卡或修改客户端上报配置。更换接收地址时才更新各实际执行账户的 `collector_url`。接收电脑关机时客户端保留待传状态，后续每日任务或手动补传再发送，不能保证离线期间的看板实时更新。

数据目录和凭据应仅向接收账户及必要的本机管理员授权。升级只替换程序目录，保留服务配置与数据目录。程序不会修改已部署的登录任务、现有服务或知识库内容。

## 服务文件与验证

- `collector.py`：独立启动入口。
- `himate_knowledge_collector/server.py`：接收、SQLite 汇总及本机 HTTP 服务。
- `himate_knowledge_collector/protocol.py`：快照和反馈的协议校验与摘要实现。
- `himate_knowledge_collector/feedback.py`：知识卡反馈去重、汇总与 CSV 自动刷新。
- `himate_knowledge_collector/web/index.html`：看板资源。
- `tests/`：独立入口、HTTP 行为及客户端线协议兼容测试。

协议兼容测试连接原 CLI 发送端与独立接收器，校验摘要、ACK、重传去重和覆盖标记。独立接收器本身不依赖 CLI。仅跨包集成测试需要发送端源码。

服务切换后先核对数据库状态和本机看板，再让客户端执行手动补传。确认最后接收时间更新、重复上传未增加计数，并检查筛选结果和导出的 CSV。离线期间的数据通常在下次每日任务或手动补传后出现。
