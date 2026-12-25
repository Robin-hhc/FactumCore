# 搜索、精读与来源

## 按来源选择知识库

以执行端和实际知识根区分来源。不要从显示名、上次访问的库或相同卡 ID 推断归属。以下两种接口按当前工具定义选一种。

**聚合查询**。默认调用一次，核对 `data.searched`、`total` 和 `failures`。示例中两库都命中 `shared`，按各自的库 ID 和版本精读。用户明确只查 Device 时，首查就传 `"library_id":"device"`。遇到 `timeout` 或 `unavailable` 时，按失败项的 `library_id` 仅补查该库一次。`changed` 等待新的授权范围。

```text
knowledge_search({"query":"AMSDU"})
knowledge_read({"library_id":"host","card_id":"shared","view_revision":"r1"})
knowledge_read({"library_id":"device","card_id":"shared","view_revision":"r2"})
knowledge_source_resolve({"library_id":"device","source_id":"code-example"})
```

聚合结果中的 `data.truncated_libraries` 列出只返回了部分命中的库 ID，`data.query_hints` 按 `library_id` 给出换词提示。即使所有库都查询成功，也要核对这些信息，按证据缺口调整关键词。保持用户指定的检索范围。回源需要指定 `parser` 时按工具声明传对象。

**逐根查询**。从工具参数枚举或 `knowledge_system_info({})` 返回的 `data.knowledge_roots` 取得清单。假设已授权 Host 和 Device 两库，默认并行发出前两条调用。接下来用 Device 命中的卡和版本回查其源码，Host 的证据也在 Host 内核对。

```text
knowledge_search({"knowledge_root":"/kb/host","query":"AMSDU"})
knowledge_search({"knowledge_root":"/kb/device","query":"AMSDU"})
knowledge_read({"knowledge_root":"/kb/device","card_id":"shared","view_revision":"r2"})
knowledge_source_resolve({"knowledge_root":"/kb/device","source_id":"code-example"})
```

按各库实际返回的 `citation_markdown` 原文引用。工具未声明 `knowledge_root` 时不能添加它。固定根工具沿用其连接。直接 CLI 逐库传 `--knowledge-root`。

## 搜索请求

以下字段用于普通 CLI `knowledge search "关键词" --top-k 5 --json` 与 `knowledge query --input FILE.json --json`，两者使用同一整卡候选搜索能力。MCP 和 CLI 发布视图入口的差异见下文。

若普通搜索因无法写入 `artifacts/query` 报告而失败，且只需查询已发布卡片，可在同一知识根按下文使用 `library search` 和 `library read`。发布视图不可用时说明原因，不把权限错误当成零命中。

| 请求字段 | 规则 |
|---|---|
| `query` | 必填关键词；NFKC 归一化后确定性分词并忽略大小写，多余分隔空白不影响结果；同一卡须命中全部查询词组，可分布于不同段落 |
| `tags` | 可选字符串数组；标签比较双方均经 NFKC、首尾去空白和 casefold 后按完整字符串 AND 匹配，保留原始展示值；缺省不按标签过滤 |
| `top_k` | 可选整数，1—100，默认 10；CLI 可用 `--top-k` |
| `include_deprecated` | 可选布尔值，默认 false；CLI 可用 `--include-deprecated` 额外包含显式整卡退役卡 |

标签通过 `--input` 提供，不猜宏、芯片或版本。只检索正式 `knowledge/`，不读 `.build/`；旧 draft 不自动升为 stable，也不进入默认搜索。没有用途或 context 资格门，缺适用条件不让相关卡消失。

标题、标签、正文权重分别为 8、5、1；同一归一化词项在同一卡的同一字段只计一次，平分按 card_id 稳定排序。仅改变查询大小写不改变分数、排序和截断结果。标签内部空格和标点仍参与完整值比较，例如 `80211` 不匹配标签 `80211BE`；`80211be` 与 `802.11be` 不自动等价。分数仅表示词项相关性。`matches` 包含 `card_id/path/title/tags/lifecycle/score`，另有 `truncated` 和本次独立 `report_ref`，不返回 Claim 资格集合。

显式传入旧 `--purpose`，或 JSON 中含 `purpose/context`，在搜索或读卡执行前返回 `QUERY_PARAMETERS_REMOVED`、退出码 2，不生成正常命中报告。删除旧字段，改用关键词、可选标签，再通过正文与来源判断适用性；不把旧参数静默忽略。

长问句未命中时，成功回执可能附 `SEARCH_QUERY_HINT` warning。按提示缩短关键词并保留显式筛选后重试；这不是执行失败，也不证明库内没有相关知识。

## 发布视图与执行入口

`knowledge_search` / `knowledge_read` 查询宿主绑定的发布视图。搜索返回 `view_revision`，精读时将它和 `card_id` 一起传回；它们不提供 `include_deprecated`，不能把普通 CLI 的退役卡选项附加到 MCP 请求中。参数限制以当前工具 Schema 为准，宿主可比 CLI 更严格。MCP 在读卡时生成指向 `knowledge://` 的 `citation_markdown`，宿主负责展示。只复制支持结论的段落或整卡引用。仅有旧链接或路径时，在同一授权库核实版本并重读一次。仍无有效引用或直接使用 CLI 时，用库名、卡 ID 和来源标明依据，不自行拼接链接。

没有 Knowledge MCP 时，直接使用已确认执行端的 CLI。若需与上述发布视图相同的版本化过程，用 `knowledge library search --input SEARCH.json --knowledge-root "<知识根绝对路径>" --json`，例如请求 `{"query":"关键词","tags":["标签"]}`；再用 `knowledge library read --input READ.json --knowledge-root "<同一知识根绝对路径>" --json`，请求为 `{"card_id":"实际卡ID","view_revision":"本次搜索返回的版本"}`。`library search` 同样不提供 `include_deprecated`。只有用户要查整卡退役资料时，才选用支持该选项的普通 CLI `search`。

在远端运行时，用现有获准的 SSH 工具或 `ssh` 在已确认主机执行这些 CLI 命令，使用远端知识根和入口；不要求为当前 harness 安装 Knowledge MCP。已经选择 MCP 的调用被拒、失败或 `blocked` 时，先按该诊断处理，不把 CLI 当成绕过绑定或权限限制的退路。

## 精读

`knowledge read CARD_ID --json` 不要求前序搜索回执，直接读取完整正式卡，允许读取 deprecated 和只读旧 draft。结果保留作者实际声明的原始 metadata、完整 body、规范化 doc_ref/code_ref 及来源入口；系统派生的路径、标题和有效生命周期与原声明区分，不补造 Claim、用途或范围。旧卡的显式条件、历史依据和验证要求继续可见。

读卡结果的 `card_ref` 和 `backlinks` 提供同库关联卡的 `card_id`、`title`。例如仅命中基础卡时，在 `backlinks` 里查找增补卡。再将目标 ID 传给同一读卡入口，发布视图继续传本轮版本。版本失效时重新搜索和精读，不混用新旧回执。普通 CLI 读当前卡，无需构造版本。

`card_ref_total` 和 `backlinks_total` 分别给出总数。若对应的 `card_ref_truncated` 或 `backlinks_truncated` 为真，或旧回执未提供关联信息，仍有缺口时用关键词补查。关联卡 ID 不用于 `source resolve`，旧正文链接的段落定位仍按原文核对。

命中卡、stable 状态或含 code_ref 都不证明问题已有适用答案。精读正文，分别核对设计要求、代码观察及测量依据，未知条件如实说明；必要时回源检查实际代码和版本。

搜索报告位于 `artifacts/query/`；使用本次返回值，不读取其他查询的报告。显式 `--output` 在知识根内也只能写 `artifacts/query/`，不能覆盖入库暂存或数据库。

`read` 返回的 `sources[].path` 是登记路径，其基准来自同一绑定知识库：普通文档相对知识根，外部目录来源沿用已配置映射；代码未指定仓库时相对配置确定的代码工作区基准（默认布局的 manifest 根），指定仓库时相对对应的已配置仓库。会话 cwd 不自动等于该基准，同名文件也不证明来源相同。直接打开原文件前先根据绑定知识根的 `config.yml` 确认代码根、模块及仓库映射；路径基准未知时先确认，不能按 cwd 猜测。

需要回查当前登记代码时，使用 `knowledge_source_resolve`，传入实际 `source_id`（来自 `code_ref.code_id` 或对应 `sources` 项）及该工具要求的原库标识。固定根连接示例为 `{"source_id":"code-example"}`。CLI 对应 `knowledge source resolve --knowledge-root "<知识根绝对路径>" --input FILE.json --json`。无版本参数时读取当前登记位置的内容，不需要 Git。返回 `hash` 为本次原字节指纹，`original_ref` 和可用的 `text_ref` 相对同一知识根，沿用同一执行端读取。本次材料不能再按其他工作区的 artifacts 目录定位。原件同样可按文档来源 ID 解析，章节、PDF 页和行号按实际卡片定位核对。

宿主可在成功来源回执中提供 `execution: {mode, knowledgeRoot}`，表示本次操作实际执行端的知识根。`mode: ssh_mcp` 时将材料相对路径与该远端根组合，通过已有且获准的 SSH 文件读取工具读取；`mode: local` 才在本地读取。Windows 绑定盘符或 UNC 展示路径不代替远端根。未提供该字段的 CLI 等入口仍沿用已确认的知识根和执行端。来源解析成功后误走 Samba 读取被拒绝，应纠正为同一已授权 SSH 端读取；不能把此情况等同于 Knowledge MCP 的授权拒绝，也不能据此放宽权限。该规则同样适用于 `extract` 的阅读材料。

只有明确比较历史时才传已有的 `hash`、`commit` 或 `snapshot_id`，分别保留当前与历史的身份和指纹。历史缺失或当前解析受阻时保留诊断，不拿 cwd 下的同名文件补作已确认版本。卡片指纹与某个本地文件不同，应先确认它们是否属于同一登记来源，再判断版本变化；只解释卡片已有内容而无需回源时不要求额外解析代码。

## 文档与图片回源

当前已登记文档可用 `knowledge source extract --input FILE.json --json`。请求示例为 `{"source_id":"doc-example","page_start":10,"page_end":15}`，页范围在实际转换时生效；不需要范围时省略两项。`parser` 可提供明确的本地解析选项，native 不做 OCR，standard 需要预置模型。返回 `read_id`、`expires_at`、原件副本及 `parsed` 阅读稿/JSON/图片入口，目录独立于入库 `.build` 和搜索报告；解析不推进入库成功标记。

PDF 可用 `page_range: [start, end]` 或旧 `page_start` / `page_end` 指定物理页。默认按像素与 PNG 字节配额逐页生成 `role: page_preview`，回执说明未生成范围；`page_preview: false` 仅取提取材料。正式 PDF 引用采用物理页定位。

按回执而非调用名管理阅读材料：`resolve` 对 XLSX 等来源也可能返回 `read_id`、`expires_at` 和 `parsed`。任何来源回执带 `read_id` 时，消费后以 `{"read_id":"本次返回的ID"}` 调用 `knowledge source release --input FILE.json --json`，只释放该阅读目录；仍需继续时用 `source renew`。MCP 对应 `knowledge_source_release` / `knowledge_source_renew`。ready 租约默认 1800 秒，到期入口失效；`source cleanup --json` 只回收过期且没有活跃转换的来源阅读产物。没有 `read_id` 不猜造 ID，也不批量删除 artifacts；临时图像路径不作为正式卡唯一依据。图片需通过宿主实际图片工具读取，Markdown 链接本身不证明 Agent 已看图。

空命中先核关键词、显式标签、退役状态、截断和诊断。运行错误保持错误，不能当零命中。需重新入库或索引维护时使用相应入口。
