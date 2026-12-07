# Knowledge 统计接收器

`knowledge-collector/` 与 `knowledge-cli/`、`knowledge-mcp/` 同级，独立提供统计接收服务、团队看板和 CSV 导出。运行只需要 Python 标准库，无需安装 Knowledge CLI、MCP、Node.js 或绑定知识根。

| 运行位置 | 职责 |
| --- | --- |
| 用户的实际执行端 | CLI 记录检索、读取与引用统计，按已配置的每日任务批量上报；MCP 可调用同一 CLI 手动补传 |
| 接收电脑 | 本程序校验并保存统计快照，提供本机团队看板，不执行知识库查询、入库或治理 |

两端通过版本化 HTTP 协议对接，不互相导入 Python 模块，也不直接打开对方的数据库。发送端配置见[每日统计上报](../knowledge-cli/docs/USAGE-COLLECTION.md)。

## 独立运行

将整个 `knowledge-collector/` 目录复制到接收电脑的固定程序目录，保留包目录和网页资源。以下命令在该目录运行；数据另存于本机普通磁盘，避免放进源码仓、知识仓或 Samba 共享目录。

```text
python collector.py init --data-dir "C:/Users/you/AppData/Local/HiMate/UsageCollector/data" --json
```

首次初始化成功返回上传 token，后续 `init` 或 `status` 不再返回已有 token。保存首次回执，向客户端提供接收地址和上传凭据；不要将凭据提交 Git。初始化不覆盖已有配置和数据库。

```text
python collector.py serve --data-dir "C:/Users/you/AppData/Local/HiMate/UsageCollector/data" --host 0.0.0.0 --port 58980 --json
```

在接收电脑打开 <http://127.0.0.1:58980/>。看板提供知识库、环境和时间筛选，检索/空检索/读取/引用趋势、热门卡、来源最后接收时间及 CSV 导出。网页及读取接口仅允许接收电脑本机访问；其他执行端通过带 Bearer token 的 `POST /api/ingest` 上传。网页不返回上传凭据，也不加载外部脚本或 CDN。

服务前台持续运行，终端中按 Ctrl+C 停止。可在部署时配置登录任务或已有进程管理器，使用固定 Python 和 `collector.py` 的绝对路径；程序本身不自动安装系统任务。Windows 无窗口登录任务可用同一 Python 安装的 `pythonw.exe`。

本地状态查询：

```text
python collector.py status --data-dir "C:/Users/you/AppData/Local/HiMate/UsageCollector/data" --json
```

## 使用配置文件

原接收器的 `serve.json` 可以继续使用：

```json
{"action":"serve","data_dir":"C:/Users/you/AppData/Local/HiMate/UsageCollector/data","host":"0.0.0.0","port":58980}
```

```text
python collector.py --input "C:/Users/you/AppData/Local/HiMate/UsageCollector/serve.json" --json
```

也可将 `action` 设为 `init` 或 `status`。接收端不接受知识根，不读取 CLI 的账户状态目录；显式指定 `data_dir` 可以保持原数据位置。

## 从 CLI 内置接收器迁移

CLI 0.26.26 起，`knowledge usage collector` 仅返回 `USAGE_COLLECTOR_MOVED` 迁移指引，不再运行服务。已有接收程序与登录任务不会因源码拆分被自动替换，按以下步骤迁移：

1. 记录旧服务使用的 Python、`serve.json`、数据目录和登录任务。安排切换时停止旧服务，确认原进程退出、监听端口释放后，备份该数据目录。
2. 将独立程序放入固定目录。保留原 `data/config.json` 和 `data/collection.sqlite`，连同可能存在的 SQLite 配套文件；不要用空目录替换原数据，也不要重新生成上传 token。
3. 保留 `serve.json` 中原有的绝对 `data_dir`、host 和 port。将接收任务的执行入口从 `knowledge.py usage collector` 改为新 `collector.py --input <原serve.json> --json`；任务工作目录与 Python 使用实际固定路径。
4. 用新入口查询 `status`，再启动服务。检查 `/health`、本机看板、原来源和计数；客户端继续使用原接收地址与 token，首次补传后检查最后接收时间和计数是否连续。

数据库结构、快照 schema、摘要和 ACK 沿用原协议，不需要搬动知识卡或修改客户端上报配置。更换接收地址时才更新各实际执行账户的 `collector_url`。接收电脑关机时客户端保留待传状态，后续每日任务或手动补传再发送，不能保证离线期间的看板实时更新。

数据目录和凭据应仅向接收账户及必要的本机管理员授权。升级只替换程序目录，保留服务配置与数据目录；程序不会修改已部署的登录任务、现有服务或知识库内容。

## 源码与验证

- `collector.py`：独立启动入口。
- `himate_knowledge_collector/server.py`：接收、SQLite 汇总及本机 HTTP 服务。
- `himate_knowledge_collector/protocol.py`：独立的快照校验与摘要实现。
- `himate_knowledge_collector/web/index.html`：看板资源。
- `tests/`：独立入口、HTTP 行为及客户端线协议兼容测试。

协议兼容测试连接原 CLI 发送端与独立接收器，校验摘要、ACK、重传去重和覆盖标记。独立接收器本身不依赖 CLI；仅跨包集成测试需要发送端源码。

开发验证复用已登记的 Python 3.12 和 pytest；先创建本轮临时目录与报告目录，再从仓库根执行：

```text
python -m pytest himate/himate-tools/knowledge-collector/tests -q --basetemp "<测试根>/runs/<run-id>/work/pytest" --junitxml "<测试根>/reports/<run-id>/collector.xml"
```

独立包的测试不在 CLI 的 `evals/cli` 组内，修改两端协议时需同时运行接收器测试和相关 CLI 上报测试。环境与目录规则见[开发和验证指南](../../../docs/DEVELOPMENT.md)。
