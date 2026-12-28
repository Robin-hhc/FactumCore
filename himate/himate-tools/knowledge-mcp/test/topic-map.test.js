import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdir, mkdtemp, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { connect, fixture, testRoot } from '../test-support/stdio.js';

const tools = ['graph', 'cards'];
const mapArgs = { scope: 'topics', view_revision: 'R' };
const cardsArgs = { topic_filter: { mode: 'any', tags: ['dscp', 'diffserv'] }, view_revision: 'R', limit: 30 };

async function endpoint(t, version, profile = 'host', allowed_operations = tools) {
  await mkdir(testRoot, { recursive: true });
  const directory = await mkdtemp(path.join(testRoot, 'map-'));
  const root = path.join(directory, 'knowledge');
  await mkdir(root);
  const entry = path.join(directory, 'cli.cjs');
  await writeFile(entry, `const words = process.argv.slice(2), input = require('node:fs').readFileSync(0, 'utf8');
    const data = words[0] === 'doctor'
      ? { knowledge_root: ${JSON.stringify(root)}, runtime_version: ${JSON.stringify(version)}, rules_digest: 'a'.repeat(64) }
      : { view_revision: 'R', action: words.slice(0, 2), args: JSON.parse(input) };
    console.log(JSON.stringify({ schema_version:'2.0', record_kind:'result', status:'ok', phase:'listed', data, diagnostics:[] }));`);
  const session = await connect(root, { profile, allowed_operations, cli: { command: process.execPath, args: [entry] } });
  t.after(() => session.close());
  return (op, args = {}) => session.client.callTool({ name: 'knowledge_' + op, arguments: args });
}

test('the fixed host passes map and page requests with the same revision and no root override', async t => {
  const call = await endpoint(t, '0.26.45');
  assert.equal((await call('system_info')).structuredContent.data.capabilities.topic_map, true);
  for (const [op, args] of [['graph', mapArgs], ['cards', cardsArgs],
    ['cards', { topic_filter: { mode: 'none', tags: [] } }],
    ['cards', { topic_filter: { mode: 'none', tags: Array.from({ length: 10000 }, (_, i) => 'wifi-' + i) } }]]) {
    const { data } = (await call(op, args)).structuredContent;
    assert.deepEqual(data.action, ['library', op]);
    assert.deepEqual(data.args, args);
  }
  for (const topic_filter of [
    { ...cardsArgs.topic_filter, knowledge_root: 'other' }, { mode: 'all', tags: [] },
    { mode: 'any', tags: [' '] }, { mode: 'any', tags: [] }, { mode: 'none', tags: ['x'.repeat(161)] },
    { mode: 'none', tags: Array(10001).fill('a') }, { mode: 'any', tags: Array(700).fill('对'.repeat(140)) }
  ]) assert.equal((await call('cards', { topic_filter })).isError, true);
  assert.equal((await call('graph', { ...mapArgs, knowledge_root: 'other' })).isError, true);
});

for (const version of ['0.26.42', '0.26.43', '0.26.44', '0.26.45']) {
  test(`CLI ${version} gates first search, feedback and map independently without breaking graph or cards`, async t => {
    const call = await endpoint(t, version, 'host', [...tools, 'usage-sync']);
    const { capabilities } = (await call('system_info')).structuredContent.data;
    assert.equal(capabilities.search_initialization_supported, version !== '0.26.42');
    assert.equal(capabilities.feedback_events, ['0.26.44', '0.26.45'].includes(version));
    assert.equal(capabilities.topic_map, version === '0.26.45');
    for (const [op, args] of [['graph', mapArgs], ['cards', cardsArgs]]) {
      const result = (await call(op, args)).structuredContent;
      if (version === '0.26.45') assert.deepEqual(result.data.args, args);
      else assert.equal(result.diagnostics[0].code, 'KNOWLEDGE_CLI_UPDATE_REQUIRED');
    }
    for (const [op, args] of [['graph', { scope: 'global' }], ['cards', { tag: 'radio' }]]) {
      assert.deepEqual((await call(op, args)).structuredContent.data.args, args);
    }
  });
}

test('model and restricted host grants keep only their original input schemas', async t => {
  for (const [profile, operations] of [['model', tools], ['host', ['graph']], ['host', ['cards']]]) {
    const call = await endpoint(t, '0.26.45', profile, operations);
    assert.equal((await call('system_info')).structuredContent.data.capabilities.topic_map, false);
    if (operations.includes('graph')) assert.equal((await call('graph', mapArgs)).isError, true);
    if (operations.includes('cards')) assert.equal((await call('cards', cardsArgs)).isError, true);
  }
});

test('actual CLI map, filtering and revision errors travel through the published host tools', async t => {
  const root = await fixture('map-real');
  const session = await connect(root, { profile: 'host', allowed_operations: tools });
  t.after(() => session.close());
  const call = async (op, args = {}) => (await session.client.callTool({ name: 'knowledge_' + op, arguments: args })).structuredContent;
  const info = await call('system_info');
  const view_revision = info.data.context.view_revision;
  assert.equal(info.data.capabilities.topic_map, true);
  const map = await call('graph', { scope: 'topics', view_revision });
  assert.equal(map.data.total, 3);
  assert.equal(map.data.view_revision, view_revision);
  const topic_filter = { mode: 'any', tags: ['radio'] };
  assert.equal((await call('cards', { topic_filter, view_revision })).data.items.length, 3);
  assert.equal((await call('cards', { topic_filter: { ...topic_filter, mode: 'none' }, view_revision })).data.items.length, 0);
  assert.equal((await call('cards', { topic_filter, tag: 'radio', view_revision })).diagnostics[0].code, 'PANEL_INVALID_REQUEST');
  for (const [op, args] of [['graph', mapArgs], ['cards', cardsArgs]]) {
    assert.equal((await call(op, args)).diagnostics[0].code, 'PANEL_REVISION_MISMATCH');
  }
});
