import test from 'node:test';
import assert from 'node:assert/strict';
import { access, mkdir, readFile, unlink, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fixture, connect, assertPublishedCitation } from '../test-support/stdio.js';

const index = root => path.join(root, 'artifacts', 'knowledge.sqlite');
async function cold(name) {
  const root = await fixture('first-search-' + name);
  await unlink(index(root));
  return root;
}
async function open(t, root, options = {}) {
  const session = await connect(root, { initialize_on_search: true, ...options });
  t.after(() => session.close());
  const call = (name, args = {}) => session.client.callTool({ name: 'knowledge_' + name, arguments: args });
  return { ...session, call, search: async args => (await call('search', { query: 'Aster', ...args })).structuredContent };
}
const code = value => value.diagnostics[0]?.code;
const missing = root => assert.rejects(access(index(root)), { code: 'ENOENT' });

test('single root first query publishes once, replays actual filters and can read and cite the same revision', async t => {
  const root = await cold('one');
  const { call, search, client } = await open(t, root);
  const info = (await call('system_info')).structuredContent.data;
  await missing(root);
  const result = await search({ top_k: 1 });
  assert.equal(result.status, 'ok', JSON.stringify(result.diagnostics));
  assert.ok(result.data.view_revision);
  assert.equal(result.data.matches[0].card_id, 'shared');
  assert.equal(info.capabilities.search_initialization, true);
  const tools = (await client.listTools()).tools;
  assert.equal(tools.find(x => x.name === 'knowledge_search').annotations.readOnlyHint, false);
  const { view_revision } = result.data;
  assertPublishedCitation(await call('read', { card_id: 'shared', view_revision }));
  const warm = await search({ tags: ['absent'] });
  assert.deepEqual(warm.data.matches, []);
  assert.equal(warm.data.view_revision, view_revision);
  const summary = (await call('usage_summary', { days: 1 })).structuredContent.data;
  assert.equal(summary.totals.searches, 2);
  assert.equal(summary.totals.empty_searches, 1);
  assert.equal(summary.totals.reads, 1);
});

test('opt-in is trusted configuration only, not a tool argument, host privilege or pinned search', async t => {
  const root = await cold('deny');
  for (const options of [{ initialize_on_search: false }, { profile: 'host' }]) {
    const { search, call } = await open(t, root, options);
    assert.equal(code(await search()), 'PANEL_VIEW_UNAVAILABLE');
    assert.equal((await call('search', { query: 'Aster', initialize_on_search: true })).isError, true);
  }
  const { call, search } = await open(t, root);
  assert.equal(code(await search({ view_revision: 'older' })), 'PANEL_VIEW_UNAVAILABLE');
  assert.equal(code(await search({ query: '!!!' })), 'QUERY_REQUIRED');
  assert.equal((await call('search', { query: 'Aster', top_k: 50 })).isError, true);
  assert.equal((await call('read', { card_id: 'shared' })).isError, true);
  await missing(root);
  assert.equal((await search({ top_k: 30 })).status, 'ok');
});

test('pending anonymous work blocks first publish and retry after resolving it succeeds', async t => {
  const root = await cold('pending');
  const plan = path.join(root, '.build', 'plan.md');
  await mkdir(path.dirname(plan), { recursive: true });
  await writeFile(plan, 'pending');
  const { search } = await open(t, root);
  assert.equal(code(await search()), 'KNOWLEDGE_INGEST_BUSY');
  await missing(root);
  assert.equal(await readFile(plan, 'utf8'), 'pending');
  await unlink(plan);
  assert.equal((await search()).status, 'ok');
});

test('two MCP processes share a root while a different grant stays untouched, changed grants fail closed', async t => {
  const a = await cold('common');
  const b = await cold('other');
  const session = await open(t, a, { knowledge_roots: [a, b].map((knowledge_root, i) => ({ knowledge_root, name: 'Root' + i })) });
  const fixed = await open(t, a);
  const args = { knowledge_root: a };
  const results = await Promise.all([session.search(args), fixed.search(), session.search(args)]);
  for (const response of results) {
    assert.equal(response.status, 'ok', JSON.stringify(response.diagnostics));
    assert.equal(response.data.matches.length, 1);
    assert.ok(response.data.view_revision);
    assert.equal(response.data.view_revision, results[0].data.view_revision);
  }
  await missing(b);
  await writeFile(session.configPath, '{}');
  assert.equal(code(await session.search({ knowledge_root: b })), 'KNOWLEDGE_CONFIGURATION_CHANGED');
  await missing(b);
});

test('no silent recovery for broken index files', async t => {
  const root = await cold('corrupt');
  await writeFile(index(root), 'broken index file');
  const { search } = await open(t, root);
  assert.equal(code(await search()), 'PANEL_VIEW_UNAVAILABLE');
  assert.equal(await readFile(index(root), 'utf8'), 'broken index file');
});
