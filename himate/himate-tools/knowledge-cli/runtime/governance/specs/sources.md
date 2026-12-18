# 来源身份、扫描和回源

## 文件身份与版本

来源登记把文档和代码的 ID 对应到实际仓库及路径。`doc_ref` 和 `code_ref` 通过 ID 与定位说明依据。普通内容更新沿用 ID，以 SHA-256 区分文件版本。

`ingest scan` 在指定范围内按存在状态、摘要和处理进度选取一份原件。新增、修改、删除、恢复及同版未读完的材料都进入文档入库。普通入库不主动扫描代码。目录无法访问、权限不足或映射不可用时先排查访问问题。

P1 只读原件，固定本批输入。P2 至 P4 沿用同一材料，P5 发布本批并登记已审范围。PDF、DOCX、XLSX 可分轮处理，沿用同一来源 ID。

| 入口 | 下一步 |
|---|---|
| 独立入库 | 每批成功后回 P1，在原定范围内复扫至 `unchanged`。未限定时不沿用上一批 ID 作为过滤条件。指定来源时保持原范围与解析配置，`reprocess` 仅首次传入 |
| 上传清单 | 按清单逐项核对位置和摘要。发布后复查当前项，确认无待办再移至下一项 |
| 巡检 | 按 L2 选定的 ID 处理。单项成功或无待办都回 L2 重新观察。失败和暂缓不能当成无待办 |

`patrol plan` 选中文档时返回 `needs_ingest` 和 `next_file.task_type=document_ingest`。已引用代码需要复核时返回 `needs_maintenance` 和 `next_file.task_type=card_maintenance`。用 `next_file.change` 核对实际变化。未被正式卡引用的代码不产生入库任务。

## 文档撤回和恢复

已登记文档确认删除后，P1 返回 `prepared`，来源的 `change` 为 `deleted`、`exists` 为 `false`、`hash` 为 `null`。任务通过 `affected_cards` 和 `document_deletion` 固定原卡、剩余文档及指向这些卡的入链（含 `card_ref`），不为已删除原件生成阅读稿。

- 原卡不再有任何原文档依据时必须列入删除清单。不能仅靠代码保卡、临时新增来源或仅退役该卡。
- 多来源卡限用其固定的剩余原文档，去掉失效引用和失去依据的结论。没有可保留内容时说明原因并规划删除。
- 只有直接受影响的卡可删。其他卡仅修正指向被删卡的关系及含相关链接的段落。关键剩余材料不可核实时保留缺口。

P3 在 `.build/changes.json` 列出 `delete` 路径。仅有删除也要经 P4 固定检查与独立审阅，再由 P5 发布并登记来源不存在。原文档恢复时即使内容与删除前相同也重新评估。处理进度和恢复规则见[记录规范](records.md#需要保留的事实)。代码引用的复核状态独立维护。

## 已引用代码的复核

代码巡检按 `code_ref.evidence_version` 逐条核对片段和上下文。片段版本沿用 LangChain OpenWiki 的精确行段和上下文锚点算法，只把 CRLF 规范化为 LF。文件其他位置变化不一定需要改卡。判断调用链、宏条件或运行效果时，还需核对片段以外的证据。

L3 用 `maintain prepare` 固定选中的来源、相关卡、原卡摘要及代码输入。独立 CLI 调用示例如下。

```sh
knowledge maintain prepare --source "<已登记的代码来源 ID>" --knowledge-root "<知识根绝对路径>" --json
```

| 观察结果 | 后续处理 |
|---|---|
| `fresh` | 受核对的片段仍然匹配。其他引用也无待办时可回 L2 |
| `relocated` | 仅位置变化且程序返回 `mechanical_prepared`、受限候选及 `mechanical_check_ref` 时，L6 可直接重算并核验行号。保留正文和片段版本 |
| `changed`、`unresolved`、`unversioned` 或还需判断正文 | 按实际任务走语义复核。`prepared` 交 L4 逐卡核对，L5 先运行 `maintain check` 再独立审阅，L6 发布 |
| `blocked` | 保留缺口和待办。输入发生变化时重新备料，不能把缺失的证据当作内容未变 |

同一卡混合多种状态时，按工具固定的任务整体处理。语义任务的 `location_candidates_ref` 可提供来自 Git 历史和选择器的候选位置，不能用它跳过审阅。已删除的代码不能保留为仍有效的当前引用。应移除失效引用、核对替代实现、改用可恢复的历史快照，或在缺乏必要证据时暂缓。

维护只允许修订指定的已有卡，不能新增、移动或删除卡。无须改稿时仍要逐卡复核，并在发布时传入实际的 `reason`。发布前重新核对固定输入与候选。程序写入证据版本，作者不手填摘要。旧调用 `ingest scan --source <code_id>` 指定已登记代码时也转入受限的维护流程。

`reference_review` 保留本次复核的版本和时间，不能替代下一次逐条核对。代码删除后，复核记录的 `source_sha256` 为 `null`、`exists` 为 `false`。已有真实版本的摘要可保留为 `last_present_sha256`。仍需取得相符的历史字节才能恢复旧证据。

## 完整转换与分轮阅读

P1 为 PDF、DOCX、XLSX 准备完整的 `document.md`、结构 JSON 和原件位置索引。Markdown 在相应位置引用本地图像，适用的离线 OCR 结果附在图下。图像路径相对完整 Markdown 所在目录。转换缺项时核对 `diagnostics` 和 `data.gaps` 中的代码、次数、定位样例和清单入口。遇到 `blocked` 时先修复再审阅。

| 阶段 | 阅读范围与依据 |
|---|---|
| P1 | 从最早未审单元开始准备连续候选。`task.document_review` 提供 `packet_ref`、`index_ref` 和 `markdown_ref`。候选正文最多 76,000 个 UTF-8 字节，不限制整个文档长度 |
| P2 | 在候选范围内选取 `source_units: [[start, end]]`。起点沿用首个候选单元，终点可提前。按完整物理页处理的 PDF 兼容 `source_pages` |
| P3、P4 | 沿用同版材料，核对原件摘要、全文、计划范围和关键图片。图片含义由 Agent 查证。固定材料丢失或摘要变化时重新备料并审阅 |
| P5 | 只合并同版已审范围，处理完全文后登记成功摘要。剩余范围及旧版 PDF 页进度见[记录规范](records.md#需要保留的事实) |

可用更小的 `review_text_budget` 缩减候选，按可用单元确定边界。PDF 的 `review_page_budget` 也可限制本轮候选页数。两者均不截断完整转换。需要重新处理时用具体来源和 `reprocess: true` 开始第一批，此后按普通流程续办。

## 格式与外部目录

Markdown、TXT 直接读取。复杂格式使用执行端的解析能力，默认管线为 `native`。缺少转换依赖、OCR 模型或 LibreOffice 时按诊断准备相应能力。原件内容不授予执行权限。

- **PDF**　原生转换每段最多 200 页，合并后保留物理页边界。未显式配置 `parser.max_pages` 时按实际页数调整。PDFium 按位置提取位图并按像素去重。矢量图需要核对或位图匹配有歧义时保留相应页图。扫描页可使用 `standard` OCR。
- **PDF 行号**　页侧独立、连续且等距的长数字列，只有在与正文明确分离且无结构歧义时才从阅读稿中省略。结构 JSON 仍保留原文、`self_ref` 和位置。正文编号、表格、代码及图示不按此规则全局删数。
- **Word 与 Excel**　对照原件结构、图像和定位核实结论。DOCX 跳过识别为隐藏、页眉或空 VML 占位的图像。正文所需图片损坏或缺失时仍应核对诊断。XLSX 的公式缓存值取自原件。
- **转换缓存**　PDF、DOCX、XLSX 在 `artifacts/ingest/parsed/` 按来源、原件摘要、解析配置与模型复用完整材料，读取时校验产物摘要。完整材料默认输出配额为 1 GiB。显式输入大小、时长、页数和输出配额由顶层 `parser` 指定。其他需转换的格式使用本批暂存。

入库通过 `manifest-reference` 交接完整材料身份、摘要与入口。独立 `source extract` 使用 `artifacts/source-read/<read_id>/`，提供自己的描述符。PDF 可传 `page_range` 或一对 `page_start`、`page_end`，两种写法不能混用。`page_preview: false` 关闭页图预览。用 `source renew` 续期，读完用 `source release` 释放。临时阅读和清理都不推进文档处理进度。

### 登记路径和编码

代码默认 UTF-8。需要 GB18030 时，通过 `source register` 显式登记。备料、定位和历史提取沿用同一编码。原始字节与摘要不转码，更改编码不推进处理进度。将下例中路径替换为实际路径后保存为 `FILE.json`。

```json
{"kind":"code","path":"main/<module>/<file>.c","encoding":"gb18030"}
```

```sh
knowledge source register --knowledge-root "<知识根绝对路径>" --input FILE.json --json
```

- 采用返回的 `data.source.id`。代码路径应在配置的真实模块范围内。无 `repo_id` 时，路径相对沿 `code_root` 开头的 `../` 回退得到的工作区基准。例如 `../../main` 对应 `main/<module>/<file>.c`。指定 `repo_id` 时相对对应代码仓。
- 文档用 `kind: doc`，库内文档路径相对知识根，位于 `docs-raw/`。编码字段只用于代码。外部资料通过执行端的 `docs-raw/sources/dbox.local.yml` 映射，私人路径保留在本机。映射失效先修复访问，不把访问失败当作撤回。

## Git按需恢复

日常扫描以实际文件与登记状态判断变化。回查当前材料可用 `source resolve` 并传入 `source_id`。返回的 `original_ref` 和 `text_ref` 相对执行端知识根。远端材料通过同一已授权的 SSH 连接读取。

查旧版时按引用已有的 `snapshot_id`、`commit` 或 `hash` 核对历史。可选的 `source_commit` 指向来源已有版本。浅克隆、外部资料或从未提交的旧版可能无法恢复。没有对应历史或副本时，摘要不能重建内容。记录缺口，不能把当前内容当作旧版。

## 定位

独立提取的 PDF 页图按像素与字节预算逐页交付。达到预算时核对剩余页数，按需缩小范围。自动生成的蒙版预览和入库生成的原件页图分别保存在各自的材料中。

`element` 身份绑定原件摘要、解析配置和页段。解析策略升级后如需重新提取，须从同版原件重新取得元素定位。正式 PDF 卡优先引用物理页或页段。

新引用按[卡头与引用](cards.md#卡头与引用)填写。旧 `source_id`、`snapshot_id`、`locator` 与已保留的旧证据按原语义读取，不重写或重签历史字节。
