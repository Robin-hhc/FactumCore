import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { readFile, lstat } from 'node:fs/promises';
import { fixture, connect, actualCliVersion } from '../test-support/stdio.js';

test('trusted legacy workflow calls retain raw prefixes relative reprocess selection and original CLI publication phases', async () => {
  const root = await fixture('legacy-workflow');
  const allowed_operations = ['doctor', 'raw-path', 'source-register', 'ingest-scan', 'ingest-status', 'ingest-check', 'ingest-commit',
    'maintain-audit', 'maintain-prepare', 'maintain-check', 'maintain-commit', 'patrol-sync', 'patrol-plan', 'patrol-reindex', 'patrol-complete'];
  const session = await connect(root, { allowed_operations });
  try {
    const call = async (name, args = {}) => (await session.client.callTool({ name: `knowledge_${name}`, arguments: args })).structuredContent;
    const info = await call('system_info');
    assert.deepEqual(Object.keys(info.data.operations).sort(), [...allowed_operations, 'system-info'].sort());
    assert.equal(info.data.cli.runtime_version, actualCliVersion());
    const raw = await call('raw_path', { path: 'docs-raw/specs/aster.md' }); assert.equal(raw.status, 'ok', JSON.stringify(raw));
    assert.equal(raw.data.path, 'specs/aster.md');
    const scanned = await call('ingest_scan', { source: 'specs/aster.md', reprocess: true }); assert.equal(scanned.status, 'ok', JSON.stringify(scanned));
    const task = JSON.parse(await readFile(path.join(root, '.build/task.json'), 'utf8'));
    assert.equal(task.source.source_id, 'doc-aster');
    const status = await call('ingest_status'); assert.equal(status.status, 'ok'); assert.equal(status.data.task_sha256, undefined);
    const checked = await call('ingest_check'); assert.notEqual(checked.phase, 'released');
    const deferred = await call('ingest_commit', { defer: true, reason: 'Synthetic original CLI workflow deferred without publishing.' });
    assert.equal(deferred.phase, 'deferred', JSON.stringify(deferred));
    assert.equal((await call('patrol_sync')).phase, 'synced');
    assert.equal((await call('patrol_plan')).status, 'ok');
    assert.equal((await call('patrol_reindex')).status, 'ok');
    await assert.rejects(lstat(path.join(root, 'artifacts/execution')), { code: 'ENOENT' });
  } finally { await session.close(); }
});
