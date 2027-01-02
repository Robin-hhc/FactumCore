import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises';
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
  await mkdir(root); await mkdir(tool);
  // A single warm public read represents a frozen burst without 1000 slow RPCs.
  // Only the test entry changes recording frequency; the shipped queue/server are used.
  await writeFile(entry, `import { UsageQueue } from ${JSON.stringify(pathToFileURL(path.join(packageRoot, 'src/usage.js')).href)};
const record=UsageQueue.prototype.record;
UsageQueue.prototype.record=function(card){for(let i=0;i<${count};i++)record.call(this,card);clearTimeout(this.timer);this.timer=null;};
await import(${JSON.stringify(pathToFileURL(path.join(packageRoot, 'bin/knowledge-mcp.js')).href)});`);
  await writeFile(cli, `const fs=require('node:fs');const words=process.argv.slice(2),raw=fs.readFileSync(0,'utf8'),request=raw?JSON.parse(raw):{};
fs.appendFileSync(${JSON.stringify(log)},JSON.stringify({words,request})+'\\n');
let state={events:[]};try{state=JSON.parse(fs.readFileSync(${JSON.stringify(state)},'utf8'));}catch{}
let status='ok',diagnostics=[],data;
if(words[0]==='doctor')data={knowledge_root:${JSON.stringify(root)},tool_root:${JSON.stringify(tool)},runtime_version:'0.26.22',rules_digest:'a'.repeat(64)};
else if(words[0]==='library')data={view_revision:'r1',card_id:'card',title:'Card',body:'Frozen evidence.'};
else if(words[1]==='sync'){
 const events=request.events||[];let ids=events.map(e=>e.event_id);
 if(${JSON.stringify(mode)}==='no-progress'&&events.length){status='blocked';ids=[];diagnostics=[{code:'TEST_SYNC_FAILED',message:'Unavailable'}];}
 if(${JSON.stringify(mode)}==='small-progress')ids=ids.slice(0,1);
 state.events=[...new Set([...state.events,...ids])];data={acknowledged_event_ids:ids};
}else data={state:'ready',reads:state.events.length,action:words[1]};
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
  return { ...connected,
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

test('a burst of 1001 cache reads uploads the 1000 accepted events without sending empty batches', async () => {
  const connected = await burstSession({ count: 1001 });
  try {
    const result = await connected.client.callTool({ name: 'knowledge_usage_upload', arguments: {} });
    assert.equal(result.structuredContent.status, 'ok');
    assert.equal(result.structuredContent.data.reads, 1000);
    assert.equal(result.structuredContent.data.state, 'ready');
    const rows = (await connected.rows()).filter(row => row.words[0] === 'usage');
    assert.deepEqual(rows.map(row => row.words[1]), ['sync', 'sync', 'upload']);
    assert.deepEqual(rows.slice(0, 2).map(row => row.request.events.length), [500, 500]);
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
