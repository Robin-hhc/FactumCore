---
name: hs-knowledge-patrol-sync
description: 按明确配置执行工作区同步；用于巡检L1。
---

# 同步工作区

沿用本轮已确认的知识根和执行端。当前会话提供本步骤所需的 Knowledge MCP 工具时，调用该工具并沿用其绑定的知识根。采用 MCP 时，缺少工具则报告工具名，调用被拒、失败或返回 `blocked` 时按实际诊断处理。

采用 CLI 时，沿用宿主交接的知识根。独立执行且目标未指定时，在实际账户用 `knowledge bind --show --json` 读取 `data.knowledge_root`，确认属于本次任务。绑定失效时先确认要使用的目录。读取目标根的 `AGENTS.md` 和 `config.yml`，用 `knowledge doctor --knowledge-root <知识根绝对路径> --json` 核对目标和版本。涉及工作流交接、来源身份、暂存或写入时，每步显式传同一已核实的 `--knowledge-root`。明确缺少 CLI、启动入口或基础依赖时，加载 `hs-knowledge-setup` 在同一执行端修复并复查。

## 执行

配置同步时，只使用控制端明确提供的 `sync.argv/cwd`，在已确认执行端运行 `knowledge patrol sync --input SYNC.json --json`。未配置同步时，当前会话提供 `knowledge_patrol_sync` 就调用它（无参数）确认跳过。采用 CLI 时运行 `knowledge patrol sync --json`。回执 `data.synchronized: false` 表示未执行同步。

内部 Git-MM 在实际工作区根执行 `git mm sync`；具体参数由内部适配填写，不猜测 `git mm log` 等命令。子仓版本读取使用原生 Git。

成功 `synced` 或未配置同步时交 L2。同步后沿用本轮知识根、执行端和版本。下一步使用同步后的配置与源码。同步失败时保留具体错误并结束本轮。请求示例见[同步请求](references/request.md)。
