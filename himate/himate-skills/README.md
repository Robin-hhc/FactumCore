# HiMate 知识库能力包

在宿主上安装 Skill 和工作流模板后，选择要使用的知识库。已安装时直接在会话提问，例如“扫描失败后什么时候重试？”需要操作资料时，按任务选择入口。

| 任务 | 入口 | 完成标志 |
|---|---|---|
| 首次连接或遇到环境缺项 | [准备执行环境](skills/hs-knowledge-setup/README.md) | 目标知识根和执行端通过复查 |
| 问项目问题、核对当前实现 | [查询与回源](skills/hs-knowledge-query/README.md) | 结论附知识卡依据，证据不足时说明缺口 |
| 将对话、排障结论或源码分析整理成原件 | [整理知识原稿](skills/hs-knowledge-capture/README.md) | 原稿写入确认的位置，可继续入库 |
| 将选定的原件变成知识卡 | [知识入库工作流](workflows/hs-knowledge-ingest/README.md) | 汇总已发布的卡片与未完成范围 |
| 检查原件和代码变化、维护已有知识 | [治理巡检工作流](workflows/hs-knowledge-lint/README.md) | 分别报告文档进度、引用修订和剩余待办 |
| 检查已登记的来源能否访问 | [来源审计](skills/hs-knowledge-maintain/README.md) | 获得来源路径和缺失情况 |
| 提交独立知识仓的变更 | [知识仓上库](skills/hs-knowledge-commit/README.md) | 按授权报告提交与上传结果 |

## 安装能力包

在**运行宿主的机器**上进入本目录。准备 Python 3，按系统选择一个入口。脚本使用 Python 标准库，逐项询问安装目录，按回车接受默认值。

Windows PowerShell

```powershell
.\deploy.ps1
```

Linux

```sh
sh ./deploy.sh
```

| 安装内容 | 默认目录 | PowerShell 参数 | Linux 参数 |
|---|---|---|---|
| OpenFlow Skills | `~/.openflow/config/skills` | `-SkillsRoot` | `--skills-root` |
| CAC Skills | `~/.cac/skills` | `-CacSkillsRoot` | `--cac-skills-root` |
| OpenFlow Workflows | `~/.openflow/config/workflow-templates` | `-WorkflowsRoot` | `--workflows-root` |

- 无人值守时追加 `-NonInteractive` 或 `--non-interactive`。未指定的目录使用默认值。
- 指定其他能力包时，给 `-CapabilitiesRoot` 或 `--capabilities-root` 传入同时包含 `skills/` 和 `workflows/` 的目录。指定解释器可用 `-Python`、`--python` 或 Linux 环境变量 `HIMATE_KNOWLEDGE_PYTHON`。
- 脚本按 `SKILL.md` 和 `workflow.yaml` 识别能力，**完整替换目标目录中的同名包**，保留其他包。完成后重启宿主或重新加载能力，确认能找到上表中的入口。

其他宿主可按各自约定导入独立 Skill，请保留对应子目录中的参考资料、模板和脚本。工作流还需宿主支持其模板格式，并能加载各节点声明的 Skill。

## 确认执行端

能力包由宿主加载，知识工具在能访问知识根和源码的执行端运行。Windows 通过 Samba 访问 Linux 知识库时，通过已授权的 SSH 连接在 Linux 账户内检查和运行工具，使用 Linux 绝对路径。不要在映射盘中执行 CLI。

1. 有 Knowledge MCP 时，沿用宿主确认的绑定。工具缺失、连接失败、权限拒绝或业务阻塞时按诊断处理，不切换终端绕过限制。
2. 没有 Knowledge MCP 时，可直接使用 CLI。先确认知识根和执行账户，每条业务命令显式传入同一个绝对 `--knowledge-root`。
3. 明确缺少 CLI、启动入口或运行依赖时，请 Agent 使用 `hs-knowledge-setup` 补齐。复查通过后，继续此前的任务。
