# npm 发布

三个包使用同一内网 npm 源。普通发布按下表顺序进行。携带团队上报策略时，CLI 与 MCP 走[内部配套发行](#内部配套发行)，模型仍单独发布。安装与更新见[安装与部署](DEPLOY.md)。

| 顺序 | 包 | 相对 `himate-tools` 的源码目录 | 发行内容 |
|---|---|---|---|
| 1 | `@himate/knowledge-cli` | `knowledge-cli/` | `knowledge` 命令与运行代码 |
| 2 | `@himate/knowledge-models` | `knowledge-cli/distribution/models/` | 离线 OCR 模型，使用时按需安装 |
| 3 | `@himate/knowledge-mcp` | `knowledge-mcp/` | `knowledge-mcp` stdio 服务，调用配套 CLI |

## 发布前检查

1. 核对三个 `package.json`。MCP 的 `knowledgeCompatibility.cli.version` 是推荐 CLI 版本，`range` 是兼容范围。配套发布时，推荐版本须与本次 CLI 版本一致，且位于范围内。模型独立维护版本，已发布且内容未变时可复用。
2. 如需发布模型，确认 Verdaccio 允许较大的请求体，例如在 `config.yaml` 设置 `max_body_size: 1gb`。
3. 以下 Bash 示例从工具源码根目录运行。由受控环境注入短期 `NPM_TOKEN`，仅用于该内网源。避免在终端历史、日志或脚本中留下凭据，使用命令行参数时留意同机进程可见性。

```bash
REG=http://100.102.196.131:4873/
AUTH="--//100.102.196.131:4873/:_authToken=${NPM_TOKEN:?需要内网 npm 发布凭据}"
npm whoami --registry "$REG" "$AUTH"
npm view @himate/knowledge-cli versions --json --registry "$REG" "$AUTH"
npm view @himate/knowledge-models versions --json --registry "$REG" "$AUTH"
npm view @himate/knowledge-mcp versions --json --registry "$REG" "$AUTH"
```

确认返回预期的发布账户，逐包核对待发布版本尚未存在。出现 401 时先处理凭据，查询失败时先查明原因。发布前完成各包的发行校验，核对 `npm pack --dry-run` 列出的文件。

## 普通发布

### 1. 选择要发布的包

从源码目录发布 CLI 时，`prepublishOnly` 会执行发布守卫，`publishConfig.access` 已设为 `public`。MCP 需显式指定访问级别。下列命令逐条执行，每一步成功后再继续，跳过无需更新的包。

### 2. 发布到已核对的内网源

```bash
(cd knowledge-cli && npm publish --registry "$REG" "$AUTH")
(cd knowledge-cli/distribution/models && npm publish --registry "$REG" --access public "$AUTH")
(cd knowledge-mcp && node --check bin/knowledge-mcp.js && node --check src/server.js && npm publish --registry "$REG" --access public "$AUTH")
unset AUTH NPM_TOKEN
```

### 3. 安装

使用 OpenFlow 时，按[启动与连接](DEPLOY.md#启动-openflow)选择知识根并准备环境。Windows 选择 Samba 共享的 Linux 知识库时，CLI 和 MCP 都安装在 SSH 对应的 Linux 执行端。

手工安装或验证发行包时，从同一内网源核对已发布版本，按[安装基础环境](DEPLOY.md#安装基础环境)验证实际的 CLI、MCP 与 doctor 回执。发布了模型时再按[文档解析步骤](DEPLOY.md#按需准备文档解析)安装，核对分片校验和最终模型。

## 内部配套发行

1. 在独立的接收电脑部署 Knowledge 统计接收器。维护者在私有目录准备团队策略，填入执行端可达的接收地址和上传凭据。团队策略 2.0 按实际知识根的文件夹名归集，不需要维护逐库映射。升级旧策略时沿用原 `policy_id` 并递增 `revision`。统计凭据和 npm 发布凭据分开管理。
2. 使用受控发行流程打包，在临时副本注入 `runtime/deployment/team-usage-policy.json`，运行策略校验并把摘要写入 `manifest.assets`。MCP 仅声明 CLI 配对，接收地址和凭据只随 CLI 分发。
3. 核对两个 `.tgz` 及 `knowledge-tools-release.json`。清单记录版本配对、归档摘要和固定内网源，不含上传凭据。归档携带 `private: true` 和内部资料，仅限授权环境保存、分发。任何取得 CLI 归档的人均可能读取部署凭据。
4. 先预演，确认包、策略摘要及配对无误后，再由受控入口发布同一份归档。该入口只对临时副本解除私有标记并发布到固定源。不要手工发布内部归档，从 tarball 发布会跳过目录发布时的 `prepublishOnly`。若中途失败，先核对源中已存在的版本，再处理剩余包。
5. 变更策略时，递增 `revision`，同时更新 CLI 版本和 MCP 推荐版本，重新打包并核验。用户按常规流程安装或更新，在实际知识根运行 `knowledge setup` 和 `knowledge doctor`，确认[策略生效与配置保留](USAGE-COLLECTION.md#内部发行自动部署)。
