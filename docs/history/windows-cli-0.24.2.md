# Windows CLI 0.24.2 历史问题复核

这份记录只用于回归定位。原问题清单基于 Windows 11、Python 3.11.4、Node 24.13.1 和 CLI 0.24.2。[原始报告和复现命令](https://github.com/Robin-hhc/FactumCore/blob/76f4cb8730967c159be0fafefa834a36151d0264/himate/himate-tools/knowledge-cli/issues.md)保存在当时的源码快照中。[后续修复](https://github.com/Robin-hhc/FactumCore/commit/0a4ab388)调整了图片路径、模型安装测试和升级逻辑。

## 复核结果

在 76f4cb87 基线的 Windows 工作区使用 Python 3.12.10、Node 24.14.0 和隔离的临时目录，离线运行以下 22 个用例，全部通过。测试只涉及本机机制，未重复当年的完整组合或跨平台安装验收。

| 旧现象 | 本次覆盖 | 结论 |
|---|---|---|
| 图片路径被误拒绝 | 四种嵌入图片输入、两项多帧 TIFF | 6 项通过 |
| 模型安装测试长路径误报 | 分片拼接与已有 CLI、日志保留 | 1 项通过 |
| npm 启动器偶发 EPERM | 完整启动器测试文件 | 8 项通过，未复现 |
| 批量升级时偶发失败 | 完整 npm 升级测试文件 | 7 项通过，未复现 |

最后两项的历史触发条件包含批量执行和文件占用。定向通过不能排除偶发问题。若再次出现，请记录版本、并发、路径长度和失败日志，按新问题追踪。

## 复查入口

从 `himate/himate-tools/knowledge-cli/` 运行。使用开发手册中登记的解释器，临时状态和日志保存在测试根。

```sh
python -m pytest -q evals/contracts/test_document_parser.py::test_real_embedded_images_are_saved_and_bound_to_source evals/contracts/test_document_parser.py::test_two_frame_tiff_explicitly_reports_the_unprocessed_frame evals/contracts/test_document_parser.py::test_successful_standard_first_frame_does_not_hide_later_tiff_frames
python -m pytest -q evals/deploy/test_npm_models.py::test_model_install_joins_parts_and_keeps_cli_and_logs evals/cli/test_npm_cli_launcher.py evals/deploy/test_npm_upgrade.py
```
