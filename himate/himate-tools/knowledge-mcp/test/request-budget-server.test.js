import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, readFile } from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL, fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { CliRunner } from '../src/cli.js';
import { RequestBudget } from '../src/request-context.js';
import requestBudgets from '../src/request-budgets.cjs';

const packageRoot = fileURLToPath(new URL('..', import.meta.url));
const testRoot = process.env.KNOWLEDGE_MCP_TEST_ROOT;
if (!testRoot) throw new Error('Set KNOWLEDGE_MCP_TEST_ROOT to an isolated test directory');

async function session({ mode = 'normal', readMs = 200, managedCliVerified = false } = {}) {
  await mkdir(testRoot, { recursive: true });
  const directory = await mkdtemp(path.join(testRoot, 'request-budget-'));
  const root = path.join(directory, 'knowledge'), tool = path.join(directory, 'tool');
  await mkdir(root); await mkdir(path.join(tool, 'runtime'), { recursive: true });
  await writeFile(path.join(tool, 'runtime/manifest.json'), JSON.stringify({ version: '0.26.25', files: {}, assets: {} }));
  await writeFile(path.join(root, 'config.yml'), 'revision: initial\n');
  const entry = path.join(directory, 'server.mjs'), log = path.join(directory, 'calls.jsonl');
  await writeFile(entry, `
import { serveStdio } from ${JSON.stringify(import.meta.resolve('@modelcontextprotocol/server/stdio'))};
import { createKnowledgeServer } from ${JSON.stringify(pathToFileURL(path.join(packageRoot, 'src/server.js')).href)};
import { failure } from ${JSON.stringify(pathToFileURL(path.join(packageRoot, 'src/cli.js')).href)};
import { appendFile } from 'node:fs/promises';
import { setTimeout as delay } from 'node:timers/promises';
const root=${JSON.stringify(root)}, tool=${JSON.stringify(tool)}, mode=${JSON.stringify(mode)};
const signals=new WeakMap();let nextSignal=0;
const ok=(data,phase='listed')=>({schema_version:'2.0',record_kind:'result',status:'ok',phase,data,diagnostics:[]});
const runner={async run(words,request,signal,timeout){
 if(!signals.has(signal))signals.set(signal,++nextSignal);
 await appendFile(${JSON.stringify(log)},JSON.stringify({words,signal:signals.get(signal),timeout})+'\\n');
 if(words.includes('--environment-only')||words[0]==='setup'){
   if(mode==='late-success'||mode==='stop-unconfirmed')await delay(60);
   if(mode==='stop-unconfirmed')return this.stopFailure=failure('KNOWLEDGE_STOP_UNCONFIRMED','Injected stop uncertainty.','blocked');
   return ok({status:'ready',toolkit_version:'0.26.25',dependencies:[],diagnostics:[]},'ready');
 }
 await delay(60,undefined,{signal});
 if(words[0]==='doctor')return ok({knowledge_root:root,tool_root:tool,runtime_version:'0.26.25',rules_digest:'a'.repeat(64)},'ready');
 return ok({view_revision:'r1',card_id:'card',title:'Card',body:'Frozen request-budget evidence.'});
}};
let instance;const handle=serveStdio(()=>instance=createKnowledgeServer({root,root_id:'a'.repeat(32),execution_id:'local:budget',profile:'host',usage_origin:'background',managedCliVerified:${managedCliVerified},allowed_operations:['system-info','published-read','refresh','environment-check','environment-install']},runner,'0.4.3',
 {timeouts:{read_ms:${readMs},refresh_ms:500,environment_ms:1000,shutdown_ms:10000}}),{legacy:'serve',onerror:error=>console.error(error.message)});
process.stdin.on('end',async()=>{instance.stopUsage();await handle.close();});
`);
  const transport = new StdioClientTransport({ command: process.execPath, args: [entry], stderr: 'pipe' });
  let stderr = ''; transport.stderr?.on('data', value => { stderr += value; });
  const client = new Client({ name: 'request-budget-test', version: '1' });
  try { await client.connect(transport); }
  catch (error) { await client.close(); error.message += '\n' + stderr; throw error; }
  return { root, client, close: () => client.close(),
    calls: async () => (await readFile(log, 'utf8')).trim().split('\n').filter(Boolean).map(JSON.parse) };
}

test('real stdio advertises total budgets and a changed health stamp permits all read prerequisites', async () => {
  const target = await session();
  try {
    const call = async (name, args = {}) => (await target.client.callTool({ name, arguments: args })).structuredContent;
    const info = await call('knowledge_system_info');
    assert.equal(info.status, 'ok', JSON.stringify(info));
    assert.equal(info.data.timeouts.request_budget_version, 1);
    assert.equal(requestBudgets.readRequestBudget(info.data, 'published-read'), 12000);
    assert.equal(info.data.timeouts.operations_ms['published-read'], 200);
    assert.equal((await call('knowledge_read', { card_id: 'card' })).status, 'ok');
    const before = (await target.calls()).length;
    await writeFile(path.join(target.root, 'config.yml'), 'revision: changed health stamp\n');
    const result = await call('knowledge_read', { card_id: 'card' });
    assert.equal(result.status, 'ok', JSON.stringify(result));
    const calls = (await target.calls()).slice(before);
    assert.deepEqual(calls.map(row => row.words.slice(0, 2)), [['doctor'], ['library', 'overview'], ['library', 'read']]);
    assert.equal(new Set(calls.map(row => row.signal)).size, 1, 'Health, publication and main work share one request signal');
  } finally { await target.close(); }
});

test('an exhausted request never publishes a late success', async () => {
  const target = await session({ mode: 'late-success', readMs: 10 });
  try {
    const response = await target.client.callTool({ name: 'knowledge_environment_check', arguments: {} });
    assert.equal(response.isError, true);
    assert.equal(response.structuredContent.diagnostics[0].code, 'KNOWLEDGE_REQUEST_TIMEOUT');
  } finally { await target.close(); }
});

test('stop uncertainty remains the resource fence after the same request deadline expires', async () => {
  const target = await session({ mode: 'stop-unconfirmed', readMs: 10 });
  try {
    const response = await target.client.callTool({ name: 'knowledge_environment_check', arguments: {} });
    assert.equal(response.isError, true);
    assert.equal(response.structuredContent.diagnostics[0].code, 'KNOWLEDGE_STOP_UNCONFIRMED');
    const later = await target.client.callTool({ name: 'knowledge_system_info', arguments: {} });
    assert.equal(later.structuredContent.diagnostics[0].code, 'KNOWLEDGE_STOP_UNCONFIRMED');
    assert.equal(later.structuredContent.data.contract, 'knowledge/1');
    assert.equal(later.structuredContent.data.timeouts.request_budget_version, 1);
  } finally { await target.close(); }
});

test('the real CLI runner stops its process tree when the shared request deadline expires', async () => {
  await mkdir(testRoot, { recursive: true });
  const directory = await mkdtemp(path.join(testRoot, 'budget-runner-'));
  const entry = path.join(directory, 'cli.cjs'), marker = path.join(directory, 'pid');
  await writeFile(entry, `require('node:fs').writeFileSync(${JSON.stringify(marker)},String(process.pid));setInterval(()=>{},1000);`);
  const runner = new CliRunner({ root: directory, cli: { command: process.execPath, args: [entry] } });
  const budget = new RequestBudget(250);
  try {
    const result = await runner.run(['library', 'read'], {}, budget.signal, 30000);
    assert.equal(budget.expired(), true);
    // The clamped stage timer and the shared abort may become runnable on the
    // same turn; the server translates either into the public request timeout.
    assert.match(result.diagnostics[0].code, /^KNOWLEDGE_(?:CANCELLED|CLI_TIMEOUT)$/u);
    assert.equal(runner.active.size, 0);
    const pid = Number(await readFile(marker, 'utf8'));
    assert.throws(() => process.kill(pid, 0), 'The owned CLI actually stopped');
  } finally { budget.dispose(); await runner.close(); }
});

test('verified npm argv uses dependency-only environment checks and setup preflight', async () => {
  const target = await session({ managedCliVerified: true });
  try {
    const check = await target.client.callTool({ name: 'knowledge_environment_check', arguments: { capability: 'documents' } });
    assert.equal(check.structuredContent.data.status, 'ready');
    const install = await target.client.callTool({ name: 'knowledge_environment_install', arguments: {} });
    assert.equal(install.structuredContent.data.status, 'ready');
    assert.deepEqual((await target.calls()).map(call => call.words), [
      ['doctor', '--environment-only', '--dependencies-only', '--capability', 'documents'],
      ['doctor', '--environment-only', '--dependencies-only'],
      ['setup', '--dependencies-only']
    ]);
  } finally { await target.close(); }
});
