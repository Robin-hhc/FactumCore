'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');
const driver = require('./openflow.cjs');

const hash = value => crypto.createHash('sha256').update(value).digest('hex');
function write(file, content) { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, content); }
function json(file, data) { write(file, JSON.stringify(data)); }
function read(file) { return JSON.parse(fs.readFileSync(file, 'utf8')); }
function fixture(t, entry = 'direct') {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'factum-acceptance-host-'));
  t.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const config = { schemaVersion: 1, runRoot: path.join(temporary, 'run'), reportRoot: path.join(temporary, 'report'),
    runtimeHome: path.join(temporary, 'host'), baseUrl: 'http://127.0.0.1:1',
    expectedAdapter: 'codex-cli', expectedModel: 'test-model', expectedCliVersion: 'test-cli' };
  const ctx = driver.context(config, 'scope-split', entry);
  write(path.join(ctx.library, 'docs-raw', 'input.md'), '# Source\nFact');
  write(path.join(ctx.library, '.build', 'README.md'), 'Template');
  write(path.join(ctx.code, 'sample.c'), 'int number = 1;');
  json(ctx.prompt, { name: 'Normal request', content: 'Process docs-raw/input.md.' });
  const configFile = path.join(temporary, 'runtime.json'); json(configFile, config);
  const freeze = (target = ctx) => {
    const files = [];
    function visit(directory) { for (const item of fs.readdirSync(directory, { withFileTypes: true })) {
      if (item.name === '.git') continue;
      const file = path.join(directory, item.name);
      if (item.isDirectory()) visit(file); else files.push({ path: file, sha256: hash(fs.readFileSync(file)) });
    } }
    visit(target.work);
    const oracle = path.join(config.reportRoot, 'cases', ctx.caseId, 'oracle.json'); json(oracle, { role: 'independent evaluator only' });
    json(target.freezeFile, { schemaVersion: 1, at: '2026-01-01T00:00:00.000Z', status: 'FROZEN_BEFORE_MODEL_EXECUTION',
      cases: { [ctx.caseId]: { oracle: { path: oracle, sha256: hash(fs.readFileSync(oracle)) }, entries: {
        [entry]: { workspaceRoot: target.work, files, prompt: { path: target.prompt, sha256: hash(fs.readFileSync(target.prompt)) } } } } } });
  };
  const id = 'conv_fixture_1';
  const launched = () => json(ctx.launchFile, { caseId: ctx.caseId, entry, baseUrl: config.baseUrl,
    conversationId: id, knowledgeRoot: ctx.library, workspace: ctx.code, dispatched: true });
  const native = (roles = entry === 'query' ? ['coder'] : ['coder', 'reviewer'], actualId = id) => {
    for (const role of roles) write(path.join(config.runtimeHome, 'runtime', 'codex', actualId + '_' + role, 'sessions', 'session.jsonl'),
      JSON.stringify({ type: 'session_meta', payload: { id: role, cli_version: 'test-cli', source: 'cli', model_provider: 'test', apiKey: 'DO_NOT_COPY' } }) + '\n'
      + JSON.stringify({ type: 'turn_context', timestamp: '2026-01-01', payload: { model: 'test-model', cwd: ctx.code, apiKey: 'DO_NOT_COPY' } }) + '\n'
      + JSON.stringify({ type: 'response_item', payload: { text: 'PRIVATE_SESSION_BODY' } }));
  };
  const project = { id: 'p', workspacePath: ctx.code, mainId: 'l', candidates: [{ id: 'l', knowledgeRoot: ctx.library }] };
  return { temporary, config, configFile, ctx, freeze, id, launched, native, project, projects: [project] };
}
async function server(t, f, handler) {
  const calls = [];
  const instance = http.createServer(async (request, response) => {
    let bytes = '';
    for await (const chunk of request) bytes += chunk;
    const call = { method: request.method, url: new URL(request.url, 'http://localhost'), headers: request.headers,
      body: bytes ? JSON.parse(bytes) : undefined };
    calls.push(call);
    try {
      const result = call.method === 'GET' && call.url.pathname === '/api/knowledge/projects'
        ? { projects: f.projects } : await handler(call, calls);
      response.writeHead(result?.httpStatus || 200, { 'content-type': 'application/json' });
      response.end(JSON.stringify(Object.hasOwn(result || {}, 'httpStatus') ? result.data : (result ?? { success: true })));
    } catch (error) { response.writeHead(500, { 'content-type': 'application/json' }); response.end(JSON.stringify({ success: false, message: error.message })); }
  });
  await new Promise(resolve => instance.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise(resolve => { instance.closeAllConnections(); instance.close(resolve); }));
  f.config.baseUrl = 'http://127.0.0.1:' + instance.address().port;
  json(f.configFile, f.config);
  return calls;
}
function observationApi(f, call, options = {}) {
  const route = call.url.pathname;
  if (route === '/api/knowledge/binding/configuration') return { binding: { knowledgeRoot: f.ctx.library }, activity: null };
  if (route === '/api/conversations/' + f.id) return { conversation: { id: f.id, workspacePath: f.ctx.code } };
  if (route.endsWith('/workflow-runtime')) return options.query ? { httpStatus: 409, data: { success: false } }
    : { workflowRuntime: { currentNode: options.completed === false ? 'view' : '__end__', flowState: options.completed === false ? 'active' : 'completed' } };
  if (route.endsWith('/messages')) return { messages: options.messages || [{ id: 'm1', senderId: 'human_test', content: 'Process docs-raw/input.md.', timestamp: Date.parse('2026-01-01T00:00:01.000Z') }], messagesPage: { total: options.messages?.length || 1 } };
  if (route === '/api/invocations') return { records: options.invocations || [{ id: 'i1', convId: f.id, status: 'succeeded', createdAt: '2026-01-01T00:00:02.000Z' }], pagination: { totalPages: 1 } };
  if (route.endsWith('/openflow-ask-user')) return { requests: options.asks || [] };
  throw Error('Unexpected route: ' + route);
}

test('public help and dry-run do not touch host, freeze or launch evidence', async t => {
  const f = fixture(t);
  const result = spawnSync(process.execPath, [path.join(__dirname, 'openflow.cjs'), '--help'], { encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /attach/);
  const ready = await driver.launch(f.ctx);
  assert.equal(ready.status, 'prepared-only');
  assert.equal(fs.existsSync(f.ctx.launchFile), false);
});
test('driver honours finish lock and cannot recreate a released workspace', async t => {
  const f = fixture(t);
  const call = () => driver.main(['launch', '--config', f.configFile, '--case', f.ctx.caseId, '--entry', 'direct', '--execute']);
  const lock = path.join(f.config.reportRoot, '.lab.lock');
  write(lock, '123');
  await assert.rejects(call(), /locked/);
  fs.unlinkSync(lock);
  fs.renameSync(f.config.runRoot, path.join(f.temporary, 'released'));
  await assert.rejects(call(), /already released/);
  assert.equal(fs.existsSync(f.config.runRoot), false);
  assert.equal(fs.readdirSync(f.config.reportRoot).some(name => name.endsWith('.lock')), false);
});
test('driver publishes a cleanup guard until the host request has returned', async t => {
  const f = fixture(t); f.freeze();
  const guards = () => fs.readdirSync(f.config.reportRoot).filter(name => name.startsWith('.openflow-'));
  let guarded = false;
  await server(t, f, () => {
    guarded = guards().length === 1;
    return { activity: { conversationId: 'conv_existing' } };
  });
  await assert.rejects(driver.main(['launch', '--config', f.configFile, '--case', f.ctx.caseId, '--entry', 'direct', '--execute']), /activity/);
  assert.equal(guarded, true);
  assert.deepEqual(guards(), []);
});
test('config rejects relative, overlapping, credentialed and non-http locations', t => {
  const f = fixture(t);
  assert.equal(driver.loadConfig(f.configFile).expectedModel, 'test-model');
  for (const bad of [
    { runRoot: 'relative' }, { reportRoot: f.config.runRoot }, { baseUrl: 'http://user:secret@localhost:88' },
    { baseUrl: 'file:///tmp' }, { baseUrl: 'http://localhost:80?token=secret' }, { apiKey: 'secret' },
    { expectedAdapter: 'unknown' }, { expectedAdapter: null }
  ]) { json(f.configFile, { ...f.config, ...bad }); assert.throws(() => driver.loadConfig(f.configFile)); }
  json(f.configFile, { ...f.config, baseUrl: 'https://explicit-linux-proxy.example' });
  assert.equal(driver.loadConfig(f.configFile).baseUrl, 'https://explicit-linux-proxy.example');
  assert.throws(() => driver.context(f.config, '../escape', 'direct'));
});
test('launch cannot run without pre-frozen inputs; mutated and added inputs are rejected', async t => {
  const f = fixture(t);
  await assert.rejects(driver.launch(f.ctx, true), /Freeze/);
  f.freeze();
  write(path.join(f.ctx.code, 'new.c'), 'oracle answer');
  await assert.rejects(driver.launch(f.ctx, true), /file set/);
  fs.unlinkSync(path.join(f.ctx.code, 'new.c'));
  write(path.join(f.ctx.code, 'sample.c'), 'changed');
  await assert.rejects(driver.launch(f.ctx, true), /business input changed/);
  assert.equal(fs.existsSync(f.ctx.launchFile), false);
});
test('freeze is entry-local and .git does not enter the business file set', t => {
  const f = fixture(t); f.freeze();
  write(path.join(f.ctx.work, '.git', 'HEAD'), 'ref: refs/heads/input');
  write(path.join(f.config.runRoot, 'cases', 'other', 'entries', 'l2', 'workspace', 'changed.md'), 'later output');
  assert.equal(driver.frozenInputs(f.ctx).workspaceVerifiedBeforeLaunch, true);
});
test('linked inputs are rejected without touching their external target', t => {
  const f = fixture(t), external = path.join(f.temporary, 'external'); fs.mkdirSync(external);
  fs.symlinkSync(external, path.join(f.ctx.library, 'linked'), process.platform === 'win32' ? 'junction' : 'dir');
  assert.throws(() => driver.frozenInputs(f.ctx), /Freeze/);
  // Freeze metadata is deliberately created before a link is added in a second fixture.
  const g = fixture(t); g.freeze();
  fs.symlinkSync(external, path.join(g.ctx.library, 'linked'), process.platform === 'win32' ? 'junction' : 'dir');
  assert.throws(() => driver.frozenInputs(g.ctx), /Linked/);
  assert.equal(fs.readdirSync(external).length, 0);
});
test('busy host is recorded and never creates a conversation; existing launch is preserved', async t => {
  const f = fixture(t); f.freeze();
  const calls = await server(t, f, () => ({ activity: { conversationId: 'conv_existing' } }));
  await assert.rejects(driver.launch(f.ctx, true), /activity/);
  assert.equal(calls.length, 2);
  const original = fs.readFileSync(f.ctx.launchFile);
  await assert.rejects(driver.launch(f.ctx, true), /EEXIST/);
  assert.deepEqual(fs.readFileSync(f.ctx.launchFile), original);
  assert.equal(calls.length, 2);
});
test('launch uses normal frozen prompt and natural workflow start, without role mutations', async t => {
  const f = fixture(t); f.freeze();
  const calls = await server(t, f, call => {
    if (call.url.pathname === '/api/knowledge/binding/configuration') return { activity: null, binding: { knowledgeRoot: f.ctx.library } };
    if (call.url.pathname === '/api/knowledge/binding/check') return { status: 'ready' };
    if (call.url.pathname === '/api/conversations') return { conversation: { id: f.id, workspacePath: call.body.workspacePath } };
    return { success: true };
  });
  const result = await driver.launch(f.ctx, true);
  assert.equal(result.dispatched, true);
  assert.deepEqual(calls.find(call => call.url.pathname === '/api/conversations').body.aiMembers, ['coder', 'reviewer']);
  const bound = calls.find(call => call.url.pathname.endsWith('/workflow-bindings'));
  assert.deepEqual(bound.body, { templateId: 'hs-knowledge-ingest', startRuntime: false });
  assert.equal(calls.find(call => call.url.pathname.endsWith('/messages')).body.content, 'Process docs-raw/input.md.');
  assert.equal(calls.some(call => /roles|handoff|maintain|reindex/.test(call.url.pathname)), false);
});
test('first use creates a workspace and chooses the intended project primary with both scopes verified', async t => {
  for (const action of ['add', 'select']) {
    const f = fixture(t); f.freeze();
    f.projects = [{ ...f.project, workspacePath: f.ctx.library, id: 'other' }];
    f.project.mainId = null;
    if (action === 'add') f.project.candidates = [];
    const calls = await server(t, f, call => {
      if (call.url.pathname === '/api/conversations') {
        f.projects.push(f.project);
        return { conversation: { id: f.id, workspacePath: call.body.workspacePath } };
      }
      if (call.url.pathname === '/api/knowledge/projects') {
        f.project.mainId = 'l';
        f.project.candidates = [{ id: 'l', knowledgeRoot: f.ctx.library }];
      }
      if (call.url.pathname.endsWith('/configuration')) return { binding: { knowledgeRoot: f.ctx.library } };
      if (call.url.pathname.endsWith('/check')) return { status: 'ready' };
    });
    assert.equal((await driver.launch(f.ctx, true)).dispatched, true);
    const selected = calls.find(call => call.url.pathname.endsWith('/projects') && call.method === 'POST');
    assert.deepEqual(selected.body, { action, projectId: 'p', expectedMain: null, ...(action === 'add'
      ? { knowledgeRoot: f.ctx.library, alias: 'Acceptance', primary: true } : { libraryId: 'l' }) });
    const checked = calls.find(call => call.url.pathname.endsWith('/check'));
    assert.equal(checked.headers['x-openflow-project'], 'p'); assert.equal(checked.headers['x-openflow-library'], 'l');
    const scoped = calls.filter(call => call.url.pathname.endsWith('/configuration')).at(-1);
    assert.equal(scoped.headers['x-openflow-conversation-id'], f.id);
    assert.equal(scoped.headers['x-openflow-project'], undefined);
    assert.equal(calls.filter(call => call.url.pathname === '/api/conversations').length, 1);
  }
});
test('linked host adds a candidate before associating and uses the grant instead of the set revision', async t => {
  const f = fixture(t); f.freeze();
  Object.assign(f.project, { linkedIds: [], candidates: [], mainId: null });
  const calls = await server(t, f, call => {
    if (call.url.pathname.endsWith('/projects')) {
      if (call.body.action === 'add') f.project.candidates.push({ id: 'l', knowledgeRoot: f.ctx.library });
      if (call.body.action === 'associate') {
        Object.assign(f.project, { mainId: 'l', linkedIds: ['l'], mainRevision: 'set' });
        f.project.candidates[0].revision = 'grant';
      }
    }
    if (call.url.pathname.endsWith('/configuration')) return { binding: { knowledgeRoot: f.ctx.library },
      workspacePath: f.ctx.code, projectId: 'p', libraryId: 'l', mainRevision: 'grant' };
    if (call.url.pathname.endsWith('/check')) return { status: 'ready' };
    if (call.url.pathname.endsWith('/conversations')) return { conversation: { id: f.id, workspacePath: f.ctx.code } };
  });
  assert.equal((await driver.launch(f.ctx, true)).dispatched, true);
  const edits = calls.filter(c => c.method === 'POST' && c.url.pathname.endsWith('/projects')).map(c => c.body);
  assert.deepEqual(edits.map(e => e.action), ['add', 'associate']);
  assert.equal(edits[0].primary, false);
  assert.deepEqual(edits[1].libraryIds, ['l']);
  assert.ok(edits.every(e => e.expectedRevision === null));
  assert.equal(calls.find(c => c.url.pathname.endsWith('/check')).headers['x-openflow-main-revision'], 'grant');
  assert.equal(read(f.ctx.launchFile).libraryRevision, 'grant');
});
test('query verifies both conversation grants and no automatic launch replaces a multi-library binding', async t => {
  for (const mode of ['query', 'stale', 'write']) {
    const f = fixture(t, mode === 'write' ? 'direct' : 'query'); f.freeze();
    Object.assign(f.project, { mainId: null, linkedIds: ['l', 'b'], mainRevision: 'set' });
    f.project.candidates[0].revision = 'ga';
    f.project.candidates.push({ id: 'b', knowledgeRoot: f.ctx.code, revision: 'gb' });
    const calls = await server(t, f, call => {
      if (call.url.pathname.endsWith('/configuration')) {
        const state = { workspacePath: f.ctx.code, projectId: 'p' };
        if (call.headers['x-openflow-conversation-id']) return { ...state, libraries: f.project.candidates.map(
          c => mode === 'stale' && c.id === 'b' ? { ...c, revision: 'different' } : c) };
        return { ...state, binding: { knowledgeRoot: f.ctx.library }, libraryId: 'l', mainRevision: 'ga' };
      }
      if (call.url.pathname.endsWith('/check')) return { status: 'ready' };
      if (call.url.pathname.endsWith('/conversations')) return { conversation: { id: f.id, workspacePath: f.ctx.code } };
    });
    if (mode === 'query') assert.equal((await driver.launch(f.ctx, true)).dispatched, true);
    else {
      await assert.rejects(driver.launch(f.ctx, true), /different linked libraries|workflow target/);
      assert.ok(!calls.some(c => c.url.pathname.endsWith('/messages')));
    }
    assert.ok(!calls.some(c => c.method === 'POST' && c.url.pathname.endsWith('/projects')));
  }
});
test('wrong primary, mismatched session and absent project list fail closed before dispatch', async t => {
  for (const mode of ['primary', 'session', 'legacy']) {
    const f = fixture(t); f.freeze();
    if (mode === 'primary') {
      f.project.candidates.push({ id: 'other', knowledgeRoot: f.ctx.code });
      f.project.mainId = 'other';
    }
    if (mode === 'legacy') delete f.projects;
    const calls = await server(t, f, call => {
      if (call.url.pathname.endsWith('/check')) return { status: 'ready' };
      if (call.url.pathname === '/api/conversations') return { conversation: { id: f.id, workspacePath: f.ctx.code } };
      return { binding: { knowledgeRoot: call.headers['x-openflow-conversation-id'] ? f.ctx.code : f.ctx.library } };
    });
    await assert.rejects(driver.launch(f.ctx, true), /different knowledge root|Missing project list/);
    assert.equal(calls.some(call => /workflow-bindings|messages/.test(call.url.pathname)), false);
    assert.equal(calls.some(call => call.method === 'POST' && call.url.pathname.endsWith('/projects')), false);
    assert.equal(read(f.ctx.launchFile).dispatchAttempted, false);
  }
});
test('business readiness failure prevents any conversation creation', async t => {
  const f = fixture(t); f.freeze();
  const calls = await server(t, f, call => call.url.pathname.endsWith('/check') ? { status: 'needs_install' }
    : { activity: null, binding: { knowledgeRoot: f.ctx.library } });
  await assert.rejects(driver.launch(f.ctx, true), /not ready/);
  assert.equal(calls.some(call => call.url.pathname === '/api/conversations'), false);
  assert.match(read(f.ctx.launchFile).failure.message, /not ready/);
});
test('HTTP failures keep redacted diagnostics, never role/auth secrets', async t => {
  const f = fixture(t); f.freeze();
  await server(t, f, () => ({ httpStatus: 403, data: { success: false, apiKey: 'PRIVATE_KEY', auth: { token: 'PRIVATE_AUTH' } } }));
  await assert.rejects(driver.launch(f.ctx, true), /HTTP 403/);
  const evidence = fs.readFileSync(f.ctx.launchFile, 'utf8');
  assert.doesNotMatch(evidence, /PRIVATE_KEY|PRIVATE_AUTH/);
  assert.match(evidence, /REDACTED/);
});
test('query launch has coder only and no workflow binding', async t => {
  const f = fixture(t, 'query'); f.freeze();
  const calls = await server(t, f, call => {
    if (call.url.pathname.endsWith('/configuration')) return { activity: null, binding: { knowledgeRoot: f.ctx.library } };
    if (call.url.pathname.endsWith('/check')) return { status: 'ready' };
    if (call.url.pathname === '/api/conversations') return { conversation: { id: f.id, workspacePath: call.body.workspacePath } };
    return { success: true };
  });
  await driver.launch(f.ctx, true);
  assert.deepEqual(calls.find(call => call.url.pathname === '/api/conversations').body.aiMembers, ['coder']);
  assert.equal(calls.some(call => call.url.pathname.endsWith('/workflow-bindings')), false);
});
test('an uncertain message response is preserved as unknown dispatch, never resent', async t => {
  const f = fixture(t); f.freeze();
  const calls = await server(t, f, call => {
    if (call.url.pathname.endsWith('/configuration')) return { activity: null, binding: { knowledgeRoot: f.ctx.library } };
    if (call.url.pathname.endsWith('/check')) return { status: 'ready' };
    if (call.url.pathname === '/api/conversations') return { conversation: { id: f.id, workspacePath: call.body.workspacePath } };
    if (call.url.pathname.endsWith('/messages')) return { httpStatus: 502, data: { success: false } };
    return { success: true };
  });
  await assert.rejects(driver.launch(f.ctx, true), /HTTP 502/);
  const evidence = read(f.ctx.launchFile);
  assert.equal(evidence.dispatchAttempted, true); assert.equal(evidence.dispatched, null);
  await assert.rejects(driver.launch(f.ctx, true), /EEXIST/);
  assert.equal(calls.filter(call => call.url.pathname.endsWith('/messages')).length, 1);
});
test('UI attach verifies actual prompt, binding and workspace without replaying a model action', async t => {
  const f = fixture(t); f.freeze();
  write(path.join(f.ctx.library, 'knowledge', 'output.md'), 'Actual UI output already exists');
  const calls = await server(t, f, call => observationApi(f, call));
  const result = await driver.attach(f.ctx, f.id);
  assert.equal(result.dispatched, false);
  assert.equal(read(f.ctx.launchFile).normalPromptObserved, true);
  assert.equal(read(f.ctx.launchFile).frozenInputs.workspaceVerifiedBeforeLaunch, false);
  assert.equal(calls.find(call => call.url.pathname.endsWith('/configuration')).headers['x-openflow-conversation-id'], f.id);
  assert.equal(calls.every(call => call.method === 'GET'), true);
  await assert.rejects(driver.attach(f.ctx, f.id), /Preserve/);
});
test('UI attach rejects a mismatched session binding even when the host lists the expected project', async t => {
  const f = fixture(t); f.freeze();
  const calls = await server(t, f, call => call.url.pathname.endsWith('/configuration')
    ? { binding: { knowledgeRoot: call.headers['x-openflow-conversation-id'] ? f.ctx.code : f.ctx.library } }
    : observationApi(f, call));
  await assert.rejects(driver.attach(f.ctx, f.id), /different knowledge root/);
  assert.equal(calls.every(call => call.method === 'GET'), true);
  assert.equal(fs.existsSync(f.ctx.launchFile), false);
});
test('UI attach rejects changed oracle and unrelated actual user messages', async t => {
  const f = fixture(t); f.freeze();
  await server(t, f, call => observationApi(f, call, { messages: [{ id: 'm1', senderId: 'human_test', content: 'different' }] }));
  await assert.rejects(driver.attach(f.ctx, f.id), /normal prompt/);
  const frozen = read(path.join(f.config.reportRoot, 'freeze.json'));
  write(frozen.cases[f.ctx.caseId].oracle.path, 'changed');
  await assert.rejects(driver.attach(f.ctx, f.id), /oracle changed/);
  assert.equal(fs.existsSync(f.ctx.launchFile), false);
});
test('UI attach blocks post-start freezes and missing chronology without dispatching anything', async t => {
  for (const mode of ['after-prompt', 'after-invocation', 'missing-freeze-time', 'missing-message-time', 'missing-invocation-time']) {
    const f = fixture(t); f.freeze();
    const manifest = read(f.ctx.freezeFile);
    if (mode === 'after-prompt') manifest.at = '2026-01-01T00:00:01.500Z';
    if (mode === 'after-invocation') manifest.at = '2026-01-01T00:00:02.500Z';
    if (mode === 'missing-freeze-time') delete manifest.at;
    json(f.ctx.freezeFile, manifest);
    const message = { id: 'm1', senderId: 'human_test', content: 'Process docs-raw/input.md.',
      timestamp: Date.parse(mode === 'after-invocation' ? '2026-01-01T00:00:03.000Z' : '2026-01-01T00:00:01.000Z') };
    const invocation = { id: 'i1', convId: f.id, status: 'succeeded', createdAt: '2026-01-01T00:00:02.000Z' };
    if (mode === 'missing-message-time') delete message.timestamp;
    if (mode === 'missing-invocation-time') delete invocation.createdAt;
    const calls = await server(t, f, call => observationApi(f, call, { messages: [message], invocations: [invocation] }));
    await assert.rejects(driver.attach(f.ctx, f.id), mode.startsWith('after-') ? /post-execution freeze is blocked/ : /timestamp/);
    assert.equal(fs.existsSync(f.ctx.launchFile), false);
    assert.equal(calls.every(call => call.method === 'GET'), true);
  }
});
test('round re-enters the actual deferred workspace using its own freeze and preserves all base evidence', async t => {
  const f = fixture(t, 'l2'); f.freeze();
  const nextId = 'conv_round_2';
  const calls = await server(t, f, call => {
    if (call.method === 'POST') {
      if (call.url.pathname === '/api/knowledge/binding/check') return { status: 'ready' };
      if (call.url.pathname === '/api/conversations') return { conversation: { id: nextId, workspacePath: call.body.workspacePath } };
      return { success: true };
    }
    if (call.url.pathname.includes(nextId) || call.url.searchParams.get('convId') === nextId) return observationApi({ ...f, id: nextId }, call, {
      invocations: [{ id: 'round-coder', role: 'coder', convId: nextId, status: 'succeeded' },
        { id: 'round-reviewer', role: 'reviewer', convId: nextId, status: 'succeeded' }]
    });
    return observationApi(f, call, { invocations: [{ id: 'base-defer', role: 'coder', convId: f.id, status: 'succeeded' }] });
  });
  f.launched(); await driver.observe(f.ctx);
  const originals = new Map([f.ctx.freezeFile, f.ctx.launchFile, path.join(f.ctx.out, 'observer', 'final.json')]
    .map(file => [file, fs.readFileSync(file)]));
  write(path.join(f.ctx.code, 'sample.c'), 'int newly_available_evidence = 1;');
  const round = driver.context(f.config, f.ctx.caseId, f.ctx.entry, 'after-evidence');
  assert.equal(round.work, f.ctx.work); assert.equal(round.prompt, f.ctx.prompt);
  assert.equal(round.out, path.join(f.ctx.out, 'rounds', 'after-evidence'));
  json(round.freezeFile, read(f.ctx.freezeFile));
  await assert.rejects(driver.launch(round, true), /Frozen business input changed/);
  f.freeze(round);
  const started = await driver.launch(round, true);
  assert.equal(started.conversationId, nextId);
  const record = read(round.launchFile);
  assert.equal(record.round, 'after-evidence');
  assert.equal(record.frozenInputs.freezeFile, round.freezeFile);
  assert.equal(record.roundBase.conversationId, f.id);
  assert.equal(record.roundBase.recreatedFromSeed, false);
  assert.equal(record.workspace, f.ctx.code);
  assert.equal(fs.readFileSync(path.join(f.ctx.code, 'sample.c'), 'utf8'), 'int newly_available_evidence = 1;');
  f.native(['coder', 'reviewer'], nextId);
  const finished = await driver.watch(round, { minutes: 0.1, pollMs: 1 });
  assert.equal(finished.native.provenanceVerified, true);
  assert.equal(read(path.join(round.out, 'observer', 'final.json')).round, 'after-evidence');
  assert.equal(read(path.join(round.out, 'observer', 'final.json')).conversationId, nextId);
  for (const [file, bytes] of originals) assert.deepEqual(fs.readFileSync(file), bytes);
  assert.equal(calls.filter(call => call.url.pathname === '/api/conversations' && call.method === 'POST').length, 1);
});
test('round refuses a missing terminal base and a base that resumed work or has pending Ask', async t => {
  for (const mode of ['missing-base', 'active-base', 'pending-ask']) {
    const f = fixture(t); f.freeze();
    let resumed = false;
    const calls = await server(t, f, call => observationApi(f, call, {
      invocations: resumed && mode === 'active-base' ? [{ id: 'running', role: 'coder', convId: f.id, status: 'running' }] : undefined,
      asks: resumed && mode === 'pending-ask' ? [{ id: 'ask1', status: 'pending' }] : undefined
    }));
    f.launched();
    if (mode !== 'missing-base') await driver.observe(f.ctx);
    resumed = true;
    const round = driver.context(f.config, f.ctx.caseId, f.ctx.entry, mode); f.freeze(round);
    await assert.rejects(driver.launch(round, true), mode === 'missing-base' ? /completed actual base/ : /active work or unanswered Ask/);
    assert.equal(calls.some(call => call.method === 'POST'), false);
  }
});
test('base and round launch records cannot be mixed even though they share a workspace', async t => {
  const f = fixture(t);
  await server(t, f, call => observationApi(f, call)); f.launched(); await driver.observe(f.ctx);
  const round = driver.context(f.config, f.ctx.caseId, f.ctx.entry, 'resume'); f.freeze(round);
  json(round.launchFile, read(f.ctx.launchFile));
  await assert.rejects(driver.observe(round), /does not match/);
  assert.throws(() => driver.context(f.config, f.ctx.caseId, f.ctx.entry, '../escape'), /round/);
});
test('observation collects all message and invocation pages, and separates active work from Ask', async t => {
  const f = fixture(t);
  const calls = await server(t, f, call => {
    if (call.url.pathname.endsWith('/messages')) {
      const offset = Number(call.url.searchParams.get('offset'));
      return { messages: Array.from({ length: offset ? 1 : 100 }, (_, i) => ({ id: 'm' + (offset + i), blocks: [] })), messagesPage: { total: 101 } };
    }
    if (call.url.pathname === '/api/invocations') return { records: [{ id: call.url.searchParams.get('page') || '1', convId: f.id,
      status: call.url.searchParams.get('page') ? 'waiting_user' : 'succeeded' }], pagination: { totalPages: 2 } };
    return observationApi(f, call, { asks: [{ status: 'pending' }] });
  });
  f.launched();
  const result = await driver.observe(f.ctx);
  assert.equal(result.conversation.evidencePagination.loaded, 101);
  assert.equal(result.invocations.length, 2);
  assert.equal(result.observation.active, 1); assert.equal(result.observation.unanswered, 1);
  assert.equal(result.observation.terminalNoActivity, false);
  assert.equal(calls.some(call => call.url.searchParams.get('offset') === '100'), true);
  assert.equal(fs.existsSync(path.join(f.ctx.out, 'observer', 'final.json')), false);
});
test('repeated or empty message pages cannot masquerade as complete evidence', async t => {
  const f = fixture(t);
  await server(t, f, () => ({ messages: [{ id: 'same' }], messagesPage: { total: 2 } }));
  await assert.rejects(driver.allMessages(f.ctx, f.id), /repeated/);
});
test('missing/repeated invocation pagination cannot masquerade as complete evidence', async t => {
  const f = fixture(t);
  await server(t, f, () => ({ records: [{ id: 'same' }], pagination: { totalPages: 2 } }));
  await assert.rejects(driver.allInvocations(f.ctx, f.id), /repeated invocation/);
});
test('P3/P4 changes preserve every content version instead of overwriting a rejected draft', async t => {
  const f = fixture(t), file = path.join(f.ctx.library, '.build', 'cards', 'candidate.md');
  write(file, '# First draft'); const first = driver.collectBuild(f.ctx);
  write(file, '# Corrected draft'); const second = driver.collectBuild(f.ctx);
  const a = first.find(row => row.path.endsWith('candidate.md')), b = second.find(row => row.path.endsWith('candidate.md'));
  assert.notEqual(a.sha256, b.sha256);
  assert.equal(fs.readFileSync(a.archived, 'utf8'), '# First draft');
  assert.equal(fs.readFileSync(b.archived, 'utf8'), '# Corrected draft');
});
function dshFixture(t, entry = 'direct') {
  const f = fixture(t, entry);
  delete f.config.expectedAdapter;
  delete f.config.expectedCliVersion;
  f.config.expectedModel = 'deepseek-flash';
  json(f.configFile, f.config);
  const invocations = (entry === 'query' ? ['coder'] : ['coder', 'reviewer']).map(aiId => ({
    id: 'inv_' + aiId, convId: f.id, aiId, status: 'succeeded',
    startedAt: '2026-01-01T23:59:59.000Z', finishedAt: '2026-01-02T00:00:10.000Z'
  }));
  const rows = invocations.map(item => ({ invocationId: item.id, status: 'ok', scope: 'response',
    provider: 'deepseek', adapter: 'dsh-cli', model: 'deepseek-flash', time: '2026-01-02T00:00:01.000Z',
    spawnMs: 10, initMs: 200, firstKind: 'thinking', firstMs: 900, elapsedMs: 1500 }));
  const log = records => write(path.join(f.config.runtimeHome, 'logs', 'agent-performance-2026-01-02.jsonl'),
    records.map(row => JSON.stringify(row)).join('\n') + '\n');
  return { ...f, invocations, rows, log };
}
test('default DSH proof matches terminal invocations across midnight without copying the host log', async t => {
  const f = dshFixture(t);
  assert.equal(driver.loadConfig(f.configFile).expectedAdapter, 'dsh-cli');
  await server(t, f, call => observationApi(f, call, { invocations: f.invocations }));
  f.launched();
  f.log([{ ...f.rows[0], invocationId: 'other', model: 'PRIVATE_OTHER' },
    { ...f.rows[0], scope: 'private', model: 'PRIVATE_CHAT' }, { ...f.rows[0], status: 'error' },
    { ...f.rows[0], apiKey: 'DO_NOT_COPY', tag: 'PRIVATE_TAG' }, f.rows[1]]);
  const { native } = await driver.watch(f.ctx, { minutes: 0.1, pollMs: 1 });
  assert.equal(native.provenanceVerified, true);
  assert.equal(native.modelVerified, true);
  assert.equal(native.actualCliObserved, false);
  assert.equal(native.cliVersionVerified, null);
  assert.equal(native.sessions.length, 0);
  for (const name of ['final.json', 'latest.json']) {
    assert.equal(native.observationSha256, hash(fs.readFileSync(path.join(f.ctx.out, 'observer', name))));
  }
  assert.deepEqual(native.calls.map(item => item.role), ['coder', 'reviewer']);
  assert.equal(native.calls[0].requestedModel, 'deepseek-flash');
  assert.match(native.calls[0].rowSha256, /^[a-f0-9]{64}$/);
  assert.doesNotMatch(fs.readFileSync(path.join(f.ctx.out, 'native', 'provenance.json'), 'utf8'), /PRIVATE_|DO_NOT_COPY/);
  f.config.expectedCliVersion = 'test-cli';
  const version = driver.native(f.ctx);
  assert.equal(version.cliVersionVerified, false);
  assert.equal(version.provenanceVerified, false);
});
test('DSH defaults to Flash, checks every role and refuses an obsolete terminal snapshot', async t => {
  const f = dshFixture(t);
  delete f.config.expectedModel;
  json(f.configFile, f.config);
  Object.assign(f.config, driver.loadConfig(f.configFile));
  assert.equal(f.config.expectedModel, 'deepseek-flash');
  await server(t, f, call => observationApi(f, call, { invocations: f.invocations }));
  f.launched(); f.log(f.rows);
  const terminal = await driver.observe(f.ctx);
  assert.equal(driver.native(f.ctx).provenanceVerified, true);
  f.log([f.rows[0], { ...f.rows[1], model: 'another-model' }]);
  assert.equal(driver.native(f.ctx).provenanceVerified, false);
  f.log(f.rows);
  json(path.join(f.ctx.out, 'observer', 'latest.json'), {
    ...terminal, observation: { ...terminal.observation, terminalNoActivity: false, unanswered: 1 }
  });
  const stale = driver.native(f.ctx);
  assert.equal(stale.provenanceVerified, false);
  assert.equal(stale.observationSha256, undefined);
});
test('DSH rejects missing, unrelated, ambiguous or unsuccessful attempts and cannot fall back to Codex', async t => {
  const f = dshFixture(t);
  await server(t, f, call => observationApi(f, call, { invocations: f.invocations }));
  f.launched(); f.native(); f.log(f.rows);
  assert.equal(driver.native(f.ctx).provenanceVerified, false);
  await driver.observe(f.ctx);
  f.log([]);
  assert.equal(driver.native(f.ctx).provenanceVerified, false);
  f.log([f.rows[0]]);
  const missing = driver.native(f.ctx);
  assert.equal(missing.reviewerRequired, true);
  assert.equal(missing.reviewerObserved, false);
  assert.equal(missing.provenanceVerified, false);
  for (const bad of [{ status: 'error' }, { scope: 'private' }, { adapter: 'codex-cli' }, { provider: 'other' },
    { model: 'other' }, { invocationId: 'other' }, { initMs: undefined }, { spawnMs: null }, { firstMs: 1 },
    { time: '2026-01-02T00:00:20.000Z' }, { elapsedMs: 10000 }]) {
    f.log([f.rows[0], { ...f.rows[1], ...bad }]);
    assert.equal(driver.native(f.ctx).provenanceVerified, false, JSON.stringify(bad));
  }
  f.log([...f.rows, f.rows[0]]);
  assert.equal(driver.native(f.ctx).provenanceVerified, false);
  f.invocations.push({ ...f.invocations[0], id: 'inv_second_coder' });
  await driver.observe(f.ctx);
  f.log(f.rows);
  assert.equal(driver.native(f.ctx).provenanceVerified, false);
});
test('DSH permits an actual pre-review defer but requires independent evidence for publication', async t => {
  const f = dshFixture(t, 'l2');
  const options = { invocations: [f.invocations[0]], messages: [{ id: 'm1', blocks: [
    { type: 'tool', toolName: 'workflow_handoff', toolParams: { arguments: { exitId: 'defer' } }, status: 'completed' }
  ] }] };
  await server(t, f, call => observationApi(f, call, options));
  f.launched(); f.log(f.rows);
  await driver.observe(f.ctx);
  const deferred = driver.native(f.ctx);
  assert.equal(deferred.provenanceVerified, true);
  assert.equal(deferred.reviewerObserved, false);
  options.messages = [{ id: 'm1', blocks: [{ type: 'tool', toolName: 'knowledge_ingest_commit',
    status: 'completed', resultPreview: JSON.stringify({ status: 'ok', phase: 'completed' }) }] }];
  await driver.observe(f.ctx);
  const published = driver.native(f.ctx);
  assert.equal(published.reviewerRequired, true);
  assert.equal(published.provenanceVerified, false);
});
test('DSH ordinary query requires terminal evidence and a matching coder call', async t => {
  const f = dshFixture(t, 'query');
  await server(t, f, call => observationApi(f, call, { query: true, invocations: f.invocations }));
  f.launched(); f.log(f.rows);
  const { native } = await driver.watch(f.ctx, { minutes: 0.1, pollMs: 1 });
  assert.equal(native.provenanceVerified, true);
  assert.equal(native.reviewerRequired, false);
  const file = path.join(f.ctx.out, 'observer', 'final.json'), final = read(file);
  for (const bad of [{ convId: 'conv_other' }, { status: 'failed' }, { finishedAt: null }, { aiId: 'other' }]) {
    json(file, { ...final, invocations: [{ ...f.invocations[0], ...bad }] });
    assert.equal(driver.native(f.ctx).provenanceVerified, false);
  }
});
test('explicit Codex proof reads only this conversation and exports metadata, never raw credentials or session text', t => {
  const f = fixture(t); f.launched(); f.native();
  write(path.join(f.config.runtimeHome, 'auth.json'), 'PRIVATE_AUTH');
  write(path.join(f.config.runtimeHome, 'runtime', 'codex', 'conv_other_coder', 'sessions', 'bad.jsonl'), 'PRIVATE_OTHER_SESSION');
  const result = driver.native(f.ctx);
  assert.equal(result.provenanceVerified, true); assert.equal(result.sessions.length, 2);
  const output = fs.readFileSync(path.join(f.ctx.out, 'native', 'provenance.json'), 'utf8');
  assert.doesNotMatch(output, /PRIVATE_|DO_NOT_COPY/);
  f.config.expectedModel = 'different';
  assert.equal(driver.native(f.ctx).modelVerified, false);
});
test('configured expectations cannot replace missing actual reviewer/native turns', t => {
  const f = fixture(t); f.launched();
  assert.equal(driver.native(f.ctx).provenanceVerified, false);
  f.native(['coder']);
  const coderOnly = driver.native(f.ctx);
  assert.equal(coderOnly.modelVerified, true);
  assert.equal(coderOnly.provenanceVerified, false);
  assert.equal(coderOnly.roles.find(role => role.role === 'reviewer').observed, false);
});
test('an unspecified expected version still requires an actually observed CLI version', t => {
  const f = fixture(t, 'query'); f.launched();
  delete f.config.expectedCliVersion;
  write(path.join(f.config.runtimeHome, 'runtime', 'codex', f.id + '_coder', 'sessions', 'session.jsonl'),
    JSON.stringify({ type: 'turn_context', payload: { model: 'test-model' } }));
  const result = driver.native(f.ctx);
  assert.equal(result.modelVerified, true);
  assert.equal(result.actualCliObserved, false);
  assert.equal(result.provenanceVerified, false);
});
test('natural P2 defer without P4 proves actual coder without fabricating a reviewer', async t => {
  const f = fixture(t, 'l2');
  await server(t, f, call => observationApi(f, call, {
    invocations: [{ id: 'coder-defer', role: 'coder', convId: f.id, status: 'succeeded' }],
    messages: [{ id: 'm1', blocks: [
      { type: 'tool', toolName: 'workflow_handoff', toolParams: { arguments: { exitId: 'defer' } }, status: 'completed' },
      { type: 'tool', toolName: 'knowledge_patrol_complete', status: 'completed', resultPreview: JSON.stringify({ status: 'ok', phase: 'completed' }) }
    ] }]
  }));
  f.launched(); f.native(['coder']);
  const result = await driver.watch(f.ctx, { minutes: 0.1, pollMs: 1 });
  assert.equal(result.native.reviewerRequired, false);
  assert.equal(result.native.reviewerObserved, false);
  assert.equal(result.native.provenanceVerified, true);
  assert.deepEqual(result.native.roles, [{ role: 'coder', observed: true }]);
  assert.match(result.native.reviewerRequirementBasis, /Complete terminal observation/);
});
test('actual P4/publish still requires reviewer provenance even when the invocation list omits it', async t => {
  const f = fixture(t);
  await server(t, f, call => observationApi(f, call, {
    invocations: [{ id: 'coder-publish', role: 'coder', convId: f.id, status: 'succeeded' }],
    messages: [{ id: 'm1', blocks: [
      { type: 'tool', toolName: 'knowledge_ingest_commit', status: 'completed', resultPreview: JSON.stringify({ status: 'ok', phase: 'completed' }) }
    ] }]
  }));
  f.launched(); f.native(['coder']);
  const result = await driver.watch(f.ctx, { minutes: 0.1, pollMs: 1 });
  assert.equal(result.native.reviewerRequired, true);
  assert.equal(result.native.reviewerObserved, false);
  assert.equal(result.native.provenanceVerified, false);
  assert.match(result.native.reviewerRequirementBasis, /P4 pass or ingest publish/);
});
test('an actual reviewer invocation requires its native log independently of tool text', async t => {
  const f = fixture(t);
  await server(t, f, call => observationApi(f, call, {
    invocations: [{ id: 'coder', role: 'coder', convId: f.id, status: 'succeeded' },
      { id: 'reviewer', role: 'reviewer', convId: f.id, status: 'succeeded' }]
  }));
  f.launched(); f.native(['coder']); await driver.observe(f.ctx);
  const result = driver.native(f.ctx);
  assert.equal(result.reviewerRequired, true);
  assert.equal(result.provenanceVerified, false);
  assert.match(result.reviewerRequirementBasis, /Actual reviewer invocation/);
});
test('query completion requires two stable observations and native proof only requires coder', async t => {
  const f = fixture(t, 'query');
  const calls = await server(t, f, call => observationApi(f, call, { query: true }));
  f.launched(); f.native();
  const observations = [];
  const result = await driver.watch(f.ctx, { minutes: 0.1, pollMs: 1, onObservation: row => observations.push(row.observation) });
  assert.equal(observations.length, 2);
  assert.equal(observations[0].terminalNoActivity, false);
  assert.equal(observations[1].terminalNoActivity, true);
  assert.equal(result.native.provenanceVerified, true);
  assert.equal(calls.every(call => call.method === 'GET'), true);
});
test('watch timeout preserves the actual workflow without business mutations or retries', async t => {
  const f = fixture(t);
  const calls = await server(t, f, call => observationApi(f, call, { completed: false, invocations: [{ id: 'i1', status: 'running' }] }));
  f.launched();
  await assert.rejects(driver.watch(f.ctx, { minutes: 0.0005, pollMs: 10 }), /timed out/);
  const timeout = read(path.join(f.ctx.out, 'observer', 'timeout.json'));
  assert.equal(timeout.workflowStopped, false); assert.equal(timeout.workflowRetried, false);
  assert.equal(calls.every(call => call.method === 'GET'), true);
});
function snapshot(f, cards) { json(path.join(f.ctx.out, 'after', 'snapshot.json'), { knowledge_root: f.ctx.library, cards }); }
function publicationApi(f, call, options = {}) {
  if (call.url.pathname.endsWith('/configuration')) return { binding: { knowledgeRoot: options.wrongBinding ? f.ctx.code : f.ctx.library }, activity: null };
  const { operation, args } = call.body;
  const cards = options.cards || [{ id: 'one', title: 'One', body: '# One' }, { id: 'old', title: 'Old', body: '# Old', lifecycle: 'deprecated' }];
  let data;
  if (operation === 'overview') data = { card_count: cards.length };
  else if (operation === 'cards') data = { view_revision: 'revision-1', items: args.cursor ? [cards[1]] : [cards[0]], next_cursor: args.cursor ? null : 'page2' };
  else if (operation === 'published-read') data = { view_revision: 'revision-1', card_id: args.card_id, body: cards.find(card => card.id === args.card_id).body };
  else if (operation === 'published-search') data = { view_revision: 'revision-1', matches: cards.filter(card => card.title === args.query).map(card => ({ card_id: card.id })) };
  else throw Error('Mutation or unknown operation: ' + operation);
  return { status: 'ok', data };
}
test('index reads the entire cursor-paginated published set, fixed revision and formal contents', async t => {
  const f = fixture(t), cards = [{ id: 'one', title: 'One', body: '# One' }, { id: 'old', title: 'Old', body: '# Old', metadata: { lifecycle: 'deprecated' } }];
  snapshot(f, cards);
  const calls = await server(t, f, call => publicationApi(f, call));
  const result = await driver.index(f.ctx);
  assert.equal(result.indexChecksPassed, true); assert.deepEqual(result.listedCardIds, ['one', 'old']);
  assert.equal(result.checks[1].titleSearch, 'not-run-deprecated');
  assert.equal(calls.filter(call => call.body?.operation === 'cards').length, 2);
  assert.equal(calls.some(call => /refresh|reindex/.test(call.body?.operation)), false);
  await assert.rejects(driver.index(f.ctx), /EEXIST/);
});
function linkedPublication(f, mode = 'valid') {
  const cards = [{ id: 'one', title: 'One', body: '# One', metadata: { card_ref: [{ card_id: 'old' }] } },
    { id: 'old', title: 'Old', body: '# Old', card_ref: [] }];
  if (mode === 'top-level') {
    cards[0].card_ref = cards[0].metadata.card_ref;
    delete cards[0].metadata;
  }
  snapshot(f, cards);
  return call => {
    const { operation, args } = call.body || {};
    if (operation === 'graph') {
      const first = !args.cursor;
      const edge = { source: 'card/one', target: 'card/old', kind: 'card_ref' };
      if (mode === 'reversed') [edge.source, edge.target] = [edge.target, edge.source];
      const edges = first ? [{ ...edge, kind: 'related_to' }] : mode === 'missing-edge' ? [] : [edge];
      return { status: 'ok', data: { view_revision: mode === 'stale' ? 'revision-2' : 'revision-1',
        edges, next_cursor: first || mode === 'loop' ? 'more' : null } };
    }
    const result = publicationApi(f, call, { cards });
    if (operation === 'published-read') {
      const source = args.card_id === 'one';
      Object.assign(result.data, {
        card_ref: source ? [{ card_id: 'old', title: mode === 'stale-title' ? 'Former' : 'Old' }] : [],
        backlinks: source || mode === 'missing-backlinks' ? [] : [{ card_id: 'one', title: 'One' }],
        card_ref_total: source ? 1 : 0, backlinks_total: source ? 0 : 1, card_ref_truncated: false, backlinks_truncated: false
      });
      if (mode === 'drift') f.project.mainId = 'other';
    }
    return result;
  };
}
test('an older baseline with no declared relationships needs no graph or enhanced read response', async t => {
  const f = fixture(t);
  snapshot(f, [{ id: 'one', title: 'One', body: '# One', card_ref: [] },
    { id: 'old', title: 'Old', body: '# Old', card_ref: [] }]);
  const calls = await server(t, f, call => publicationApi(f, call));
  assert.equal((await driver.index(f.ctx)).indexChecksPassed, true);
  assert.equal(calls.some(call => call.body?.operation === 'graph'), false);
});
test('published reads and both graph directions use the pinned project, library and revision', async t => {
  for (const mode of ['valid', 'top-level']) {
    const f = fixture(t);
    const calls = await server(t, f, linkedPublication(f, mode)); f.launched();
    const report = await driver.index(f.ctx);
    assert.equal(report.indexChecksPassed, true);
    assert.deepEqual(report.checks.map(c => c.links), [{ cardRefs: 1, backlinks: 0, graphEdges: 1 },
      { cardRefs: 0, backlinks: 1, graphEdges: 1 }]);
    const operations = calls.filter(call => call.body?.operation);
    assert.equal(operations.every(call => call.headers['x-openflow-project'] === 'p'
      && call.headers['x-openflow-library'] === 'l' && !call.headers['x-openflow-conversation-id']), true);
    const graph = operations.filter(call => call.body.operation === 'graph');
    assert.equal(graph.every(call => call.body.args.scope === 'neighbors' && call.body.args.view_revision === 'revision-1'), true);
    assert.deepEqual(graph.map(call => call.body.args.node_id), ['card/one', 'card/one', 'card/old', 'card/old']);
  }
});
test('published relationship evidence rejects wrong titles, directions, missing links, page loops and scope drift', async t => {
  for (const [mode, expected] of [['stale-title', /card_ref mismatch/], ['missing-backlinks', /backlinks mismatch/],
    ['reversed', /Unexpected card_ref edge/], ['missing-edge', /Missing card_ref edge/],
    ['stale', /stale graph/], ['loop', /graph cursor/], ['drift', /Project primary/]]) {
    const f = fixture(t);
    await server(t, f, linkedPublication(f, mode));
    await assert.rejects(driver.index(f.ctx), expected);
    assert.equal(read(path.join(f.ctx.out, 'index', 'published.json')).status, 'failed');
  }
});
test('index rejects a wrong binding and a snapshot from a different library without business mutations', async t => {
  const f = fixture(t); snapshot(f, [{ id: 'one', title: 'One', body: '# One' }]);
  const calls = await server(t, f, call => publicationApi(f, call, { wrongBinding: true }));
  await assert.rejects(driver.index(f.ctx), /different knowledge root/);
  assert.equal(calls.length, 2);
  const g = fixture(t); snapshot(g, []);
  const after = path.join(g.ctx.out, 'after', 'snapshot.json'), changed = read(after); changed.knowledge_root = g.ctx.code; json(after, changed);
  await assert.rejects(driver.index(g.ctx), /Snapshot/);
});
test('HTTP 200 business failures and missing published cards fail index verification with evidence', async t => {
  const f = fixture(t); snapshot(f, [{ id: 'one', title: 'One', body: '# One' }]);
  await server(t, f, call => call.url.pathname.endsWith('/configuration') ? { binding: { knowledgeRoot: f.ctx.library } }
    : { status: 'needs_reindex', data: {} });
  await assert.rejects(driver.index(f.ctx), /business data/);
  assert.equal(read(path.join(f.ctx.out, 'index', 'published.json')).status, 'failed');
  const g = fixture(t); snapshot(g, [{ id: 'missing', title: 'Missing', body: '# Missing' }]);
  await server(t, g, call => publicationApi(g, call));
  await assert.rejects(driver.index(g.ctx), /card set/);
});
test('empty formal libraries are verified by an equally empty published set, not invented reads', async t => {
  const f = fixture(t); snapshot(f, []);
  const calls = await server(t, f, call => call.url.pathname.endsWith('/configuration') ? { binding: { knowledgeRoot: f.ctx.library } }
    : { status: 'ok', data: call.body.operation === 'cards' ? { items: [], next_cursor: null, view_revision: 'empty-1' } : { card_count: 0 } });
  const result = await driver.index(f.ctx);
  assert.equal(result.indexChecksPassed, true); assert.equal(result.checks.length, 0);
  assert.equal(calls.some(call => call.body?.operation === 'published-read'), false);
});
test('cursor loops and publication revision changes fail rather than truncating the card set', async t => {
  for (const mode of ['cursor-loop', 'revision-change']) {
    const f = fixture(t); snapshot(f, [{ id: 'one', title: 'One', body: '# One' }, { id: 'two', title: 'Two', body: '# Two' }]);
    await server(t, f, call => {
      if (call.url.pathname.endsWith('/configuration')) return { binding: { knowledgeRoot: f.ctx.library } };
      if (call.body.operation === 'overview') return { status: 'ok', data: {} };
      const second = !!call.body.args.cursor;
      return { status: 'ok', data: { items: [{ id: second ? 'two' : 'one' }], next_cursor: 'same',
        view_revision: second && mode === 'revision-change' ? 'revision-2' : 'revision-1' } };
    });
    await assert.rejects(driver.index(f.ctx), mode === 'cursor-loop' ? /repeated cards cursor/ : /revision changed/);
  }
});
