---
name: hs-knowledge-patrol-plan
description: 从实际变化中选择文档入库、已有卡维护或索引刷新任务，用于 L2。
---

# 选择并分流巡检待办

沿用本轮已确认的知识根和执行端。当前会话提供本步骤所需的 Knowledge MCP 工具时，调用该工具并沿用其绑定的知识根。采用 MCP 时，缺少工具则报告工具名，调用被拒、失败或返回 `blocked` 时按实际诊断处理。

采用 CLI 时，从知识根运行该执行端已确认的 `knowledge` 入口，每次传入同一 `--knowledge-root`。首次单独使用 CLI 时，先读取知识根的 `AGENTS.md` 和 `config.yml`，运行 `knowledge doctor --knowledge-root <知识根绝对路径> --json` 核对目标和版本。命令找不到、启动入口有明确缺项或诊断仅表明缺运行依赖时，加载 `hs-knowledge-setup`，在同一执行端补齐并复查。得到与知识根匹配的就绪回执后继续原任务。

当前会话提供 `knowledge_patrol_plan` 时使用它。使用 CLI 时运行 `knowledge patrol plan --json`。采用回执返回的待办和变化类型，不根据文件名或记忆改选来源。

- `needs_ingest`：文档新增、修改、删除、恢复或续办均进入 P1，原样交接 `data.next_file` 的来源身份、路径、`change` 和 `task_type`。已确认的文档删除也是文档任务，不改交代码维护。
- `needs_maintenance`：原样交接选定代码来源及维护任务，进入 L3。代码缺失仍走此分支；采用程序根据引用状态确定的定位或语义待办，不因整文件其他内容改变就自行扩大到所有关联卡。
- `needs_reindex`：无内容待办但索引过期，进入 L7。
- `unchanged`：进入 L8 汇总。

代码范围限于已登记且被正式卡直接引用的文件。引用缺版本时为 unversioned，兼容的 `baseline_missing` 也只表示需要核验，不表示代码尚未全文入库。fresh 不成为内容治理待办；relocated 是否可走机械发布由 L3 的程序回执决定，L2 不自行认定。任务类型与范围由 CLI 根据实际来源登记和正式引用确定，调用失败报告真实错误。
