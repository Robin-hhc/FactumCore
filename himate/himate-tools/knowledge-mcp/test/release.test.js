import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

test('the release declares a fixed tested CLI pair and a rootless version command', async () => {
  const manifest = JSON.parse(await readFile(new URL('../package.json', import.meta.url), 'utf8'));
  const lock = JSON.parse(await readFile(new URL('../package-lock.json', import.meta.url), 'utf8'));
  assert.equal(manifest.version, '0.4.15');
  assert.deepEqual(manifest.knowledgeCompatibility, { contract: 'knowledge/1',
    cli: { version: '0.26.36', range: '>=0.26.21 <0.27.0' }, managedUpdates: 1, requestBudgets: 1, multiRoot: 1 });
  assert.equal(lock.version, '0.4.15'); assert.equal(lock.packages[''].version, '0.4.15');
  const result = spawnSync(process.execPath, [fileURLToPath(new URL('../bin/knowledge-mcp.js', import.meta.url)), '--version'],
    { encoding: 'utf8', windowsHide: true });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim(), 'knowledge-mcp 0.4.15');
});
