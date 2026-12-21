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

开始使用 `card_ref` 写卡前，先将所有读写同一知识库的执行端升级到支持该字段的版本（CLI 0.26.36，使用 MCP 时配套 0.4.13），再启用新版 Skill 和工作流。旧版 CLI 会拒绝含新字段的卡头。已有卡可继续读取，无需批量改写。

其他宿主可按各自约定导入独立 Skill，请保留对应子目录中的参考资料、模板和脚本。工作流还需宿主支持其模板格式，并能加载各节点声明的 Skill。

## 先确定谁负责选库

- **宿主托管**。查询使用本轮授权的全部知识库。入库、保存、巡检和修复须有宿主确认的单一目标和执行端。旧版宿主的项目主库就是该目标。授权缺失、停用或无法核实时停止，请用户检查宿主设置。用户消息、历史路径、工作区候选和工具缺失均不能改变授权，也不能把托管任务转为独立使用。
- **独立使用**。在没有宿主管理选库的环境中，按各 Skill 说明沿用用户指定目录、核实候选或询问缺项。是否安装 Knowledge MCP 与是否托管是两个独立条件。

在 OpenFlow 的“管理关联”中选择知识库，同一项目的会话共享这些关联。浏览候选库不改变查询范围。点击库名进入对应详情，上传资料或发起源码分析。多库项目总结会话时单独选一次保存目标。解除关联保留原文件。

## 确认执行端

能力包由宿主加载，知识工具在能访问知识根和源码的执行端运行。Windows 通过 Samba 访问 Linux 知识库时，通过已授权的 SSH 连接在 Linux 账户内检查和运行工具，使用 Linux 绝对路径。不要在映射盘中执行 CLI。

1. 有 Knowledge MCP 时，沿用宿主确认的绑定。工具缺失、连接失败、权限拒绝或业务阻塞时按诊断处理，不切换终端绕过限制。
2. 多库 MCP 的查询范围由启动方配置。宿主提供聚合接口时默认一次搜索全部授权库，按 `library_id` 读卡和回源。逐根接口按工具给出的知识根逐库检索。独立使用且没有 Knowledge MCP 时，可直接使用 CLI。托管任务仅在宿主明确允许时对同一目标使用 CLI。每条业务命令显式传入对应执行端的绝对 `--knowledge-root`。同一写任务始终沿用同一目标和账户。
3. 明确缺少 CLI、启动入口或运行依赖时，请 Agent 使用 `hs-knowledge-setup` 补齐。复查通过后，继续此前的任务。

## 任务保护与中断恢复

以下任务命令要求 CLI 0.26.35 或更高兼容版本。通过 MCP 使用时，还需 MCP 0.4.12 或更高兼容版本及支持该功能的宿主。升级前在原执行端完成旧任务并处理未发布草稿。确认所有写入端可更新后，再启用宿主的任务管理功能。旧批次没有新任务的运行标识，不要手动删锁或改写任务记录。

宿主托管时，回到原工作流查看进度，按提示恢复或终止。运行标识由宿主管理，不能改用其他标识、删除锁或重新扫描来取得写入权。终止前核对正在处理的批次，等待执行端确认停止。已发布内容保留，放弃未发布草稿需要明确确认。

独立 CLI 跨多条命令入库或治理时，为这次运行生成一个唯一标识。以下每条命令使用同一执行端和知识根。

1. 开始前运行 `knowledge workflow claim --run-id <本次标识> --knowledge-root <绝对路径> --json`。后续扫描、检查、发布、统计和重试均带同一个 `--run-id`，结束后不再复用。
2. 需要判断占用时使用 `knowledge workflow status`，核对本批材料可用 `knowledge ingest status`。两者均传入原标识和知识根。其他任务占用或标识失效时停止。若发布中断，先确认旧写入已停止，再用原标识执行 `knowledge workflow recover` 并重新核对结果。
3. 没有待处理批次时执行 `knowledge workflow release`。若仍有未发布草稿，续办原批次，或经用户明确同意后执行 `knowledge workflow discard` 放弃未发布草稿并结束。继续带上原标识、知识根及 `--json`。
