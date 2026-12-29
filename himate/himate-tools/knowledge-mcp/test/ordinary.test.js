import test from 'node:test';
import assert from 'node:assert/strict';
import { writeFile, readFile, lstat, rename } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fixture, connect, environment, actualCliVersion, invoke } from '../test-support/stdio.js';

test('model tools carry query guidance without requiring handshake text or an installed Skill', async () => {
  const root = await fixture('query-instructions');
  const both = ['published-search', 'published-read'];
  const skillFirst = /^请先加载并阅读 hs-knowledge-query Skill。/u;
  for (const [config, expected] of [
    [{}, true],
    [{ profile: 'model', allowed_operations: both }, true],
    [{ knowledge_roots: [{ name: 'A', knowledge_root: root },
      { name: 'B', knowledge_root: path.join(root, '../../other') }] }, true],
    [{ profile: 'host', allowed_operations: both }, false],
    [{ allowed_operations: ['published-search'] }, false],
    [{ allowed_operations: ['published-read'] }, false],
    [{ allowed_operations: ['published-read-path'] }, false],
  ]) {
    const session = await connect(root, config);
    try {
      const { tools } = await session.client.listTools();
      const search = tools.find(tool => tool.name === 'knowledge_search')?.description;
      const read = tools.find(tool => ['knowledge_read', 'knowledge_read_path'].includes(tool.name))?.description;
      // Some clients expose tool descriptions without initialize.instructions or a Skill.
      if (config.profile !== 'host') {
        if (expected) assert.ok(search && read);
        for (const text of [search, read].filter(Boolean)) {
          assert.match(text, skillFirst);
          assert.match(text, /不可用.*继续/u);
          if (config.knowledge_roots) assert.match(text, /knowledge_root/);
          else assert.doesNotMatch(text, /knowledge_root|library_id/);
        }
        if (search && read) assert.match(search, /通用协议.*搜空.*knowledge_read.*view_revision/u);
        if (search && !read) assert.doesNotMatch(search, /knowledge_read/);
        if (read) {
          assert.match(read, /data\.truncated.*正文为空.*不能作为依据.*重读/u);
          assert.match(read, /短答.*追问.*确认/u);
          assert.match(read, /citation_markdown.*knowledge:\/\//u);
          assert.match(read, /同一授权库.*重读一次.*库名、卡 ID 和来源.*不拼接.*文件路径/u);
        }
      } else assert.doesNotMatch(search + read, /hs-knowledge-query/);
      const instructions = session.client.getInstructions();
      if (expected) {
        assert.match(instructions, skillFirst);
        if (config.knowledge_roots) assert.match(instructions, /knowledge_system_info.*knowledge_roots/);
        assert.match(instructions, /knowledge_search.*knowledge_read/);
        assert.match(instructions, /citation_markdown/);
        assert.ok(instructions.includes('knowledge://'));
        assert.match(instructions, /重读一次.*库名、卡 ID 和来源.*文件路径/);
        assert.match(instructions, /确认.*原卡链接/);
      } else {
        assert.equal(instructions, undefined);
      }
      if (config.allowed_operations) {
        const names = ['knowledge_system_info', ...config.allowed_operations.map(op => op.replace('published-', 'knowledge_').replaceAll('-', '_'))];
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

test('ordinary discovery exposes read-only source audit and native source-material delivery without model events', async () => {
  const root = await fixture('ordinary-sources'), session = await connect(root);
  try {
    const tools = (await session.client.listTools()).tools;
    assert.deepEqual(tools.map(tool => tool.name).sort(), ['knowledge_system_info', 'knowledge_search', 'knowledge_read',
      'knowledge_source_list', 'knowledge_source_resolve', 'knowledge_source_extract', 'knowledge_source_renew', 'knowledge_source_release',
      'knowledge_maintain_audit', 'knowledge_repo_status', 'knowledge_repo_commit', 'knowledge_usage_summary', 'knowledge_usage_sync',
      'knowledge_usage_export', 'knowledge_usage_upload', 'knowledge_usage_upload_status'].sort());
    const call = async (name, args = {}) => (await session.client.callTool({ name: `knowledge_${name}`, arguments: args })).structuredContent;
    const info = await call('system_info');
    assert.deepEqual(Object.values(info.data.operations).sort(), tools.map(tool => tool.name).sort());
    assert.equal((await call('source_list')).status, 'ok');
    const resolved = await call('source_resolve', { source_id: 'code-retry' }); assert.equal(resolved.status, 'ok');
    assert.equal(resolved.data.context.knowledge_root, root); assert.equal(resolved.data.source_receipt, undefined);
    assert.match(await readFile(path.join(root, resolved.data.text_ref), 'utf8'), /retry_limit/);
    assert.equal(resolved.data.encoding, 'utf-8');
    assert.equal((await call('source_resolve', { source_id: 'doc-aster' })).data.encoding, undefined);
    const extracted = await call('source_extract', { source_id: 'doc-aster' }); assert.equal(extracted.status, 'ok');
    assert.match(await readFile(path.join(root, extracted.data.original_ref), 'utf8'), /aster/);
    assert.equal((await call('source_renew', { read_id: extracted.data.read_id })).status, 'ok');
    assert.equal((await call('source_release', { read_id: extracted.data.read_id })).status, 'ok');
    assert.equal(tools.find(tool => tool.name === 'knowledge_usage_sync').inputSchema.properties.events, undefined);
    assert.equal((await session.client.callTool({ name: 'knowledge_usage_sync', arguments: { events: [] } })).isError, true);
    assert.equal((await call('usage_sync')).status, 'ok');
  } finally { await session.close(); }
});

test('host source resolution passes through the registered GB18030 encoding and exact bytes', async t => {
  const root = await fixture('host-code-encoding');
  const raw = Buffer.from('2f2f20d6d0cec40a', 'hex'); // GB18030 for "// 中文\n"
  await writeFile(path.join(root, '../../main/radio/legacy.c'), raw);
  const source_id = 'legacy';
  invoke(root, ['source', 'register'], { source_id, kind: 'code', path: 'main/radio/legacy.c', encoding: 'gb18030' });
  const session = await connect(root, { profile: 'host', allowed_operations: ['source-resolve'] });
  t.after(() => session.close());
  const result = await session.client.callTool({ name: 'knowledge_source_resolve', arguments: { source_id } });
  const { data, status } = result.structuredContent;
  assert.equal(status, 'ok');
  assert.equal(data.encoding, 'gb18030');
  assert.equal(JSON.parse(result.content[0].text).data.encoding, data.encoding);
  assert.deepEqual(await readFile(path.join(root, data.original_ref)), raw);
  assert.equal((await readFile(path.join(root, data.text_ref), 'utf8')).trim(), '// 中文');
});

test('a fixed model connection reports missing sources and their cards without changing business files', async t => {
  const root = await fixture('ordinary-audit');
  const session = await connect(root, { profile: 'model' });
  t.after(() => session.close());
  const tools = (await session.client.listTools()).tools;
  const audit = tools.find(tool => tool.name === 'knowledge_maintain_audit');
  assert.equal(audit?.annotations?.readOnlyHint, true);
  assert.match(audit.description, /hs-knowledge-maintain/);
  const call = (name, args = {}) => session.client.callTool({ name, arguments: args });
  const original = path.join(root, 'docs-raw/specs/aster.md');
  const saved = path.join(root, '..', 'aster.md');
  const contents = () => Promise.all(['governance/sources.lock.yaml', 'knowledge/rules/shared.md',
    'knowledge/rules/link.md', 'knowledge/rules/peer.md'].map(file => readFile(path.join(root, file), 'utf8')));
  const before = await contents();
  const checkClean = async () => {
    const result = await call(audit.name);
    assert.equal(result.structuredContent.phase, 'passed');
    assert.deepEqual(result.structuredContent.data.findings, []);
  };
  await checkClean();
  await rename(original, saved);
  try {
    const missing = await call(audit.name);
    assert.equal(missing.isError, true);
    assert.equal(missing.structuredContent.status, 'failed');
    assert.equal(missing.structuredContent.phase, 'failed');
    assert.equal(missing.structuredContent.cli_exit_code, 1);
    const findings = missing.structuredContent.data.findings;
    assert.deepEqual(findings, [{ source_id: 'doc-aster', code: 'SOURCE_MISSING', path: 'docs-raw/specs/aster.md' }]);
    const links = await call('knowledge_source_list', { source_id: findings[0].source_id });
    assert.deepEqual(links.structuredContent.data.cards.map(card => card.id).sort(), ['link', 'shared']);
    await assert.rejects(lstat(original), { code: 'ENOENT' });
  } finally { await rename(saved, original); }
  await checkClean();
  assert.deepEqual(await contents(), before);
});

test('default model audit does not expand the host catalog or explicit operation lists', async () => {
  const root = await fixture('audit-disabled');
  for (const config of [{ profile: 'host' }, { allowed_operations: [] }, { allowed_operations: ['source-list'] }]) {
    const session = await connect(root, config);
    try {
      const tools = (await session.client.listTools()).tools;
      assert.ok(!tools.some(tool => tool.name === 'knowledge_maintain_audit'));
      const info = await session.client.callTool({ name: 'knowledge_system_info', arguments: {} });
      assert.equal(Object.hasOwn(info.structuredContent.data.operations, 'maintain-audit'), false);
    } finally { await session.close(); }
  }
});
