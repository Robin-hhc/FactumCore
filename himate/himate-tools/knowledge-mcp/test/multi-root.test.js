import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { mkdir, readFile, rename, unlink, writeFile } from 'node:fs/promises';
import { setTimeout as delay } from 'node:timers/promises';
import { fixture, connect, testRoot, invoke, assertPublishedCitation } from '../test-support/stdio.js';
import { loadConfiguration } from '../src/cli.js';
import { createKnowledgeServer } from '../src/server.js';

test('one stdio session isolates published reads, sources and grants for overlapping card IDs', async t => {
  const a = await fixture('multi-a', 'Aster retries seven times.', 7);
  const b = await fixture('multi-b', 'Aster retries three times.');
  const missing = path.join(testRoot, 'offline');
  const knowledge_roots = [a, b, missing].map((knowledge_root, i) => ({ name: 'Library ' + i, knowledge_root }));
  const session = await connect(a, { knowledge_roots });
  t.after(() => session.close());
  const call = (name, args = {}) => session.client.callTool({ name: 'knowledge_' + name, arguments: args });
  const info = (await call('system_info')).structuredContent.data;
  assert.equal(info.capabilities.multi_root, true);
  assert.deepEqual(info.knowledge_roots.map(r => r.knowledge_root), [a, b, missing]);
  const tools = (await session.client.listTools()).tools;
  assert.equal(tools.length, 8);
  assert.deepEqual(tools.map(t => t.name).sort(), Object.values(info.operations).sort());
  assert.ok(!tools.some(t => /commit|workflow|register|upload|install|maintain/.test(t.name)));
  for (const tool of tools.filter(t => t.name !== 'knowledge_system_info')) {
    assert.ok(tool.inputSchema.required.includes('knowledge_root'));
    assert.deepEqual(tool.inputSchema.properties.knowledge_root.enum, [a, b, missing]);
  }
  for (const knowledge_root of [undefined, path.join(testRoot, 'other'), missing]) {
    assert.equal((await call('search', { query: 'Aster', knowledge_root })).isError, true);
  }
  const [first, second] = await Promise.all([a, b].map(async knowledge_root => {
    const search = (await call('search', { query: 'Aster', knowledge_root })).structuredContent;
    assert.equal(search.status, 'ok', JSON.stringify(search));
    assert.equal(search.data.knowledge_root, knowledge_root);
    assert.equal(search.data.context.execution_id, 'local:test');
    assert.equal(search.data.matches[0].card_id, 'shared');
    return search.data;
  }));
  assert.notEqual(first.root_id, second.root_id);
  for (const [target, body] of [[first, /seven/], [second, /three/], [first, /seven/]]) {
    const { knowledge_root, root_id, view_revision } = target;
    const response = await call('read', { knowledge_root, card_id: 'shared', view_revision });
    assertPublishedCitation(response);
    const result = response.structuredContent;
    assert.equal(result.status, 'ok', JSON.stringify(result));
    assert.match(result.data.body, body);
    assert.equal(result.data.root_id, root_id);
    assert.equal(result.data.view_revision, view_revision);
    assert.ok(result.data.citation_markdown.includes(root_id));
    const source = (await call('source_resolve', { knowledge_root, source_id: 'doc-aster' })).structuredContent;
    assert.equal(source.status, 'ok', JSON.stringify(source));
    assert.equal(source.data.context.root_id, root_id);
  }
  const cache = (await call('system_info')).structuredContent.data.cache;
  assert.equal(cache.entries, 2);
  assert.equal(cache.hits, 1);
  for (const [root, expected] of [[a, 2], [b, 1]]) {
    let reads;
    for (let i = 0; i < 8; i++) {
      reads = invoke(root, ['usage', 'summary']).data.totals.reads;
      if (reads >= expected) break;
      await delay(100);
    }
    assert.equal(reads, expected);
  }
  await writeFile(session.configPath, JSON.stringify({ knowledge_roots: knowledge_roots.slice(1) }));
  assert.equal((await call('read', { knowledge_root: a, card_id: 'shared' })).isError, true);
});

test('an open multi-root reader can see first publication only after a separate fixed-root refresh', async t => {
  const a = await fixture('published-a', 'Aster retries seven times.', 7);
  const b = await fixture('unpublished-b', 'Aster retries three times.');
  const db = path.join(b, 'artifacts/knowledge.sqlite');
  await unlink(db);
  const reader = await connect(a, { knowledge_roots: [{ name: 'A', knowledge_root: a }, { name: 'B', knowledge_root: b }] });
  t.after(() => reader.close());
  const call = async (session, name, args = {}) =>
    (await session.client.callTool({ name: 'knowledge_' + name, arguments: args })).structuredContent;
  const read = knowledge_root => call(reader, 'read', { knowledge_root, card_id: 'shared' });
  const info = await call(reader, 'system_info');
  assert.equal(info.data.capabilities.index_initialization, false);
  assert.equal(Object.hasOwn(info.data.operations, 'refresh'), false);
  const first = await read(a);
  assert.match(first.data.body, /seven/);
  const totals = root => invoke(root, ['usage', 'summary']).data.totals;
  const before = totals(a);
  const missing = await read(b);
  assert.equal(missing.diagnostics[0].code, 'PANEL_VIEW_UNAVAILABLE');
  assert.equal(missing.data.index_state, 'missing');
  await assert.rejects(readFile(db), { code: 'ENOENT' });

  const writer = await connect(b, { profile: 'host', allowed_operations: ['refresh'] });
  t.after(() => writer.close());
  assert.equal((await call(writer, 'system_info')).data.capabilities.index_initialization, true);
  const published = await call(writer, 'refresh', { initialize_only: true });
  assert.equal(published.status, 'ok', JSON.stringify(published));
  const second = await read(b);
  assert.match(second.data.body, /three/);
  assert.equal(second.data.view_revision, published.data.view_revision);
  assert.notEqual(first.data.root_id, second.data.root_id);
  assert.deepEqual(totals(a), before);
  assert.equal(totals(b).reads, 1);
  const again = await read(a);
  assert.equal(again.data.view_revision, first.data.view_revision);
  assert.equal(again.data.body, first.data.body);
});

test('multi-root grants never overlap fixed roots or workflow credentials', async () => {
  const file = path.join(testRoot, 'invalid-grants.json');
  const root = { name: 'A', knowledge_root: testRoot };
  const check = async (knowledge_roots, extra = {}, ...args) => {
    await writeFile(file, JSON.stringify({ knowledge_roots, ...extra }));
    return loadConfiguration(['--config', file, ...args]);
  };
  await assert.rejects(check([]), /knowledge_roots/);
  await assert.rejects(check([{ ...root, knowledge_root: '.' }]), /native absolute/);
  await assert.rejects(check([root, { ...root, knowledge_root: testRoot + path.sep }]), /Duplicate/);
  await assert.rejects(check([root], {}, '--knowledge-root', testRoot), /either/);
  await assert.rejects(check([root], { profile: 'host', workflow_run_id: 'run' }), /single/);
  await assert.rejects(check([{ ...root, allowed_operations: ['repo-commit'] }]), /named/);
  for (const op of ['repo-commit', 'workflow-claim', 'refresh', 'source-register', 'usage-upload', 'environment-install', 'maintain-audit', 'graph', 'cards']) {
    const config = await check([root], { profile: 'host', allowed_operations: [op] });
    assert.throws(() => createKnowledgeServer(config, {}, 'test'), /only supports query/);
  }
});

test('one-entry lists stay read-only and do not imply a default root', async t => {
  const root = path.join(testRoot, 'restricted', 'himate', 'library');
  await mkdir(root, { recursive: true });
  const session = await connect(root, { allowed_operations: ['published-search'],
    knowledge_roots: [{ name: 'Only', knowledge_root: root }] });
  t.after(() => session.close());
  const tools = (await session.client.listTools()).tools;
  assert.deepEqual(tools.map(tool => tool.name).sort(), ['knowledge_search', 'knowledge_system_info']);
  for (const args of [{ query: 'Aster' }, { query: 'Aster', knowledge_root: root + path.sep },
    { query: 'Aster', knowledge_root: root, library_id: 'unauthorized' }]) {
    assert.equal((await session.client.callTool({ name: 'knowledge_search', arguments: args })).isError, true);
  }
});

test('one cache budget across roots, late revocation, directory replacement and strict CLI payloads', async t => {
  const a = path.join(testRoot, 'slow', 'a', 'root');
  const b = path.join(testRoot, 'slow', 'b', 'root');
  for (const dir of [a, b]) await mkdir(dir, { recursive: true });
  const knowledge_roots = [a, b].map((knowledge_root, i) => ({ name: 'Library ' + i, knowledge_root }));
  const fake = path.join(testRoot, 'multi.cjs');
  const marker = path.join(testRoot, 'held');
  const release = path.join(testRoot, 'release');
  await writeFile(fake, `const fs = require('node:fs');
    const words = process.argv.slice(2), root = words[words.indexOf('--knowledge-root') + 1];
    const args = JSON.parse(fs.readFileSync(0, 'utf8') || '{}');
    if ('knowledge_root' in args || words.filter(w => w === '--knowledge-root').length !== 1) process.exit(1);
    const data = words[0] === 'doctor'
      ? { knowledge_root:root, runtime_version:'0.26.36', rules_digest:'1'.repeat(64) }
      : { card_id:'shared', body:root, view_revision:'same', title:'title' };
    const reply = () => console.log(JSON.stringify({ schema_version:'2.0', record_kind:'result', status:'ok', phase:'read', data, diagnostics:[] }));
    if (args.query === 'hold') {
      fs.writeFileSync(${JSON.stringify(marker)}, root);
      const timer = setInterval(() => { if (fs.existsSync(${JSON.stringify(release)})) { clearInterval(timer); reply(); } }, 25);
    } else reply();`);
  const session = await connect(a, { knowledge_roots, cli: { command: process.execPath, args: [fake] },
    profile: 'host', usage_context: { origin: 'background' }, cache: { max_entries: 1 } });
  t.after(() => session.close());
  const call = (name, args) => session.client.callTool({ name: 'knowledge_' + name, arguments: args });
  const read = knowledge_root => call('read', { knowledge_root, card_id: 'shared' });
  for (const root of [a, b, a]) assert.equal((await read(root)).structuredContent.data.body, root);
  const info = (await call('system_info', {})).structuredContent.data;
  assert.equal(info.cache.entries, 1);
  assert.equal(info.cache.evictions, 2);
  const held = call('search', { knowledge_root: a, query: 'hold' });
  for (let i = 0; i < 100 && !await readFile(marker).catch(() => false); i++) await delay(50);
  assert.equal(await readFile(marker, 'utf8'), a);
  assert.equal((await read(b)).structuredContent.data.body, b);
  await rename(b, b + '-old');
  await mkdir(b);
  assert.equal((await read(b)).structuredContent.diagnostics[0].code, 'KNOWLEDGE_ROOT_MISMATCH');
  await writeFile(session.configPath, '{}');
  await writeFile(release, 'ok');
  const late = (await held).structuredContent;
  assert.equal(late.diagnostics[0].code, 'KNOWLEDGE_CONFIGURATION_CHANGED');
  assert.equal(late.data.body, undefined);
});
