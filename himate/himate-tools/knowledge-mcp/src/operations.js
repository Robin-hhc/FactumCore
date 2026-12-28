import { z } from 'zod';
import requestBudgets from './request-budgets.cjs';

const text = z.string().min(1).max(65536).regex(/^[^\u0000]*$/u).refine(value => Boolean(value.trim()));
const id = z.string().min(1).max(256);
const sha = z.string().regex(/^[a-f0-9]{64}$/);
const readId = z.string().regex(/^[a-f0-9]{32}$/);
const parser = z.record(z.string(), z.json()).optional();
const publication = { defer: z.boolean().optional(), reason: text.optional() };
const stagedFile = saving => z.strictObject({ path: text, staged_path: text,
  [saving ? 'expected_size' : 'size']: z.int().min(0).max(134217728), [saving ? 'expected_sha256' : 'sha256']: sha,
  ...(!saving ? { sample: z.boolean().optional() } : {}) });
export const workflowControls = ['status', 'claim', 'release', 'recover', 'discard'].map(action => 'workflow-' + action);
export const multiRootReads = new Set(['published-search', 'published-read', 'source-list', 'source-resolve',
  'source-extract', 'source-renew', 'source-release']);
export const extraDefinitions = [
  ...workflowControls.map(operation => [operation, 'knowledge_' + operation.replace('-', '_'), {},
    'Trusted host lifecycle operation for the bound workflow. Never select a run from model input.']),
  ['usage-export', 'knowledge_usage_export', { knowledge_base_id: z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/), knowledge_base_name: z.string().min(1).max(256).optional(), environment: z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$/).optional() }, 'Export complete daily usage counters from this execution endpoint. Requires CLI 0.26.22+. Does not export query, answer or card text, or configure a collector.'],
  ['usage-upload', 'knowledge_usage_upload', {}, 'When a user requests a manual report, upload pending usage counters to the collector already configured for this execution account. Requires CLI 0.26.22+. The OS daily task uses the same CLI; this tool does not install a task or change collector settings.'],
  ['usage-upload-status', 'knowledge_usage_upload_status', {}, 'Read the configured usage reporting status, last attempt/success and errors without uploading. Requires CLI 0.26.22+. Credentials are never returned.'],
  ['source-list', 'knowledge_source_list', { kind: z.enum(['doc', 'code']).optional(), referenced: z.boolean().optional(), card_id: id.optional(), source_id: id.optional() }, 'List registered document or code sources, optionally those cited by a card.'],
  ['source-resolve', 'knowledge_source_resolve', { source_id: id, snapshot_id: id.optional(), hash: sha.optional(), commit: z.string().regex(/^[a-f0-9]{7,64}$/).optional(), parser }, 'Read hs-knowledge-query Skill when checking evidence. For source code, pass code_ref.code_id as source_id here. Also resolves registered documents. Read returned relative refs with native file/SSH tools on data.context.knowledge_root and its endpoint; do not use the conversation cwd.'],
  ['source-extract', 'knowledge_source_extract', { source_id: id, page_start: z.int().positive().optional(), page_end: z.int().positive().optional(), page_range: z.tuple([z.int().positive(), z.int().positive()]).optional(), page_preview: z.boolean().optional(), parser }, 'Read hs-knowledge-query Skill when checking evidence. Extract a registered document only. Use knowledge_source_resolve for code. Use native file/image tools at data.context.knowledge_root to read the returned materials; renew or release its read_id when appropriate.'],
  ['source-renew', 'knowledge_source_renew', { read_id: readId, ttl_seconds: z.int().positive().max(86400).optional() }, 'Renew a still-needed source-reading lease.'],
  ['source-release', 'knowledge_source_release', { read_id: readId }, 'Release source-reading materials after finishing.'],
  ['repo-status', 'knowledge_repo_status', {}, 'Read hs-knowledge-commit Skill. Inspect the repository before preparing an explicitly approved commit.'],
  ['repo-commit', 'knowledge_repo_commit', { approved: z.literal(true), message: text.optional(), dts: text.optional(), upload: z.boolean().optional() }, 'Read hs-knowledge-commit Skill. Explain the complete commit/amend and upload scope and obtain explicit user approval before approved=true.'],
  ['raw-path', 'knowledge_raw_path', { path: text, path_base: z.enum(['knowledge-root', 'docs-raw']).optional() }, 'Resolve a file under docs-raw. For a path starting with docs-raw/ use path_base=knowledge-root. Use path_base=docs-raw for category-relative paths, including legacy paths with a category named docs-raw.'],
  ['raw-list', 'knowledge_raw_list', { path: z.string().max(1024), cursor: text.optional(), limit: z.int().min(1).max(100).optional() }, 'List original files through the existing CLI.'],
  ['raw-mkdir', 'knowledge_raw_mkdir', { path: text }, 'Create an original-file category through the CLI.'],
  ['raw-rmdir', 'knowledge_raw_rmdir', { path: text }, 'Remove an empty original-file category through the CLI.'],
  ['raw-save', 'knowledge_raw_save', { path: text, staged_path: text, expected_size: z.int().min(0).max(134217728), expected_sha256: sha }, 'Save an original staged by the trusted caller using existing CLI validation.'],
  ['intake-categories', 'knowledge_intake_categories', {}, 'List existing original-file categories.'],
  ['intake-preflight', 'knowledge_intake_preflight', { files: z.array(stagedFile(false)).min(1).max(100) }, 'Inspect originals staged by the trusted caller with existing title/excerpt semantics.'],
  ['intake-save', 'knowledge_intake_save', { category: text, document_path: text, files: z.array(stagedFile(true)).min(1).max(100) }, 'Save a staged original and attachments through the existing CLI.'],
  ['source-register', 'knowledge_source_register', { kind: z.enum(['code', 'doc']), path: text, repo_id: text.optional(), encoding: z.enum(['utf-8', 'gb18030']).optional() }, 'Read hs-knowledge-view-materialize Skill. Register the selected source using original CLI checks.'],
  ['ingest-scan', 'knowledge_ingest_scan', { source: text.optional(), reprocess: z.boolean().optional(), code_review: z.boolean().optional(), parser, review_page_budget: z.int().positive().max(1000).optional(), review_text_budget: z.int().positive().max(4000000).optional() }, 'Read hs-knowledge-source Skill. Prepare one document change, including removal or resumption. Use knowledge_ingest_status to inspect an interrupted batch. Never replace an unfinished plan with a fresh scan.'],
  ['ingest-status', 'knowledge_ingest_status', {}, 'Read the existing ingestion task or latest receipt.'],
  ['ingest-check', 'knowledge_ingest_check', {}, 'Read hs-knowledge-review Skill. Check the plan, candidates, deletions and evidence before independent content review. Passing the checks does not complete the review.'],
  ['ingest-commit', 'knowledge_ingest_commit', publication, 'Read hs-knowledge-apply Skill. Publish the independently reviewed document batch. Supply a reason when there are no card changes or deletions. Check source_complete before continuing.'],
  ['maintain-audit', 'knowledge_maintain_audit', {}, 'Read hs-knowledge-maintain Skill. Check paths and existence of referenced sources only. For phase=failed with data.findings, report each issue and use knowledge_source_list with its source_id to identify affected cards when authorized.'],
  ['maintain-prepare', 'knowledge_maintain_prepare', { source: text }, 'Read hs-knowledge-patrol-prepare Skill. Prepare affected cards for a registered code source. Follow the returned semantic or mechanical route. Use the document ingestion workflow for removed documents.'],
  ['maintain-check', 'knowledge_maintain_check', {}, 'Read hs-knowledge-patrol-review Skill. Validate the semantic maintenance candidates and evidence before independent content review.'],
  ['maintain-commit', 'knowledge_maintain_commit', publication, 'Read hs-knowledge-patrol-apply Skill. Recheck and publish independently reviewed semantic edits or verified mechanical location changes.'],
  ['patrol-sync', 'knowledge_patrol_sync', {}, 'Record the original patrol sync step; use native execution-end tools for separate repository synchronization.'],
  ['patrol-plan', 'knowledge_patrol_plan', {}, 'Read hs-knowledge-patrol-plan Skill. Select the next document, code reference review or index refresh. A deleted document follows the document ingestion workflow.'],
  ['patrol-reindex', 'knowledge_patrol_reindex', { full: z.boolean().optional() }, 'Read hs-knowledge-patrol-reindex Skill. Refresh the derived index without advancing source progress. Use full=true for a full rebuild.'],
  ['patrol-complete', 'knowledge_patrol_complete', {}, 'Read hs-knowledge-patrol-complete Skill. Record a summary with the remaining work count. Completion of this step does not imply an empty backlog.'],
];
export const reportingOperations = new Set(['usage-export', 'usage-upload', 'usage-upload-status']);
export const ordinaryOperations = new Set(['published-search', 'published-read', 'source-list', 'source-resolve', 'source-extract', 'source-renew', 'source-release', 'repo-status', 'repo-commit', 'usage-summary', 'usage-sync', ...reportingOperations]);
export const writers = new Set([...workflowControls.filter(op => op !== 'workflow-status'), 'repo-commit', 'raw-mkdir', 'raw-rmdir', 'raw-save', 'intake-save', 'source-register', 'ingest-scan', 'ingest-check', 'ingest-commit', 'maintain-prepare', 'maintain-check', 'maintain-commit', 'patrol-sync', 'patrol-plan', 'patrol-reindex', 'patrol-complete']);
export const commands = operation => operation === 'usage-upload-status' ? ['usage', 'upload-status']
  : operation.startsWith('intake-') ? ['raw', { 'intake-categories': 'categories', 'intake-preflight': 'preflight', 'intake-save': 'save-package' }[operation]] : operation.split('-');
export const operationTimeout = (operation, timeouts = requestBudgets.TIMEOUTS) => ['source-resolve', 'source-extract', 'repo-commit', 'ingest-scan', 'maintain-prepare', 'patrol-sync'].includes(operation) ? 630000
  : operation === 'environment-install' ? timeouts.environment_ms : operation === 'refresh' || operation === 'usage-settings' || operation === 'patrol-reindex' ? timeouts.refresh_ms
    : extraDefinitions.some(([known]) => known === operation) ? timeouts.refresh_ms : timeouts.read_ms;
