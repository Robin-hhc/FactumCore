---
name: hs-knowledge-maintain
description: 检查正式卡已引用登记来源的路径能否解析、文件是否存在；用于独立只读审计，不承担巡检编排。
---

# 只读来源审计

沿用本轮已确认的知识根和执行端。当前会话确实提供 `knowledge_maintain_audit` 时，调用它并沿用其绑定的知识根；普通会话未提供此工具时，按下文使用 CLI，本 Skill 不以安装 MCP 为前提。采用 MCP 后，调用被拒、失败或返回 `blocked` 时按实际诊断处理，不改用 CLI 绕过原绑定或授权。

采用 CLI 时，在实际执行账户用 `knowledge bind --show --json` 核对默认库。读取这次要审计的根的 `AGENTS.md` 和 `config.yml`，用 `knowledge doctor --json` 核对目标和版本。仅在默认库已确认与本次目标一致时省略路径，否则给 doctor 和审计命令加同一个显式 `--knowledge-root`。默认库失效且没有明确目标时，先确认目录。明确缺少 CLI、启动入口或基础依赖时，用 `hs-knowledge-setup` 在同一执行端修复并复查。

## 执行

使用 CLI 时运行 `knowledge maintain audit --json`，审计任务有独立指定的目录时按上文显式指定。检查范围是正式卡已引用的登记来源：路径能否解析、对应文件是否存在。按本次 `findings` 报告实际问题和涉及的来源文件、已知关联卡，不自动修卡或修改来源。

`phase=passed`、`findings=[]` 仅说明上述范围未发现问题，不证明文件内容可读取、代码符号或行号正确、卡片结论仍成立，也不能确认未被正式卡引用的原件已入库。

文档新增或变更使用 ingest Workflow；已有代码引用的持续复核及修复使用 lint Workflow。独立审计不清理 `.build`，不触发同步，不推进文件成功处理版本。
