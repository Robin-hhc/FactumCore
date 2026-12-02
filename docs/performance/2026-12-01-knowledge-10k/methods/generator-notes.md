# 万卡连通性能夹具

本脚本从 FactumCore Git 提交 `95130c3e46c955df93ef26104c0685ec614eaa37` 的 `perf/10k/generate.py` 导出。保留原来的 1,000 份合成原件、10,000 张知识卡、10,000 个代码源和对应 doc_ref/code_ref。没有导出旧索引、运行环境或完整仓库。

原夹具每份原件的 10 张卡各自成环，整个图有 1,000 个互不相通的分量。本版把每张卡的 Markdown 链接改为全局下一张卡：00001 → 00002 → … → 10000 → 00001。所有文档和代码节点通过其卡片连入同一个图；这表示关系贯通，不是创建所有节点两两之间的边。

相对原脚本仅有以下调整：

- 原件内的下一张卡改为全局下一张卡，并按下一卡的原件编号计算 `area`，保证跨组、跨目录的相对链接正确。
- 链接文案从“同原件下一用例”改为“下一关联用例”。
- 夹具名改为 `perf-10k-connected-v2`；`workspace_id` 对应改名。

原脚本 SHA-256：`0f41bcb1847143d231fe3d30fb0da83fc109fd3252e156d9db1b68496913e915`。

本脚本 SHA-256：`4dc23254efebf2d4d7ff33ee8720711affd7376f90feec51b283a97d75ab3d10`。

默认数据内容 SHA-256：`782d85f20278233b76d2a7e42b407d769f589d26ece72a6d8048aff59632249e`，有效载荷 16,870,767 字节。这里的摘要计算范围与原夹具一致，覆盖生成的数据文件，独立于目标绝对目录。

## 生成和核对

脚本的 `create` 要求目标目录尚不存在，不覆盖既有资料。由宿主准备流程选择标准测试根下本轮工作目录，再执行：

```powershell
& 'E:\FactumCore-Test\path-check-e2be3f\python\tools\python.exe' 'E:\FactumCore\.scratch\openflow-perf-20261201\generate_fixture.py' create '<本轮work下尚不存在的corpus绝对路径>'
& 'E:\FactumCore-Test\path-check-e2be3f\python\tools\python.exe' 'E:\FactumCore\.scratch\openflow-perf-20261201\generate_fixture.py' verify '<同一corpus绝对路径>'
```

知识根位于 `corpus/himate/himate-knowledge-wifi-mp`，代码位于 `corpus/main/perf-10k`。配置的 `code_root: ../../main` 与此目录结构匹配。

本次仅在内存中调用 `generate()`，没有生成数据目录。检查了 10,000 条卡片 Markdown 链接均解析到实际生成卡，并从任意起点遍历，10,000 步后回到起点、恰好访问全部 10,000 张卡。

构建后应通过最新 CLI 的 `maintain reindex`、`library overview` 和实际 SQLite 统计验证：10,000 cards、1,000 documents、10,000 code，合计 21,000 节点和 30,000 条边。卡片环为 10,000 条，另有 10,000 doc_ref 和 10,000 code_ref。`library search` 查询 `case10000` 应命中 `perf-card-10000`。

注意当前全局图接口有上限：`GRAPH_MAX_NODES = 4000`、`GRAPH_MAX_EDGES = 15000`、响应 4 MiB。因此全局 API 会对这份数据返回 `truncated=true`；这不能据此误判夹具缺少关联。完整连通性应根据数据库或全部原始链接验证，页面性能需要分别记录截断的全局图和逐节点展开。
