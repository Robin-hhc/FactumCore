import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile, writeFile, lstat } from 'node:fs/promises';
import path from 'node:path';
import { fixture, connect, testRoot } from '../test-support/stdio.js';

test('trusted host original-file commands preserve unchanged CLI staging preflight save and native path results', async () => {
  const root = await fixture('host-originals'), staged_path = path.join(testRoot, 'staged-note.md'), bytes = Buffer.from('# Staged source\n\nAster retries three times.\n');
  await writeFile(staged_path, bytes);
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  const session = await connect(root, { profile: 'host', allowed_operations: ['raw-list', 'raw-path', 'raw-mkdir', 'raw-rmdir', 'raw-save', 'intake-categories', 'intake-preflight', 'intake-save'] });
  try {
    const call = async (name, args = {}) => (await session.client.callTool({ name: `knowledge_${name}`, arguments: args })).structuredContent;
    assert.equal((await call('intake_categories')).status, 'ok');
    assert.equal((await call('raw_list', { path: 'specs', limit: 1 })).status, 'ok');
    assert.equal((await call('raw_mkdir', { path: 'empty' })).status, 'ok');
    assert.equal((await call('raw_rmdir', { path: 'empty' })).status, 'ok');
    await assert.rejects(lstat(path.join(root, 'docs-raw/empty')), { code: 'ENOENT' });
    const preflight = await call('intake_preflight', { files: [{ path: 'new.md', staged_path, size: bytes.length, sha256 }] });
    assert.equal(preflight.status, 'ok', JSON.stringify(preflight));
    const saved = await call('intake_save', { category: 'specs', document_path: 'new.md', files: [{ path: 'new.md', staged_path, expected_size: bytes.length, expected_sha256: sha256 }] });
    assert.equal(saved.status, 'ok', JSON.stringify(saved));
    assert.deepEqual(await readFile(path.join(root, 'docs-raw/specs/new.md')), bytes);
    const standalone = await call('raw_save', { path: 'specs/standalone.md', staged_path, expected_size: bytes.length, expected_sha256: sha256 });
    assert.equal(standalone.status, 'ok', JSON.stringify(standalone));
    const located = await call('raw_path', { path: 'docs-raw/specs/standalone.md' });
    assert.equal(located.status, 'ok'); assert.equal(located.data.ref, undefined);
    assert.deepEqual(await readFile(located.data.absolute_path), bytes);
    await assert.rejects(lstat(path.join(root, 'artifacts/execution')), { code: 'ENOENT' });
  } finally { await session.close(); }
});
