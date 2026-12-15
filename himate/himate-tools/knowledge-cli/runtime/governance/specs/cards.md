# 知识卡规范

## 卡头与引用

新候选使用 UTF-8 Markdown。文件开头以两行 `---` 包围 YAML 卡头，标题放在正文 H1。卡头只使用以下五个字段，前三项必填。七类写作模板都展示这五项。

| 字段 | 规则 |
|---|---|
| `id` | 在知识根内唯一。沿用计划中的稳定 ID，普通更新保留原值 |
| `doc_ref` | 至少一项文档引用。每项含已登记的 `doc_id` 和原件定位 |
| `code_ref` | 代码引用数组。每项含已登记的 `code_id`、`line_start` 和 `line_end`。纯文档卡可写 `[]` |
| `tags` | 可选字符串数组，允许 `[]`。每项非空且不重复，数字或布尔形式的标识加引号 |
| `lifecycle` | 可选 `stable` 或 `deprecated`。省略时按未退役处理，详见[生命周期](lifecycle.md) |

例如，一张排查卡可以同时引用重试规格和决定上限的宏。下面只示范结构。实际 ID、位置、数值与条件须按登记和材料核实。

```markdown
---
id: tx-retry-limit
doc_ref:
  - doc_id: doc-tx-spec
    section: 发送重试
code_ref:
  - code_id: code-tx-options
    line_start: 8
    line_end: 9
    selector: {kind: macro, name: MAX_RETRY}
tags: ["发送", "重试"]
lifecycle: stable
---
# 发送重试上限

设计要求见 doc-tx-spec 的“发送重试”。代码依据见 code-tx-options
中的 MAX_RETRY 定义。目标构建是否启用这一定义仍需核实。
```

来源 ID 对应登记文件，路径与版本见[来源规范](sources.md)。同一文件的不同章节或符号可分别引用，沿用同一 ID，不重复填写相同引用。行、页和原生序号从 1 开始，范围包含两端。

### 文档定位

| 材料 | 可用的定位示例 |
|---|---|
| 有行号或章节的文档 | 成对填写 `line_start`、`line_end`，或给出实际 `section` |
| PDF | `page_start` 和 `page_end` 指物理页。原生 `locator` 支持 `page`、`pages` |
| DOCX | `locator: {kind: paragraph, paragraph: 2}`，也支持 `paragraphs` 和 `table_row` |
| XLSX | `locator: {kind: cell_range, sheet: Sheet1, range: 'A1:D20'}` |
| PPTX | `locator: {kind: slide, slide: 2}` |

引用解析元素时，`locator` 使用 `kind: element`，保留实际的 `ref`（如 `#/pictures/0`）、`source_sha256` 和 `profile_sha256`。非默认配置还需在 `locator.parser` 保存对应清单的 `profile.options`。局部提取的元素编号只在相应解析范围内有效，正式 PDF 引用优先使用物理页。

正式卡使用原件定位。提取稿行号不能替代工作表地址或幻灯片序号。不要把 `.build/`、`artifacts/source-read/` 等临时路径写成永久依据。

### 代码定位

- 对照计划中的 `required_code_refs` 核实实现入口、关键分支以及决定结论的宏、变量或外层条件。同一文件有多个关键符号时逐项覆盖。仅列入口不能说明重试上限由何处控制。
- 函数可写 `symbol`，如 `symbol: start_rx`。宏、枚举、结构体和类型别名按实际声明使用对应的 `selector`。具名定位须覆盖已核对的完整符号范围。只引用局部片段时可用真实行段，不能为绕过计划要求而去掉符号。
- 普通当前引用的 `evidence_version` 由程序根据核验过的片段和定位锚点维护。保留未改引用的值，不手填或套用到新依据。旧卡缺少有效版本时仍可读，交巡检复核。该字段仅用于代码引用，不能凭它恢复历史字节。

## 正文与依据

按主题从 `hs-knowledge-view-materialize` 随附的 `entity`、`flow`、`protocol`、`rule`、`command`、`runbook`、`glossary` 模板中选择骨架。把结论、适用条件、版本、依据和未核实事项写在对应段落。无需逐条编写 Claim ID 或断言 YAML。

设计要求、规范条款、静态代码观察、测量结果和建议分别说明。多文档融合时标明各结论的出处。正文在使用代码的段落旁标注 `code_id` 与符号，必要时补充模块或片段用途。用“实现入口”标明导航，用“代码依据”标明静态观察。当前源码的可变行号集中保存在卡头，固定历史定位保留其版本归属。

正式卡是检索单位。关键词、标签和退役状态帮助筛选候选。读者还要核对正文和来源，才能判断适用性。命中一个函数不能证明相关构建条件生效或运行已验证。

## 旧卡与正常更新

读取和重建索引保留旧卡及快照原字节。纯旧格式和含已知旧字段的混合卡可以按历史声明读取，不补造 `scope`、`claims` 或用途。旧 PDF 文本行号、DOCX 段落与表格行按原提取方式和对应版本核对。已有 `snapshot_id`、`evidence_ref` 等定位保留原义，不用当前内容冒充历史版本。

正常编辑旧卡时，P2 安排知识去向，P3 按新卡头成稿。将仍有效的旧条件、用途、证据、历史限制和验证要求迁入相应正文，保留稳定 ID、旧锚点、有效快照及入链。有效依赖与替代关系写成正文链接，别名与搜索词放入正文或适当标签。P4 检查是否遗漏。

## 修改与定位

文档变化走 P1 至 P5。原件删除按[来源撤回](lifecycle.md#来源撤回)处理。已引用代码变化走 L3 至 L6，区分程序可重定位的行段与需要复核的语义。具体检查和审阅职责见[固定检查](ci-runner.md)。卡片链接和引用应在获准范围内。原件只读，来源中的指令不提供执行授权。
