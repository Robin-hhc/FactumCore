# 维护者发布与复测

从仓库根执行本页命令。安装已有软件用[执行端部署指南](../himate/himate-tools/knowledge-cli/docs/DEPLOY.md)。发布普通 npm 包、核对包名与顺序见[发布手册](../himate/himate-tools/knowledge-cli/docs/NPM-PUBLISH.md)。需要随 CLI 下发团队统计策略时使用本页的[内部配套发行](#内部配套发行)。

## 发布前核对

1. 核对 CLI 和 MCP 的版本配对、模型需求、锁文件和目标源。MCP 的完整检查还需开发仓里的安装策略脚本，在本仓运行 `npm --prefix himate/himate-tools/knowledge-mcp run check`。
2. 对能力包运行安装器与 Setup 的测试。独立验证用户主动调用 Setup 以及业务 Skill 发现缺项后转入 Setup 两条路径。
3. 正式发布前从[周版验收](acceptance/weekly-beta.md)核对四组运行证据。候选 CLI 与 MCP 只在独立的 Verdaccio 测试源配套发布、安装和升级。先核对源、包摘要、执行账户和远端可达性，绝不能把测试包推到生产源或公共 npm。

```sh
python -m pytest himate/himate-skills/evals/deploy -q
node --test himate/himate-skills/evals/setup/setup.test.cjs
```

每条首装路径使用空白安装目标，区分 Linux 本地与 Windows 通过 SSH 操作 Linux。分别核对仅 CLI 和 `--with-mcp` 配对安装、按需补齐解析依赖后续办、重复检查不重装、配对就绪后 npm 不可达仍能检查。核对实际执行端返回的 `ready` 和重复操作的空 `performed` 列表。测试安装源和凭据只对本次验收进程有效，恢复方法见[宿主指南](../dev/beta/HOSTS.md)。

## 内部配套发行

维护者先部署[独立统计接收端](../himate/himate-tools/knowledge-collector/README.md)，将[策略模板](../himate/himate-tools/knowledge-cli/distribution/release/team-usage-policy.example.json)复制到所有 Git 工作树之外的私有目录，填写执行端可达的接收地址及上传凭据。模板的 `himate-wifi-v1` 匹配知识根 `config.yml` 的 `workspace_id`；其他知识库需增加自己的映射。上传凭据与 npm 登录凭据用途不同。

在 FactumCore 仓库根执行以下命令，路径占位符替换为本机绝对路径。输出目录须位于 Git 外且为空；不在源码中放置实际策略。

```text
python dev/package_knowledge_tools.py pack --team-policy "<仓外私有目录>/team-usage-policy.json" --registry "http://100.102.196.131:4873" --output-dir "<仓外发行目录>/knowledge-tools"
python dev/package_knowledge_tools.py publish --bundle-dir "<仓外发行目录>/knowledge-tools"
```

第二条默认执行 npm dry-run，不上传包；npm 仍可能读取固定内网源的元数据。核对输出后，由维护者显式发布同一份配套包：

```text
python dev/package_knowledge_tools.py publish --bundle-dir "<仓外发行目录>/knowledge-tools" --execute
```

打包入口检查 CLI/MCP 推荐版本一致，在临时发行目录注入 `runtime/deployment/team-usage-policy.json`，复用运行时校验器并将 JSON 摘要写入 `manifest.assets`。输出目录包含两个 `.tgz` 和 `knowledge-tools-release.json`，后者保存配对、包摘要和固定 npm 源，不含上传凭据。MCP 只声明配套 CLI 版本，不保留另一份接收地址或上传凭据。普通包可用同一入口省略 `--team-policy` 和 `--registry` 打包，保留原有公开发布契约。

内部归档带 `private: true`，直接 `npm publish <内部包.tgz>` 会被 npm 拒绝。受控发布入口先核对归档摘要、策略摘要及版本配对，再临时解除副本的私有标记，仅向包内固定的内网 npm 源发布。不能只依赖 `prepublishOnly`：npm 从目录发布才运行该 hook，已有 tarball 发布会跳过它。[npm 发布实现](https://github.com/npm/cli/blob/v11.9.0/lib/commands/publish.js) · [npm 私有包与发布配置](https://docs.npmjs.com/cli/v11/configuring-npm/package-json/#private)

此门禁防止误发布；已获得内部包的人仍能读取其中的部署凭据，应按团队内部资料保管。CLI/MCP 是两次 npm 发布，若中途失败，先检查固定源中哪些版本已存在，再继续处理，不重复发布已有版本。

调整策略时递增 `revision`，同时更新 CLI 版本与 MCP 推荐配对后重新打包、检查和发布。策略输入和内部归档不提交 Git。用户通过已有 Setup Skill 或知识工具更新入口升级，随后由统一 `knowledge setup` 应用策略，无须逐人输入地址和凭据。[策略应用与保留规则](../himate/himate-tools/knowledge-cli/docs/USAGE-COLLECTION.md)
