# Knowledge CLI 文档

| 任务 | 入口 |
|---|---|
| 准备环境、连接宿主、更新依赖 | [安装与部署](DEPLOY.md) |
| 分清基础依赖、解析组件和配套 MCP 的检查结果 | [检查与排查](DEPLOY.md#检查与排查) |
| 核对包版本、发布顺序与内部发行策略 | [npm 发布](NPM-PUBLISH.md) |
| 配置或排查发送端统计 | [每日统计上报](USAGE-COLLECTION.md) |
| 核对检索、读卡、引用次数与离线补传 | [统计与去重口径](USAGE-COLLECTION.md#统计与去重口径) |
| 了解卡片字段、来源与生命周期 | [治理规则](../runtime/governance/index.md) |

安装脚本将本包的 `docs/DEPLOY.md` 和 `runtime/governance/` 随运行文件复制到执行账户的 `~/.himate/knowledge/`。要找全部随包文档，在实际执行端运行 `npm root -g`，从输出目录进入 `@himate/knowledge-cli/`。

## 接口维护

业务数据保存在调用方传入的知识根。CLI 执行确定性的业务操作与校验，独立的 Skill 提供任务方法、内容判断和写作模板，Workflow 编排节点、角色和交接。Knowledge MCP 供宿主按需接入，直接调用 CLI 不需要注册 MCP。

| 任务 | 直接调用 CLI | 宿主通过 Knowledge MCP 调用 |
|---|---|---|
| 选择知识库 | 每条业务命令显式传入执行端绝对路径 `--knowledge-root` | 固定连接沿用启动时指定的知识根。多库连接的每次业务请求须传入已授权的 `knowledge_root` |
| 检索、读卡 | `search`、`read` 可直接读取正式卡。使用发布视图时选 `library search`、`library read` | `knowledge_search`、`knowledge_read` 使用发布视图。精读时沿用搜索返回的 `view_revision` |
| 发布视图尚未建立 | 手动执行 `maintain reindex`。普通 `library search` 自身只读，未指定版本且缺失时返回 `index_state: missing` | 获得首建授权的 MCP 0.4.21 搭配 CLI 0.26.43 起可直接搜索并自动首建。工作台固定连接继续按 `index_initialization` 与概览的 `missing` 调用 `knowledge_refresh` 并传 `{"initialize_only":true}`。未决工作流先处理，不自动全量重建 |

修改参数、路径基准或返回值时，同时核对 CLI 与 MCP 的公开契约。宿主负责保留工具授权和操作范围。受控任务遇到拒绝或 `blocked` 时按原诊断处理，不能切到其他执行端或终端绕过限制。

## 验证边界

按变更范围核对文档入库、六种决策、引用与整卡检索、旧卡读取、P4 返工和 P5 重试。文档撤回与恢复仍走文档入库，已引用代码的变动走关联卡维护。分流依据见[来源规范](../runtime/governance/specs/sources.md)。新卡字段和旧知识迁移以[卡片规范](../runtime/governance/specs/cards.md)为准。读取和重建索引不得批量改写正式卡或推进来源处理版本。

业务行为、独立算法、依赖安装、模型可用性和真实宿主集成分别验证。规则、模板或代码受发行清单保护时，配套更新测试、说明与摘要。
