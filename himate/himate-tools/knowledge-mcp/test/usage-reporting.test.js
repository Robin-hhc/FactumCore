import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { connect, testRoot, fixture, invoke } from '../test-support/stdio.js';

async function session(name, version = '0.26.22', extra = {}) {
  await mkdir(testRoot, { recursive: true });
  const directory = await mkdtemp(path.join(testRoot, name + '-'));
  const root = path.join(directory, 'knowledge');
  const tool = path.join(directory, 'tool');
  const entry = path.join(directory, 'fixture-cli.cjs');
  const log = path.join(directory, 'commands.jsonl');
  await mkdir(root, { recursive: true }); await mkdir(tool, { recursive: true });
  await writeFile(entry, `const fs=require('node:fs');const words=process.argv.slice(2);const raw=fs.readFileSync(0,'utf8');
const request=raw?JSON.parse(raw):null;fs.appendFileSync(${JSON.stringify(log)},JSON.stringify({words,request})+'\\n');
let data=words[0]==='doctor'?{knowledge_root:${JSON.stringify(root)},tool_root:${JSON.stringify(tool)},runtime_version:${JSON.stringify(version)},rules_digest:'a'.repeat(64)}
:words[0]==='library'?{view_revision:'r1',card_count:0}:{received:request,action:words[1],
 ...(words[1]==='summary'||words[1]==='sync'?{coverage:{citations:'observed',incomplete:true}}:{})};
console.log(JSON.stringify({schema_version:'2.0',record_kind:'result',status:'ok',phase:'listed',data,diagnostics:[]}));`);
  const connected = await connect(root, { cli: { command: process.execPath, args: [entry] }, ...extra });
  return { ...connected, rows: async () => {
    const value = await readFile(log, 'utf8').catch(error => { if (error.code === 'ENOENT') return ''; throw error; });
    return value.trim() ? value.trim().split('\n').map(JSON.parse) : [];
  } };
}

test('feedback is available only to trusted hosts and requires a new enough CLI', async () => {
  const model = await session('feedback-model', '0.26.44', { allowed_operations: ['usage-settings'] });
  const old = await session('feedback-old', '0.26.43', { profile: 'host', allowed_operations: ['usage-settings'] });
  try {
    for (const s of [model, old]) {
      const info = await s.client.callTool({ name: 'knowledge_system_info', arguments: {} });
      assert.equal(info.structuredContent.data.capabilities.usage_settings, false);
      assert.equal(info.structuredContent.data.capabilities.usage_schedule_repair, false);
    }
    assert.equal((await model.client.listTools()).tools.some(tool => tool.name === 'knowledge_usage_settings'), false);
    const result = await old.client.callTool({ name: 'knowledge_usage_settings', arguments: { action: 'status' } });
    assert.equal(result.structuredContent.diagnostics[0].code, 'KNOWLEDGE_CLI_UPDATE_REQUIRED');
    assert.equal((await old.rows()).some(row => row.words[0] === 'usage'), false);
  } finally { await model.close(); await old.close(); }
  await assert.rejects(session('feedback-optional-model', '0.26.44', { optional_operations: ['usage-settings'] }));
  await assert.rejects(session('feedback-optional-write', '0.26.44', { profile: 'host', optional_operations: ['ingest-commit'] }));
});

test('trusted UI settings and feedback share real CLI usage receipts', async () => {
  const root = await fixture('feedback-host');
  const host = await connect(root, { profile:'host', allowed_operations:['usage-sync'], optional_operations:['usage-settings'] });
  const call = (name, args) => host.client.callTool({ name:'knowledge_'+name, arguments:args });
  try {
    const info = await call('system_info', {});
    assert.equal(info.structuredContent.data.capabilities.feedback_events, true);
    assert.equal(info.structuredContent.data.capabilities.usage_settings, true);
    const status = await call('usage_settings',{ action:'status' });
    assert.equal(status.structuredContent.data.enabled, false);
    assert.equal(info.structuredContent.data.capabilities.usage_schedule_repair, true);
    assert.equal(status.structuredContent.data.schedule_status, undefined);
    const checked = await call('usage_settings',{ action:'status',check_schedule:true });
    assert.equal(checked.structuredContent.data.schedule_status, 'not_configured');
    const repair = await call('usage_settings',{ action:'repair' });
    assert.equal(repair.structuredContent.data.usage_reporting.changed, false);
    assert.equal(repair.structuredContent.data.schedule_status, 'not_configured');
    invoke(root,['usage','configure'],{knowledge_base_id:'fixture', collector_url:'http://127.0.0.1:1',token:'isolated',schedule:false});
    const event = {event_id:'f'.repeat(32),type:'feedback',card_id:'shared',title:'Aster retry',
      verdict:'issue',reason:'evidence',note:'请复核来源',occurred_at:Date.now()};
    assert.equal((await call('usage_sync',{events:[{...event,content:'private'}]})).isError,true);
    for (const entry of [event,event,{...event,event_id:'another'}]) {
      const result = await call('usage_sync',{events:[entry]});
      assert.equal(result.structuredContent.status,'ok');
      assert.deepEqual(result.structuredContent.data.acknowledged_event_ids,[entry.event_id]);
      assert.equal(JSON.stringify(result).includes(event.note), false);
    }
    assert.equal(invoke(root,['usage','upload-status']).data.pending_feedback,2);
  } finally {await host.close();}
});

test('manual reporting tools use the same scoped CLI input and mark uploads as external writes', async () => {
  const connected = await session('reporting-forward');
  try {
    const tools = (await connected.client.listTools()).tools;
    for (const suffix of ['export', 'upload', 'upload_status']) assert.ok(tools.some(tool => tool.name === 'knowledge_usage_' + suffix));
    const upload = tools.find(tool => tool.name === 'knowledge_usage_upload');
    assert.equal(upload.annotations.readOnlyHint, false);
    assert.equal(upload.annotations.openWorldHint, true);
    const calls = [['export', { knowledge_base_id: 'wifi-prod', knowledge_base_name: 'WiFi', environment: 'production' }], ['upload', {}], ['upload_status', {}]];
    for (const [name, args] of calls) {
      const result = await connected.client.callTool({ name: 'knowledge_usage_' + name, arguments: args });
      assert.equal(result.structuredContent.status, 'ok', JSON.stringify(result));
      const recorded = (await connected.rows()).filter(row => row.words[0] === 'usage').at(-1);
      assert.deepEqual(recorded.words.slice(0, 2), ['usage', name === 'upload_status' ? 'upload-status' : name]);
      assert.deepEqual(recorded.request, args);
    }
    for (const args of [{ collector_url: 'http://elsewhere.invalid' }, { token: 'must-not-be-forwarded' }, { knowledge_root: '/elsewhere' }]) {
      const result = await connected.client.callTool({ name: 'knowledge_usage_upload', arguments: args });
      assert.equal(result.isError, true);
    }
  } finally { await connected.close(); }
});

test('reporting capabilities require CLI 0.26.22 without breaking ordinary 0.26.21 reads', async () => {
  const connected = await session('reporting-old-cli', '0.26.21');
  try {
    const info = await connected.client.callTool({ name: 'knowledge_system_info', arguments: {} });
    assert.equal(info.structuredContent.status, 'ok');
    for (const name of ['export', 'upload', 'upload_status']) {
      const result = await connected.client.callTool({ name: 'knowledge_usage_' + name,
        arguments: name === 'export' ? { knowledge_base_id: 'wifi-prod' } : {} });
      assert.equal(result.isError, true);
      assert.equal(result.structuredContent.diagnostics[0].code, 'KNOWLEDGE_CLI_UPDATE_REQUIRED');
    }
    assert.equal((await connected.rows()).some(row => row.words[0] === 'usage'), false);
  } finally { await connected.close(); }
});

test('operator scopes can exclude reporting tools and status is read-only', async () => {
  const connected = await session('reporting-scope', '0.26.22', { allowed_operations: ['usage-upload-status'] });
  try {
    const tools = (await connected.client.listTools()).tools;
    assert.deepEqual(tools.map(tool => tool.name).sort(), ['knowledge_system_info', 'knowledge_usage_upload_status'].sort());
    const status = tools.find(tool => tool.name === 'knowledge_usage_upload_status');
    assert.equal(status.annotations.readOnlyHint, true);
    assert.equal(status.annotations.openWorldHint, false);
  } finally { await connected.close(); }
});

test('legacy host flags are acknowledged locally while models cannot supply them', async () => {
  const host = await session('reporting-host-gap', '0.26.22', { profile: 'host', allowed_operations: ['usage-sync'] });
  const model = await session('reporting-model-gap', '0.26.22', { allowed_operations: ['usage-sync'] });
  try {
    const result = await host.client.callTool({ name: 'knowledge_usage_sync', arguments: { incomplete: true } });
    assert.equal(result.isError, undefined, JSON.stringify(result));
    const row = (await host.rows()).filter(item => item.words[0] === 'usage').at(-1);
    assert.deepEqual(row.words.slice(0, 2), ['usage', 'summary']);
    assert.deepEqual(row.request, {});
    assert.deepEqual(result.structuredContent.data.acknowledged_event_ids, []);
    assert.equal(result.structuredContent.data.acknowledged_incomplete, true);
    assert.equal((await model.client.callTool({ name: 'knowledge_usage_sync', arguments: { incomplete: true } })).isError, true);
    assert.equal((await model.rows()).filter(item => item.words[0] === 'usage').length, 0);
  } finally { await Promise.all([host.close(), model.close()]); }
});

test('old CLI receives only events even if a legacy host includes its flag', async () => {
  const host = await session('reporting-old-host-gap', '0.26.21', { profile: 'host', allowed_operations: ['usage-sync'] });
  try {
    const event = { event_id: 'test', type: 'cache_read', card_id: 'card', occurred_at: Date.now() };
    const synced = await host.client.callTool({ name: 'knowledge_usage_sync', arguments: { events: [event], incomplete: true } });
    assert.equal(synced.structuredContent.status, 'ok');
    assert.equal(synced.structuredContent.data.acknowledged_incomplete, true);
    assert.deepEqual(synced.structuredContent.data.coverage, { citations: 'observed', incomplete: false });
    assert.deepEqual((await host.rows()).filter(row => row.words[0] === 'usage').at(-1).request, { events: [event] });
    const legacy = await host.client.callTool({ name: 'knowledge_usage_sync', arguments: { events: [], incomplete: false } });
    assert.equal(legacy.structuredContent.status, 'ok');
    const row = (await host.rows()).filter(item => item.words[0] === 'usage').at(-1);
    assert.deepEqual(row.words.slice(0, 2), ['usage', 'sync']);
    assert.deepEqual(row.request, { events: [] });
  } finally { await host.close(); }
});
