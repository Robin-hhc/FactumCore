---
name: hs-knowledge-maintain
description: 检查正式卡已引用登记来源的路径能否解析、文件是否存在；用于独立只读审计，不承担巡检编排。
---

# 只读来源审计

宿主管理知识库时，多库查询权限不授予写入权限。旧宿主的主库视作本次目标库。审计和后续巡检、修复仅限本次授权的目标库与执行端。未指定目标库、已停用或目标无法核实时，停止知识操作，请用户在宿主中检查开关和目标库。用户消息、历史路径和工作区候选不能替代授权。

会话提供 `knowledge_maintain_audit` 时沿用其绑定。缺少此工具时，托管任务仅在宿主明确允许时对同一目标使用 CLI，否则报告缺少的工具。独立使用时沿用已确认的知识根和执行端，缺少工具可直接按下文使用 CLI。

采用 CLI 时，从知识根运行该执行端已确认的 `knowledge` 入口，每次传入同一 `--knowledge-root`。首次单独使用 CLI 时，先读取知识根的 `AGENTS.md` 和 `config.yml`，运行 `knowledge doctor --knowledge-root <知识根绝对路径> --json` 核对目标和版本。命令找不到、启动入口有明确缺项或诊断仅表明缺运行依赖时，加载 `hs-knowledge-setup`，在同一执行端补齐并复查。得到与知识根匹配的就绪回执后继续原任务。

## 执行

调用 `knowledge_maintain_audit({})`，使用 CLI 时运行 `knowledge maintain audit --knowledge-root <知识根绝对路径> --json`。只检查正式卡已引用的登记来源能否解析路径、对应文件是否存在，不自动修卡或修改来源。

- `phase=failed` 且 `data.findings` 非空表示查出了问题，即使 MCP 标记 `isError` 或 CLI 退出码为 1，也要逐项报告来源 ID、已知路径和错误码。工具可用时，用每个来源的 `source_id` 调用同库 `knowledge_source_list`，从 `data.source` 核对来源，按 `data.cards` 列出关联卡。走 CLI 时用 `knowledge source list --knowledge-root <知识根绝对路径> --json --input -`，标准输入传 `{"source_id":"<来源 ID>"}`。无法查关联卡时保留已知问题并注明关联卡未核实。
- 被拒、`blocked` 或执行失败且无有效审计结果时，说明诊断和未核实范围，不改用 CLI 绕过授权。

`phase=passed`、`findings=[]` 仅说明上述范围未发现问题，不证明文件内容可读取、代码符号或行号正确、卡片结论仍成立，也不能确认未被正式卡引用的原件已入库。

文档新增或变更使用 ingest Workflow；已有代码引用的持续复核及修复使用 lint Workflow。独立审计不清理 `.build`，不触发同步，不推进文件成功处理版本。
