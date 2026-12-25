import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { fixture, connect, environment, packageRoot, cli, python } from '../test-support/stdio.js';

async function fromEnvironment(root, value) {
  const transport = new StdioClientTransport({ command: process.execPath,
    args: [process.env.KNOWLEDGE_MCP_TEST_ENTRY || path.join(packageRoot, 'bin/knowledge-mcp.js'), '--knowledge-root', root],
    env: { ...environment, KNOWLEDGE_MCP_CONFIG_JSON: value }, stderr: 'pipe' });
  let stderr = ''; transport.stderr?.on('data', chunk => { stderr += chunk; });
  const client = new Client({ name: 'environment-launch-test', version: '1' });
  return { client, transport, stderr: () => stderr, close: () => client.close() };
}

test('native-root stdio startup consumes trusted JSON env without a caller-side configuration path', async () => {
  const root = await fixture('config-env');
  const session = await fromEnvironment(root, JSON.stringify({ cli: { command: python, args: ['-B', cli] }, profile: 'host',
    execution_id: 'remote:test', usage_context: { origin: 'background' }, allowed_operations: ['published-read', 'usage-summary'] }));
  try {
    await session.client.connect(session.transport);
    const call = async (name, args = {}) => (await session.client.callTool({ name: `knowledge_${name}`, arguments: args })).structuredContent;
    const info = await call('system_info'); assert.equal(info.status, 'ok', JSON.stringify(info));
    assert.equal(info.data.package_version, '0.4.20'); assert.equal(info.data.profile, 'host');
    assert.equal(info.data.capabilities.index_initialization, false);
    assert.equal(Object.hasOwn(info.data.operations, 'refresh'), false);
    assert.equal(info.data.context.execution_id, 'remote:test'); assert.equal(info.data.context.knowledge_root, root);
    assert.equal((await call('read', { card_id: 'shared' })).status, 'ok');
    assert.equal((await call('usage_summary', { days: 1, include_card_counts: true })).data.totals.reads, 0);
  } finally { await session.close(); }
});

test('an explicit config file wins before a malformed environment config is parsed', async () => {
  const root = await fixture('config-priority'), session = await connect(root, { allowed_operations: ['published-read'] }, Client, StdioClientTransport,
    { KNOWLEDGE_MCP_CONFIG_JSON: '{malformed JSON must be ignored' });
  try {
    const info = (await session.client.callTool({ name: 'knowledge_system_info', arguments: {} })).structuredContent;
    assert.equal(info.status, 'ok'); assert.equal(info.data.profile, 'model');
    assert.deepEqual(Object.keys(info.data.operations).sort(), ['system-info', 'published-read'].sort());
  } finally { await session.close(); }
});

test('malformed or nonobject environment config fails startup rather than falling back to another CLI', async () => {
  const root = await fixture('config-invalid');
  for (const value of ['{malformed', '[]']) {
    const session = await fromEnvironment(root, value);
    try { await assert.rejects(session.client.connect(session.transport)); assert.match(session.stderr(), /JSON|configuration/iu); }
    finally { await session.close(); }
  }
});
