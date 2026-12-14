---
name: hs-knowledge-patrol-plan
description: 从实际变化中选择文档入库、已有卡维护或索引刷新任务，用于 L2。
---

# 选择并分流巡检待办

沿用本轮已确认的知识根和执行端。当前会话提供本步骤所需的 Knowledge MCP 工具时，调用该工具并沿用其绑定的知识根。采用 MCP 时，缺少工具则报告工具名，调用被拒、失败或返回 `blocked` 时按实际诊断处理。

采用 CLI 时，沿用宿主交接的知识根。独立执行且目标未指定时，在实际账户用 `knowledge bind --show --json` 读取 `data.knowledge_root`，确认属于本次任务。绑定失效时先确认要使用的目录。读取目标根的 `AGENTS.md` 和 `config.yml`，用 `knowledge doctor --knowledge-root <知识根绝对路径> --json` 核对目标和版本。涉及工作流交接、来源身份、暂存或写入时，每步显式传同一已核实的 `--knowledge-root`。明确缺少 CLI、启动入口或基础依赖时，加载 `hs-knowledge-setup` 在同一执行端修复并复查。

当前会话提供 `knowledge_patrol_plan` 时使用它。使用 CLI 时运行 `knowledge patrol plan --json`。采用回执返回的待办和变化类型，不根据文件名或记忆改选来源。

- `needs_ingest`：文档新增、修改、删除、恢复或续办均进入 P1，原样交接 `data.next_file` 的来源身份、路径、`change` 和 `task_type`。已确认的文档删除也是文档任务，不改交代码维护。
- `needs_maintenance`：原样交接选定代码来源及维护任务，进入 L3。代码缺失仍走此分支；采用程序根据引用状态确定的定位或语义待办，不因整文件其他内容改变就自行扩大到所有关联卡。
- `needs_reindex`：无内容待办但索引过期，进入 L7。
- `unchanged`：进入 L8 汇总。

代码范围限于已登记且被正式卡直接引用的文件。引用缺版本时为 unversioned，兼容的 `baseline_missing` 也只表示需要核验，不表示代码尚未全文入库。fresh 不成为内容治理待办；relocated 是否可走机械发布由 L3 的程序回执决定，L2 不自行认定。任务类型与范围由 CLI 根据实际来源登记和正式引用确定，调用失败报告真实错误。
