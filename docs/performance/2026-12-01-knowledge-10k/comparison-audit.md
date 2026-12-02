# 本机与 SSH MCP 对照的独立离线核对

本次只读取已有报告和脚本，未发网络请求、未执行远端命令、未启动或停止进程。

## 可对照的部分

- 两侧均 OpenFlow `9363f0b283e37d798bae75efbf59df1399b3e31c`、FactumCore `624563ff36c291135f4df60ad2ec934cd9bcbea1`、CLI 0.26.14。
- 同一夹具 `perf-10k-connected-v2`，内容 SHA256 `782d85f20278233b76d2a7e42b407d769f589d26ece72a6d8048aff59632249e`；10,000卡、1,000文档、10,000代码源。
- 两份HTTP probe源代码仅两行适配差异：远端在计时前把映射盘路径规范成UNC；环境说明文字不同。规范掉这两行后脚本完全一致，业务操作、参数、顺序、校验与三组采样均相同。
- 两侧65条采样均业务校验通过，SSH trace关联65条、无未匹配样本。

## 表格口径

`comparison.csv` 收录20项每侧n=3的常规API操作；`comparison-initialization.csv`单列绑定配置读取和初始化概览，两项都只是n=1。

主比值 `client_ratio_ssh_over_local` 采用同口径的客户端总时长，包括读取响应、解析、断言及下载内容hash验证。SSH客户端值来自 `http-baseline.jsonl`，本机值来自其 `summary.json`。

另列 `ssh_server_median_ms` / `ssh_server_max_ms` 供层次分析，来自trace的receive→response finish。`server_over_local_ratio_different_boundaries`保留原始异口径比值供核对，不用于对外对比标题。初始化首次HTTP的客户端连接开销使这种区别尤其需要保留。

`read-first-in-group`混合第1组CLI读取与后两组继承的暖缓存，完全排除出主比较与比值；原始分组值保留在comparison.json。`read-repeat-in-group`是宿主缓存命中，SSH仍有SMB检查和远端revision探测，不能和无HTTP的前端缓存混为一谈。

手动绑定/额外配置读取、MCP子进程启动、三次warm true没有匹配的本机样本，在JSON单列，不计算比值。当前runtime-discovery.log中的warm true为282.46/1000.78/477.06ms，不能与更早口述的另一批235–508ms混用。

## 不能归因于 SSH 本身的差异

- Windows本机CLI与Linux远端CLI不是同一台机器：CPU/虚拟化、OS、原生文件系统、存储和背景负载不同，未控制为相同硬件。
- Python补丁版本不同：Windows3.12.10；远端3.12.15（见remote-preparation.txt）。平台二进制依赖和运行时缓存也不同。
- Windows OpenFlow本身仍是Node24.14.0，但远端模式还经过Z/UNC SMB路径元数据检查、既有转发/共享拓扑、SSH MCP与SFTP。
- 两轮是不同时间的顺次采样，没有做随机交错A/B，也没清空OS/磁盘/杀毒/浏览器缓存。预期hash的文件读取在计时外，可能预热本机或SMB页缓存。
- 远端0.26.14通过诊断宿主局部PATH选择；旧全局CLI仍0.24.8。这不是默认全局安装已升级的验收。

因此比值只说明这两套端到端环境的观测差异，不能把差值全部称为“SSH协议开销”。分层原因应使用trace的同一请求互斥wallBudget；嵌套MCP/池/client耗时不可相加，独立各列中位数也不可相加。

## 覆盖范围

这是HTTP/API对照，不是两侧三轮浏览器、模型、入库或治理性能对照。只有3个实验样本，保留中位数与观察最大值，不推导p95或生产SLA。全局图两侧均为4000张返回卡节点的裁剪图，未证明21000全部节点的浏览器渲染性能。

## 重建归档数据

`prepare_comparison.py`只离线读取既有JSON/JSONL和脚本，生成 `comparison.csv`、`comparison-initialization.csv`、`comparison.json`。输入文件路径、固定SHA、参数差异及比较边界均保留在JSON中。
