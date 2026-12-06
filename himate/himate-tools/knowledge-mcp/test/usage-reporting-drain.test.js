import test from 'node:test';
import assert from 'node:assert/strict';
import { access, mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { connect, packageRoot, testRoot } from '../test-support/stdio.js';

async function burstSession({ count = 750, mode = 'ack' } = {}) {
  await mkdir(testRoot, { recursive: true });
  const directory = await mkdtemp(path.join(testRoot, 'reporting-drain-'));
  const root = path.join(directory, 'knowledge'), tool = path.join(directory, 'tool');
  const cli = path.join(directory, 'cli.cjs'), entry = path.join(directory, 'seed.mjs');
  const log = path.join(directory, 'calls.jsonl'), state = path.join(directory, 'state.json');
  const gapStarted = path.join(directory, 'gap-started'), releaseGap = path.join(directory, 'release-gap');
  await mkdir(root); await mkdir(tool);
  // A single warm public read represents a frozen burst without 1000 slow RPCs.
  // Only the test entry changes recording frequency; the shipped queue/server are used.
  await writeFile(entry, `import { UsageQueue } from ${JSON.stringify(pathToFileURL(path.join(packageRoot, 'src/usage.js')).href)};
const record=UsageQueue.prototype.record;
UsageQueue.prototype.record=function(card){for(let i=0;i<${count};i++)record.call(this,card);clearTimeout(this.timer);this.timer=null;};
await import(${JSON.stringify(pathToFileURL(path.join(packageRoot, 'bin/knowledge-mcp.js')).href)});`);
  await writeFile(cli, `const fs=require('node:fs');const words=process.argv.slice(2),raw=fs.readFileSync(0,'utf8'),request=raw?JSON.parse(raw):{};
fs.appendFileSync(${JSON.stringify(log)},JSON.stringify({words,request})+'\\n');
let state={events:[],incomplete:false};try{state=JSON.parse(fs.readFileSync(${JSON.stringify(state)},'utf8'));}catch{}
let status='ok',diagnostics=[],data;
if(words[0]==='doctor')data={knowledge_root:${JSON.stringify(root)},tool_root:${JSON.stringify(tool)},runtime_version:'0.26.22',rules_digest:'a'.repeat(64)};
else if(words[0]==='library')data={view_revision:'r1',card_id:'card',title:'Card',body:'Frozen evidence.'};
else if(words[1]==='sync'){
 const events=request.events||[];let ids=events.map(e=>e.event_id);
 if(${JSON.stringify(mode)}==='no-progress'&&events.length){status='blocked';ids=[];diagnostics=[{code:'TEST_SYNC_FAILED',message:'Unavailable'}];}
 if(${JSON.stringify(mode)}==='small-progress')ids=ids.slice(0,1);
 state.events=[...new Set([...state.events,...ids])];data={acknowledged_event_ids:ids};
 if(request.incomplete===true&&${JSON.stringify(mode)}!=='missing-gap-ack'){state.incomplete=true;data.acknowledged_incomplete=true;}
 if(request.incomplete===true&&${JSON.stringify(mode)}==='wrong-gap-ack')data.acknowledged_event_ids=['unrelated'];
 if(request.incomplete===true&&${JSON.stringify(mode)}==='gap-race'){fs.writeFileSync(${JSON.stringify(gapStarted)},'1');while(!fs.existsSync(${JSON.stringify(releaseGap)}))Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,10);}
}else data={state:state.incomplete?'partial':'ready',coverage:{incomplete:state.incomplete},reads:state.events.length,action:words[1]};
fs.writeFileSync(${JSON.stringify(state)},JSON.stringify(state));
console.log(JSON.stringify({schema_version:'2.0',record_kind:'result',status,phase:status==='ok'?'listed':'blocked',data,diagnostics}));`);
  class SeedTransport extends StdioClientTransport {
    constructor(options) { super({ ...options, args: [entry, ...options.args.slice(1)] }); }
  }
  const connected = await connect(root, { cli: { command: process.execPath, args: [cli] },
    allowed_operations: ['published-read', 'usage-export', 'usage-upload'] }, undefined, SeedTransport);
  for (let i = 0; i < 2; i++) {
    const result = await connected.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'card' } });
    assert.equal(result.isError, undefined, JSON.stringify(result));
  }
  return { ...connected, gapStarted, releaseGap,
    rows: async () => (await readFile(log, 'utf8')).trim().split('\n').map(JSON.parse) };
}

for (const operation of ['export', 'upload']) {
  test(`public ${operation} drains more than 500 cached events before reporting`, async () => {
    const connected = await burstSession();
    try {
      const result = await connected.client.callTool({ name: 'knowledge_usage_' + operation,
        arguments: operation === 'export' ? { knowledge_base_id: 'frozen' } : {} });
      assert.equal(result.structuredContent.status, 'ok');
      assert.equal(result.structuredContent.data.reads, 750);
      const rows = (await connected.rows()).filter(row => row.words[0] === 'usage');
      assert.deepEqual(rows.filter(row => row.words[1] === 'sync').map(row => row.request.events.length), [500, 250]);
      assert.equal(rows.at(-1).words[1], operation);
      assert.equal(rows.some(row => row.request.incomplete === true), false);
    } finally { await connected.close(); }
  });
  test(`public ${operation} refuses failed synchronization without permanently declaring a gap`, async () => {
    const connected = await burstSession({ mode: 'no-progress' });
    try {
      const result = await connected.client.callTool({ name: 'knowledge_usage_' + operation,
        arguments: operation === 'export' ? { knowledge_base_id: 'frozen' } : {} });
      assert.equal(result.isError, true);
      assert.equal(result.structuredContent.diagnostics[0].code, 'USAGE_PENDING');
      const rows = (await connected.rows()).filter(row => row.words[0] === 'usage');
      assert.equal(rows.some(row => row.words[1] === operation), false);
      assert.equal(rows.some(row => row.request.incomplete === true), false);
    } finally { await connected.close(); }
  });
}

test('a dropped cache burst is durably acknowledged as incomplete before public upload', async () => {
  const connected = await burstSession({ count: 1001 });
  try {
    const result = await connected.client.callTool({ name: 'knowledge_usage_upload', arguments: {} });
    assert.equal(result.structuredContent.status, 'ok');
    assert.equal(result.structuredContent.data.reads, 1000);
    assert.equal(result.structuredContent.data.state, 'partial');
    assert.equal(result.structuredContent.data.coverage.incomplete, true);
    const rows = (await connected.rows()).filter(row => row.words[0] === 'usage');
    assert.deepEqual(rows.map(row => row.words[1]), ['sync', 'sync', 'sync', 'upload']);
    assert.deepEqual(rows.at(-2).request, { events: [], incomplete: true });
  } finally { await connected.close(); }
});

test('a missing durable gap ACK blocks reporting after the events drain', async () => {
  const connected = await burstSession({ count: 1001, mode: 'missing-gap-ack' });
  try {
    const result = await connected.client.callTool({ name: 'knowledge_usage_upload', arguments: {} });
    assert.equal(result.isError, true);
    assert.equal(result.structuredContent.diagnostics[0].code, 'USAGE_PENDING');
    assert.equal((await connected.rows()).some(row => row.words[0] === 'usage' && row.words[1] === 'upload'), false);
  } finally { await connected.close(); }
});

test('continuing but small progress has a bounded number of drain batches', async () => {
  const connected = await burstSession({ count: 1000, mode: 'small-progress' });
  try {
    const result = await connected.client.callTool({ name: 'knowledge_usage_upload', arguments: {} });
    assert.equal(result.isError, true);
    assert.equal(result.structuredContent.diagnostics[0].code, 'USAGE_PENDING');
    const rows = (await connected.rows()).filter(row => row.words[0] === 'usage');
    assert.ok(rows.length <= 4);
    assert.equal(rows.some(row => row.words[1] === 'upload' || row.request.incomplete === true), false);
  } finally { await connected.close(); }
});

test('an unrelated event ACK cannot confirm an empty gap declaration', async () => {
  const connected = await burstSession({ count: 1001, mode: 'wrong-gap-ack' });
  try {
    const result = await connected.client.callTool({ name: 'knowledge_usage_upload', arguments: {} });
    assert.equal(result.isError, true);
    assert.equal(result.structuredContent.diagnostics[0].code, 'USAGE_PENDING');
    assert.equal((await connected.rows()).some(row => row.words[1] === 'upload'), false);
  } finally { await connected.close(); }
});

test('new reads arriving during the durable gap ACK stop the report', async () => {
  const connected = await burstSession({ count: 1001, mode: 'gap-race' });
  let reporting;
  try {
    reporting = connected.client.callTool({ name: 'knowledge_usage_upload', arguments: {} });
    const deadline = Date.now() + 5000;
    while (!await access(connected.gapStarted).then(() => true, () => false)) {
      assert.ok(Date.now() < deadline, 'The real gap request must reach the CLI');
      await new Promise(resolve => setTimeout(resolve, 10));
    }
    assert.equal((await connected.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'card' } })).isError, undefined);
    await writeFile(connected.releaseGap, '1');
    const result = await reporting;
    assert.equal(result.isError, true);
    assert.equal(result.structuredContent.diagnostics[0].code, 'USAGE_PENDING');
    assert.equal((await connected.rows()).some(row => row.words[1] === 'upload'), false);
  } finally { await writeFile(connected.releaseGap, '1'); await reporting?.catch(() => {}); await connected.close(); }
});
