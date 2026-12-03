# HiMate 工具集合开发入口

本目录维护独立发行的知识工具。现有 CLI 包位于 `knowledge-cli/`，包名为 `@himate/knowledge-cli`，全局命令为 `knowledge`。进入子包后读取其 `AGENTS.md`；CLI 安装、规则和验证入口见[CLI 开发文档](knowledge-cli/docs/README.md)。

工具包以实际执行端的绝对知识根调用业务能力。`himate-skills/` 位于本目录上一级，独立维护 Skill、Workflow 和能力安装器。修改公开接口时检查调用方与 CLI-only 用法，保持工具包内部的校验入口和固定运行字节。

独立 MCP 按冻结规格开发和发行，复用兼容的已部署 CLI；不得通过自动安装依赖覆盖共享的 `~/.himate/knowledge`。本目录的本机状态和其他任务文件不随子包布局调整移动或清理。Git 提交和推送按本轮授权范围执行。
