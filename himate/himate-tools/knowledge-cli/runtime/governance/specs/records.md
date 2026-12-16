# 来源处理事实与运行记录

## 需要保留的事实

知识根的 `governance/sources.lock.yaml` 保存来源身份、路径、处理版本和进度。正式卡保存引用与结论，SQLite 提供双向查询与发布视图。判断一份原件是否已处理完，要同时检查当前版本和登记进度。仅有卡片、索引或上轮回执都不足以说明全文已审。

| 要核对的事实 | 查看哪里 |
|---|---|
| 这次观察到了什么 | 本批来源的 `source_id`、`exists`、`hash`。同一 ID 可以对应不同版本 |
| 上次完整处理了哪个版本 | `processed_exists`、`processed_hash`、`processed_at`，以及可用的 `source_commit` |
| 当前文档还有哪些未读部分 | `processing` 中的原件摘要与已审范围，结合本批阅读单元索引 |
| 代码引用是否仍然有效 | 逐条核对 `code_ref.evidence_version` 与实际源码。`reference_review` 保留已完成的复核记录 |
| 页面展示的是哪一版 | 正式视图的 `view_revision`。刷新视图不会推进文档或代码复核进度 |

PDF、DOCX、XLSX 可以分批审阅。下例中的第 43 至 78 单元仍需处理。摘要为占位说明，实际登记由 CLI 生成。

```yaml
processing:
  source_sha256: <本次原件的SHA-256>
  review_sha256: <阅读稿与分段身份>
  reviewed_units: [[1, 42], [79, 96]]
```

范围从 1 开始，含起止单元。仅合并同一原件版本、同一阅读材料的有效区间。阅读单元与物理页一一对应的 PDF 也可使用 `reviewed_pages`。重建索引从正式登记恢复已有进度。换版或明确重新处理时从头评估。

## 本轮交接

### 文档入库

1. P1 固定来源和本批输入。需要分批的文档用 `task.document_review` 交接候选，用 `manifest-reference` 指向完整材料。已确认撤回的文档用 `document_deletion` 固定受影响的卡和剩余依据。转换受阻时保留诊断和待办。
2. P2 在计划中明确实际审阅范围与决策。P3 准备候选及适用的删除清单。P4 先运行固定检查，再独立审阅事实、范围和证据。仅删除或没有候选的批次也需审阅。
3. P5 复核已审输入，写入候选并执行获批的删除，准备索引与视图，再登记本批结果。无候选且无删除时必须提供实际不改卡的 `reason`。一次发布只登记所选来源的本批处理结果。

| 本批结果 | 登记及回执 |
|---|---|
| 仍有未审范围 | `completed` 且 `source_complete: false`。回执给出 `processing` 和 `remaining_units` 或 `remaining_pages`。保留上一次完整处理的摘要 |
| 当前文档已全部审阅 | `source_complete: true`。登记 `processed_exists: true` 和本版摘要，移除部分进度。没有新增知识也可能完成 |
| 已完成原件撤回 | 登记 `processed_exists: false`、`processed_hash: null` 并清除部分进度。来源身份保留，恢复后重新评估 |
| 暂缓或受阻 | 不把未完成范围登记为成功。保留原因、已核对范围和继续所需的材料 |

`completed` 只说明本批已完成。普通入库回 P1 按原范围复扫，上传清单先复核当前项，巡检回 L2 选择下一项。具体分流见[来源规范](sources.md#文件身份与版本)。

### 代码引用复核

L3 在本地 SQLite 固定任务的来源与原卡输入摘要。记录丢失后重新备料，不能仅凭可编辑的任务文件扩大写入范围。语义维护由 L4 复核、L5 检查并独立审阅。程序已生成机械定位候选和凭据时，L6 可直接重验该受限变更。

L6 成功后，`reference_review` 保存 `source_sha256`、`exists`、`reviewed_at` 和 `source_commit`。维护回执返回 `maintenance_complete`、`reviewed_card_ids` 和 `reviewed_hash`，不返回文档的 `source_complete`。代码复核和文档阅读进度分别维护。L8 汇总仍需报告剩余事项。

### 中断与恢复

同一知识根的入库和治理串行执行。项目、窗口、进程或连接名不同，访问同一实际目录时仍共用一份写入资格。已发布视图可继续读取。检查未决批次使用 `workflow status` 和 `ingest status`，不要通过重新扫描探测。

- 托管时由宿主分配唯一运行 ID，执行端沿用 `HIMATE_KNOWLEDGE_RUN_ID` 或 `--run-id`。独立调用可先 `knowledge workflow claim --run-id <唯一ID> --knowledge-root <绝对路径> --json`，包括交接后的扫描、检查、发布在内，所有后续命令使用相同 ID。未提供 ID 的独立命令仍可串行处理单一匿名批次。不要通过修改运行 ID 接管别人的批次。
- `workflow status` 返回 `state`、`owned`、`executing` 和 `can_discard`。`active` 表示已占用，`pending` 表示存在未完成任务。`KNOWLEDGE_INGEST_BUSY` 时等待原任务。`KNOWLEDGE_WORKFLOW_STALE` 表示运行已结束，旧请求不可再写。只有同一具名运行在需要重新备料时可以对同一代码来源再次执行 `maintain prepare`。
- 确认原写者停止后，`recovery_required` 由原运行执行 `workflow recover`。`recovery: published` 表示已提交，仅清理残留暂存，不重复发布。`recovery: restored` 表示恢复到发布前的卡片和来源登记，保留同批计划和草稿，检查后再继续。出现未预期的文件变化或记录损坏时保留现场，人工核查，不能直接删锁或暂存目录。
- 全部批次完结后 `workflow release`，明确放弃未发布批次时经用户确认再 `workflow discard`。两者均结束该运行，已发布批次和原件保持不变。工作流结束后使用新的 ID。不得清理知识根中的 `.scratch/knowledge-workflow/` 来抢占写入。

- P5 已完成但返回 `receipt_warning` 时，`artifacts/ingest/latest.json` 可能仍是上一批。`cleanup_error` 表示暂存清理失败。按本次实际发布结果继续，不能仅因这两类告警重复发布。
- 数据库事务不能回滚已经落位的所有文件。可恢复的执行错误沿用同批已审材料重试。已确认未写入且候选需改时，改稿后重新检查和审阅。发布状态不明时停止写入并核实现场。

## 历史兼容

保留已有 `schema_version: '2.0'`、`operation`、`publication` 和 `completion` 等记录的原始字节，按需读取，不批量重签或搬迁。新任务不要求补造旧式记录。

运行摘要可供追溯，不证明执行身份、访问权限、事实正确或代码实际生效。固定检查与内容审阅的分工见[固定检查](ci-runner.md)。
