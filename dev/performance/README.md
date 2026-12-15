# 万卡测试

两版生成器共用 [generate.py](generate.py)。[fixtures.json](fixtures.json) 记录独立的历史指纹。每版有 1,000 篇合成文档、10,000 张卡、10,000 个 C 文件，另含配置、登记和清单。所有内容均在测试目录内生成。日常不向知识库和分支提交生成结果。

| 版本 | 原始基线 | 区别 |
|---|---|---|
| v1 | [归档标签 perf-10k-v1](https://github.com/Robin-hhc/FactumCore/tree/perf-10k-v1/perf/10k) 对应 Git 提交 `95130c3e46c955df93ef26104c0685ec614eaa37` | 每篇文档的 10 张卡组成一个环，共 1,000 个连通分量 |
| v2 | [连通图生成器原稿及摘要](../../docs/performance/2026-12-01-knowledge-10k/methods/generator-notes.md) | 每张卡指向全局下一张，末卡指回首卡，全部节点连通 |

## 周版基础检查

按[周版指南](../../docs/acceptance/weekly-beta.md)在 Linux 执行端准备好真实安装的候选 CLI。Windows 部署经 SSH 登录同一执行账户执行。用同一 Linux 环境的 Python 3.12、Node 和 CLI 绝对路径。运行目录须位于已有的 Linux 本地测试目录下，末级目录尚未创建。

```sh
"$PY" -B control/dev/performance/check.py --run "$PERF" --deployment "$DEPLOYMENT" --node "$NODE" --cli "$CLI"
```

从仓库直接执行时，去掉 `control/`。Linux 本机用 `--deployment linux`，Windows 经 SSH 用 `--deployment windows-ssh`。后者仅标记执行来源，另保存连接和 OpenFlow 真实页面证据。脚本复用 [命令验收](../beta/operations.py) 的隔离环境，禁用外部上报包，使用全新 HOME 和候选包的安装入口。禁止在 Windows 映射盘上运行 CLI。

1. 两版均校验历史内容摘要，生成后逐文件回读。内容摘要按路径排序，涵盖相对路径和对应文件的 SHA-256，不包含清单自身。
2. 在 v2 上执行一次显式全量重建，再查概览并执行一次默认重建，要求第二次无内容变化、更新卡数为 0、视图版本不变。
3. `case10000` 必须唯一命中末卡。全局图应有 21,000 个节点和 30,000 条边。接口可按自身限制截断，脚本检查回传节点、边、截断标记，再只读核对新建索引中的全图连通性。
4. 将 `$PERF/performance.json` 保存至对应验收报告。每个耗时是一次 Linux CLI 子进程的墙钟耗时，含启动和输出传输。采样不含生成数据、独立索引检查、SSH 传输及网页渲染。时延供同机同条件对比，当前不设未校准的性能门槛。命令失败、版本错误、命中或计数不符都返回非零。

## 单独重建和回归

保留原有 `create`、`verify` 语义，默认 v1。准备全新绝对路径 `$CORPUS` 后执行以下命令。若只需查验原分支的现有目录，可仅运行第二条。

```sh
python dev/performance/generate.py create "$CORPUS" --version v1
python dev/performance/generate.py verify "$CORPUS" --version v1
python -B -m unittest discover -s dev/performance -p "test_*.py"
```

两条命令都改成 `--version v2` 即可复现连通图。归档前若需对照提交对象，在保有上表完整 Git 提交的 FactumCore 仓库根运行以下只读检查。预期返回 21003，覆盖原分支中所有生成的文件，包含清单本身。

```sh
python -B -c "from dev.performance.check import verify_archive; print(verify_archive('95130c3e46c955df93ef26104c0685ec614eaa37', '.'))"
```

更换数据分布或拓扑时增加新版本，保留历史版本及指纹。在相同版本内不要用新生成的摘要覆盖校验基线。
