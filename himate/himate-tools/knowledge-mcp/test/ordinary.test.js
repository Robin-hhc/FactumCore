import test from 'node:test';
import assert from 'node:assert/strict';
import { writeFile, readFile, lstat } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fixture, connect, environment, actualCliVersion } from '../test-support/stdio.js';

test('query guidance is scoped to model connections that can both search and read', async () => {
  const root = await fixture('query-instructions');
  const both = ['published-search', 'published-read'];
  for (const [config, expected] of [
    [{}, true],
    [{ profile: 'model', allowed_operations: both }, true],
    [{ profile: 'host', allowed_operations: both }, false],
    [{ allowed_operations: ['published-search'] }, false],
    [{ allowed_operations: ['published-read'] }, false],
  ]) {
    const session = await connect(root, config);
    try {
      const instructions = session.client.getInstructions();
      if (expected) {
        assert.match(instructions, /hs-knowledge-query/);
        assert.match(instructions, /knowledge_search.*knowledge_read/);
        assert.match(instructions, /citation_markdown/);
        assert.match(instructions, /确认.*原卡链接/);
      } else {
        assert.equal(instructions, undefined);
      }
      if (config.allowed_operations) {
        const tools = (await session.client.listTools()).tools;
        const names = ['knowledge_system_info', ...config.allowed_operations.map(op => op.replace('published-', 'knowledge_'))];
        assert.deepEqual(tools.map(tool => tool.name).sort(), names.sort());
      }
    } finally { await session.close(); }
  }
});

test('ordinary approved repository commit uses the configured CLI without execution reservations', async () => {
  const root = await fixture('ordinary-commit');
  const git = args => { const value = spawnSync('git', ['-C', root, ...args], { env: environment, encoding: 'utf8' }); assert.equal(value.status, 0, value.stderr); return value.stdout.trim(); };
  git(['init', '-b', 'master']); git(['config', 'user.name', 'Isolated MCP A']); git(['config', 'user.email', 'mcp-a@example.invalid']);
  await writeFile(path.join(root, '.gitignore'), '/.scratch/\n/artifacts/\n/.build/\n');
  git(['add', '.']); git(['commit', '-m', 'Initial fixture']); git(['update-ref', 'refs/remotes/origin/master', 'HEAD']);
  await writeFile(path.join(root, 'docs-raw/specs/new.md'), '# Approved new document\n');
  const session = await connect(root);
  try {
    const tools = (await session.client.listTools()).tools;
    assert.ok(tools.some(tool => tool.name === 'knowledge_repo_commit'), 'Old ordinary repository tool remains discoverable');
    const call = async (name, args = {}) => (await session.client.callTool({ name: `knowledge_${name}`, arguments: args })).structuredContent;
    assert.equal((await call('system_info')).data.cli.runtime_version, actualCliVersion());
    assert.equal((await call('repo_status')).status, 'ok');
    assert.equal((await session.client.callTool({ name: 'knowledge_repo_commit', arguments: { approved: false } })).isError, true);
    const committed = await call('repo_commit', { approved: true, message: 'Ordinary explicitly approved update.', upload: false });
    assert.equal(committed.phase, 'committed', JSON.stringify(committed)); assert.equal(git(['rev-parse', 'HEAD']), committed.data.commit_sha);
    await assert.rejects(lstat(path.join(root, 'artifacts/execution')), { code: 'ENOENT' });
    await assert.rejects(lstat(path.join(environment.HOME, '.himate/knowledge-execution')), { code: 'ENOENT' });
    await assert.rejects(lstat(path.join(environment.HOME, '.himate/knowledge-mcp/control')), { code: 'ENOENT' });
  } finally { await session.close(); }
});

test('ordinary discovery preserves the eleven legacy business tools and native source-material delivery without model events', async () => {
  const root = await fixture('ordinary-sources'), session = await connect(root);
  try {
    const tools = (await session.client.listTools()).tools;
    assert.deepEqual(tools.map(tool => tool.name).sort(), ['knowledge_system_info', 'knowledge_search', 'knowledge_read',
      'knowledge_source_list', 'knowledge_source_resolve', 'knowledge_source_extract', 'knowledge_source_renew', 'knowledge_source_release',
      'knowledge_repo_status', 'knowledge_repo_commit', 'knowledge_usage_summary', 'knowledge_usage_sync',
      'knowledge_usage_export', 'knowledge_usage_upload', 'knowledge_usage_upload_status'].sort());
    const call = async (name, args = {}) => (await session.client.callTool({ name: `knowledge_${name}`, arguments: args })).structuredContent;
    const info = await call('system_info');
    assert.deepEqual(Object.values(info.data.operations).sort(), tools.map(tool => tool.name).sort());
    assert.equal((await call('source_list')).status, 'ok');
    const resolved = await call('source_resolve', { source_id: 'code-retry' }); assert.equal(resolved.status, 'ok');
    assert.equal(resolved.data.context.knowledge_root, root); assert.equal(resolved.data.source_receipt, undefined);
    assert.match(await readFile(path.join(root, resolved.data.text_ref), 'utf8'), /retry_limit/);
    const extracted = await call('source_extract', { source_id: 'doc-aster' }); assert.equal(extracted.status, 'ok');
    assert.match(await readFile(path.join(root, extracted.data.original_ref), 'utf8'), /aster/);
    assert.equal((await call('source_renew', { read_id: extracted.data.read_id })).status, 'ok');
    assert.equal((await call('source_release', { read_id: extracted.data.read_id })).status, 'ok');
    assert.equal(tools.find(tool => tool.name === 'knowledge_usage_sync').inputSchema.properties.events, undefined);
    assert.equal((await session.client.callTool({ name: 'knowledge_usage_sync', arguments: { events: [] } })).isError, true);
    assert.equal((await call('usage_sync')).status, 'ok');
  } finally { await session.close(); }
});
