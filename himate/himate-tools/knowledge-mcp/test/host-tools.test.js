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
    const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j4WQAAAAASUVORK5CYII=', 'base64');
    const brokenPdf = Buffer.from('%PDF-1.4\ninvalid xref\n');
    const extraFiles = [];
    for (const [name, content] of [['image.png', image], ['broken.pdf', brokenPdf]]) {
      const staged = path.join(testRoot, name);
      await writeFile(staged, content);
      extraFiles.push({ path: name, staged_path: staged, size: content.length,
        sha256: createHash('sha256').update(content).digest('hex') });
    }
    const preflight = await call('intake_preflight', { files: [{ path: 'new.md', staged_path, size: bytes.length, sha256 }, ...extraFiles] });
    assert.equal(preflight.status, 'ok', JSON.stringify(preflight));
    const samples = new Map(preflight.data.items.map(item => [item.path, item.sampling]));
    assert.equal(samples.get('new.md').status, 'sampled');
    assert.equal(samples.get('image.png').status, 'no_text');
    assert.equal(samples.get('broken.pdf').status, 'unreadable');
    for (const sample of samples.values()) assert.equal(typeof sample.message, 'string');
    const manualResponse = await session.client.callTool({ name: 'knowledge_intake_preflight', arguments: { files: [
      { path: 'new.md', staged_path, size: bytes.length, sha256, sample: false }
    ] } });
    assert.notEqual(manualResponse.isError, true, JSON.stringify(manualResponse));
    const manual = manualResponse.structuredContent;
    assert.equal(manual.status, 'ok', JSON.stringify(manual));
    assert.equal(manual.data.items[0].sampling.status, 'skipped');
    assert.equal(manual.data.items[0].excerpt, '');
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
