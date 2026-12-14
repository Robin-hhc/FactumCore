import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { connect, fixture, environment, cli, python, packageRoot, testRoot } from '../test-support/stdio.js';

test('each stdio connection requires its own root and ignores legacy CLI defaults', async t => {
  const first = await fixture('explicit-root-first', 'Aster retries exactly 3 times.');
  const second = await fixture('explicit-root-second', 'Aster retries exactly 7 times.');
  const account = path.join(testRoot, 'explicit-root-account');
  const state = path.join(account, '.himate', 'knowledge', 'state', 'binding.json');
  await mkdir(path.dirname(state), { recursive: true });
  const legacy = JSON.stringify({ knowledge_root: first });
  await writeFile(state, legacy);
  const env = { HOME: account, USERPROFILE: account };
  const entry = process.env.KNOWLEDGE_MCP_TEST_ENTRY || path.join(packageRoot, 'bin/knowledge-mcp.js');
  const result = spawnSync(process.execPath, [entry], {
    cwd: second, env: { ...environment, ...env,
      KNOWLEDGE_MCP_CONFIG_JSON: JSON.stringify({ cli: { command: python, args: ['-B', cli] } }) },
    encoding: 'utf8', timeout: 30000, windowsHide: true,
  });
  assert.equal(result.status, 1);
  assert.equal(result.stdout, '');
  assert.match(result.stderr, /KNOWLEDGE_UNCONFIGURED.*--knowledge-root/u);

  async function open(root) {
    const session = await connect(root, {}, undefined, undefined, env);
    t.after(session.close);
    return async () => {
      const reply = (await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } })).structuredContent;
      assert.equal(reply.status, 'ok', JSON.stringify(reply));
      return reply.data.body;
    };
  }

  const readFirst = await open(first);
  const readSecond = await open(second);
  assert.match(await readSecond(), /exactly 7 times/u);
  assert.match(await readFirst(), /exactly 3 times/u);
  assert.equal(await readFile(state, 'utf8'), legacy);
  await writeFile(state, '{invalid');
  const readAgain = await open(second);
  assert.match(await readAgain(), /exactly 7 times/u);
  assert.match(await readFirst(), /exactly 3 times/u);
  assert.equal(await readFile(state, 'utf8'), '{invalid');
});
