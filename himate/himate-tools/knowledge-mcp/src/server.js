import { McpServer } from '@modelcontextprotocol/server';
import { z } from 'zod';
import { readFile, lstat, realpath } from 'node:fs/promises';
import path from 'node:path';
import { parse as parseYaml } from 'yaml';
import { checkRoot, CONTRACT, PROJECTION, TIMEOUTS, CLI_RANGE, supportsCliVersion, supportsUsageReporting, failure } from './cli.js';
import { withCitations } from './references.js';
import { CardStore, ReadCache } from './cache.js';
import { UsageQueue } from './usage.js';
import { multiRootReads, workflowControls, extraDefinitions, ordinaryOperations, reportingOperations, writers, commands, operationTimeout } from './operations.js';
import requestBudgets from './request-budgets.cjs';
import { RequestBudget } from './request-context.js';
import { createSearch, supportsSearchInitialization } from './search.js';

// Some clients expose tools/list but omit initialize.instructions.
const querySkill = '请先加载并阅读 hs-knowledge-query Skill。若该 Skill 不可用，按以下规则继续。';
const queryScope = '已绑定知识库时，开发修改现有功能、查配置、定位故障或补充任何技术事实与背景，都先查库。即使未提项目或只问通用协议也查。纯改写、限定只看给定材料、不依赖项目事实的独立新设计除外。';
const searchGuidance = '用 knowledge_search 先搜一个特征词或精确符号，搜空换短词或别名。证据不全针对缺口补搜，没有适用卡就说明缺口。';
const readAfterSearch = '调用 knowledge_read 精读相关卡，沿用命中项的 card_id 和 view_revision。读卡返回前不并行定位特性代码，之后按证据核对当前源码。';
const citationGuidance = [
  '检查正文及 data.truncated。正文为空或标记为 true 时不能作为依据，须重读完整后再引用。',
  '只引用实际读过且支持结论的卡。每轮最终答复在结论旁原样复制读卡回执的 citation_markdown（knowledge://），优先段落，其次整卡。',
  '短答、追问和确认后交付都要保留仍有效的原卡链接。旧卡说明原有依据，新行为由改动和测试证明。',
  '仅有旧链接、路径或缺少有效引用时，在同一授权库核实版本并重读一次。仍无标准引用时写明库名、卡 ID 和来源，不拼接链接，也不用文件路径代替引用。',
].join('');

const revision = z.string().min(1).max(128).optional();
const id = z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$/);
const text = length => z.string().max(length).regex(/^[^\u0000]*$/u);
const graphScopes = ['global', 'neighbors'];
const graphFields = { scope: z.enum(graphScopes).optional(), card_id: id.optional(), node_id: text(170).optional(),
  view_revision: revision, kinds: z.array(z.enum(['card', 'document', 'code'])).optional(), cursor: text(4096).optional(), limit: z.int().min(1).max(50).optional() };
const topicFilter = z.strictObject({
  mode: z.enum(['any', 'none']),
  tags: z.array(z.string().regex(/^[^\u0000]{1,160}$/u).refine(value => Boolean(value.trim())))
    .max(10000).refine(tags => Buffer.byteLength(JSON.stringify(tags)) <= 256 * 1024),
}).refine(({ mode, tags }) => mode === 'none' || tags.length > 0);
const usageFields = { days: z.union([z.literal(1), z.literal(7), z.literal(30)]).optional(), limit: z.int().min(1).max(100).optional(), include_card_counts: z.boolean().optional() };
const event = z.strictObject({ event_id: z.string().regex(/^[A-Za-z0-9_.:-]{1,160}$/), type: z.enum(['cache_read', 'citation']),
  card_id: text(256).min(1).refine(value => Boolean(value.trim())), title: text(512).optional(), occurred_at: z.int() });
const supportsIndexInitialization = version => supportsCliVersion(version) && Number(version.split('.')[2]) >= 39;
const feedback = z.strictObject({
  event_id: z.string().regex(/^[A-Za-z0-9_.:-]{1,160}$/), type: z.literal('feedback'),
  report_scope: z.string().regex(/^[a-f0-9]{64}$/).optional(),
  card_id: text(256).min(1), title: text(512).min(1), occurred_at: z.int().positive(),
  verdict: z.enum(['accurate','issue']), reason: z.enum(['','wrong','outdated','missing_condition','evidence','other']),
  note: z.string().refine(value => [...value].length <= 120),
});
const supportsFeedback = version => supportsCliVersion(version) && Number(version.split('.')[2]) >= 44;
const supportsTopicMap = version => supportsCliVersion(version) && Number(version.split('.')[2]) >= 45;
const definitions = [
  ['system-info', 'knowledge_system_info', {}, 'Return package, CLI compatibility, knowledge/1 capabilities and target identity.'],
  ['read-context', 'knowledge_read_context', {}, 'Return the canonical root, execution identity, published view revision and reader projection.'],
  ['overview', 'knowledge_overview', { view_revision: revision }, 'Read the published knowledge overview.'],
  ['cards', 'knowledge_cards', { view_revision: revision, query: text(160).optional(), type: text(40).optional(), tag: text(160).optional(), cursor: text(4096).optional(), limit: z.int().min(1).max(100).optional() }, 'List published cards with revision-pinned pagination.'],
  ['graph', 'knowledge_graph', graphFields, 'Read the global graph or card/source neighbors from the published view.'],
  ['published-search', 'knowledge_search', { query: text(160).trim().min(1), tags: z.array(text(160).min(1).refine(value => Boolean(value.trim()))).max(16).optional(), top_k: z.int().min(1).max(30).optional(), view_revision: revision }, 'Search published cards by technical keyword or exact symbol.'],
  ['published-read', 'knowledge_read', { card_id: id, view_revision: revision }, 'Read a published card and sources. For related rules, follow relevant card_ref or backlinks with the same view_revision.'],
  ['published-read-path', 'knowledge_read_path', { path: text(2048).min(1), view_revision: revision }, 'Read a published card by its controlled knowledge/ Markdown path.'],
  ['refresh', 'knowledge_refresh', { initialize_only: z.boolean().optional() },
    'Refresh the derived published view. For a writable, fixed knowledge root, initialize_only:true asks the CLI to publish only a missing index with existing cards.'],
  ['doctor', 'knowledge_doctor', {}, 'Check the actual CLI, locked rules, dependencies and knowledge-root configuration.'],
  ['usage-summary', 'knowledge_usage_summary', usageFields, 'Read usage counts for this knowledge root. Tool reads and completed-answer citations are counted separately.'],
  ['usage-sync', 'knowledge_usage_sync', { ...usageFields, events: z.array(z.union([event, feedback])).max(500).optional(), incomplete: z.boolean().optional() }, 'Trusted host only: synchronize stable cache-read, citation and explicit feedback events. Retry with the same event_id and occurred_at. incomplete=true durably reports a known host collection gap and requires CLI 0.26.22+.'],
  ['usage-settings', 'knowledge_usage_settings', { action: z.enum(['status', 'save', 'enable', 'test', 'upload', 'repair']),
    check_schedule: z.boolean().optional(),
    mode: z.enum(['default','disabled','custom']).optional(), collector_url: text(2048).optional(), token: text(512).optional() },
    'Trusted UI only. Manage reporting for this execution environment. Never return credentials.'],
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

function createReader(config, runner, timeouts, store, active) {
  const context = view_revision => ({ contract: CONTRACT, root_id: config.root_id, knowledge_root: config.root,
    execution_id: config.execution_id, view_revision, projection_version: PROJECTION });

  async function doctor(signal) {
    const result = await runner.run(['doctor'], undefined, signal, timeouts.read_ms);
    if (isFailure(result)) return result;
    const data = result.data;
    if (data.knowledge_root !== config.root) return failure('KNOWLEDGE_ROOT_MISMATCH', 'CLI doctor returned a different knowledge root.', 'blocked');
    if (!supportsCliVersion(data.runtime_version)) return failure('KNOWLEDGE_CLI_INCOMPATIBLE', `CLI ${data.runtime_version || 'unknown'} is unsupported; expected ${CLI_RANGE}.`, 'blocked');
    if (!/^[a-f0-9]{64}$/.test(data.rules_digest)) return failure('KNOWLEDGE_RULES_UNVERIFIED', 'CLI doctor did not provide a verified rules digest.', 'blocked');
    return result;
  }
  const cache = new ReadCache(config, runner, doctor, timeouts, store);
  const usage = new UsageQueue(runner, config.usage_origin);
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

  async function refresh(request, signal) {
    cache.invalidate();
    const result = await runner.run(['maintain', 'reindex'], request, signal, timeouts.refresh_ms);
    return isFailure(result) ? result : cache.publication(signal, true);
  }
  const search = createSearch({ runner, cache, origin: config.usage_origin, timeouts, refresh, active });
  return { config, runner, cache, usage, context, readPublished, refresh, search };
}

export function createKnowledgeServer(config, runner, packageVersion, { timeouts = TIMEOUTS } = {}) {
  const allDefinitions = [...definitions, ...extraDefinitions];
  const multi = config.knowledge_roots;
  const allowed = new Set(config.allowed_operations ?? (multi ? multiRootReads : config.profile === 'host'
    ? [...definitions.map(([operation]) => operation).filter(operation => !['environment-install', 'prepare-update'].includes(operation)), ...ordinaryOperations]
    : [...ordinaryOperations, 'maintain-audit']));
  for (const operation of allowed) if (!allDefinitions.some(([known]) => known === operation)) throw new Error(`Unsupported allowed operation: ${operation}`);
  if (multi) {
    for (const op of allowed) {
      if (op !== 'system-info' && !multiRootReads.has(op)) throw new Error('Multi-root access only supports query and source reads.');
    }
  }
  if (config.profile !== 'host') { allowed.delete('environment-install'); allowed.delete('prepare-update'); allowed.delete('usage-settings'); }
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
  const initializeSearch = config.profile === 'model' && config.initialize_on_search === true && allowed.has('published-search');
  const mapGranted = config.profile === 'host' && allowed.has('graph') && allowed.has('cards');
  const multiInstructions = '先调用 knowledge_system_info({}) 获取本次授权的 knowledge_roots。默认逐库查询全部授权库，可并行，用户明确指定范围时只查该范围。每次搜索、读卡和回源都原样传入一个 knowledge_root。每库使用自己的 view_revision，按原始 citation_markdown 分库引用，说明未覆盖的库。';
  const queryInstructions = [querySkill, multi && multiInstructions, queryScope, searchGuidance + readAfterSearch, citationGuidance];
  const server = new McpServer({ name: '@himate/knowledge-mcp', version: packageVersion }, {
    capabilities: { tools: {} },
    instructions: canQuery ? queryInstructions.filter(Boolean).join('\n\n') : multi ? multiInstructions : undefined,
  });
  const ok = (data, phase = 'listed') => ({ schema_version: '2.0', record_kind: 'result', status: 'ok', phase, data, diagnostics: [] });
  const store = new CardStore(config.cache);
  const active = new Set();
  const publications = new Set();
  function scopedRunner(bound, grant) {
    // The process supervisor is shared, but each CLI invocation is checked
    // against the original grant, including the conditional write and replay.
    return {
      get stopFailure() { return runner.stopFailure; },
      async run(words, request, signal, timeout) {
        return await checkRoot(config, grant, signal) || runner.run(words, request, signal, timeout, bound);
      }
    };
  }
  const fixedGrant = !multi && initializeSearch ? { knowledge_root: config.root } : null;
  const fixed = multi ? null : createReader(config, fixedGrant ? scopedRunner(config, fixedGrant) : runner, timeouts, store, publications);
  const readers = new Map();
  const queues = () => fixed ? [fixed.usage] : [...readers.values()].map(reader => reader.usage);

  async function readerFor(grant) {
    const root = grant.knowledge_root;
    if (!readers.has(root)) {
      const bound = await config.bind(grant);
      if (!readers.has(root)) {
        readers.set(root, createReader(bound, scopedRunner(bound, grant), timeouts, store, publications));
      }
    }
    return readers.get(root);
  }

  let preparing, prepared, shuttingDown = false;
  server.stopUsage = () => queues().forEach(q => q.stop());

  async function prepareUpdate(signal, timeoutMs = timeouts.shutdown_ms) {
    if (prepared) return prepared;
    if (preparing) return preparing;
    preparing = (async () => {
      const deadline = Date.now() + timeoutMs;
      let timer;
      try {
        const idle = await Promise.race([Promise.allSettled([...active, ...publications]).then(() => true),
          new Promise(resolve => { timer = setTimeout(() => resolve(false), timeoutMs); })]);
        if (!idle || signal?.aborted) return failure('KNOWLEDGE_MCP_UPDATE_BUSY', 'Knowledge calls have not finished; retry the update.', 'blocked');
        const all = queues();
        all.forEach(q => q.pause());
        const results = await Promise.all(all.map(q => q.drain(signal, { timeoutMs: Math.max(0, deadline - Date.now()) })));
        const result = multi ? { drained: results.every(r => r.drained),
          pending_events: results.reduce((count, r) => count + r.pending_events, 0) } : results[0];
        if (!result.drained) return { ...failure('USAGE_PENDING', 'Usage synchronization is pending; retry the update.', 'blocked'),
          data: { ...result, update_ready: false } };
        prepared = ok({ ...result, update_ready: true }, 'prepared');
        return prepared;
      } finally {
        clearTimeout(timer);
        if (!prepared && !shuttingDown) queues().forEach(q => q.resume());
      }
    })().finally(() => { preparing = null; });
    return preparing;
  }
  server.beginShutdown = () => { shuttingDown = true; queues().forEach(q => q.stopTimer()); };
  server.prepareShutdown = async (timeoutMs = timeouts.shutdown_ms) => {
    shuttingDown = true;
    // A cancelled host preparation can finish while stdin is closing. A fresh
    // attempt uses the remaining shutdown budget, rather than its old signal.
    const started = Date.now();
    if (preparing) await preparing;
    return prepareUpdate(undefined, Math.max(0, timeoutMs - (Date.now() - started)));
  };

  async function prepareUsageReporting(signal) {
    const { usage } = fixed;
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

  const budgets = { ...timeouts, operations_ms: Object.fromEntries(Object.keys(operations).map(operation => [operation, mainTimeout(operation)])), request_budget_version: requestBudgets.REQUEST_BUDGET_VERSION, requests_ms };
  async function execute(operation, args, signal, { config, runner, cache, usage, context, readPublished, refresh, search }) {
    let result;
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
        capabilities: { multi_root_supported: true, multi_root: false, published_reads: true,
          index_initialization: allowed.has('refresh') && supportsIndexInitialization(health.data.runtime_version),
          topic_map: mapGranted && supportsTopicMap(health.data.runtime_version),
          search_initialization_supported: supportsSearchInitialization(health.data.runtime_version),
          search_initialization: initializeSearch && supportsSearchInitialization(health.data.runtime_version),
          workflow_control: supportsCliVersion(health.data.runtime_version) && Number(health.data.runtime_version.split('.')[2]) >= 35, generic_citations: true, read_cache: true, usage_sync: allowed.has('usage-sync'), usage_reporting: supportsUsageReporting(health.data.runtime_version) && [...reportingOperations].some(value => allowed.has(value)),
          feedback_events: config.profile === 'host' && allowed.has('usage-sync') && supportsFeedback(health.data.runtime_version),
          usage_settings: allowed.has('usage-settings') && supportsFeedback(health.data.runtime_version),
          usage_schedule_repair: allowed.has('usage-settings') && supportsFeedback(health.data.runtime_version),
          environment_check: allowed.has('environment-check'), environment_install: allowed.has('environment-install'), prepare_update: allowed.has('prepare-update') }, timeouts: budgets } };
    } else if (isFailure(health)) result = health;
    else if (config.workflow_run_id && Number(health.data.runtime_version.split('.')[2]) < 35) {
      result = failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', '工作流保护需要 CLI 0.26.35 或更新版本，请先更新知识环境。', 'blocked');
    }
    else if (((operation === 'graph' && args.scope === 'topics') || (operation === 'cards' && args.topic_filter))
        && !supportsTopicMap(health.data.runtime_version)) {
      result = failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', '知识地图需要 CLI 0.26.45 或更新版本，请先更新知识环境。', 'blocked');
    }
    else if (operation === 'intake-preflight' && args.files?.some(file => file.sample === false)
      && Number(health.data.runtime_version.split('.')[2]) < 30) {
      result = failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', 'Skipping optional intake sampling requires CLI 0.26.30 or newer.', 'blocked');
    }
    else if ((reportingOperations.has(operation) || operation === 'usage-sync' && args.incomplete === true)
      && !supportsUsageReporting(health.data.runtime_version)) {
      result = failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', 'Usage reporting requires CLI 0.26.22 or newer in the supported 0.26 release line.', 'blocked');
    }
    else if ((operation === 'usage-settings' || (operation === 'usage-sync' && args.events?.some(e => e.type === 'feedback')))
        && !supportsFeedback(health.data.runtime_version)) {
      result = failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', '统计设置和知识卡反馈需要 CLI 0.26.44 或更新版本。', 'blocked');
    }
    else if (operation === 'usage-settings') {
      if (['upload', 'save', 'enable'].includes(args.action)) result = await prepareUsageReporting(signal);
      if (!result) result = await runner.run(['usage', 'settings'], args, signal,
        ['upload', 'repair'].includes(args.action) ? timeouts.refresh_ms : Math.max(timeouts.read_ms, 15000));
    }
    else if (operation === 'read-context') {
      const overview = await cache.publication(signal);
      if (!isFailure(overview)) result = ok(context(overview.data.view_revision));
      else if (overview.diagnostics.some(item => item.code === 'PANEL_VIEW_UNAVAILABLE')) result = ok(context(null));
      else result = overview;
    } else if (operation === 'refresh' && args.initialize_only && !supportsIndexInitialization(health.data.runtime_version)) {
      result = failure('KNOWLEDGE_CLI_UPDATE_REQUIRED', 'Index initialization requires CLI 0.26.39 or newer.', 'blocked');
    } else if (operation === 'refresh') {
      result = await refresh(args.initialize_only ? { initialize_only: true } : {}, signal);
    } else if (operation === 'published-search') {
      result = await search(args, signal, initializeSearch && supportsSearchInitialization(health.data.runtime_version));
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
      result = await runner.run(['library', operation], args, signal, timeouts.read_ms);
    }
    return result;
  }

  async function dispatch(operation, args, signal) {
    if (operation === 'prepare-update') return prepareUpdate(signal);
    if ((preparing || prepared || shuttingDown) && operation !== 'system-info') {
      return failure('KNOWLEDGE_MCP_UPDATING', 'Knowledge MCP is preparing for an update; retry after reconnecting.', 'blocked');
    }
    if (multi && operation === 'system-info') {
      return await checkRoot(config, null, signal) || ok({
        contract: CONTRACT, package_version: packageVersion, operations, profile: config.profile,
        knowledge_roots: multi, cache: store.summary(), timeouts: budgets,
        capabilities: { multi_root_supported: true, multi_root: true, published_reads: true,
          search_initialization: initializeSearch,
          generic_citations: true, read_cache: true, workflow_control: false, index_initialization: false }
      });
    }
    if (multi && active.size >= 16) return failure('KNOWLEDGE_MCP_BUSY', 'Too many concurrent requests. Retry.', 'blocked');
    let release;
    const completed = new Promise(resolve => { release = resolve; });
    if (operation !== 'system-info') active.add(completed);
    try {
      if (!multi) {
        const result = await execute(operation, args, signal, fixed);
        return fixedGrant ? await checkRoot(config, fixedGrant, signal) || result : result;
      }
      const { knowledge_root, ...business } = args;
      const grant = multi.find(r => r.knowledge_root === knowledge_root);
      if (!grant) return failure('KNOWLEDGE_ROOT_UNAUTHORIZED', 'Choose an authorized knowledge root.', 'blocked');
      const denied = await checkRoot(config, grant, signal);
      if (denied) return denied;
      const reader = await readerFor(grant);
      const result = await execute(operation, business, signal, reader);
      const changed = await checkRoot(config, grant, signal);
      if (changed) { reader.cache.invalidate(); return changed; }
      const { root_id } = grant;
      return { ...result, data: { ...result.data, knowledge_root, root_id,
        context: reader.context(result.data.view_revision ?? null) } };
    } finally { active.delete(completed); release(); }
  }

  for (const [operation, name, fields, description] of allDefinitions) {
    if (!allowed.has(operation)) continue;
    let visibleFields = operation === 'usage-sync' && config.profile !== 'host' ? usageFields : fields;
    if (mapGranted && operation === 'graph') visibleFields = { ...fields, scope: z.enum([...graphScopes, 'topics']).optional() };
    if (mapGranted && operation === 'cards') visibleFields = { ...fields, topic_filter: topicFilter.optional() };
    const schema = multi && operation !== 'system-info'
      ? { ...visibleFields, knowledge_root: z.enum(multi.map(r => r.knowledge_root)).describe('Choose one exact path from this enum. Keep the same root for follow-up reads.') } : visibleFields;
    const help = multi ? (operation === 'system-info' ? 'List all authorized knowledge_roots before querying. ' :
      'Choose one knowledge_root from this tool’s enum or knowledge_system_info. Query all authorized roots separately unless scoped. ') : '';
    let toolDescription = help + description;
    if (mapGranted && operation === 'graph') toolDescription += ' With topic_map capability, scope=topics reads the tag map for this revision.';
    if (mapGranted && operation === 'cards') toolDescription += ' With topic_map capability, topic_filter matches any or none of the supplied tags. Omit tag.';
    if (config.profile === 'model' && operation === 'published-search') {
      toolDescription = querySkill + help + queryScope + searchGuidance + (canQuery ? readAfterSearch : '');
      if (initializeSearch) toolDescription += '授权范围内已有知识卡但缺少索引时，首次搜索会按需建立本地派生索引。';
    } else if (config.profile === 'model' && ['published-read', 'published-read-path'].includes(operation)) {
      toolDescription = querySkill + help + description + ' ' + citationGuidance;
    } else if (operation === 'usage-sync' && config.profile !== 'host') {
      toolDescription = 'Flush pending adapter reads and return usage counts. Caller-supplied events are unavailable in this profile.';
    }
    server.registerTool(name, { description: toolDescription, inputSchema: z.strictObject(schema), outputSchema,
      annotations: { readOnlyHint: !(initializeSearch && operation === 'published-search') && !writers.has(operation) && !['source-resolve', 'source-extract', 'source-renew', 'source-release', 'refresh', 'usage-sync', 'usage-settings', 'usage-upload', 'environment-install', 'prepare-update'].includes(operation), destructiveHint: false, openWorldHint: operation === 'usage-upload' || operation === 'usage-settings' } }, async (args, ctx) => {
      return toolResponse(operation, await withinRequestBudget(operation, ctx.mcpReq.signal,
        signal => dispatch(operation, args, signal)));
    });
  }
  return server;
}
