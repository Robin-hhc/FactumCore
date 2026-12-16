import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fixture, connect, testRoot, python, cli } from '../test-support/stdio.js';
import { extraDefinitions, commands, operationTimeout, workflowControls } from '../src/operations.js';

// Migrates DTO/forwarding vectors from OpenFlow knowledge-server.test.js:
// ordinary repository approval and literal messages; typed source routing;
// workflow business-only arguments. Host binding/owner tests stay in OpenFlow.
test('legacy schemas reject transport overrides and preserve typed original CLI requests', async () => {
  const root = await fixture('legacy-schema'), log = path.join(testRoot, 'legacy-requests.jsonl'), wrapper = path.join(testRoot, 'legacy-cli.cjs');
  await writeFile(wrapper, `const fs = require('node:fs'); const cp = require('node:child_process');
const input = fs.readFileSync(0, 'utf8'); const args = process.argv.slice(2);
fs.appendFileSync(${JSON.stringify(log)}, JSON.stringify({ args, input: input ? JSON.parse(input) : null })+'\\n');
const result = cp.spawnSync(${JSON.stringify(python)}, ['-B', ${JSON.stringify(cli)}, ...args], { input, env: process.env });
if (result.stdout) process.stdout.write(result.stdout); if (result.stderr) process.stderr.write(result.stderr);
process.exit(result.status === null ? 1 : result.status);
`);
  const allowed_operations = [...extraDefinitions.map(([op]) => op), 'published-read', 'published-search', 'doctor'];
  const session = await connect(root, { cli: { command: process.execPath, args: [wrapper] }, profile: 'host', allowed_operations });
  try {
    const tools = (await session.client.listTools()).tools, byName = Object.fromEntries(tools.map(tool => [tool.name, tool]));
    assert.ok(byName.knowledge_search, 'Search rejection vectors must target the discovered search Schema');
    const call = (name, args) => session.client.callTool({ name: `knowledge_${name}`, arguments: args });
    const rows = async () => (await readFile(log, 'utf8')).trim().split('\n').map(JSON.parse);
    const info = (await call('system_info', {})).structuredContent.data;
    assert.deepEqual(Object.values(info.operations).sort(), tools.map(tool => tool.name).sort());
    assert.deepEqual(Object.keys(info.timeouts.operations_ms).sort(), Object.keys(info.operations).sort());
    for (const [op, name] of extraDefinitions) {
      if (workflowControls.includes(op)) {
        assert.equal(info.operations[op], undefined, 'No lifecycle access on legacy connections without a trusted run identity');
        assert.equal(byName[name], undefined);
        continue;
      }
      assert.equal(info.operations[op], name); assert.equal(info.timeouts.operations_ms[op], operationTimeout(op));
      assert.deepEqual(commands(op), op === 'usage-upload-status' ? ['usage', 'upload-status']
        : op.startsWith('intake-') ? ['raw', { 'intake-categories': 'categories', 'intake-preflight': 'preflight', 'intake-save': 'save-package' }[op]] : op.split('-'));
      assert.equal(byName[name].inputSchema.additionalProperties, false);
    }
    assert.equal(byName.knowledge_repo_status.annotations.readOnlyHint, true);
    assert.equal(byName.knowledge_repo_commit.annotations.readOnlyHint, false);
    const before = (await rows()).length;
    for (const [name, args] of [
      ['repo_status', { knowledge_root: '/other' }], ['repo_status', { argv: ['git', 'status'] }],
      ['repo_commit', {}], ['repo_commit', { approved: false }], ['repo_commit', { approved: true, message: ' \n' }],
      ['repo_commit', { approved: true, dts: '' }], ['repo_commit', { approved: true, upload: 'true' }],
      ['repo_commit', { approved: true, root: '/other' }], ['repo_commit', { approved: true, argv: ['git', 'push'] }],
      ['repo_commit', { approved: true, knowledge_root: '/other' }],
      ['repo_commit', { approved: 'true' }], ['repo_commit', { approved: true, message: 1 }], ['repo_commit', { approved: true, dts: {} }],
      ['read', { card_id: 'shared', project_root: '/other-checkout' }],
      ...[{ query: '词'.repeat(161) }, { query: ' '.repeat(160) + '词' }, { query: '词\u0000' },
        { query: '词', tags: Array.from({ length: 17 }, () => 'tag') }, { query: '词', tags: [' \t '] },
        { query: '词', tags: ['词'.repeat(161)] }, { query: '' }, { query: '词', top_k: 31 }].map(args => ['search', args]),
      ...[['source_list', { card_id: 'shared', referenced: true }], ['source_resolve', { source_id: 'doc-aster', snapshot_id: 'snap-2' }],
        ['source_extract', { source_id: 'doc-aster', page_start: 2, page_end: 4 }], ['source_renew', { read_id: 'a'.repeat(32) }],
        ['source_release', { read_id: 'a'.repeat(32) }]].map(([name, args]) => [name, { ...args, knowledge_root: 'elsewhere' }]),
      ['source_renew', { read_id: 'a'.repeat(32), ttl_seconds: 86401 }],
      ['source_release', { read_id: 'a'.repeat(32), ttl_seconds: 86401 }],
      ['source_renew', { read_id: '../unstaged' }], ['source_release', { read_id: '../unstaged' }],
      ['raw_list', { path: '', limit: 101 }], ['intake_preflight', { files: [] }],
      ['ingest_scan', { source: 'docs-raw/specs/aster.md', cwd: '/other' }], ['ingest_scan', { argv: ['anything'] }],
      ['ingest_scan', { knowledge_root: '/other' }], ['ingest_scan', { review_page_budget: 1001 }],
      ['ingest_check', { formal: true }], ['doctor', { environment_only: true }], ['source_register', { kind: 'code' }],
      ['maintain_prepare', { source: '' }], ['patrol_sync', { argv: ['git', 'pull'] }], ['patrol_sync', { sync: { argv: ['git', 'pull'], cwd: 'repo' } }],
    ]) { assert.ok(byName[`knowledge_${name}`], `${name} must be discovered before testing invalid input`); assert.equal((await call(name, args)).isError, true, name); }
    assert.equal((await rows()).length, before, 'Rejected DTOs must not invoke the CLI');
    const requests = [
      ['search', { query: ' ' + '词'.repeat(158) + ' ', tags: Array.from({ length: 16 }, (_, index) => ' ' + `标签${index}`.padEnd(158, '词') + ' '), top_k: 30 }],
      ['source_list', { card_id: 'shared', referenced: true }],
      ['source_resolve', { source_id: 'doc-aster', snapshot_id: 'missing-snapshot', hash: 'a'.repeat(64), commit: 'abcdef0', parser: { nested: { mode: 'original' } } }],
      ['source_extract', { source_id: 'doc-aster', page_start: 2, page_end: 4, page_range: [2, 4], page_preview: true, parser: { original: true } }],
      ['source_renew', { read_id: 'a'.repeat(32), ttl_seconds: 123 }], ['source_release', { read_id: 'a'.repeat(32) }],
      ['repo_commit', { message: '  Subject\n\n[Team] WIFI\nChange-Id: I123\n', dts: ' opaque DTS ', upload: true, approved: true }],
    ];
    for (const [name, args] of requests) {
      const result = await call(name, args), recorded = (await rows()).at(-1);
      assert.deepEqual(recorded.args.slice(0, 2), name === 'search' ? ['library', 'search'] : name.split('_'));
      assert.deepEqual(recorded.input, name === 'search' ? { ...args, query: args.query.trim() } : args);
      if (result.structuredContent.status !== 'ok') assert.equal(result.isError, true, 'Real CLI failures remain visible');
      assert.deepEqual(JSON.parse(result.content[0].text), result.structuredContent);
    }
    // Path admission for workflow grants stays in the host; CLI owns actual root confinement.
    const outside = path.join(testRoot, 'outside.md'); await writeFile(outside, '# Outside secret sentinel\n');
    for (const rawPath of ['docs-raw/specs/aster.md', 'specs/aster.md']) {
      const located = await call('raw_path', { path: rawPath }); assert.equal(located.structuredContent.status, 'ok');
      assert.match(await readFile(located.structuredContent.data.absolute_path, 'utf8'), /aster/u);
    }
    for (const args of [{ path: outside, path_base: 'knowledge-root' }, { path: '../outside.md', path_base: 'knowledge-root' }]) {
      const denied = await call('raw_path', args); assert.equal(denied.isError, true);
      assert.doesNotMatch(JSON.stringify(denied), /Outside secret sentinel/u);
    }
  } finally { await session.close(); }
});

test('usage synchronization discovery explains the distinct model and host inputs', async () => {
  const root = await fixture('usage-description');
  for (const profile of ['model', 'host']) {
    const session = await connect(root, { profile, allowed_operations: ['usage-sync'] });
    try {
      const tool = (await session.client.listTools()).tools.find(tool => tool.name === 'knowledge_usage_sync');
      if (profile === 'model') {
        assert.match(tool.description, /Flush.*pending.*usage/iu); assert.doesNotMatch(tool.description, /host only/iu);
        assert.equal(tool.inputSchema.properties.events, undefined);
      } else {
        assert.match(tool.description, /Trusted host.*events/iu); assert.ok(tool.inputSchema.properties.events);
      }
    } finally { await session.close(); }
  }
});
