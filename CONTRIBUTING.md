# 参与 FactumCore 开发

## 从 main 创建分支

接受 GitHub 协作者邀请后，可以在本仓创建功能分支。没有写权限的贡献者可以先 Fork，再从自己的分支向本仓的 `main` 提交 PR。

在干净的本地仓库中执行以下命令。将示例分支名换成本次改动的主题。

```sh
git status --short --branch
git switch main
git pull --ff-only origin main
git switch -c feature/query-example
```

## 开发和验证

- 根据[开发和验证指南](docs/README.md)选择受影响的测试组。涉及 CLI、MCP 或 Skill 协议时，核对调用端、返回值、文档和测试。
- `main` 保留空知识库模板。可复用的合成夹具放在 `dev/` 等测试目录。真实原件、知识卡、来源登记和配套样本只在 `test` 维护。验收时从主仓[按提交导出样本](docs/README.md#从-test-导出样本)，只修改本轮副本。不要把 `test` 合回 `main`。
- 工作树共享主仓下的 `.lab/`。日常使用 `python dev/lab.py run --groups <受影响组>`，成功后默认回收临时状态，保留报告。手工试验结束后按[回收规则](docs/README.md#回收与证据)处理本轮副本。
- 本仓公开。提交及 PR 日志中不要包含内部资料、账号凭据、个人配置或运行数据。

文档改动请运行 [Markdown 检查](docs/README.md#文档维护)，确认独立部署后仍能访问引用。

## 提交 PR

按文件暂存改动，检查 `git diff --cached` 和 `git diff --cached --check`，提交后运行 `git push -u origin HEAD`。在 GitHub 选择本仓的 `main` 为目标分支。

PR 中写明解决的问题、改动范围、验证结果和未覆盖场景。关联其他仓库的改动时，说明依赖和合入顺序。

[基础检查](.github/workflows/pr-checks.yml)在 PR 创建、更新、重开或转为待审时自动运行，覆盖文档链接、CLI 启动、安装策略、Setup、宿主和 MCP 的部分测试，以及周版运行器的离线单测。需要端到端验证时，请另附实际运行证据。[周版验收](docs/acceptance/weekly-beta.md)由维护者手动执行。

协作者提交的改动需要至少一人批准。推送新的代码后请重新请求审阅。合入后由维护者按[开发规范](AGENTS.md)将 `main` 单向同步到 `test`，保留测试数据。
