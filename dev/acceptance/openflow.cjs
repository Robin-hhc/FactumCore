'use strict';
// Reusable acceptance driver. No role/auth/permission configuration, business CLI,
// workflow handoff, state repair, reindex or automatic retries are performed here.
// Usage: node dev/acceptance/openflow.cjs launch|attach|watch|native|index
//   --config /absolute/runtime.json --case CASE --entry direct|l2|query [--execute]
// attach also requires --conversation conv_ID and never starts model work.
// Optional --round NAME re-enters the same actual workspace after the base run;
// it has separate evidence and a new pre-execution freeze, not a fresh seed.
// launch is a dry run unless --execute is present. API launches are a repeated
// matrix seam, not evidence of clicking the real UI. End is not a quality verdict.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');

const hash = value => crypto.createHash('sha256').update(value).digest('hex');
const parseJson = bytes => JSON.parse(bytes.toString('utf8').replace(/^\uFEFF/, ''));
const read = file => parseJson(fs.readFileSync(file));
const now = () => new Date().toISOString();
const sensitiveKey = /^(?:api[_-]?key|apiSecret|secretKey|password|passwd|access[_-]?token|refresh[_-]?token|authToken|sessionToken|token|auth|authorization|cookie|credentials?|secret|privateKey)$/i;
function redacted(value) {
  if (Array.isArray(value)) return value.map(redacted);
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value)
    .map(([key, item]) => [key, sensitiveKey.test(key) ? '[REDACTED]' : redacted(item)]));
  return value;
}
function inside(root, file, equal = false) {
  const relative = path.relative(root, file);
  return (equal || relative !== '') && relative !== '..' && !relative.startsWith('..' + path.sep) && !path.isAbsolute(relative);
}
function noLinks(file) {
  let current = path.resolve(file);
  for (;;) {
    try {
      const stat = fs.lstatSync(current);
      if (stat.isSymbolicLink()) throw Error('Linked acceptance path is not supported: ' + current);
    } catch (error) { if (error.code !== 'ENOENT') throw error; }
    const parent = path.dirname(current);
    if (parent === current) return;
    current = parent;
  }
}
function save(file, value, exclusive = false) {
  noLinks(file);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const bytes = JSON.stringify(redacted(value), null, 2) + '\n';
  if (exclusive) fs.writeFileSync(file, bytes, { flag: 'wx' });
  else {
    const temporary = file + '.' + crypto.randomBytes(6).toString('hex') + '.tmp';
    fs.writeFileSync(temporary, bytes, { flag: 'wx' });
    fs.renameSync(temporary, file);
  }
  return file;
}
function loadConfig(file) {
  if (!path.isAbsolute(file || '')) throw Error('--config must be an absolute path');
  noLinks(file);
  const config = read(file);
  const keys = new Set(['schemaVersion', 'runRoot', 'reportRoot', 'baseUrl', 'runtimeHome', 'expectedAdapter', 'expectedModel', 'expectedCliVersion']);
  if (Object.keys(config).some(key => !keys.has(key)) || config.schemaVersion !== 1) throw Error('Unsupported runtime configuration');
  for (const key of ['runRoot', 'reportRoot', 'runtimeHome']) {
    if (!path.isAbsolute(config[key] || '')) throw Error(key + ' must be an absolute path');
    config[key] = path.resolve(config[key]);
    noLinks(config[key]);
  }
  if (inside(config.runRoot, config.reportRoot, true) || inside(config.reportRoot, config.runRoot, true)) {
    throw Error('Run and report roots must be separate');
  }
  const url = new URL(config.baseUrl);
  if (!['http:', 'https:'].includes(url.protocol) || !url.hostname
      || url.username || url.password || url.pathname !== '/' || url.search || url.hash) {
    throw Error('baseUrl must be an explicit HTTP origin without credentials or a path');
  }
  config.baseUrl = url.origin;
  if (config.expectedAdapter === undefined) config.expectedAdapter = 'dsh-cli';
  if (config.expectedAdapter === 'dsh-cli' && config.expectedModel === undefined) config.expectedModel = 'deepseek-flash';
  if (!['dsh-cli', 'codex-cli'].includes(config.expectedAdapter)) throw Error('Invalid expectedAdapter');
  for (const key of ['expectedModel', 'expectedCliVersion']) {
    if (config[key] !== undefined && (typeof config[key] !== 'string' || !config[key].trim())) throw Error('Invalid ' + key);
  }
  return config;
}
function context(config, caseId, entry, round = null) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(caseId || '')) throw Error('Expected a simple --case ID');
  if (!['direct', 'l2', 'query'].includes(entry)) throw Error('--entry must be direct, l2 or query');
  if (round !== null && !/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(round || '')) throw Error('Expected a simple --round name');
  const work = path.join(config.runRoot, 'cases', caseId, 'entries', entry, 'workspace');
  const baseOut = path.join(config.reportRoot, 'cases', caseId, 'entries', entry);
  const out = round === null ? baseOut : path.join(baseOut, 'rounds', round);
  for (const file of [work, out]) noLinks(file);
  return { config, caseId, entry, round, work, out, baseOut, library: path.join(work, 'library'), code: path.join(work, 'code'),
    prompt: path.join(config.reportRoot, 'cases', caseId, 'prompts', entry + '.json'),
    launchFile: path.join(out, 'observer', 'launch.json'),
    freezeFile: round === null ? path.join(config.reportRoot, 'freeze.json') : path.join(out, 'freeze.json') };
}
function conversationId(value) {
  if (!/^conv_[A-Za-z0-9_-]+$/.test(value || '')) throw Error('Expected an actual conversation ID');
  return value;
}
function frozenInputs(ctx, verifyWorkspace = true) {
  const freezeFile = ctx.freezeFile; noLinks(freezeFile);
  if (!fs.existsSync(freezeFile)) throw Error('Freeze the run before model execution or UI attachment');
  const freeze = read(freezeFile), frozenCase = freeze.cases?.[ctx.caseId], entry = frozenCase?.entries?.[ctx.entry];
  if (freeze.schemaVersion !== 1 || freeze.status !== 'FROZEN_BEFORE_MODEL_EXECUTION' || !entry) throw Error('Missing frozen case/entry');
  function verify(row, expected, label) {
    if (!row || !path.isAbsolute(row.path || '') || !/^[0-9a-f]{64}$/.test(row.sha256 || '')) throw Error('Invalid frozen ' + label);
    const file = path.resolve(row.path); noLinks(file);
    if ((expected && file !== expected) || hash(fs.readFileSync(file)) !== row.sha256) throw Error('Frozen ' + label + ' changed');
    return file;
  }
  if (!inside(ctx.config.reportRoot, path.resolve(frozenCase.oracle?.path || ''))) throw Error('Oracle must be outside model workspace in reportRoot');
  verify(frozenCase.oracle, null, 'oracle'); verify(entry.prompt, ctx.prompt, 'prompt');
  if (path.resolve(entry.workspaceRoot || '') !== ctx.work || !Array.isArray(entry.files) || !entry.files.length) throw Error('Invalid frozen workspace');
  if (verifyWorkspace) {
    const frozenPaths = new Set();
    for (const row of entry.files) {
      if (!path.isAbsolute(row.path || '') || !inside(ctx.work, path.resolve(row.path))
          || path.relative(ctx.work, row.path).split(path.sep).includes('.git')) throw Error('Frozen input escapes workspace');
      const file = verify(row, null, 'business input');
      if (frozenPaths.has(file)) throw Error('Duplicate frozen input');
      frozenPaths.add(file);
    }
    const current = [];
    function visit(directory) {
      noLinks(directory);
      for (const item of fs.readdirSync(directory, { withFileTypes: true })) {
        if (item.name === '.git') continue;
        const file = path.join(directory, item.name); noLinks(file);
        if (item.isDirectory()) visit(file);
        else if (item.isFile()) current.push(file);
        else throw Error('Unsupported business input: ' + file);
      }
    }
    visit(ctx.work);
    if (current.length !== frozenPaths.size || current.some(file => !frozenPaths.has(file))) throw Error('Workspace file set changed after freeze');
  }
  return { freezeFile, frozenAt: freeze.at, freezeSha256: hash(fs.readFileSync(freezeFile)), oracleSha256: frozenCase.oracle.sha256,
    promptSha256: entry.prompt.sha256, workspaceVerifiedBeforeLaunch: verifyWorkspace };
}
function clockValue(value) {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) return value;
  if (typeof value === 'string' && /T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value)) {
    const parsed = Date.parse(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  throw Error('Missing or ambiguous execution timestamp; pre-execution freeze is not proven');
}
function baseRoundEvidence(ctx) {
  const file = path.join(ctx.baseOut, 'observer', 'final.json'); noLinks(file);
  if (!fs.existsSync(file)) throw Error('Round requires a completed actual base entry first');
  const final = read(file);
  if (final.caseId !== ctx.caseId || final.entry !== ctx.entry || (final.round ?? null) !== null
      || path.resolve(final.knowledgeRoot || '') !== ctx.library
      || final.observation?.terminalNoActivity !== true || final.observation.active !== 0 || final.observation.unanswered !== 0) {
    throw Error('Base entry is not a complete terminal observation without active work or Ask');
  }
  conversationId(final.conversationId);
  return { file, final, sha256: hash(fs.readFileSync(file)) };
}
async function verifyRoundReady(ctx) {
  if (ctx.round === null) return undefined;
  const base = baseRoundEvidence(ctx), id = base.final.conversationId;
  const [invocations, asks, messages] = await Promise.all([allInvocations(ctx, id),
    api(ctx, '/api/conversations/' + id + '/openflow-ask-user').then(row => row.data), allMessages(ctx, id)]);
  const active = invocations.some(item => ['queued', 'running', 'waiting_user', 'waiting_input', 'waiting_permission'].includes(item.status));
  const unanswered = (asks.requests || []).some(item => !['answered', 'cancelled', 'expired'].includes(item.status));
  if (active || unanswered) throw Error('Base conversation has active work or unanswered Ask; do not enter another round');
  const beforeIds = base.final.conversation?.messages?.map(item => item.id);
  if (!Array.isArray(beforeIds) || messages.messages.length !== beforeIds.length
      || messages.messages.some(item => !beforeIds.includes(item.id))) throw Error('Base conversation changed after its terminal observation');
  if (ctx.entry !== 'query') {
    const workflow = (await api(ctx, '/api/conversations/' + id + '/workflow-runtime')).data;
    if (workflow.workflowRuntime?.flowState !== 'completed') throw Error('Base workflow is no longer completed');
  } else if (!invocations.length || invocations.some(item => item.status !== 'succeeded')) {
    throw Error('Base ordinary conversation is not completed');
  }
  return { at: now(), conversationId: id, observationFile: base.file, observationSha256: base.sha256,
    sameWorkspace: ctx.work, recreatedFromSeed: false, active: 0, unanswered: 0 };
}
async function api(ctx, route, body, scope = {}) {
  const method = body === undefined ? 'GET' : 'POST';
  const response = await fetch(ctx.config.baseUrl + route, { method,
    headers: { 'Content-Type': 'application/json', Origin: ctx.config.baseUrl, ...scope },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }), signal: AbortSignal.timeout(120000) });
  let data;
  try { data = await response.json(); } catch { throw Error(method + ' ' + route + ': response is not JSON'); }
  if (!response.ok || data.success === false) {
    const error = Error(method + ' ' + route + ' failed (HTTP ' + response.status + ')');
    error.status = response.status;
    error.response = redacted(data);
    throw error;
  }
  return { data, httpStatus: response.status };
}
function samePath(actual, expected) {
  return typeof actual === 'string' && path.isAbsolute(actual) && path.relative(expected, actual) === '';
}
async function projectFor(ctx, allowUnbound = false) {
  const { projects } = (await api(ctx, '/api/knowledge/projects')).data;
  if (!Array.isArray(projects)) throw Error('Missing project list; global binding cannot prove the selected library');
  const matches = projects.filter(p => samePath(p.workspacePath, ctx.code));
  if (!matches.length && allowUnbound) return null;
  const [p] = matches;
  if (matches.length !== 1 || !p.id || !Array.isArray(p.candidates)) throw Error('Expected exactly one project for the prepared workspace');
  if (Object.hasOwn(p, 'linkedIds')) {
    if (!Array.isArray(p.linkedIds) || new Set(p.linkedIds).size !== p.linkedIds.length
        || p.mainId !== (p.linkedIds.length === 1 ? p.linkedIds[0] : null)) throw Error('Malformed project associations');
    if (!p.linkedIds.length && allowUnbound) return p;
    const linked = p.candidates.filter(c => p.linkedIds.includes(c.id));
    const targets = linked.filter(c => samePath(c.knowledgeRoot, ctx.library));
    if (targets.length !== 1 || !p.mainRevision || linked.length !== p.linkedIds.length
        || !p.linkedIds.every(id => linked.filter(c => c.id === id && c.revision).length === 1)) {
      throw Error('Project has no unique grant for the prepared knowledge root');
    }
    return { ...p, targetId: targets[0].id, targetRevision: targets[0].revision };
  }
  if (p.mainId === null && allowUnbound) return p;
  const main = p.candidates.filter(c => c.id === p.mainId);
  if (!p.mainId || main.length !== 1 || !samePath(main[0].knowledgeRoot, ctx.library)) {
    throw Error('Project primary is absent or points to a different knowledge root');
  }
  return { ...p, targetId: p.mainId, targetRevision: p.mainRevision };
}
function projectHeaders(project) {
  return { 'X-OpenFlow-Project': project.id, 'X-OpenFlow-Library': project.targetId,
    ...(project.targetRevision && { 'X-OpenFlow-Main-Revision': project.targetRevision }) };
}
function identity(project) {
  return { projectId: project.id, libraryId: project.targetId,
    ...(project.linkedIds && { linkedIds: project.linkedIds, libraryRevision: project.targetRevision }) };
}
async function scopedBinding(ctx, scope, allowActivity = false, project) {
  const state = (await api(ctx, '/api/knowledge/binding/configuration', undefined, scope)).data;
  if (state.activity && !allowActivity) throw Error('Existing knowledge workflow activity; do not overlap');
  if (project?.linkedIds) {
    if (state.projectId !== project.id || !samePath(state.workspacePath, ctx.code)) throw Error('Wrong conversation project');
    if (scope['X-OpenFlow-Conversation-Id'] && project.linkedIds.length > 1) {
      if (state.libraries?.length !== project.linkedIds.length || !project.linkedIds.every(id => {
        const grant = project.candidates.find(c => c.id === id);
        return state.libraries.some(c => c.id === id && c.revision === grant.revision && samePath(c.knowledgeRoot, grant.knowledgeRoot));
      })) throw Error('Conversation has different linked libraries or grants');
      return state;
    }
    if (state.preview || state.libraryId !== project.targetId || state.mainRevision !== project.targetRevision) {
      throw Error('Wrong library or stale grant');
    }
  }
  if (!samePath(state.binding?.knowledgeRoot, ctx.library)) throw Error('Scoped binding points to a different knowledge root');
  return state;
}
function launchRecord(ctx) {
  noLinks(ctx.launchFile);
  const record = read(ctx.launchFile);
  conversationId(record.conversationId);
  if (record.caseId !== ctx.caseId || record.entry !== ctx.entry || record.baseUrl !== ctx.config.baseUrl
      || (record.round ?? null) !== ctx.round
      || path.resolve(record.knowledgeRoot || '') !== ctx.library || path.resolve(record.workspace || '') !== ctx.code) {
    throw Error('Launch record does not match this runtime/case/entry');
  }
  if (ctx.round !== null) {
    baseRoundEvidence(ctx);
    if (path.resolve(record.frozenInputs?.freezeFile || '') !== ctx.freezeFile) throw Error('Round launch must use its own frozen inputs');
  }
  return record;
}
async function launch(ctx, execute = false) {
  for (const file of [ctx.library, ctx.code, ctx.prompt]) {
    noLinks(file);
    if (!fs.existsSync(file)) throw Error('Prepared input is absent: ' + file);
  }
  const user = read(ctx.prompt);
  if (Object.keys(user).sort().join(',') !== 'content,name'
      || ![user.name, user.content].every(item => typeof item === 'string' && item.trim())) {
    throw Error('Prompt accepts only normal name/content');
  }
  const record = { at: now(), caseId: ctx.caseId, entry: ctx.entry, round: ctx.round, baseUrl: ctx.config.baseUrl,
    template: ctx.entry === 'query' ? null : (ctx.entry === 'direct' ? 'hs-knowledge-ingest' : 'hs-knowledge-lint'),
    knowledgeRoot: ctx.library, workspace: ctx.code, normalUserPayload: user,
    launchScope: 'Formal API repeated matrix, not real page-click acceptance', steps: [], dispatchAttempted: false, dispatched: false };
  if (!execute) return { ...record, status: 'prepared-only', normalUserPayload: {
    name: user.name, chars: user.content.length, sha256: hash(user.content) } };
  record.frozenInputs = frozenInputs(ctx);
  save(ctx.launchFile, record, true);
  try {
    record.roundBase = await verifyRoundReady(ctx); save(ctx.launchFile, record);
    async function createConversation() {
      const created = (await api(ctx, '/api/conversations', { name: user.name, workspacePath: ctx.code,
        aiMembers: ctx.entry === 'query' ? ['coder'] : ['coder', 'reviewer'], preferredResponders: ['coder'] })).data;
      record.conversationId = conversationId(created.conversation?.id);
      record.steps.push({ route: 'create-conversation', result: created }); save(ctx.launchFile, record);
      if (!samePath(created.conversation.workspacePath, ctx.code)) throw Error('Created conversation has a different workspace');
    }
    let project = await projectFor(ctx, true);
    if (!project) {
      // OpenFlow lists a fresh workspace only after a conversation exists.
      await createConversation();
      project = await projectFor(ctx, true);
      if (!project) throw Error('Created workspace is missing from the project list');
    }
    if (!project.targetId && project.linkedIds) {
      let candidate = project.candidates.find(c => samePath(c.knowledgeRoot, ctx.library));
      const change = async action => {
        await api(ctx, '/api/knowledge/projects', { projectId: project.id, expectedMain: null,
          expectedRevision: project.mainRevision ?? null, ...action });
        record.steps.push({ route: 'projects', action: action.action }); save(ctx.launchFile, record);
      };
      if (!candidate) {
        await change({ action: 'add', knowledgeRoot: ctx.library, alias: 'Acceptance', primary: false });
        const previous = project;
        project = await projectFor(ctx, true);
        if (project?.id !== previous.id || project?.linkedIds?.length !== 0
            || project.mainRevision !== previous.mainRevision) throw Error('Associations changed while adding candidate');
        candidate = project.candidates.find(c => samePath(c.knowledgeRoot, ctx.library));
      }
      if (!candidate?.id) throw Error('Missing candidate for the prepared library');
      await change({ action: 'associate', libraryIds: [candidate.id] });
      project = await projectFor(ctx);
    } else if (!project.targetId) {
      const candidate = project.candidates.find(c => samePath(c.knowledgeRoot, ctx.library));
      const action = candidate ? { action: 'select', libraryId: candidate.id }
        : { action: 'add', knowledgeRoot: ctx.library, alias: 'Acceptance', primary: true };
      await api(ctx, '/api/knowledge/projects', { projectId: project.id, expectedMain: null, ...action });
      record.steps.push({ route: 'projects', action: action.action }); save(ctx.launchFile, record);
      project = await projectFor(ctx);
    }
    const scope = projectHeaders(project);
    Object.assign(record, identity(project));
    // This blind driver never auto-selects a write destination on behalf of the user.
    if (record.template && project.linkedIds?.length > 1) throw Error('Use the page to select a workflow target, then attach');
    await scopedBinding(ctx, scope, false, project);
    const checked = (await api(ctx, '/api/knowledge/binding/check', { knowledgeRoot: ctx.library }, scope)).data;
    record.steps.push({ route: 'binding/check', result: checked }); save(ctx.launchFile, record);
    if (checked.status !== 'ready') throw Error('Knowledge root is not ready; no workflow started');
    if (!record.conversationId) await createConversation();
    const prefix = '/api/conversations/' + record.conversationId;
    await scopedBinding(ctx, { 'X-OpenFlow-Conversation-Id': record.conversationId }, false, project);
    if (record.template) {
      const bound = (await api(ctx, prefix + '/workflow-bindings', { templateId: record.template, startRuntime: false })).data;
      record.steps.push({ route: 'workflow-bindings', result: bound }); save(ctx.launchFile, record);
      if (bound.workflowRuntime || bound.dispatch) throw Error('Binding unexpectedly started workflow runtime');
      await scopedBinding(ctx, { 'X-OpenFlow-Conversation-Id': record.conversationId }, false, project);
    }
    record.dispatchAttempted = true; record.dispatched = null; save(ctx.launchFile, record);
    record.steps.push({ route: 'messages', result: (await api(ctx, prefix + '/messages', {
      content: user.content, clientMessageId: 'msg_client_' + crypto.randomBytes(16).toString('hex') })).data });
    record.dispatched = true; save(ctx.launchFile, record);
    return { conversationId: record.conversationId, template: record.template, output: ctx.launchFile, dispatched: true };
  } catch (error) {
    record.failure = { at: now(), message: error.message, response: error.response };
    save(ctx.launchFile, record);
    throw error;
  }
}
async function attach(ctx, suppliedId) {
  const id = conversationId(suppliedId), frozen = frozenInputs(ctx, false);
  if (fs.existsSync(ctx.launchFile)) throw Error('Preserve previous launch/attachment evidence');
  const roundBase = await verifyRoundReady(ctx);
  const [project, cr, messages, invocations] = await Promise.all([
    projectFor(ctx),
    api(ctx, '/api/conversations/' + id).then(row => row.data), allMessages(ctx, id), allInvocations(ctx, id) ]);
  if (cr.conversation?.id !== id || !samePath(cr.conversation.workspacePath, ctx.code)) throw Error('UI conversation/workspace does not match prepared case');
  await scopedBinding(ctx, { 'X-OpenFlow-Conversation-Id': id }, true, project);
  const user = read(ctx.prompt);
  const matching = messages.messages.filter(message => /^human_/.test(message.senderId || '') && message.content === user.content);
  if (!matching.length) throw Error('Frozen normal prompt was not observed in actual UI conversation messages');
  const frozenAt = clockValue(frozen.frozenAt);
  const normalPromptAt = Math.min(...matching.map(message => clockValue(message.timestamp)));
  if (!invocations.length) throw Error('No actual invocation timestamp; pre-execution freeze is not proven');
  const firstInvocationAt = Math.min(...invocations.map(item => {
    const times = [item.createdAt, item.startedAt].filter(value => value !== undefined && value !== null);
    if (!times.length) throw Error('Missing actual invocation timestamp; pre-execution freeze is not proven');
    return Math.min(...times.map(clockValue));
  }));
  if (frozenAt >= normalPromptAt || frozenAt >= firstInvocationAt) throw Error('Freeze must precede the actual human prompt and first invocation; post-execution freeze is blocked');
  const record = { at: now(), caseId: ctx.caseId, entry: ctx.entry, round: ctx.round, baseUrl: ctx.config.baseUrl,
    conversationId: id, ...identity(project),
    knowledgeRoot: ctx.library, workspace: ctx.code, normalUserPayload: user,
    frozenInputs: frozen, roundBase, dispatched: false, normalPromptObserved: true,
    preExecutionFreezeVerified: true, chronology: { frozenAt, normalPromptAt, firstInvocationAt },
    launchScope: 'User-supplied real UI conversation, read-only attachment; no workflow or message dispatched',
    blindScope: 'Exact normal human prompt observed. Other execution inputs and oracle exclusion still need independent review.' };
  save(ctx.launchFile, record, true);
  return { conversationId: id, output: ctx.launchFile, attached: true, dispatched: false };
}
async function allMessages(ctx, id) {
  const messages = new Map(), pages = [];
  let offset = 0, total = 0;
  for (let count = 0; count < 1000; count++) {
    const data = (await api(ctx, '/api/conversations/' + id + '/messages?limit=100&offset=' + offset)).data;
    const batch = data.messages;
    if (!Array.isArray(batch) || !Number.isInteger(data.messagesPage?.total) || data.messagesPage.total < 0) throw Error('Missing message pagination contract');
    pages.push(data.messagesPage); total = Math.max(total, data.messagesPage.total);
    const previous = messages.size;
    for (const message of batch) {
      if (typeof message.id !== 'string') throw Error('Message has no ID');
      messages.set(message.id, message);
    }
    offset += batch.length;
    if (messages.size >= total) return { messages: [...messages.values()], pagination: { pages, loaded: messages.size, total, completeAtObservation: true } };
    if (!batch.length || previous === messages.size) throw Error('Incomplete or repeated message page');
  }
  throw Error('Message pagination limit reached; evidence is incomplete');
}
async function allInvocations(ctx, id) {
  const first = (await api(ctx, '/api/invocations?convId=' + id + '&limit=100')).data;
  if (!Array.isArray(first.records)) throw Error('Missing invocation records');
  const totalPages = first.pagination?.totalPages;
  if (!Number.isInteger(totalPages) || totalPages < 0 || totalPages > 1000) throw Error('Invalid invocation pagination');
  const records = [...first.records];
  for (let page = 2; page <= totalPages; page++) {
    const next = (await api(ctx, '/api/invocations?convId=' + id + '&limit=100&page=' + page)).data;
    if (!Array.isArray(next.records) || !next.records.length) throw Error('Missing invocation page');
    records.push(...next.records);
  }
  if ((totalPages === 0 && records.length) || records.some(record => typeof record.id !== 'string')
      || new Set(records.map(record => record.id)).size !== records.length) throw Error('Invalid or repeated invocation page');
  for (const record of records) if ((record.convId || record.conversationId) && (record.convId || record.conversationId) !== id) throw Error('Invocation belongs to a different conversation');
  return records;
}
function toolBlocks(items, out = []) {
  for (const item of items || []) {
    if (item.type === 'tool') out.push(item);
    toolBlocks(item.children, out); toolBlocks(item.blocks, out);
  }
  return out;
}
function collectBuild(ctx) {
  const build = path.join(ctx.library, '.build'), rows = [];
  if (!fs.existsSync(build)) return rows;
  noLinks(build);
  function visit(directory) {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const file = path.join(directory, entry.name);
      if (entry.isSymbolicLink()) continue;
      if (entry.isDirectory()) {
        if (!['materials', '.cache', 'vendor', 'models'].includes(entry.name)) visit(file);
        continue;
      }
      if (!entry.isFile() || !/\.(json|md|ya?ml)$/i.test(entry.name)) continue;
      try {
        const before = fs.statSync(file);
        if (before.size > 8 * 1024 * 1024) {
          rows.push({ path: path.relative(ctx.library, file), observation: 'Larger than 8 MiB; not archived' }); continue;
        }
        const bytes = fs.readFileSync(file), after = fs.statSync(file);
        if (before.ino !== after.ino || before.size !== after.size || before.mtimeMs !== after.mtimeMs) {
          rows.push({ path: path.relative(ctx.library, file), observation: 'Changed while reading; wait for a later stable observation' }); continue;
        }
        const sha256 = hash(bytes);
        const archived = path.join(ctx.out, 'artifacts', sha256 + '-' + entry.name);
        noLinks(archived); fs.mkdirSync(path.dirname(archived), { recursive: true });
        try { fs.writeFileSync(archived, bytes, { flag: 'wx' }); }
        catch (error) { if (error.code !== 'EEXIST' || hash(fs.readFileSync(archived)) !== sha256) throw error; }
        rows.push({ path: path.relative(ctx.library, file).split(path.sep).join('/'), bytes: bytes.length, sha256, archived });
      } catch (error) { if (error.code !== 'ENOENT') throw error; }
    }
  }
  visit(build); return rows;
}
async function observe(ctx) {
  const launch = launchRecord(ctx), id = launch.conversationId;
  const [cr, messages, invocations, asks] = await Promise.all([
    api(ctx, '/api/conversations/' + id).then(row => row.data), allMessages(ctx, id), allInvocations(ctx, id),
    api(ctx, '/api/conversations/' + id + '/openflow-ask-user').then(row => row.data) ]);
  if (cr.conversation?.id !== id || !samePath(cr.conversation.workspacePath, ctx.code)) throw Error('Observed conversation/workspace changed');
  await scopedBinding(ctx, { 'X-OpenFlow-Conversation-Id': id }, true);
  let workflow;
  try { workflow = (await api(ctx, '/api/conversations/' + id + '/workflow-runtime')).data; }
  catch (error) { if (error.status !== 409) throw error; workflow = { workflowRuntime: null, unbound: true }; }
  const tools = [];
  for (const tool of messages.messages.flatMap(message => toolBlocks(message.blocks))) {
    let full;
    if (tool.resultRef) {
      const file = path.join(ctx.out, 'observer', 'tool-' + hash(tool.resultRef) + '.json');
      if (fs.existsSync(file)) full = read(file);
      else {
        try { full = (await api(ctx, '/api/conversations/' + id + '/tool-results/' + encodeURIComponent(tool.resultRef))).data; save(file, full, true); }
        catch (error) { full = { collectionError: error.message }; }
      }
    }
    let business;
    try { business = JSON.parse(full?.result || tool.resultPreview); } catch { /* not every tool returns business JSON */ }
    tools.push({ name: tool.mcpIdentity?.toolName || tool.toolName, server: tool.mcpIdentity?.serverName,
      arguments: tool.toolParams, status: tool.status, lifecycleStatus: tool.lifecycleStatus,
      resultRef: tool.resultRef, collectionError: full?.collectionError,
      businessStatus: business?.status, businessPhase: business?.phase, businessDiagnostics: business?.diagnostics,
      startedAt: tool.startedAt, endedAt: tool.endedAt, durationMs: tool.durationMs });
  }
  const runtime = workflow.workflowRuntime;
  const active = invocations.filter(item => ['queued', 'running', 'waiting_user', 'waiting_input', 'waiting_permission'].includes(item.status));
  const unanswered = (asks.requests || []).filter(item => !['answered', 'cancelled', 'expired'].includes(item.status));
  const result = { at: now(), baseUrl: ctx.config.baseUrl, caseId: ctx.caseId, entry: ctx.entry, round: ctx.round,
    conversationId: id, knowledgeRoot: ctx.library,
    conversation: { ...cr.conversation, messages: messages.messages, evidencePagination: messages.pagination },
    workflow, invocations, asks, tools, buildArtifacts: collectBuild(ctx), observation: {
      node: runtime?.currentNode, flowState: runtime?.flowState, active: active.length, unanswered: unanswered.length,
      failed: invocations.filter(item => item.status === 'failed').length,
      interrupted: invocations.filter(item => item.status === 'interrupted').length,
      queryReadyForCompletion: ctx.entry === 'query' && invocations.length > 0
        && invocations.every(item => item.status === 'succeeded') && active.length === 0 && unanswered.length === 0,
      terminalNoActivity: ctx.entry !== 'query' && runtime?.flowState === 'completed' && active.length === 0 && unanswered.length === 0,
      notBusinessPass: 'Completed workflow and successful HTTP/tool processes are not quality verdicts' } };
  const stamp = result.at.replace(/[:.]/g, '-') + '-' + crypto.randomBytes(3).toString('hex');
  save(path.join(ctx.out, 'observer', stamp + '.json'), result, true);
  save(path.join(ctx.out, 'observer', 'latest.json'), result);
  if (result.observation.terminalNoActivity) save(path.join(ctx.out, 'observer', 'final.json'), result);
  return result;
}
function codexSessions(ctx, id, diagnostics) {
  const runtime = path.join(ctx.config.runtimeHome, 'runtime', 'codex'), sessions = [];
  if (fs.existsSync(runtime)) {
    noLinks(runtime);
    for (const entry of fs.readdirSync(runtime, { withFileTypes: true })) {
      if (!entry.isDirectory() || !entry.name.startsWith(id + '_')) continue;
      const start = path.join(runtime, entry.name, 'sessions');
      if (!fs.existsSync(start)) continue;
      noLinks(start);
      function visit(directory) {
        for (const item of fs.readdirSync(directory, { withFileTypes: true })) {
          const file = path.join(directory, item.name);
          if (item.isSymbolicLink()) continue;
          if (item.isDirectory()) { visit(file); continue; }
          if (!item.isFile() || !item.name.endsWith('.jsonl')) continue;
          const bytes = fs.readFileSync(file), rows = [];
          for (const line of bytes.toString('utf8').split('\n').filter(Boolean)) {
            try { rows.push(JSON.parse(line)); } catch { diagnostics.push({ file, issue: 'Unparseable native JSONL row' }); }
          }
          const meta = rows.find(row => row.type === 'session_meta')?.payload;
          const turns = rows.filter(row => row.type === 'turn_context').map(row => ({ timestamp: row.timestamp,
            model: row.payload?.model, cwd: row.payload?.cwd,
            approvalPolicy: row.payload?.approval_policy, sandboxPolicy: row.payload?.sandbox_policy }));
          sessions.push({ file, sha256: hash(bytes), bytes: bytes.length, roleDirectory: entry.name,
            sessionId: meta?.id, cliVersion: meta?.cli_version, source: meta?.source, provider: meta?.model_provider, turns });
        }
      }
      visit(start);
    }
  }
  return sessions;
}
const invocationRole = item => item.aiId || item.role || item.roleId || item.agentId;
function dshCalls(ctx, id, final, diagnostics) {
  if (!final || final.caseId !== ctx.caseId || final.entry !== ctx.entry || (final.round ?? null) !== ctx.round
      || final.baseUrl !== ctx.config.baseUrl || final.conversation?.id !== id || !samePath(final.conversation.workspacePath, ctx.code)
      || final.conversation.evidencePagination?.completeAtObservation !== true || final.observation?.terminalNoActivity !== true
      || final.observation.active !== 0 || final.observation.unanswered !== 0
      || !Array.isArray(final.invocations) || !Array.isArray(final.tools)) {
    diagnostics.push({ issue: 'DSH evidence requires a complete terminal observation for this entry and conversation' });
    return [];
  }
  // OpenFlow records one line per adapter attempt. Only inspect UTC dates covered
  // by the observed invocations, and never archive the shared log or DSH home.
  const targets = new Map(), calls = [];
  for (const item of final.invocations) {
    const role = invocationRole(item);
    if (role && !['coder', 'reviewer'].includes(role)) continue;
    let start, end;
    try {
      start = clockValue(item.startedAt ?? item.createdAt);
      end = clockValue(item.finishedAt);
    } catch {
      diagnostics.push({ issue: 'Missing or ambiguous invocation timestamps' });
      continue;
    }
    if (!role || (item.convId || item.conversationId) !== id || item.status !== 'succeeded'
        || typeof item.id !== 'string' || !item.id || targets.has(item.id) || start > end) {
      diagnostics.push({ issue: 'Expected a unique successful role invocation with conversation and timestamps' });
      continue;
    }
    targets.set(item.id, { role, start, end, matches: 0,
      from: new Date(start).toISOString().slice(0, 10), until: new Date(end).toISOString().slice(0, 10) });
  }
  const logs = path.join(ctx.config.runtimeHome, 'logs');
  noLinks(logs);
  const windows = [...targets.values()];
  const names = windows.length && fs.existsSync(logs) ? fs.readdirSync(logs) : [];
  for (const name of names) {
    const date = /^agent-performance-(\d{4}-\d\d-\d\d)\.jsonl$/.exec(name)?.[1];
    if (!date || !windows.some(item => item.from <= date && date <= item.until)) continue;
    const file = path.join(logs, name); noLinks(file);
    if (!fs.statSync(file).isFile()) continue;
    for (const line of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
      let row;
      try { row = JSON.parse(line); } catch { continue; }
      const target = targets.get(row?.invocationId);
      if (!target || row.status !== 'ok' || row.scope !== 'response') continue;
      const time = Date.parse(row.time), marks = [row.spawnMs, row.initMs, row.firstMs, row.elapsedMs];
      if (row.adapter !== 'dsh-cli' || row.provider !== 'deepseek' || typeof row.model !== 'string' || !/^[\w.\/-]+$/.test(row.model)
          || typeof row.time !== 'string' || !row.time.startsWith(date + 'T') || !row.time.endsWith('Z')
          || row.multipleChildren || !['thinking', 'content', 'tool_start'].includes(row.firstKind)
          || !marks.every((mark, i) => Number.isSafeInteger(mark) && mark >= (i ? marks[i - 1] : 0))
          || !(target.start <= time && time + row.elapsedMs <= target.end)) {
        diagnostics.push({ issue: 'Unexpected adapter or incomplete DSH timing evidence for this invocation' });
        continue;
      }
      target.matches++;
      calls.push({ file: name, rowSha256: hash(line), role: target.role, invocationId: row.invocationId,
        adapter: row.adapter, provider: row.provider, requestedModel: row.model, time: row.time, status: row.status,
        spawnMs: row.spawnMs, initMs: row.initMs, firstMs: row.firstMs, firstKind: row.firstKind, elapsedMs: row.elapsedMs });
    }
  }
  if (!windows.length || windows.some(item => item.matches !== 1)) {
    diagnostics.push({ issue: 'Missing or ambiguous successful DSH attempt for an observed role invocation' });
  }
  return calls;
}
function native(ctx) {
  const id = launchRecord(ctx).conversationId, expectedAdapter = ctx.config.expectedAdapter ?? 'dsh-cli';
  const diagnostics = [], isDsh = expectedAdapter === 'dsh-cli';
  let reviewerRequired = ctx.entry !== 'query';
  let reviewerRequirementBasis = ctx.entry === 'query' ? 'Ordinary query; no separate workflow reviewer'
    : 'No complete terminal observation; conservatively require reviewer';
  let roleObservationFile, final, observationSha256;
  if (ctx.entry !== 'query' || isDsh) {
    const observations = [];
    for (const name of ['final.json', 'latest.json']) {
      const file = path.join(ctx.out, 'observer', name);
      if (!fs.existsSync(file)) continue;
      noLinks(file);
      const bytes = fs.readFileSync(file), observation = parseJson(bytes);
      if (observation.conversationId !== id || path.resolve(observation.knowledgeRoot || '') !== ctx.library) {
        diagnostics.push({ file, issue: 'Observation does not belong to this conversation/root' }); continue;
      }
      observations.push({ file, observation, sha256: isDsh ? hash(bytes) : undefined });
    }
    // A later watch may have seen another turn or a pending Ask after the
    // previous final. The observer writes the same snapshot to both at End.
    if (isDsh) {
      if (observations.length === 2 && observations[0].sha256 === observations[1].sha256) {
        observationSha256 = observations[0].sha256;
      } else {
        diagnostics.push({ issue: 'Latest DSH observation is missing or no longer matches the final observation' });
      }
    }
    observations.sort((a, b) => Date.parse(b.observation.at) - Date.parse(a.observation.at));
    const observed = observations[0];
    final = observed?.observation;
    roleObservationFile = observed?.file;
    if (observed && ctx.entry !== 'query') {
      const complete = final.observation?.terminalNoActivity === true
        && final.conversation?.evidencePagination?.completeAtObservation === true
        && Array.isArray(final.invocations) && Array.isArray(final.tools);
      const reviewerInvocation = (final.invocations || []).some(item => invocationRole(item) === 'reviewer');
      const reviewOrPublish = (final.tools || []).some(tool => {
        const args = tool.arguments?.arguments || tool.arguments || {};
        const name = tool.name || tool.arguments?.toolName || '';
        const command = args.command || args.cmd || '';
        return (name === 'workflow_handoff' && args.exitId === 'passed')
          || (tool.businessStatus === 'ok' && tool.businessPhase === 'passed'
            && (name === 'knowledge_ingest_check' || /\bingest\s+check\b/.test(command)))
          || (tool.businessStatus === 'ok' && tool.businessPhase === 'completed'
            && (name === 'knowledge_ingest_commit' || /\bingest\s+commit\b/.test(command)));
      });
      if (reviewerInvocation || reviewOrPublish) {
        reviewerRequired = true;
        reviewerRequirementBasis = reviewerInvocation ? 'Actual reviewer invocation observed' : 'Actual P4 pass or ingest publish observed';
      } else if (complete) {
        reviewerRequired = false;
        reviewerRequirementBasis = 'Complete terminal observation without reviewer, P4 pass or ingest publish; no fabricated reviewer required';
      }
    }
  }
  const sessions = isDsh ? [] : codexSessions(ctx, id, diagnostics);
  const calls = isDsh ? dshCalls(ctx, id, final, diagnostics) : [];
  const observedRole = role => isDsh ? calls.some(call => call.role === role)
    : sessions.some(session => session.roleDirectory === id + '_' + role);
  const reviewerObserved = observedRole('reviewer');
  const roles = (reviewerRequired ? ['coder', 'reviewer'] : ['coder'])
    .map(role => ({ role, observed: observedRole(role) }));
  const actualTurnsObserved = isDsh ? calls.length > 0
    : sessions.length > 0 && sessions.every(session => session.turns.length > 0 && session.turns.every(turn => typeof turn.model === 'string'));
  const actualCliObserved = sessions.length > 0 && sessions.every(session => typeof session.cliVersion === 'string' && !!session.cliVersion);
  const models = isDsh ? calls.map(call => call.requestedModel) : sessions.flatMap(session => session.turns.map(turn => turn.model));
  const result = { at: now(), conversationId: id, expectedAdapter, expectedModel: ctx.config.expectedModel,
    expectedCliVersion: ctx.config.expectedCliVersion, sessions, diagnostics, roles,
    reviewerRequired, reviewerObserved, reviewerRequirementBasis, roleObservationFile,
    actualTurnsObserved, actualCliObserved, ...(isDsh && { calls, observationSha256 }),
    modelVerified: ctx.config.expectedModel ? actualTurnsObserved && models.every(model => model === ctx.config.expectedModel) : null,
    cliVersionVerified: ctx.config.expectedCliVersion ? sessions.length > 0 && sessions.every(session => session.cliVersion === ctx.config.expectedCliVersion) : null,
    scope: isDsh ? 'OpenFlow successful DSH attempts matched by invocation and time. Model is the worker request. No provider confirmation, CLI version or native session ID.'
      : 'Metadata allowlist only from this conversation runtime directories; no auth files, raw session copy or global log scan' };
  result.provenanceVerified = actualTurnsObserved && (isDsh || actualCliObserved) && roles.every(role => role.observed) && diagnostics.length === 0
    && result.modelVerified !== false && result.cliVersionVerified !== false;
  save(path.join(ctx.out, 'native', 'provenance.json'), result);
  return result;
}
async function watch(ctx, { minutes = 30, pollMs = 3000, onObservation = () => {} } = {}) {
  if (!Number.isFinite(minutes) || minutes <= 0 || minutes > 720 || !Number.isFinite(pollMs) || pollMs < 1 || pollMs > 60000) throw Error('Invalid watch duration or polling interval');
  const end = Date.now() + minutes * 60000;
  let querySignature, stableQueryObservations = 0;
  while (Date.now() < end) {
    const result = await observe(ctx);
    if (ctx.entry === 'query') {
      const signature = hash(JSON.stringify({ messages: result.conversation.messages,
        invocations: result.invocations, unanswered: result.observation.unanswered }));
      stableQueryObservations = result.observation.queryReadyForCompletion ? (signature === querySignature ? stableQueryObservations + 1 : 1) : 0;
      querySignature = signature; result.observation.queryStableObservations = stableQueryObservations;
      if (stableQueryObservations >= 2) {
        result.observation.terminalNoActivity = true;
        result.observation.terminationBasis = 'Two stable complete observations of succeeded ordinary-conversation invocations; not a workflow or semantic pass';
        save(path.join(ctx.out, 'observer', 'latest.json'), result);
        save(path.join(ctx.out, 'observer', 'final.json'), result);
      }
    }
    onObservation(result);
    if (result.observation.terminalNoActivity) return { observation: result.observation, native: native(ctx) };
    await new Promise(resolve => setTimeout(resolve, Math.min(pollMs, Math.max(1, end - Date.now()))));
  }
  const record = { at: now(), status: 'observation-timeout', workflowStopped: false, workflowRetried: false,
    message: 'Observation timed out; actual workflow and evidence were preserved. No business action was taken.' };
  save(path.join(ctx.out, 'observer', 'timeout.json'), record);
  throw Error(record.message);
}
function formalLinks(cards) {
  const links = new Map(cards.map(card => [card.id, {
    title: Array.from(card.title).slice(0, 160).join(''), card_ref: new Set(), backlinks: new Set()
  }]));
  for (const card of cards) {
    const refs = card.card_ref !== undefined ? card.card_ref : card.metadata?.card_ref;
    if (refs === undefined) continue;
    if (!Array.isArray(refs)) throw Error('Invalid formal card_ref for ' + card.id);
    const outgoing = links.get(card.id).card_ref;
    for (const ref of refs) {
      const target = ref?.card_id;
      if (!links.has(target) || target === card.id || outgoing.has(target) || Object.keys(ref).length !== 1) {
        throw Error('Invalid formal card_ref for ' + card.id);
      }
      outgoing.add(target);
      links.get(target).backlinks.add(card.id);
    }
  }
  // A current collector may emit [] for every legacy card in a baseline run.
  return cards.some(card => links.get(card.id).card_ref.size) ? links : null;
}
async function checkLinks(operation, links, id, detail, revision) {
  const pending = new Set();
  for (const field of ['card_ref', 'backlinks']) {
    const expected = links.get(id)[field], actual = detail[field];
    if (!Array.isArray(actual) || actual.length !== Math.min(32, expected.size)
        || detail[field + '_total'] !== expected.size || detail[field + '_truncated'] !== (actual.length < expected.size)
        || new Set(actual.map(row => row.card_id)).size !== actual.length
        || actual.some(row => !expected.has(row.card_id) || row.title !== links.get(row.card_id).title)) {
      throw Error('Published ' + field + ' mismatch for ' + id);
    }
    for (const other of expected) pending.add(field === 'card_ref' ? id + '/' + other : other + '/' + id);
  }
  const count = pending.size, cursors = new Set();
  let cursor;
  do {
    const { data } = await operation('graph', { scope: 'neighbors', node_id: 'card/' + id,
      kinds: ['card'], limit: 50, view_revision: revision, ...(cursor ? { cursor } : {}) });
    if (data.view_revision !== revision || !Array.isArray(data.edges)) throw Error('Invalid or stale graph for ' + id);
    for (const edge of data.edges) {
      if (edge.kind !== 'card_ref') continue;
      if (!edge.source?.startsWith('card/') || !edge.target?.startsWith('card/')
          || !pending.delete(edge.source.slice(5) + '/' + edge.target.slice(5))) throw Error('Unexpected card_ref edge for ' + id);
    }
    cursor = data.next_cursor;
    if (cursor === null) break;
    if (!data.edges.length || typeof cursor !== 'string' || !cursor || cursors.has(cursor) || cursors.size >= 999) {
      throw Error('Invalid or repeated graph cursor');
    }
    cursors.add(cursor);
  } while (cursor);
  if (pending.size) throw Error('Missing card_ref edge for ' + id);
  return { cardRefs: detail.card_ref_total, backlinks: detail.backlinks_total, graphEdges: count };
}
async function index(ctx) {
  const file = path.join(ctx.out, 'after', 'snapshot.json'); noLinks(file);
  const snapshot = read(file), output = path.join(ctx.out, 'index', 'published.json');
  if (path.resolve(snapshot.knowledge_root || '') !== ctx.library || !Array.isArray(snapshot.cards)) throw Error('Snapshot belongs to a different knowledge root or is invalid');
  if (snapshot.cards.some(card => typeof card.id !== 'string' || typeof card.body !== 'string' || typeof card.title !== 'string')
      || new Set(snapshot.cards.map(card => card.id)).size !== snapshot.cards.length) throw Error('Snapshot has invalid or duplicate card identities');
  const report = { at: now(), baseUrl: ctx.config.baseUrl, snapshotFile: file, operations: [], checks: [],
    scope: 'Read-only project overview/cards/read/search and declared card relations; no refresh or reindex' };
  save(output, { ...report, status: 'started' }, true);
  let scope;
  async function operation(name, args = {}) {
    const start = performance.now();
    try {
      const response = await api(ctx, '/api/knowledge/operation', { operation: name, args }, scope);
      const result = response.data;
      report.operations.push({ name, args, httpStatus: response.httpStatus, durationMs: performance.now() - start, result });
      if (!result.data || typeof result.data !== 'object' || result.status !== 'ok') throw Error(name + ' returned no successful business data');
      return result;
    } catch (error) {
      if (!report.operations.some(row => row.name === name && row.args === args)) report.operations.push({ name, args, httpStatus: error.status, failure: error.message, result: error.response });
      throw error;
    }
  }
  try {
    const links = formalLinks(snapshot.cards);
    const project = await projectFor(ctx);
    scope = projectHeaders(project);
    Object.assign(report, identity(project));
    report.binding = await scopedBinding(ctx, scope, false, project);
    if (fs.existsSync(ctx.launchFile)) {
      const launch = launchRecord(ctx);
      if (launch.projectId && (launch.projectId !== project.id || launch.libraryId !== project.targetId
          || launch.libraryRevision && launch.libraryRevision !== project.targetRevision)) {
        throw Error('Project primary changed since launch');
      }
      await scopedBinding(ctx, { 'X-OpenFlow-Conversation-Id': launch.conversationId }, false, project);
    }
    const overview = await operation('overview');
    const listedIds = [], cursors = new Set();
    let cursor, revision = overview.data.view_revision;
    for (let page = 0; page < 1000; page++) {
      const listed = await operation('cards', { limit: 100, ...(cursor ? { cursor } : {}), ...(revision ? { view_revision: revision } : {}) });
      if (!Array.isArray(listed.data.items) || !Object.hasOwn(listed.data, 'next_cursor')) throw Error('Missing cards pagination contract');
      if (revision && listed.data.view_revision !== revision) throw Error('Published revision changed during cards pagination');
      revision = listed.data.view_revision;
      if (typeof revision !== 'string' || !revision) throw Error('Cards result has no publication revision');
      for (const item of listed.data.items) {
        if (typeof item.id !== 'string' || listedIds.includes(item.id)) throw Error('Invalid or repeated published card ID');
        listedIds.push(item.id);
      }
      cursor = listed.data.next_cursor;
      if (cursor === null) break;
      if (typeof cursor !== 'string' || !cursor || cursors.has(cursor) || !listed.data.items.length) throw Error('Invalid or repeated cards cursor');
      cursors.add(cursor);
      if (page === 999) throw Error('Cards pagination limit reached');
    }
    report.listedCardIds = listedIds;
    report.cardSetMatchesFormal = listedIds.length === snapshot.cards.length && snapshot.cards.every(card => listedIds.includes(card.id));
    if (!report.cardSetMatchesFormal) throw Error('Published card set does not match the formal snapshot');
    for (const card of snapshot.cards) {
      const readResult = await operation('published-read', { card_id: card.id, view_revision: revision });
      if (readResult.data.view_revision !== revision) throw Error('Read result has a different publication revision');
      const check = { id: card.id, correctReadId: readResult.data.card_id === card.id,
        bodyMatchesFormal: readResult.data.body?.trim() === card.body.trim() };
      report.checks.push(check);
      if (links) check.links = await checkLinks(operation, links, card.id, readResult.data, revision);
      if ((card.lifecycle ?? card.metadata?.lifecycle) === 'deprecated') check.titleSearch = 'not-run-deprecated';
      else {
        const search = await operation('published-search', { query: card.title, top_k: 20, view_revision: revision });
        if (search.data.view_revision !== revision) throw Error('Search result has a different publication revision');
        if (!Array.isArray(search.data.matches)) throw Error('published-search has no matches array');
        check.foundByOwnTitle = search.data.matches.some(hit => (hit.card_id || hit.id) === card.id);
      }
    }
    const latest = await projectFor(ctx);
    if (latest.id !== project.id || latest.targetId !== project.targetId
        || latest.targetRevision !== project.targetRevision) throw Error('Project library changed during inspection');
    report.indexChecksPassed = report.checks.length === snapshot.cards.length
      && report.checks.every(check => check.correctReadId && check.bodyMatchesFormal && check.foundByOwnTitle !== false);
    if (!report.indexChecksPassed) throw Error('Published view does not match formal cards');
    report.status = 'passed'; return report;
  } catch (error) { report.status = 'failed'; report.failure = error.message; throw error; }
  finally { save(output, report); }
}
function argumentsOf(values) {
  const result = {};
  const allowed = new Set(['--config', '--case', '--entry', '--round', '--execute', '--minutes', '--poll-ms', '--conversation']);
  while (values.length) {
    const name = values.shift();
    if (!allowed.has(name) || Object.hasOwn(result, name)) throw Error('Unknown or duplicate argument: ' + name);
    if (name === '--execute') result[name] = true;
    else {
      const value = values.shift();
      if (!value || value.startsWith('--')) throw Error('Missing value for ' + name);
      result[name] = value;
    }
  }
  return result;
}
async function main(values = process.argv.slice(2)) {
  const command = values.shift();
  if (!command || command === '--help') {
    console.log('openflow.cjs launch|attach|watch|native|index --config ABS --case ID --entry direct|l2|query [--round NAME]\nlaunch [--execute] (default: dry run); attach --conversation conv_ID; watch [--minutes 30] [--poll-ms 3000]\nA round reuses the completed actual base workspace with separate evidence/freeze. No role/auth configuration or business CLI. First UI paths must be separately verified.'); return;
  }
  if (!['launch', 'attach', 'watch', 'native', 'index'].includes(command)) throw Error('Unknown command');
  const args = argumentsOf(values), ctx = context(loadConfig(args['--config']), args['--case'], args['--entry'], args['--round'] ?? null);
  if (args['--execute'] && command !== 'launch') throw Error('--execute applies only to launch');
  if ((args['--minutes'] || args['--poll-ms']) && command !== 'watch') throw Error('Watch timing flags apply only to watch');
  if (args['--conversation'] && command !== 'attach') throw Error('--conversation applies only to attach');
  // Publish our reader marker before checking the Python writer lock. Separate
  // watches can run together, but neither report nor finish can race the driver.
  const marker = path.join(ctx.config.reportRoot, '.openflow-' + process.pid + '-' + crypto.randomUUID() + '.lock');
  fs.writeFileSync(marker, String(process.pid), { flag: 'wx', mode: 0o600 });
  try {
    if (fs.existsSync(path.join(ctx.config.reportRoot, '.lab.lock'))) throw Error('Acceptance run is locked');
    if (!fs.existsSync(ctx.work)) throw Error('Acceptance workspace is missing or already released');
    return await runCommand(ctx, command, args);
  } finally {
    fs.unlinkSync(marker);
  }
}
async function runCommand(ctx, command, args) {
  if (command === 'launch') console.log(JSON.stringify(await launch(ctx, !!args['--execute'])));
  if (command === 'attach') console.log(JSON.stringify(await attach(ctx, args['--conversation'])));
  if (command === 'watch') {
    const result = await watch(ctx, { minutes: Number(args['--minutes'] ?? 30), pollMs: Number(args['--poll-ms'] ?? 3000),
      onObservation: row => console.log(JSON.stringify({ at: row.at, conversationId: row.conversationId, ...row.observation,
        messages: row.conversation.evidencePagination.loaded, invocations: row.invocations.length, tools: row.tools.length })) });
    console.log(JSON.stringify({ completedNaturally: true, provenanceVerified: result.native.provenanceVerified }));
    if (!result.native.provenanceVerified) process.exitCode = 1;
  }
  if (command === 'native') {
    const result = native(ctx);
    console.log(JSON.stringify({ provenanceVerified: result.provenanceVerified, expectedAdapter: result.expectedAdapter,
      sessions: result.sessions.length, calls: result.calls?.length, cliVersionVerified: result.cliVersionVerified }));
    if (!result.provenanceVerified) process.exitCode = 1;
  }
  if (command === 'index') {
    const result = await index(ctx); console.log(JSON.stringify({ indexChecksPassed: result.indexChecksPassed, operations: result.operations.length }));
  }
}
if (require.main === module) main().catch(error => { console.error(error.message); process.exitCode = 1; });
module.exports = { loadConfig, context, frozenInputs, launch, attach, observe, watch, native, index, collectBuild, allMessages, allInvocations, verifyRoundReady, main };
