---
name: hs-knowledge-patrol-complete
description: 汇总本轮实际处理结果及剩余待办；用于巡检 L8。
---

# 报告巡检结果

沿用本轮已确认的知识根和执行端。当前会话提供本步骤所需的 Knowledge MCP 工具时，调用该工具并沿用其绑定的知识根。采用 MCP 时，缺少工具则报告工具名，调用被拒、失败或返回 `blocked` 时按实际诊断处理。

采用 CLI 时，沿用宿主交接的知识根。独立执行且目标未指定时，在实际账户用 `knowledge bind --show --json` 读取 `data.knowledge_root`，确认属于本次任务。绑定失效时先确认要使用的目录。读取目标根的 `AGENTS.md` 和 `config.yml`，用 `knowledge doctor --knowledge-root <知识根绝对路径> --json` 核对目标和版本。涉及工作流交接、来源身份、暂存或写入时，每步显式传同一已核实的 `--knowledge-root`。明确缺少 CLI、启动入口或基础依赖时，加载 `hs-knowledge-setup` 在同一执行端修复并复查。

## 执行

调用 `knowledge_patrol_complete`，使用 CLI 时运行 `knowledge patrol complete --json`。结合本轮各次 P5、L6 和 L7 回执，报告文档已入库范围、代码巡检修订或确认有效的卡片、索引刷新、剩余事项和实际错误。按实际回执区分程序定位修复和经独立审阅的语义维护，不把机械发布描述成 L5 内容通过。列出代码巡检发现的独立新主题及证据位置，注明这些主题未立卡。

`completed` 表示完成本轮统计，不代表所有来源都已消除欠账；按返回的剩余数量和原因说明。文件成功标记已由各次 P5 或 L6 保存，本步不另建全库水位或通过凭据。
