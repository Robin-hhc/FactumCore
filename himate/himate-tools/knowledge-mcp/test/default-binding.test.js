import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { fixture, environment, cli, python, packageRoot, testRoot } from '../test-support/stdio.js';

test('default binding is resolved from the real CLI once per MCP connection', async () => {
  const first = await fixture('default-binding-first', 'Aster retries exactly 3 times.');
  const second = await fixture('default-binding-second', 'Aster retries exactly 7 times.');
  const account = path.join(testRoot, 'binding-only-account');
  await mkdir(account, { recursive: true });
  const env = { ...environment, HOME: account, USERPROFILE: account,
    KNOWLEDGE_MCP_CONFIG_JSON: JSON.stringify({ cli: { command: python, args: ['-B', cli] } }) };

  function bind(...args) {
    const reply = spawnSync(python, ['-B', cli, 'bind', ...args, '--json'], {
      cwd: second, env, encoding: 'utf8', timeout: 30000, windowsHide: true
    });
    assert.equal(reply.status, 0, reply.stderr + reply.stdout);
    return JSON.parse(reply.stdout);
  }
  async function connect(root) {
    const client = new Client({ name: 'default-binding-stdio', version: '1' });
    const entry = process.env.KNOWLEDGE_MCP_TEST_ENTRY || path.join(packageRoot, 'bin/knowledge-mcp.js');
    const transport = new StdioClientTransport({ command: process.execPath,
      args: [entry, ...(root ? ['--knowledge-root', root] : [])], cwd: second, env, stderr: 'pipe' });
    let stderr = '';
    transport.stderr?.on('data', chunk => { stderr += chunk; });
    try { await client.connect(transport); }
    catch (error) { await client.close(); error.message += stderr; throw error; }
    return client;
  }
  async function read(client) {
    const reply = (await client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } })).structuredContent;
    assert.equal(reply.status, 'ok', JSON.stringify(reply));
    return reply.data.body;
  }
  await assert.rejects(connect(), /KNOWLEDGE_UNCONFIGURED/u);
  assert.equal(bind(first).data.knowledge_root, first);
  const initial = await connect();
  try {
    const tools = (await initial.listTools()).tools;
    assert.equal(tools.some(tool => tool.name.includes('bind')), false);
    assert.match(await read(initial), /exactly 3 times/u);
    assert.equal(bind(second).data.knowledge_root, second);
    const rebound = await connect();
    try { assert.match(await read(rebound), /exactly 7 times/u); }
    finally { await rebound.close(); }
    assert.match(await read(initial), /exactly 3 times/u);
    const explicit = await connect(first);
    try { assert.match(await read(explicit), /exactly 3 times/u); }
    finally { await explicit.close(); }
  } finally { await initial.close(); }
});
