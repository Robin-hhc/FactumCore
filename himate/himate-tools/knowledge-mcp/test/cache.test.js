import assert from 'node:assert/strict';
import { test } from 'node:test';
import { writeFile, readFile, appendFile, mkdir, rename, symlink, lstat, unlink } from 'node:fs/promises';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { cli, python, testRoot, environment, fixture, connect, invoke, panelOperations, actualCliVersion } from '../test-support/stdio.js';
import { ReadCache } from '../src/cache.js';

async function counted(name) {
  const root = await fixture(name);
  const log = path.join(testRoot, `${name}-calls.jsonl`);
  const wrapper = path.join(testRoot, `${name}-cli.mjs`);
  const control = path.join(testRoot, `${name}-control.json`);
  const captured = path.join(testRoot, `${name}-captured.json`);
  await writeFile(wrapper, `import { spawn } from 'node:child_process';
import { appendFileSync, readFileSync, writeFileSync } from 'node:fs';
import { setTimeout as delay } from 'node:timers/promises';
const argv=process.argv.slice(2); let input=''; for await(const part of process.stdin) input+=part;
appendFileSync(${JSON.stringify(log)},JSON.stringify({argv,input:input?JSON.parse(input):null,HOME:process.env.HOME,USERPROFILE:process.env.USERPROFILE})+'\\n');
const child=spawn(${JSON.stringify(python)},['-B',${JSON.stringify(cli)},...argv],{windowsHide:true,stdio:['pipe','pipe','pipe']});
let output='';child.stdout.setEncoding('utf8');child.stdout.on('data',part=>output+=part);child.stderr.pipe(process.stderr);child.stdin.end(input);
const code=await new Promise(resolve=>child.on('close',resolve));
let controls={};try{controls=JSON.parse(readFileSync(${JSON.stringify(control)},'utf8'));}catch{}
if(argv[0]==='doctor'&&!argv.includes('--environment-only')&&controls.doctor_metadata){const result=JSON.parse(output);Object.assign(result.data,controls.doctor_metadata);output=JSON.stringify(result);}
if(argv[0]==='library'&&argv[1]==='read'&&controls.hold_read){writeFileSync(${JSON.stringify(captured)},output);do{await delay(20);controls=JSON.parse(readFileSync(${JSON.stringify(control)},'utf8'));}while(controls.hold_read);}
if(argv[0]==='usage'&&argv[1]==='sync'&&controls.drop_ack){controls.drop_ack=false;writeFileSync(${JSON.stringify(control)},JSON.stringify(controls));}else process.stdout.write(output);
process.exitCode=code;
`);
  return { root, wrapper, control, captured, config: { cli: { command: process.execPath, args: [wrapper] }, allowed_operations: [...panelOperations, 'usage-sync'] },
    async calls() { try { return (await readFile(log, 'utf8')).trim().split('\n').filter(Boolean).map(JSON.parse); } catch { return []; } } };
}

test('real CLI warm card reads avoid doctor overview and body subprocesses while counting each tool read once', async () => {
  const target = await counted('warm');
  const session = await connect(target.root, target.config);
  try {
    const first = await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    const revision = first.structuredContent.data.view_revision;
    const coldDoctors = (await target.calls()).filter(call => call.argv[0] === 'doctor').length;
    assert.ok(coldDoctors <= 2);
    for (let i = 0; i < 3; i++) {
      const read = await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared', view_revision: revision } });
      assert.match(read.structuredContent.data.body, /exactly 3 times/);
    }
    const calls = await target.calls();
    assert.equal(calls.filter(call => call.argv[0] === 'doctor').length, coldDoctors, 'Warm reads start no new doctor process');
    assert.equal(calls.filter(call => call.argv[0] === 'library' && call.argv[1] === 'read').length, 1);
    assert.ok(calls.filter(call => call.argv[0] === 'library' && call.argv[1] === 'overview').length <= 1);
    assert.ok(calls.every(call => call.HOME === environment.HOME && call.USERPROFILE === environment.USERPROFILE));
    const summary = await session.client.callTool({ name: 'knowledge_usage_summary', arguments: { days: 1, include_card_counts: true } });
    assert.equal(summary.structuredContent.data.totals.reads, 4);
    assert.equal(summary.structuredContent.data.totals.citations, 0);
  } finally { await session.close(); }
});

async function replacePublishedDirectoryWithAlias(root) {
  const artifacts = path.join(root, 'artifacts'), retained = path.join(root, 'artifacts-original');
  await rename(artifacts, retained);
  try {
    await symlink(retained, artifacts, process.platform === 'win32' ? 'junction' : 'dir');
    assert.ok((await lstat(artifacts)).isSymbolicLink(), 'The fixture must create an actual directory alias');
  } catch (error) { await rename(retained, artifacts); throw error; }
  return async () => { await unlink(artifacts); await rename(retained, artifacts); };
}

test('a parent directory junction rejects public context and warm card reads without altering the index', async () => {
  const target = await counted('directory-alias');
  const session = await connect(target.root, { ...target.config, profile: 'host', usage_context: { origin: 'background' } });
  let restore;
  try {
    const first = await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    assert.equal(first.isError, undefined, JSON.stringify(first));
    const revision = first.structuredContent.data.view_revision;
    const context = await session.client.callTool({ name: 'knowledge_read_context', arguments: {} });
    assert.equal(context.structuredContent.data.view_revision, revision);
    const index = path.join(target.root, 'artifacts/knowledge.sqlite');
    const originalBytes = await readFile(index);
    restore = await replacePublishedDirectoryWithAlias(target.root);
    for (const [name, args] of [['knowledge_read_context', {}], ['knowledge_read', { card_id: 'shared', view_revision: revision }]]) {
      const rejected = await session.client.callTool({ name, arguments: args });
      assert.equal(rejected.isError, true, JSON.stringify(rejected));
      assert.equal(rejected.structuredContent.diagnostics[0].code, 'UNSAFE_PATH');
      assert.equal(rejected.structuredContent.data?.view_revision, undefined);
    }
    assert.deepEqual(await readFile(path.join(target.root, 'artifacts-original/knowledge.sqlite')), originalBytes);
  } finally { await session.close(); if (restore) await restore(); }
});

test('a published index file symlink cannot return a cached revision', async t => {
  const target = await counted('index-file-alias');
  const session = await connect(target.root, { ...target.config, profile: 'host', usage_context: { origin: 'background' } });
  const index = path.join(target.root, 'artifacts/knowledge.sqlite'), retained = path.join(target.root, 'artifacts/copied.sqlite');
  let moved = false, linked = false;
  try {
    const first = await session.client.callTool({ name: 'knowledge_read_context', arguments: {} });
    assert.ok(first.structuredContent.data.view_revision);
    const originalBytes = await readFile(index);
    await rename(index, retained); moved = true;
    try { await symlink(retained, index, 'file'); linked = true; }
    catch (error) {
      if (['EPERM', 'EACCES', 'ENOTSUP'].includes(error.code)) { t.skip('The execution account cannot create file symlinks'); return; }
      throw error;
    }
    assert.ok((await lstat(index)).isSymbolicLink());
    const rejected = await session.client.callTool({ name: 'knowledge_read_context', arguments: {} });
    assert.equal(rejected.isError, true, JSON.stringify(rejected));
    assert.equal(rejected.structuredContent.diagnostics[0].code, 'UNSAFE_PATH');
    assert.equal(rejected.structuredContent.data?.view_revision, undefined);
    assert.deepEqual(await readFile(retained), originalBytes);
  } finally { await session.close(); if (linked) await unlink(index); if (moved) await rename(retained, index); }
});

test('unrelated usage files in artifacts preserve warm context and card caching', async () => {
  const target = await counted('directory-noise');
  const session = await connect(target.root, { ...target.config, profile: 'host', usage_context: { origin: 'background' } });
  try {
    const read = () => session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    const first = await read();
    const revision = first.structuredContent.data.view_revision;
    const before = await target.calls();
    await writeFile(path.join(target.root, 'artifacts/unrelated-usage-note.json'), '{"reads":1}\n');
    const context = await session.client.callTool({ name: 'knowledge_read_context', arguments: {} });
    assert.equal(context.structuredContent.data.view_revision, revision);
    assert.match((await read()).structuredContent.data.body, /exactly 3 times/);
    const after = await target.calls();
    const reads = calls => calls.filter(call => call.argv[0] === 'doctor' || call.argv[0] === 'library');
    assert.deepEqual(reads(after), reads(before), 'Unrelated directory entries must not start doctor, overview or body subprocesses');
  } finally { await session.close(); }
});

test('an index ticket is invalid after its parent directory becomes a junction', async () => {
  const root = await fixture('directory-alias-ticket');
  const cache = new ReadCache({ root }, { run: async (words, request) => invoke(root, words, request) }, () => assert.fail('Health is outside this index-ticket case'));
  assert.equal((await cache.publication()).status, 'ok');
  cache.put('cached-card', { body: 'The previously read body' });
  const ticket = cache.ticket();
  const restore = await replacePublishedDirectoryWithAlias(root);
  try {
    assert.equal(await cache.valid(ticket), false, 'Directory identity changes must invalidate in-flight published reads');
    assert.equal(cache.summary().entries, 0);
  } finally { await restore(); }
});

test('external reindex invalidates warm reads and keeps old-revision rejection authoritative', async () => {
  const target = await counted('external');
  const session = await connect(target.root, target.config);
  try {
    const old = await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    const file = path.join(target.root, 'knowledge/rules/shared.md');
    await writeFile(file, (await readFile(file, 'utf8')).replace('exactly 3 times', 'exactly 9 times'));
    invoke(target.root, ['maintain', 'reindex']);
    const fresh = await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    assert.match(fresh.structuredContent.data.body, /exactly 9 times/);
    assert.notEqual(fresh.structuredContent.data.view_revision, old.structuredContent.data.view_revision);
    const stale = await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared', view_revision: old.structuredContent.data.view_revision } });
    assert.equal(stale.structuredContent.diagnostics[0].code, 'PANEL_REVISION_MISMATCH');
  } finally { await session.close(); }
});

test('entry and workspace config changes invalidate cached health and bodies', async () => {
  const target = await counted('health');
  const session = await connect(target.root, target.config);
  try {
    const read = () => session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    await read();
    const coldDoctors = (await target.calls()).filter(call => call.argv[0] === 'doctor').length;
    await appendFile(target.wrapper, '\n// A compatible launcher update.\n');
    assert.match((await read()).structuredContent.data.body, /exactly 3 times/);
    assert.equal((await target.calls()).filter(call => call.argv[0] === 'doctor').length, coldDoctors + 1);
    const config = path.join(target.root, 'config.yml'), original = await readFile(config, 'utf8');
    await writeFile(config, 'invalid: [configuration');
    assert.equal((await read()).structuredContent.status, 'blocked');
    await writeFile(config, original);
    assert.match((await read()).structuredContent.data.body, /exactly 3 times/);
    assert.equal((await target.calls()).filter(call => call.argv[0] === 'doctor').length, coldDoctors + 3);
  } finally { await session.close(); }
});

test('first publication is explicit, passes the guard to the CLI and keeps a published revision', async () => {
  const target = await counted('first-publication');
  await unlink(path.join(target.root, 'artifacts/knowledge.sqlite'));
  const session = await connect(target.root, target.config);
  const call = async (name, args = {}) => (await session.client.callTool({ name, arguments: args })).structuredContent;
  try {
    const info = await call('knowledge_system_info');
    assert.equal(info.data.capabilities.index_initialization, true);
    const missing = await call('knowledge_overview');
    assert.equal(missing.diagnostics[0].code, 'PANEL_VIEW_UNAVAILABLE');
    assert.equal(missing.data.index_state, 'missing');
    const first = await call('knowledge_refresh', { initialize_only: true });
    assert.equal(first.status, 'ok', JSON.stringify(first));
    assert.equal(first.data.card_count, 3);
    const again = await call('knowledge_refresh', { initialize_only: true });
    assert.equal(again.data.view_revision, first.data.view_revision);
    assert.equal((await call('knowledge_overview')).data.view_revision, first.data.view_revision);
    const calls = (await target.calls()).filter(c => c.argv[0] === 'maintain');
    assert.deepEqual(calls.map(c => c.input), [{ initialize_only: true }, { initialize_only: true }]);
  } finally { await session.close(); }
});

for (const version of ['0.26.36', '0.26.38']) {
  test(`CLI ${version} refuses conditional initialization and still supports manual refresh`, async t => {
    const target = await counted('first-publication-' + version);
    await writeFile(target.control, JSON.stringify({ doctor_metadata: { runtime_version: version } }));
    const session = await connect(target.root, target.config);
    t.after(() => session.close());
    const call = async (name, args = {}) => (await session.client.callTool({ name, arguments: args })).structuredContent;
    assert.equal((await call('knowledge_system_info')).data.capabilities.index_initialization, false);
    const result = await call('knowledge_refresh', { initialize_only: true });
    assert.equal(result.diagnostics[0].code, 'KNOWLEDGE_CLI_UPDATE_REQUIRED');
    assert.equal((await target.calls()).some(c => c.argv[0] === 'maintain'), false);
    assert.equal((await call('knowledge_refresh')).status, 'ok');
    assert.deepEqual((await target.calls()).filter(c => c.argv[0] === 'maintain').map(c => c.input), [{}]);
  });
}

test('a body captured before concurrent refresh cannot repopulate the new cache', async () => {
  const target = await counted('late');
  const session = await connect(target.root, target.config);
  try {
    await writeFile(target.control, JSON.stringify({ hold_read: true }));
    const pending = session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    for (let i = 0; i < 200; i++) { try { await readFile(target.captured); break; } catch { await delay(25); } }
    assert.ok(await readFile(target.captured));
    const file = path.join(target.root, 'knowledge/rules/shared.md');
    await writeFile(file, (await readFile(file, 'utf8')).replace('exactly 3 times', 'exactly 6 times'));
    assert.equal((await session.client.callTool({ name: 'knowledge_refresh', arguments: {} })).structuredContent.status, 'ok');
    await writeFile(target.control, JSON.stringify({ hold_read: false }));
    const late = await pending;
    assert.equal(late.isError, true);
    assert.equal(late.structuredContent.diagnostics[0].code, 'KNOWLEDGE_CONTEXT_CHANGED');
    const fresh = await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    assert.match(fresh.structuredContent.data.body, /exactly 6 times/);
  } finally { await writeFile(target.control, JSON.stringify({ hold_read: false })); await session.close(); }
});

test('LRU entry and body budgets bound real published-card caching', async () => {
  const target = await counted('budget');
  let session = await connect(target.root, { ...target.config, cache: { max_entries: 1 } });
  try {
    for (const card_id of ['shared', 'peer', 'shared']) await session.client.callTool({ name: 'knowledge_read', arguments: { card_id } });
    const info = (await session.client.callTool({ name: 'knowledge_system_info', arguments: {} })).structuredContent;
    assert.equal(info.data.cache.entries, 1);
    assert.equal(info.data.cache.evictions, 2);
    assert.equal((await target.calls()).filter(call => call.argv[0] === 'library' && call.argv[1] === 'read').length, 3);
  } finally { await session.close(); }
  session = await connect(target.root, { ...target.config, cache: { max_bytes: 128 } });
  try {
    for (let i = 0; i < 2; i++) await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    assert.equal((await session.client.callTool({ name: 'knowledge_system_info', arguments: {} })).structuredContent.data.cache.entries, 0);
  } finally { await session.close(); }
});

test('host usage events are idempotent and model sessions cannot submit or override attribution', async () => {
  const target = await counted('profile');
  let session = await connect(target.root, { ...target.config, allowed_operations: ['published-read', 'usage-summary', 'usage-sync'] });
  try {
    const sync = (await session.client.listTools()).tools.find(tool => tool.name === 'knowledge_usage_sync');
    assert.ok(sync); assert.equal(sync.inputSchema.properties.events, undefined);
    assert.equal((await session.client.callTool({ name: 'knowledge_usage_sync', arguments: { events: [] } })).isError, true);
    for (const override of [{ events: [] }, { usage_origin: 'background' }, { conversation_id: 'invented' }, { invocation_id: 'invented' }, { profile: 'host' }]) {
      assert.equal((await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared', ...override } })).isError, true);
    }
  } finally { await session.close(); }
  session = await connect(target.root, { ...target.config, profile: 'host', conversation_id: 'real-host-conversation', invocation_id: 'real-host-invocation' });
  try {
    assert.ok((await session.client.listTools()).tools.some(tool => tool.name === 'knowledge_usage_sync'));
    const events = [{ event_id: 'host:answer:1', type: 'citation', card_id: 'shared', title: 'Aster retry', occurred_at: Date.now() },
      { event_id: 'host:read:1', type: 'cache_read', card_id: 'shared', occurred_at: Date.now() }];
    for (let i = 0; i < 2; i++) {
      const synced = await session.client.callTool({ name: 'knowledge_usage_sync', arguments: { events, days: 1, include_card_counts: true } });
      assert.equal(synced.structuredContent.data.totals.citations, 1);
      assert.equal(synced.structuredContent.data.totals.reads, 1);
      assert.deepEqual(synced.structuredContent.data.acknowledged_event_ids, ['host:answer:1', 'host:read:1']);
    }
    for (const event of [{ ...events[0], count: 50 }, { ...events[0], type: 'search' }]) {
      assert.equal((await session.client.callTool({ name: 'knowledge_usage_sync', arguments: { events: [event] } })).isError, true);
    }
  } finally { await session.close(); }
});

test('public-process compatibility fault injection invalidates health for manifest and rule-file metadata', async () => {
  const target = await counted('runtime');
  const runtime = path.join(testRoot, 'runtime-metadata');
  const framework = path.join(runtime, 'runtime/governance/framework.lock.yaml');
  const rule = path.join(runtime, 'runtime/governance/specs/example.yaml');
  const manifest = path.join(runtime, 'runtime/manifest.json');
  await mkdir(path.dirname(rule), { recursive: true });
  await writeFile(manifest, JSON.stringify({ assets: { 'runtime/governance/framework.lock.yaml': { sha256: '1'.repeat(64) } } }));
  await writeFile(framework, JSON.stringify({ files: { example: { path: 'runtime/governance/specs/example.yaml' } } }));
  await writeFile(rule, 'initial: true\n');
  await writeFile(target.control, JSON.stringify({ doctor_metadata: { tool_root: runtime } }));
  const session = await connect(target.root, target.config);
  try {
    const read = () => session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    assert.match((await read()).structuredContent.data.body, /exactly 3 times/);
    await writeFile(target.control, JSON.stringify({ doctor_metadata: { tool_root: runtime, runtime_version: '9.0.0' } }));
    await appendFile(rule, 'changed: true\n');
    assert.equal((await read()).structuredContent.diagnostics[0].code, 'KNOWLEDGE_CLI_INCOMPATIBLE');
    await writeFile(target.control, JSON.stringify({ doctor_metadata: { tool_root: runtime } }));
    assert.match((await read()).structuredContent.data.body, /exactly 3 times/);
    await writeFile(target.control, JSON.stringify({ doctor_metadata: { tool_root: runtime, runtime_version: '9.0.0' } }));
    await appendFile(manifest, '\n');
    assert.equal((await read()).structuredContent.diagnostics[0].code, 'KNOWLEDGE_CLI_INCOMPATIBLE');
    assert.equal((await target.calls()).filter(call => call.argv[0] === 'library' && call.argv[1] === 'read').length, 2);
  } finally { await session.close(); }
});

test('background cache reads do not count and a lost cache-event ACK retries the same event once', async () => {
  const target = await counted('ack');
  let session = await connect(target.root, { ...target.config, profile: 'host', usage_context: { origin: 'background' } });
  try {
    for (let i = 0; i < 3; i++) await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    const summary = await session.client.callTool({ name: 'knowledge_usage_summary', arguments: { days: 1 } });
    assert.equal(summary.structuredContent.data.totals.reads, 0);
  } finally { await session.close(); }
  session = await connect(target.root, target.config);
  try {
    await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    await writeFile(target.control, JSON.stringify({ drop_ack: true }));
    await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    for (let i = 0; i < 200; i++) {
      const controls = JSON.parse(await readFile(target.control, 'utf8'));
      if (!controls.drop_ack) { await delay(100); break; }
      await delay(25);
    }
    const info = (await session.client.callTool({ name: 'knowledge_system_info', arguments: {} })).structuredContent;
    assert.equal(info.data.usage.state, 'incomplete');
    assert.equal(info.data.usage.pending_events, 1);
    const summary = (await session.client.callTool({ name: 'knowledge_usage_summary', arguments: { days: 1 } })).structuredContent;
    assert.equal(summary.data.totals.reads, 2);
    assert.equal(summary.data.pending_sync.state, 'complete');
    const syncs = (await target.calls()).filter(call => call.argv[0] === 'usage' && call.argv[1] === 'sync');
    assert.equal(syncs.length, 2);
    assert.deepEqual(syncs[0].input.events, syncs[1].input.events);
  } finally { await session.close(); }
});

test('environment tools retain actual CLI readiness and restrict installation to explicit host scope', async () => {
  const target = await counted('environment');
  let session = await connect(target.root, target.config);
  try {
    const tools = (await session.client.listTools()).tools.map(tool => tool.name);
    assert.ok(tools.includes('knowledge_environment_check'));
    assert.ok(!tools.includes('knowledge_environment_install'));
    const checked = await session.client.callTool({ name: 'knowledge_environment_check', arguments: {} });
    assert.equal(checked.structuredContent.phase, 'needs_cli');
    assert.equal(checked.structuredContent.data.status, 'needs_cli');
    assert.equal(checked.structuredContent.data.toolkit_version, actualCliVersion());
    assert.ok(checked.structuredContent.data.dependencies.every(dependency => dependency.status === 'ready'));
    const expectedCommand = process.platform === 'win32'
      ? path.join(environment.LOCALAPPDATA, 'HiMate', 'bin', 'knowledge.cmd')
      : path.join(environment.HOME, '.local', 'bin', 'knowledge');
    assert.equal(checked.structuredContent.data.command.path, expectedCommand);
  } finally { await session.close(); }
  session = await connect(target.root, { ...target.config, profile: 'host', allowed_operations: ['environment-check', 'environment-install'] });
  try {
    const installed = await session.client.callTool({ name: 'knowledge_environment_install', arguments: {} });
    assert.equal(installed.structuredContent.status, 'ok', JSON.stringify(installed));
    assert.equal(installed.structuredContent.data.status, 'ready');
    assert.equal((await target.calls()).filter(call => call.argv[0] === 'setup').length, 1);
    assert.ok((await target.calls()).find(call => call.argv[0] === 'setup').argv.includes('--dependencies-only'));
  } finally { await session.close(); }
});
