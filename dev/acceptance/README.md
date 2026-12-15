# 开发验收工具

套件选择和共用证据要求见[验收目录](../../docs/acceptance/README.md)。从仓库根执行以下命令。

```text
python dev/acceptance.py list
python dev/acceptance.py prepare --suite all --run <新run-id>
python dev/acceptance.py snapshot --run <run-id> --stage before
python dev/acceptance.py freeze --run <run-id>
```

`prepare` 只准备状态。实际会话执行、只读观察和发布核验见[质量指南](../../docs/acceptance/ingest-quality.md)。本机 runtime.json 留外部报告目录；驱动不配置账户/角色/权限，`launch` 默认预览，需要显式 `--execute` 才发起模型工作。首次页面验收用真实 UI，随后 `attach` 只读登记观察。

`collect.py` 原始版本来自本轮已验证的只读快照工具；目前按仓库相对路径加载实际契约，并记录代码引用证据鲜度。`mechanical.py` 的版本链按通过 P4 到实际 P5 提交前的观测选稿，不以匹配正式 hash 反推最终稿，也不要求被退回的旧稿等于正式稿。同卡多次发布只将最后一次对应最终正文。

`review` 生成六维 NOT_RUN 表，独立审阅者填写事实/范围、证据、组织迁移、保护发布及消费引用。`report` 保留每次汇总，不将稳定性、机械核验和语义质量合并为总绿分。人工遗留 seed 和历史观察见 [fixtures](fixtures/quality/README.md)，不能冒充当轮自然建卡成功。

## 工具自身验证

使用登记的 Python 3.12 和 Node，临时目录指向本轮标准测试根。下面的命令直接调用当前解释器，请先确认它与 `python dev/lab.py status` 中登记的环境一致。夹具会解析 C 和 C++ 符号，若代码引用返回 `unavailable`，先按[基础依赖锁](../../himate/himate-tools/knowledge-cli/runtime/requirements-base.lock.txt)核对解析器，再检查引用内容。

```text
python -B -c "import tree_sitter, tree_sitter_c, tree_sitter_cpp"
python -B -m unittest discover -s dev/acceptance -p "test_*.py" -v
node --test dev/acceptance/openflow.test.cjs
```

这些只证明工具机制和夹具契约，不会启动真实模型，也不能替代业务质量验收。固定原件不重新生成字体/分页，不随轮次复制 Python/Node 环境、vendor、OCR 模型或 OpenFlow 源码。运行默认 pin 保留，收尾先核对宿主/模型活动、证据和唯一状态，再按根开发指南处理，不自动清理旧现场。

固定夹具按原始字节核 SHA，使用本目录 `.gitattributes` 保留其换行；CRLF 视为合法行尾，同时保留普通空白检查。不要用 Git 自动换行转换或格式化改写夹具，否则跨平台检出会与清单失配。
