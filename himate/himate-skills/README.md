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

## 先确定谁负责选库

- **宿主托管**。宿主在本次任务中声明管理知识库、指定授权目标，或明确提示未设主库、知识库已关闭。只使用本次授权的知识根和执行端。用户消息、历史路径、工作区内的唯一候选和工具缺失都不能改变授权。目标缺失、停用或无法核实时，先停止知识操作，请用户在宿主中检查开关和项目主库。已有托管任务不可因下一轮缺少目标而转为独立使用。
- **独立使用**。在没有宿主管理选库的环境中，按各 Skill 说明沿用用户指定目录、核实候选或询问缺项。是否安装 Knowledge MCP 与是否托管是两个独立条件。

在 OpenFlow 中，同一项目的会话共用一个主库。浏览候选库不改变 Agent 的目标。若工作区里只有 A 库，但项目主库是目录外的 B 库，Agent 只用 B。需要换库时，请先完成或停止该项目正在进行的入库和巡检，再到项目菜单的“管理项目知识库”更换主库。

## 确认执行端

能力包由宿主加载，知识工具在能访问知识根和源码的执行端运行。Windows 通过 Samba 访问 Linux 知识库时，通过已授权的 SSH 连接在 Linux 账户内检查和运行工具，使用 Linux 绝对路径。不要在映射盘中执行 CLI。

1. 有 Knowledge MCP 时，沿用宿主确认的绑定。工具缺失、连接失败、权限拒绝或业务阻塞时按诊断处理，不切换终端绕过限制。
2. 独立使用且没有 Knowledge MCP 时，可直接使用 CLI。托管任务仅在宿主明确允许时对同一目标使用 CLI。先确认知识根和执行账户，每条业务命令显式传入同一个绝对 `--knowledge-root`。
3. 明确缺少 CLI、启动入口或运行依赖时，请 Agent 使用 `hs-knowledge-setup` 补齐。复查通过后，继续此前的任务。
