import { McpServer } from '@modelcontextprotocol/server';
import { z } from 'zod';
import { readFile, lstat, realpath } from 'node:fs/promises';
import path from 'node:path';
import { parse as parseYaml } from 'yaml';
import { CONTRACT, PROJECTION, TIMEOUTS, CLI_RANGE, supportsCliVersion, supportsUsageReporting, failure } from './cli.js';
import { withCitations } from './references.js';
import { ReadCache } from './cache.js';
import { UsageQueue } from './usage.js';
import { workflowControls, extraDefinitions, ordinaryOperations, reportingOperations, writers, commands, operationTimeout } from './operations.js';
import requestBudgets from './request-budgets.cjs';
import { RequestBudget } from './request-context.js';

const queryInstructions = [
  '已绑定知识库时，开发修改现有功能、查配置、定位故障或补充任何技术事实与背景，都先查库。即使未提项目或只问通用协议也查。纯改写、限定只看给定材料、不依赖项目事实的独立新设计除外。',
  '先读 hs-knowledge-query，再 knowledge_search → knowledge_read → 按证据核对当前源码。读卡返回前不并行定位特性代码。先搜一个特征词，搜空换短词或别名，证据不全针对缺口补搜。没有适用卡就说明缺口。',
  '命中适用卡，每轮最终答复必须在结论旁保留对应 citation_markdown，短答和追问也一样。交付修改结果时，即使确认前已经引用，也要在最终回复中再次附上仍有效的原卡链接，说明原有依据。新行为由改动和测试证明。',
].join('\n\n');

const revision = z.string().min(1).max(128).optional();
const id = z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$/);
const text = length => z.string().max(length).regex(/^[^\u0000]*$/u);
const graphFields = { scope: z.enum(['global', 'neighbors']).optional(), card_id: id.optional(), node_id: text(170).optional(),
  view_revision: revision, kinds: z.array(z.enum(['card', 'document', 'code'])).optional(), cursor: text(4096).optional(), limit: z.int().min(1).max(50).optional() };
const usageFields = { days: z.union([z.literal(1), z.literal(7), z.literal(30)]).optional(), limit: z.int().min(1).max(100).optional(), include_card_counts: z.boolean().optional() };
const event = z.strictObject({ event_id: z.string().regex(/^[A-Za-z0-9_.:-]{1,160}$/), type: z.enum(['cache_read', 'citation']),
  card_id: text(256).min(1).refine(value => Boolean(value.trim())), title: text(512).optional(), occurred_at: z.int() });
const feedback = z.strictObject({
  feedback_id: z.string().regex(/^[0-9a-f]{32}$/), revision: z.int().positive(),
  card_id: text(256).min(1), title: text(512).min(1), content_revision: z.string().regex(/^[0-9a-f]{64}$/),
  verdict: z.enum(['accurate', 'issue', 'withdrawn']), reason: z.enum(['', 'wrong', 'outdated', 'missing_condition', 'evidence', 'other']),
  note: z.string().refine(value => [...value].length <= 120), occurred_at: z.int().positive(),
});
const supportsFeedback = version => supportsCliVersion(version) && Number(version.split('.')[2]) >= 36;
const definitions = [
  ['system-info', 'knowledge_system_info', {}, 'Return package, CLI compatibility, knowledge/1 capabilities and target identity.'],
  ['read-context', 'knowledge_read_context', {}, 'Return the canonical root, execution identity, published view revision and reader projection.'],
  ['overview', 'knowledge_overview', { view_revision: revision }, 'Read the published knowledge overview.'],
  ['cards', 'knowledge_cards', { view_revision: revision, query: text(160).optional(), type: text(40).optional(), tag: text(160).optional(), cursor: text(4096).optional(), limit: z.int().min(1).max(100).optional() }, 'List published cards with revision-pinned pagination.'],
  ['graph', 'knowledge_graph', graphFields, 'Read the global graph or card/source neighbors from the published view.'],
  ['published-search', 'knowledge_search', { query: text(160).trim().min(1), tags: z.array(text(160).min(1).refine(value => Boolean(value.trim()))).max(16).optional(), top_k: z.int().min(1).max(30).optional(), view_revision: revision }, 'Read hs-knowledge-query Skill before use. Search with a few technical keywords or exact symbols; inspect matching cards using their returned view_revision.'],
  ['published-read', 'knowledge_read', { card_id: id, view_revision: revision }, 'Read hs-knowledge-query Skill before use. Read a published card and sources; copy citation_markdown from the matching passage or whole card when citing.'],
  ['published-read-path', 'knowledge_read_path', { path: text(2048).min(1), view_revision: revision }, 'Read a published card by its controlled knowledge/ Markdown path.'],
  ['refresh', 'knowledge_refresh', {}, 'Refresh the derived published view with the existing CLI reindex operation.'],
  ['doctor', 'knowledge_doctor', {}, 'Check the actual CLI, locked rules, dependencies and knowledge-root configuration.'],
  ['usage-summary', 'knowledge_usage_summary', usageFields, 'Read account-local usage counts. Tool reads and completed-answer citations are counted separately.'],
  ['usage-sync', 'knowledge_usage_sync', { ...usageFields, events: z.array(event).max(500).optional(), incomplete: z.boolean().optional() }, 'Trusted host only: synchronize stable cache-read and completed-answer citation events. Retry with the same event_id and occurred_at. incomplete=true durably reports a known host collection gap and requires CLI 0.26.22+.'],
  ['feedback-sync', 'knowledge_feedback_sync', { events: z.array(feedback).max(500), destination: z.string().regex(/^[0-9a-f]{64}$/).optional() },
    'Trusted host only. Check reporting with events:[], then submit explicit user ratings to that destination. Saves locally for the existing reporting task. Requires CLI 0.26.36+.'],
  ['environment-check', 'knowledge_environment_check', { capability: z.enum(['documents', 'libreoffice']).optional() }, 'Check CLI environment readiness and optional document capabilities without modifying the environment.'],
  ['environment-install', 'knowledge_environment_install', { capability: z.enum(['documents', 'libreoffice']).optional() }, 'Explicitly authorized trusted host only: prepare locked Python dependencies through CLI setup. Does not install or replace the CLI package.'],
  ['prepare-update', 'knowledge_prepare_update', {}, 'Trusted managed host only: stop new business calls and durably drain all usage before replacing this MCP instance. A successful preparation requires this instance to be replaced before further business calls.'],
];

const outputSchema = z.object({ schema_version: z.literal('2.0'), record_kind: z.literal('result'), status: z.string(), phase: z.string(),
  data: z.record(z.string(), z.unknown()), diagnostics: z.array(z.record(z.string(), z.unknown())),
  cli_exit_code: z.number().nullable().optional(), cli_signal: z.string().nullable().optional() });

export function isFailure(value) { return value.status !== 'ok' || ['blocked', 'failed'].includes(value.phase) || Boolean(value.cli_exit_code); }

export function toolResponse(operation, result) {
  const content = [{ type: 'text', text: JSON.stringify(result) }];
  if (operation === 'published-search' && result.status === 'ok' && result.phase === 'searched'
    && Array.isArray(result.data?.matches) && result.data.matches.length === 0) {
    const hint = Array.isArray(result.diagnostics) && result.diagnostics.find(item =>
      item?.code === 'SEARCH_QUERY_HINT' && item.severity === 'warning' && typeof item.message === 'string' && item.message.trim());
    if (hint) content.push({ type: 'text', text: hint.message });
  }
  return { ...(isFailure(result) ? { isError: true } : {}), content, structuredContent: result };
}

async function controlledCard(root, requestedPath, signal) {
  signal?.throwIfAborted();
  const target = path.isAbsolute(requestedPath) ? requestedPath : path.resolve(root, requestedPath);
  const relative = path.relative(root, target);
  const parts = relative.split(path.sep);
  if (parts.length < 2 || parts[0] !== 'knowledge' || parts.some(part => ['..', '.', ''].includes(part)) || path.extname(target) !== '.md') throw new Error('Expected a Markdown path inside knowledge/.');
  let current = root;
  for (const part of parts) {
    current = path.join(current, part);
    if ((await lstat(current)).isSymbolicLink()) throw new Error('Linked card paths are not allowed.');
    signal?.throwIfAborted();
  }
  if (await realpath(target) !== path.resolve(target)) throw new Error('Card path resolves outside the configured location.');
  const file = await lstat(target);
  if (!file.isFile() || file.size > 2 * 1024 * 1024) throw new Error('Card file exceeds the reading budget.');
  const markdown = (await readFile(target, { encoding: 'utf8', signal })).replace(/^\ufeff/u, '');
  const frontmatter = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/.exec(markdown);
  if (!frontmatter) throw new Error('Card frontmatter is missing.');
  const card_id = parseYaml(frontmatter[1])?.id;
  if (!id.safeParse(card_id).success) throw new Error('Card ID is invalid.');
  return { card_id, relative: parts.join('/') };
}

export function createKnowledgeServer(config, runner, packageVersion, { timeouts = TIMEOUTS } = {}) {
  const allDefinitions = [...definitions, ...extraDefinitions];
  const allowed = new Set(config.allowed_operations ?? (config.profile === 'host'
    ? [...definitions.map(([operation]) => operation).filter(operation => !['environment-install', 'prepare-update'].includes(operation)), ...ordinaryOperations]
    : [...ordinaryOperations]));
  for (const operation of allowed) if (!allDefinitions.some(([known]) => known === operation)) throw new Error(`Unsupported allowed operation: ${operation}`);
  if (config.profile !== 'host') { allowed.delete('environment-install'); allowed.delete('prepare-update'); allowed.delete('feedback-sync'); }
  if (config.profile !== 'host' || !config.workflow_run_id) {
    for (const name of workflowControls) allowed.delete(name);
  }
  // Discovery is always available so missing CLI installations can be diagnosed.
  allowed.add('system-info');
  const operations = Object.fromEntries(allDefinitions.filter(([operation]) => allowed.has(operation)).map(([operation, name]) => [operation, name]));
  const mainTimeout = operation => operation === 'prepare-update' ? timeouts.shutdown_ms : operationTimeout(operation, timeouts);
  const requests_ms = requestBudgets.requestBudgetDirectory(Object.keys(operations), mainTimeout, timeouts);
  async function withinRequestBudget(operation, parentSignal, run) {
    const executionMs = requestBudgets.executionBudgetMs(operation, mainTimeout(operation), timeouts);
    const budget = new RequestBudget(executionMs, parentSignal);
    let result;
    try {
      if (!budget.signal.aborted) result = await run(budget.signal);
      // Stop uncertainty is a resource fence, not a replaceable timeout label.
      if (result?.diagnostics?.some(item => item.code === 'KNOWLEDGE_STOP_UNCONFIRMED')) return result;
      if (runner.stopFailure) return runner.stopFailure;
      if (budget.expired()) return failure('KNOWLEDGE_REQUEST_TIMEOUT', `Knowledge request exceeded its ${executionMs} ms execution budget.`);
      if (budget.signal.aborted) return failure('KNOWLEDGE_CANCELLED', 'The operation was cancelled.');
      return result;
    } catch (error) {
      if (runner.stopFailure) return runner.stopFailure;
      if (budget.expired()) return failure('KNOWLEDGE_REQUEST_TIMEOUT', `Knowledge request exceeded its ${executionMs} ms execution budget.`);
      if (budget.signal.aborted) return failure('KNOWLEDGE_CANCELLED', 'The operation was cancelled.');
      return failure('KNOWLEDGE_REQUEST_FAILED', error.message);
    } finally { budget.dispose(); }
  }
  const canQuery = config.profile === 'model' && allowed.has('published-search') && allowed.has('published-read');
  const server = new McpServer({ name: '@himate/knowledge-mcp', version: packageVersion }, {
    capabilities: { tools: {} },
    instructions: canQuery ? queryInstructions : undefined,
  });
  const context = view_revision => ({ contract: CONTRACT, root_id: config.root_id, knowledge_root: config.root,
    execution_id: config.execution_id, view_revision, projection_version: PROJECTION });
  const ok = (data, phase = 'listed') => ({ schema_version: '2.0', record_kind: 'result', status: 'ok', phase, data, diagnostics: [] });

  async function doctor(signal) {
    const result = await runner.run(['doctor'], undefined, signal, timeouts.read_ms);
    if (isFailure(result)) return result;
    const data = result.data;
    if (data.knowledge_root !== config.root) return failure('KNOWLEDGE_ROOT_MISMATCH', 'CLI doctor returned a different knowledge root.', 'blocked');
    if (!supportsCliVersion(data.runtime_version)) return failure('KNOWLEDGE_CLI_INCOMPATIBLE', `CLI ${data.runtime_version || 'unknown'} is unsupported; expected ${CLI_RANGE}.`, 'blocked');
    if (!/^[a-f0-9]{64}$/.test(data.rules_digest)) return failure('KNOWLEDGE_RULES_UNVERIFIED', 'CLI doctor did not provide a verified rules digest.', 'blocked');
    return result;
  }
  const cache = new ReadCache(config, runner, doctor, timeouts);
  const usage = new UsageQueue(runner, config.usage_origin);
  const active = new Set();
  let preparing, prepared, shuttingDown = false;
  server.stopUsage = () => usage.stop();

  async function prepareUpdate(signal, timeoutMs = timeouts.shutdown_ms) {
    if (prepared) return prepared;
    if (preparing) return preparing;
    preparing = (async () => {
      const deadline = Date.now() + timeoutMs;
      let timer;
      try {
        const idle = await Promise.race([Promise.allSettled([...active]).then(() => true),
          new Promise(resolve => { timer = setTimeout(() => resolve(false), timeoutMs); })]);
        if (!idle || signal?.aborted) return failure('KNOWLEDGE_MCP_UPDATE_BUSY', 'Knowledge calls have not finished; retry the update.', 'blocked');
        usage.pause();
        const result = await usage.drain(signal, { timeoutMs: Math.max(0, deadline - Date.now()) });
        if (!result.drained) return { ...failure('USAGE_PENDING', 'Usage synchronization is pending; retry the update.', 'blocked'),
          data: { ...result, update_ready: false } };
        prepared = ok({ ...result, update_ready: true }, 'prepared');
        return prepared;
      } finally {
        clearTimeout(timer);
        if (!prepared && !shuttingDown) usage.resume();
      }
    })().finally(() => { preparing = null; });
    return preparing;
  }
  server.beginShutdown = () => { shuttingDown = true; usage.stopTimer(); };
  server.prepareShutdown = async (timeoutMs = timeouts.shutdown_ms) => {
    shuttingDown = true;
    // A cancelled host preparation can finish while stdin is closing. A fresh
    // attempt uses the remaining shutdown budget, rather than its old signal.
    const started = Date.now();
    if (preparing) await preparing;
    return prepareUpdate(undefined, Math.max(0, timeoutMs - (Date.now() - started)));
  };

  async function prepareUsageReporting(signal) {
    const pending = () => failure('USAGE_PENDING', 'Usage synchronization is pending; retry reporting.', 'blocked');
    let state = usage.status();
    // The queue holds at most 1000 events; bound even concurrent producers or
    // partial ACKs so a manual report cannot wait forever to catch up.
    for (let batch = 0; state.pending_events && batch < requestBudgets.USAGE_REPORT_BATCHES; batch++) {
      const before = state.pending_events;
      try { await usage.flush(signal, timeouts.read_ms); } catch { return pending(); }
      state = usage.status();
      if (state.pending_events && state.pending_events >= before) return pending();
    }
    if (state.pending_events) return pending();
    if (state.dropped_events || state.state === 'incomplete') {
      let result;
      try { result = await runner.run(['usage', 'sync'], { events: [], incomplete: true }, signal, timeouts.read_ms); }
      catch { return pending(); }
      if (isFailure(result) || result.data.acknowledged_incomplete !== true
          || !Array.isArray(result.data.acknowledged_event_ids) || result.data.acknowledged_event_ids.length) return pending();
    }
    return usage.status().pending_events ? pending() : null;
  }

  async function readPublished(args, signal, expectedPath) {
    const publication = await cache.publication(signal);
    if (isFailure(publication)) return publication;
    const revision = publication.data.view_revision;
    const key = cache.key(context(revision), args.card_id);
    const ticket = cache.ticket();
    let result = args.view_revision && args.view_revision !== revision ? null : cache.get(key);
    const hit = Boolean(result);
    if (!result) {
      result = await runner.run(['library', 'read', '--usage-origin', config.usage_origin], { ...args, view_revision: args.view_revision || revision }, signal, timeouts.read_ms);
      if (!isFailure(result)) result = { ...result, data: withCitations(result.data, context(result.data.view_revision)) };
      if (!await cache.valid(ticket, signal)) return failure('KNOWLEDGE_CONTEXT_CHANGED', 'The reading context changed before this card completed. Retry.');
      if (!isFailure(result) && result.data.view_revision) cache.put(key, result);
    }
    if (!isFailure(result) && expectedPath && result.data.path !== expectedPath) return failure('KNOWLEDGE_CARD_PATH_MISMATCH', 'The published card no longer matches this path. Refresh and retry.');
    if (!isFailure(result)) {
      if (hit) usage.record(result.data);
      result = { ...result, data: { ...result.data, usage: usage.status() } };
    }
    return result;
  }

  for (const [operation, name, fields, description] of allDefinitions) {
    if (!allowed.has(operation)) continue;
    const visibleFields = operation === 'usage-sync' && config.profile !== 'host' ? usageFields : fields;
    server.registerTool(name, { description: operation === 'usage-sync' && config.profile !== 'host' ? 'Flush pending adapter reads and return usage counts. Caller-supplied events are unavailable in this profile.' : description, inputSchema: z.strictObject(visibleFields), outputSchema,
      annotations: { readOnlyHint: !writers.has(operation) && !['source-resolve', 'source-extract', 'source-renew', 'source-release', 'refresh', 'usage-sync', 'feedback-sync', 'usage-upload', 'environment-install', 'prepare-update'].includes(operation), destructiveHint: false, openWorldHint: operation === 'usage-upload' } }, async (args, ctx) => {
      return toolResponse(operation, await withinRequestBudget(operation, ctx.mcpReq.signal, async signal => {
      if (operation === 'prepare-update') return prepareUpdate(signal);
      if ((preparing || prepared || shuttingDown) && operation !== 'system-info') {
        return failure('KNOWLEDGE_MCP_UPDATING', 'Knowledge MCP is preparing for an update; retry after reconnecting.', 'blocked');
      }
      let release;
      const completed = new Promise(resolve => { release = resolve; });
      if (operation !== 'system-info') active.add(completed);
      let result;
      try {
        const environmentOperation = ['environment-check', 'environment-install'].includes(operation);
        const health = environmentOperation ? null : await cache.health(signal, operation === 'doctor');
        if (environmentOperation) {
          const check = ['doctor', '--environment-only'];
          // Startup already verified the managed npm launcher; the shell shim is optional.
          if (config.managedCliVerified) check.push('--dependencies-only');
          const words = operation === 'environment-check' ? check : ['setup', '--dependencies-only'];
          if (args.capability) words.push('--capability', args.capability);
          if (operation === 'environment-install') {
            const preflight = await runner.run(check, undefined, signal, timeouts.read_ms);
            if (!preflight.data.toolkit_version) result = preflight;
            else if (!supportsCliVersion(preflight.data.toolkit_version)) result = failure('KNOWLEDGE_CLI_INCOMPATIBLE', `Environment setup requires CLI ${CLI_RANGE}.`, 'blocked');
          }
          if (!result) result = await runner.run(words, undefined, signal, mainTimeout(operation));
          if (result.data.toolkit_version && !supportsCliVersion(result.data.toolkit_version)) result = failure('KNOWLEDGE_CLI_INCOMPATIBLE', `Environment check requires CLI ${CLI_RANGE}.`, 'blocked');
          if (operation === 'environment-install') { cache.invalidate(); cache.healthy = null; }
        }
        else if (operation === 'doctor') result = health;
        else if (operation === 'system-info') {
          const overview = isFailure(health) ? null : await cache.publication(signal);
          const current = context(overview && !isFailure(overview) ? overview.data.view_revision : null);
          result = { ...health, data: { contract: CONTRACT, package_version: packageVersion,
            cli: { runtime_version: health.data.runtime_version ?? null, rules_digest: health.data.rules_digest ?? null, supported_range: CLI_RANGE },
            context: current, operations, profile: config.profile, cache: cache.summary(), usage: usage.status(),
            update_state: prepared ? 'prepared' : preparing ? 'preparing' : shuttingDown ? 'closing' : 'active',
            capabilities: { published_reads: true, workflow_control: supportsCliVersion(health.data.runtime_version) && Number(health.data.runtime_version.split('.')[2]) >= 35, generic_citations: true, read_cache: true, usage_sync: allowed.has('usage-sync'), usage_reporting: supportsUsageReporting(health.data.runtime_version) && [...reportingOperations].some(value => allowed.has(value)),
              feedback_sync: allowed.has('feedback-sync') && supportsFeedback(health.data.runtime_version),
              environment_check: allowed.has('environment-check'), environment_install: allowed.has('environment-install'), prepare_update: allowed.has('prepare-update') }, timeouts: { ...timeouts, operations_ms: Object.fromEntries(Object.keys(operations).map(operation => [operation, mainTimeout(operation)])), request_budget_version: requestBudgets.REQUEST_BUDGET_VERSION, requests_ms } } };
        } else if (isFailure(health)) result = health;
        else if (config.workflow_run_id && Number(health.data.runtime_version.split('.')[2]) < 35) {
          result = failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', '工作流保护需要 CLI 0.26.35 或更新版本，请先更新知识环境。', 'blocked');
        }
        else if (operation === 'intake-preflight' && args.files?.some(file => file.sample === false)
          && Number(health.data.runtime_version.split('.')[2]) < 30) {
          result = failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', 'Skipping optional intake sampling requires CLI 0.26.30 or newer.', 'blocked');
        }
        else if ((reportingOperations.has(operation) || operation === 'usage-sync' && args.incomplete === true)
          && !supportsUsageReporting(health.data.runtime_version)) {
          result = failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', 'Usage reporting requires CLI 0.26.22 or newer in the supported 0.26 release line.', 'blocked');
        }
        else if (operation === 'feedback-sync') {
          result = supportsFeedback(health.data.runtime_version)
            ? await runner.run(['usage', 'feedback-sync'], args, signal, timeouts.read_ms)
            : failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', '知识卡反馈需要 CLI 0.26.36 或更新版本，请先更新知识环境。', 'blocked');
        }
        else if (operation === 'read-context') {
          const overview = await cache.publication(signal);
          if (!isFailure(overview)) result = ok(context(overview.data.view_revision));
          else if (overview.diagnostics.some(item => item.code === 'PANEL_VIEW_UNAVAILABLE')) result = ok(context(null));
          else result = overview;
        } else if (operation === 'refresh') {
          cache.invalidate();
          result = await runner.run(['maintain', 'reindex'], {}, signal, timeouts.refresh_ms);
          if (!isFailure(result)) result = await cache.publication(signal, true);
        } else if (operation === 'usage-summary' || operation === 'usage-sync') {
          await usage.flush(signal, timeouts.read_ms);
          const request = { ...args };
          if (request.incomplete !== true) delete request.incomplete;
          else request.events ??= [];
          result = await runner.run(['usage', operation === 'usage-sync' && Object.hasOwn(request, 'events') ? 'sync' : 'summary'], request, signal, timeouts.read_ms);
          if (!isFailure(result)) result.data = { ...result.data, coverage: { ...result.data.coverage, incomplete: result.data.coverage?.incomplete || usage.status().state !== 'complete' }, pending_sync: usage.status() };
        } else if (extraDefinitions.some(([known]) => known === operation)) {
          if (operation === 'usage-export' || operation === 'usage-upload') result = await prepareUsageReporting(signal);
          const request = { ...args };
          if (operation === 'raw-path' && request.path_base === undefined) request.path_base = request.path.startsWith('docs-raw/') ? 'knowledge-root' : 'docs-raw';
          if (operation === 'ingest-scan' && request.reprocess && !request.code_review && request.source && !request.source.startsWith('docs-raw/')) {
            const listed = await runner.run(['source', 'list'], {}, signal, mainTimeout('source-list'));
            if (isFailure(listed)) result = listed;
            else if (!Array.isArray(listed.data.files)) result = failure('KNOWLEDGE_CLI_PROTOCOL_ERROR', 'The CLI source list is unavailable.');
            else {
              const exact = listed.data.files.some(row => row.source_id === request.source || row.id === request.source || row.path === request.source);
              if (!exact && listed.data.files.some(row => ['doc', 'raw'].includes(row.kind) && row.path === `docs-raw/${request.source}`)) request.source = `docs-raw/${request.source}`;
            }
          }
          if (!result) result = await runner.run(commands(operation), request, signal, mainTimeout(operation));
          if (!isFailure(result)) result = { ...result, data: { ...result.data, context: context(null) } };
          if (writers.has(operation)) cache.invalidate();
        } else if (operation === 'published-read') {
          result = await readPublished(args, signal);
        } else if (operation === 'published-read-path') {
          const card = await controlledCard(config.root, args.path, signal);
          result = await readPublished({ card_id: card.card_id, ...(args.view_revision ? { view_revision: args.view_revision } : {}) }, signal, card.relative);
        } else if (operation === 'overview' && !args.view_revision) {
          result = await cache.publication(signal);
        } else {
          const action = { 'published-search': 'search', 'published-read': 'read' }[operation] || operation;
          result = await runner.run(['library', action, ...(['search', 'read'].includes(action) ? ['--usage-origin', config.usage_origin] : [])], args, signal, timeouts.read_ms);
        }
      } catch (error) { result = failure('KNOWLEDGE_REQUEST_FAILED', error.message); }
      finally { active.delete(completed); release(); }
      return result;
      }));
    });
  }
  return server;
}
