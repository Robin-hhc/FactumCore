import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { connect, testRoot, packageRoot, environment } from '../test-support/stdio.js';

async function updateSession(extra = {}) {
  await mkdir(testRoot, { recursive: true });
  const directory = await mkdtemp(path.join(testRoot, 'managed-update-'));
  const root = path.join(directory, 'knowledge');
  const tool = path.join(directory, 'tool');
  const entry = path.join(directory, 'cli.cjs');
  const log = path.join(directory, 'calls.jsonl');
  const mode = path.join(directory, 'mode');
  const started = path.join(directory, 'read-started'), release = path.join(directory, 'release-read');
  await mkdir(root); await mkdir(tool); await writeFile(mode, 'ack');
  await writeFile(entry, `const fs=require('node:fs');const words=process.argv.slice(2),raw=fs.readFileSync(0,'utf8'),input=raw?JSON.parse(raw):{};
fs.appendFileSync(${JSON.stringify(log)},JSON.stringify({words,input})+'\\n');
if(words[0]==='library'&&words[1]==='search'&&fs.readFileSync(${JSON.stringify(mode)},'utf8')==='hold'){
fs.writeFileSync(${JSON.stringify(started)},'started');while(!fs.existsSync(${JSON.stringify(release)}))Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,10);}
let data=words[0]==='doctor'?{knowledge_root:${JSON.stringify(root)},tool_root:${JSON.stringify(tool)},runtime_version:'0.26.25',rules_digest:'a'.repeat(64)}
:words[0]==='library'?{view_revision:'r1',card_id:'card',title:'Card',body:'Frozen evidence.'}
:{acknowledged_event_ids:fs.readFileSync(${JSON.stringify(mode)},'utf8')==='ack'?(input.events||[]).map(event=>event.event_id):[]};
console.log(JSON.stringify({schema_version:'2.0',record_kind:'result',status:'ok',phase:'listed',data,diagnostics:[]}));`);
  const connected = await connect(root, { cli: { command: process.execPath, args: [entry] },
    profile: 'host', allowed_operations: ['published-read', 'prepare-update'], ...extra });
  return { ...connected, directory, root, tool, entry, mode, started, release,
    rows: async () => (await readFile(log, 'utf8')).trim().split('\n').filter(Boolean).map(JSON.parse) };
}

test('explicit host preparation drains usage, locks business calls, and is idempotent', async () => {
  const session = await updateSession();
  try {
    const call = (name, args = {}) => session.client.callTool({ name, arguments: args });
    for (let index = 0; index < 2; index++) assert.equal((await call('knowledge_read', { card_id: 'card' })).isError, undefined);
    const result = await call('knowledge_prepare_update');
    assert.equal(result.isError, undefined, JSON.stringify(result));
    assert.equal(result.structuredContent.phase, 'prepared');
    assert.deepEqual(result.structuredContent.data, { drained: true, pending_events: 0, update_ready: true });
    const syncCount = (await session.rows()).filter(row => row.words[0] === 'usage').length;
    const denied = await call('knowledge_read', { card_id: 'card' });
    assert.equal(denied.structuredContent.diagnostics[0].code, 'KNOWLEDGE_MCP_UPDATING');
    assert.equal((await call('knowledge_system_info')).structuredContent.data.update_state, 'prepared');
    assert.deepEqual((await call('knowledge_prepare_update')).structuredContent, result.structuredContent);
    assert.equal((await session.rows()).filter(row => row.words[0] === 'usage').length, syncCount);
  } finally { await session.close(); }
});

test('only an explicitly scoped host can discover update preparation', async () => {
  for (const config of [{ profile: 'model' }, { profile: 'host', allowed_operations: undefined }]) {
    const session = await updateSession(config);
    try {
      const tools = (await session.client.listTools()).tools;
      assert.equal(tools.some(tool => tool.name === 'knowledge_prepare_update'), false);
    } finally { await session.close(); }
  }
});

test('a failed preparation retains events and permits normal work before a retry', async () => {
  const session = await updateSession();
  try {
    await writeFile(session.mode, 'no-ack');
    for (let index = 0; index < 2; index++) await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'card' } });
    const failed = await session.client.callTool({ name: 'knowledge_prepare_update', arguments: {} });
    assert.equal(failed.structuredContent.diagnostics[0].code, 'USAGE_PENDING');
    assert.equal(failed.structuredContent.data.pending_events, 1);
    assert.equal((await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'card' } })).isError, undefined);
    await writeFile(session.mode, 'ack');
    const retried = await session.client.callTool({ name: 'knowledge_prepare_update', arguments: {} });
    assert.equal(retried.structuredContent.data.update_ready, true);
    const batches = (await session.rows()).filter(row => row.words[0] === 'usage').map(row => row.input.events);
    const original = batches[0][0];
    assert.ok(batches.at(-1).some(event => event.event_id === original.event_id && event.occurred_at === original.occurred_at));
  } finally { await session.close(); }
});

test('preparation waits for admitted calls, rejects new calls, and shares one drain', async () => {
  const session = await updateSession({ allowed_operations: ['published-read', 'published-search', 'prepare-update'] });
  let reading, preparing, repeated;
  try {
    for (let index = 0; index < 2; index++) await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'card' } });
    await writeFile(session.mode, 'hold');
    reading = session.client.callTool({ name: 'knowledge_search', arguments: { query: 'frozen' } });
    for (let attempt = 0; attempt < 200; attempt++) {
      if (await readFile(session.started).then(() => true, () => false)) break;
      assert.ok(attempt < 199, 'The real admitted CLI call must start');
      await delay(10);
    }
    let finished = false;
    preparing = session.client.callTool({ name: 'knowledge_prepare_update', arguments: {} }).then(value => { finished = true; return value; });
    repeated = session.client.callTool({ name: 'knowledge_prepare_update', arguments: {} });
    const denied = await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'card' } });
    assert.equal(denied.structuredContent.diagnostics[0].code, 'KNOWLEDGE_MCP_UPDATING');
    await delay(30); assert.equal(finished, false);
    await writeFile(session.mode, 'ack'); await writeFile(session.release, 'release');
    assert.equal((await reading).isError, undefined);
    const result = await preparing;
    assert.equal(result.structuredContent.data.update_ready, true);
    assert.deepEqual((await repeated).structuredContent, result.structuredContent);
  } finally {
    await writeFile(session.mode, 'ack'); await writeFile(session.release, 'release');
    await Promise.allSettled([reading, preparing, repeated].filter(Boolean)); await session.close();
  }
});

for (const { mode, signal } of [{ mode: 'ack' }, { mode: 'no-ack' }, { mode: 'ack', signal: true }]) {
  test(`actual ${signal ? 'SIGTERM' : 'stdin EOF'} ${mode === 'ack' ? 'drains both batches before exit' : 'reports unconfirmed statistics with a nonzero exit'}`,
    { skip: signal && process.platform === 'win32' }, async () => {
    const fixture = await updateSession();
    await fixture.close();
    await writeFile(fixture.mode, mode);
    const seed = path.join(fixture.directory, 'seed.mjs');
    const shutdownReceipt = path.join(fixture.directory, 'shutdown-receipt.json');
    await writeFile(seed, `import {writeFileSync} from 'node:fs';
import {UsageQueue} from ${JSON.stringify(pathToFileURL(path.join(packageRoot, 'src/usage.js')).href)};
process.on('knowledge-mcp-shutdown',receipt=>writeFileSync(${JSON.stringify(shutdownReceipt)},JSON.stringify(receipt)));
const record=UsageQueue.prototype.record;
UsageQueue.prototype.record=function(card){for(let index=0;index<750;index++)record.call(this,card);clearTimeout(this.timer);this.timer=null;};
await import(${JSON.stringify(pathToFileURL(path.join(packageRoot, 'bin/knowledge-mcp.js')).href)});`);
    const config = path.join(fixture.directory, 'raw-config.json');
    await writeFile(config, JSON.stringify({ cli: { command: process.execPath, args: [fixture.entry] }, allowed_operations: ['published-read'] }));
    const child = spawn(process.execPath, [seed, '--knowledge-root', fixture.root, '--config', config], { env: environment, windowsHide: true });
    let stdout = '', stderr = '';
    child.stdout.on('data', chunk => { stdout += chunk; }); child.stderr.on('data', chunk => { stderr += chunk; });
    const exited = new Promise(resolve => child.once('exit', (code, signal) => resolve({ code, signal })));
    let next = 0;
    const request = async (method, params) => {
      const id = ++next;
      child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n');
      // Cold module loading across WSL mounts can take several seconds.
      // Keep the tool-call and shutdown deadlines independent of startup.
      const attempts = method === 'initialize' ? 1000 : 200;
      for (let attempt = 0; attempt < attempts; attempt++) {
        const reply = stdout.split('\n').filter(Boolean).map(line => { try { return JSON.parse(line); } catch { return null; } }).find(item => item?.id === id);
        if (reply) return reply.result;
        if (child.exitCode !== null || child.signalCode !== null) break;
        await delay(10);
      }
      throw new Error('The public stdio request did not finish: ' + method);
    };
    try {
      await request('initialize', { protocolVersion: '2024-11-05', capabilities: {}, clientInfo: { name: 'shutdown-frozen-burst', version: '1' } });
      child.stdin.write(JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }) + '\n');
      for (let index = 0; index < 2; index++) await request('tools/call', { name: 'knowledge_read', arguments: { card_id: 'card' } });
      if (signal) child.kill('SIGTERM'); else child.stdin.end();
      let timeout;
      const outcome = await Promise.race([exited, new Promise(resolve => { timeout = setTimeout(() => resolve(null), 12000); })]);
      clearTimeout(timeout);
      assert.ok(outcome, 'Graceful shutdown is bounded');
      assert.deepEqual(JSON.parse(await readFile(shutdownReceipt, 'utf8')), { processesStopped: true, usageSaved: mode === 'ack' });
      const batches = (await fixture.rows()).filter(row => row.words[0] === 'usage');
      if (mode === 'ack') {
        assert.equal(outcome.code, 0, stderr);
        assert.deepEqual(batches.map(row => row.input.events.length), [500, 250]);
        assert.doesNotMatch(stderr, /KNOWLEDGE_USAGE_INCOMPLETE/);
      } else {
        assert.equal(outcome.code, 1);
        assert.match(stderr, /USAGE_PENDING|KNOWLEDGE_USAGE_INCOMPLETE/);
      }
      for (const line of stdout.trim().split('\n')) assert.doesNotThrow(() => JSON.parse(line));
    } finally { child.kill('SIGKILL'); }
  });
}
