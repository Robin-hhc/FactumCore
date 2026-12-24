---
name: hs-knowledge-query
description: 已绑定或指定知识库时，开发或修改现有特性、调整配置、定位故障、解释术语和协议、补充技术背景，都主动先查知识卡。即使用户没有提到知识库或只问通用常识也适用。按卡片线索核对当前实现。用户确认或说“继续”后仍适用。若前文已引知识卡，改完代码、跑完测试的最终答复必须再次附上对应的知识卡链接，说明原有依据。短答、追问同样保留引用。
---

# 搜索、精读与回源

宿主管理知识库时，沿用本轮授权的库和执行端。没有授权、已停用或无法核实时停止，请用户检查宿主设置。用户路径、历史绑定和工作区候选不能覆盖授权。

默认查全本轮授权的库。用户明确限库时只查指定范围。按 `knowledge_search` 实际声明的参数选库，见[选库示例](references/public-api.md#按来源选择知识库)。

- 聚合工具提供可选 `library_id` 时，默认一次搜索，省略 `library_id` 和 `knowledge_root`。用户指定单库时首查就传该库的 `library_id`。读卡、关联卡和回源传命中项的 `library_id`。
- 工具要求 `knowledge_root` 时，从参数枚举或 `knowledge_system_info` 的 `data.knowledge_roots` 取得执行端绝对路径。逐根并行首查，读卡、关联卡和回源沿用该根。固定根工具沿用其连接。

答复前逐库核对命中、无匹配或失败。用每条回执的 `knowledge_root` 或 `root_id` 把卡片正文、源码和引用归到对应库，勿按并行返回顺序配对。逐库精读适用卡，同名同 ID 也保留各自的依据和原始引用。声称卡片与代码有出入前，核对同一库的原文和代码位置。

代码回源用 `knowledge_source_resolve`，按返回的知识根和相对路径读取实际文件。`knowledge_source_extract` 仅用于文档。某库超时、暂不可用时仅补查该库一次。授权变化时停用旧结果，等宿主更新范围后重查。说明未覆盖的库和对结论的影响。全部失败时报告不可用。

需要补充事实或背景时，先查已绑定的知识库。通用概念也查，按用户要求限定回答范围。独立新设计不依赖项目事实、纯改写或用户明确只依据所给材料时，遵守该范围。

可以先确认工作区、分支和项目指引。开发、配置修改或排障时，在搜索特性源码前先搜索并精读适用卡，等读卡结果返回后再按线索核对当前源码。查不到适用卡时说明缺口，再限定范围查源码。对比多端或多版本当前实现时，分别打开对应源码核验，缺哪侧就说明哪侧未核实。登记行号已失效时，说明旧定位失效及本次核实的新位置。

优先使用本步骤提供的 Knowledge MCP 工具。采用 MCP 时，缺少工具则报告工具名，调用被拒、失败或返回 `blocked` 时按实际诊断处理，不改用 CLI 绕过原绑定或授权。托管时仅在宿主明确允许时对同一目标使用 CLI。

独立使用时，沿用已确认的绑定、用户指定的知识根或当前工作区内唯一可核实的知识根。目标、执行端或入口仍不明确时，先询问用户。没有 Knowledge MCP 时，直接使用 CLI。远端通过现有且获准的 SSH 工具或 `ssh` 在已确认的主机和账户执行，Windows 映射盘上的项目也由对应的 Linux 对端执行。

沿用已确认的执行端直接查询和读卡。自检或只读调用明确返回 `KNOWLEDGE_CLI_NOT_FOUND`、`KNOWLEDGE_REMOTE_CLI_NOT_FOUND`，或确认缺少启动入口、基础依赖时，用 `hs-knowledge-setup` 修复同一知识根的实际执行端。复查通过后继续使用原来的调用方式。环境仍阻塞时报告安装器回执。正式检索和读卡以知识工具的结果为准。绑定不明、权限、连接以及业务诊断按实际错误处理。

使用 CLI 时，按已确认的知识根逐库执行。首次单独使用前读取各根的 `AGENTS.md` 和 `config.yml`，用 `knowledge doctor --knowledge-root "<知识根绝对路径>" --json` 核对目标和版本。每条业务命令显式传入对应的 `--knowledge-root`，同一条证据从检索到回源不换根。

## 检索

先用一个有辨识度的术语、配置名或代码标识符作为 `query`，保留用户明确指定的标签。空命中时缩短关键词或换用别名。结果截断、只有相似卡，或读到的卡缺少问题所需的条件、数值、版本差异时，针对缺口换词再搜。不要把搜索失败当作空命中。

当前会话提供 `knowledge_search` 和 `knowledge_read` 时，用 `knowledge_search` 查询，传入 `query` 和所需的 `tags`。选出相关卡后调用 `knowledge_read`，传入 `card_id` 和搜索返回的 `view_revision`。采用 CLI 时用已核实的命令入口执行。若 Setup 回执给出了 `knowledge.argv`，用它替换示例里的 `knowledge`。

```sh
knowledge search "关键词" --knowledge-root "<知识根绝对路径>" --json
knowledge read CARD_ID --knowledge-root "<知识根绝对路径>" --json
```

搜索返回完整卡的相关候选，不认证当前适用或已实现。CLI 需要标签时用 `--input`；普通 CLI `search` 的 `--include-deprecated` 可额外检索整卡退役资料，MCP 的发布视图搜索不支持此选项。CLI 需要按同一发布版本搜索、精读时，用 `library search/read`；请求和结果字段见[公开 API](references/public-api.md)。

先搜索，再读相关卡与必要来源，按问题核对正文条件、版本、依据性质及缺口。设计要求保持设计属性，代码行为和测量结论须有对应实际依据；卡片命中、stable 状态或代码定位不代替证明。

跨版本对比、前置条件或增补规则尚未答全时，检查读卡回执中 `card_ref`（引用的卡）和 `backlinks`（引用本卡的卡）。按 ID 和标题选必要的一跳，在同一知识根精读，发布视图沿用同一 `view_revision`。按实际读到的依据分别引用，不能凭标题下结论。单卡足够就停止，不循环或遍历整图。

## 答复与交付

命中适用卡时，每轮最终答复都要在对应结论旁原样附上读卡回执的 `citation_markdown`，优先选直接支持该句的段落，其次为整卡。一句话短答和追问也要保留。只命中无关卡时说明证据缺口。回答通用原理时，若卡只覆盖对应的项目实现，单独用“相关实现”附上卡链接，别把它当成协议定义的依据。

**确认后继续修改或测试**时，先核对本轮仍授权同一知识库，再从确认前的方案取回适用的卡链接。换库后只使用新库重新查证的依据。提交最终答复前检查本条消息是否含该链接，前面的方案、进度消息和代码链接都不能代替它。即使本轮没重新查库，也要把原链接带到交付结果中。例如，说明“原配置采用旧阈值”并紧跟原卡引用，再说明“按本次要求更新到新阈值，边界测试已通过”。旧卡只证明原规则，新结果以实际修改和验证为准。

同库同版本可沿用已核实的 `knowledge://` 引用。换库或版本变化时重新查证。MCP 回执只有旧链接、路径或缺少有效引用时，在当前授权库核实版本并重读一次。仍无标准引用或直接使用 CLI 时，写明库名、卡 ID 和来源。不自行拼接链接，也不用文件路径代替知识卡引用。

## 回源核验

需要核对当前登记代码时，从 `code_ref.code_id` 或对应 `sources[].source_id` 取得来源 ID，调用 `knowledge_source_resolve`，当前版本请求不附 `hash/commit/snapshot_id`，读取本次返回的 `text_ref` 或 `original_ref`。材料路径相对本次实际执行端的知识根。回执提供 `execution` 时，先核对它与本次授权目标一致，冲突时停止回源并报告。以其中的 `knowledgeRoot` 为根，`mode: ssh_mcp` 用当前已有且获准的 SSH 文件读取工具在同一对端读取，不按 Windows 盘符或 UNC 共享路径打开；`mode: local` 用本地文件工具读取。未提供执行信息时沿用本轮已确认的执行端；基准仍不明确则核实宿主绑定信息，无法确认时报告缺口或询问，不按会话 cwd 或猜测的盘符映射拼接。只解释已读卡而不需要回源的回答，不必额外解析所有代码来源。

来源解析已成功，但随后误通过 Windows/Samba 读取材料被拒绝时，按回执确认远端知识根，改用同一已授权 SSH 端读取同一材料；共享盘拒绝不代表远端材料不存在，不必为此重新转换。此恢复不适用于 Knowledge MCP 本身的绑定或授权拒绝；SSH 读取也被拒绝时报告实际诊断，不更换账户或放宽权限。`extract` 返回的材料使用相同的执行端规则。

`sources[].path` 的基准来自绑定库配置，不由当前工作区或同名目录决定。确需直接打开登记原文件时，先核实该知识根的 `config.yml` 所确定的代码工作区、模块或仓库映射；具体规则见[公开 API](references/public-api.md)。指纹或内容冲突时先辨明是否同一登记来源，再判断当前代码与卡片依据的版本差异，不能把另一副本直接当成绑定库当前源码。

需要补查登记来源时使用 `knowledge_source_list`。比较历史版本时，才按同一 `source_id` 和卡片已有的 `hash/commit/snapshot_id` 调用 `knowledge_source_resolve`，将历史材料与当前材料分别标明；历史缺失保留诊断。CLI 对应 `source list/resolve`。

需要解析 PDF/Office/图片时用 `knowledge_source_extract`，CLI 对应 `source extract --input FILE.json --json`。实际打开相关图片并结合 OCR 和结构判断。任何来源回执带 `read_id` 时，包括 `resolve` 返回的阅读材料，仍需阅读则用本次 ID 调用 `knowledge_source_renew`，读完调用 `knowledge_source_release`；CLI 分别为 `knowledge source renew --input FILE.json --json` 和 `knowledge source release --input FILE.json --json`。仅在回源返回 `PARSER_DEPENDENCIES_REQUIRED`、默认模型的 `PARSER_MODELS_REQUIRED` 或 `LIBREOFFICE_MISSING` 时，分别用 `hs-knowledge-setup` 的 `documents`、`ocr` 或 `libreoffice` 能力补齐同一执行端，复查后沿用原来源和参数继续回源。外部图片链接、自定义模型或 LibreOffice 命令配置缺口，以及未解析范围按回执说明。

指定 PDF 物理页范围可取得 `role: page_preview`，逐页生成到像素和字节预算。按实际回执查看图片，需要时缩小范围补读。

调整关键词后仍找不到相关卡时，核对显式筛选、退役状态、截断和诊断，说明库内依据缺口。旧 draft 可按 ID 阅读，不自动升为正式可搜状态。运行失败不能当作有效空结果。

使用本次返回值。CLI 返回 `report_ref` 时，报告保存在 `artifacts/query/`，显式指定报告输出也使用该目录。查询材料与入库 `.build` 独立。

用户明确要求把本轮技术结论沉淀到组库时，使用 `hs-knowledge-capture`，交接本轮已核实的结论、适用条件和依据。

[公开 API](references/public-api.md)说明查询字段、旧参数错误及来源路径。
