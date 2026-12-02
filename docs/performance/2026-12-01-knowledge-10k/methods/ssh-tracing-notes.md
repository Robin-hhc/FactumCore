# SSH MCP 补测诊断钩子

仅本轮 Windows OpenFlow 端口 **58932** 生效。产品源码、全局远端 CLI、凭据和 SSH 账户配置均不修改。

## 远端版本选择

产品的 `normalizeSshMcpSettings` 仅接受连接与路径映射。底层 transport 虽有 `commandTemplate` 分支，但配置规范化和 `_buildUpstreamConnectionConfig` 没有传递此字段；目前没有公开的逐连接 CLI/PATH 参数。

本轮在独立远端目录准备 `bin/knowledge` wrapper，由 wrapper 固定本轮 CLI 0.26.14 与兼容 Python。诊断钩子只为这个宿主的 `SshMcpService.executeDevelopmentTool('ssh_exec')` 前置 shell `export PATH='<本轮bin>':"$PATH"`，随后调用原方法。原 `knowledge-ssh` 封装、MCP开发工具协议、执行池、SSH连接、SFTP、权限和绑定校验仍照常执行。

这证明真实 SSH MCP/SMB 拓扑下的当前 CLI 性能，不证明旧全局 CLI 0.24.8 已升级，也不替代正式安装和默认 PATH 就绪验收。共享根的全局安装仍应单独报告。

## 启动

```powershell
$env:PERF_REPORT_DIR='<本轮标准reports下诊断目录>'
$env:PERF_SSH_REMOTE_BIN='<已准备的远端本轮bin绝对路径>'
node --require E:/FactumCore/.scratch/openflow-perf-ssh-20261201/trace-preload.cjs E:/FactumCore/dev/openflow_host.cjs '<本轮launch.json绝对路径>'
```

不要使用 `NODE_OPTIONS`，避免钩子扩散到MCP子进程。`launch.json` 必须是58932/127.0.0.1，且来自统一宿主启动器。缺少 `PERF_SSH_REMOTE_BIN` 时明确拒绝启动诊断，防止无意使用旧全局 CLI。

## 输出

- `perf-ssh-20261201-http.jsonl`：HTTP路径、完成时间和字节，不记录query/body。
- `...-ssh.jsonl`：ssh_exec类别、generation、MCP PID、原始退出状态和字节数；不记录命令或输出内容。
- `...-mcp.jsonl`：真实 MCPClient.callTool 的execute-command/download/upload，connectionName、PID、耗时、返回字节。
- `...-transfer.jsonl`：SFTP耗时与文件字节。
- `...-pool.jsonl`：总耗时、包含ensure-client的等待时间、入队前active/queue长度。不是纯队列时间，需结合client记录。
- `...-client.jsonl`：连接是否已经存在、generation及MCP子进程PID，检查是否复用。
- `...-smb-fs.jsonl`：fs.promises对Z盘/UNC路径的realpath、lstat、stat、access、readFile成本，不记录文件名。未覆盖其他callback/sync文件API，不能称完整SMB网络追踪。
- `...-local-cli.jsonl`：若本机knowledge.py/knowledge程序启动才出现；退出时 `...-summary.json` 的 `localCliStarts`/`localCliZero` 提供累计核对。
- `...-observer.json`：诊断PID、时钟原点、上限及版本选择边界。

HTTP通过AsyncLocalStorage的httpId关联SSH/SFTP/MCP，内层另有sshOperationId。高层和底层耗时嵌套，不能直接相加。真实远端CLI执行和仅revision探测分开标记。大图超过128KiB预期经执行、SFTP下载及cleanup执行；暖宿主卡预期只读远端SQLite revision；前端命中则没有HTTP。

`ui-observer.js` 复用上一轮的被动可信事件、DOM、双rAF、resource及longtask采集，仅调整端口和tag。输出仍为 `#openflowPerfMetrics`，按钮 `#exportOpenflowPerf`。UI脚本的相同采样限制继续适用，不能把双rAF当真实像素出图，也不能把有限采样当生产p95。

## 当前验证状态

脚本交付时仅 `node --check` 通过。后续宿主已由主 Agent 启动并开始采样；实际执行状态以本轮报告和trace为准。真实链路证据应检查环境报告execution_mode为ssh_mcp、MCP trace有记录且PID复用、实际remote CLI/Python版本正确、退出summary的localCliZero为true。绑定响应实际没有execution.mode字段，不能以该不存在字段作为验收条件。
