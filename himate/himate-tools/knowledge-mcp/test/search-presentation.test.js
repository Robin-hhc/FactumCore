import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import * as adapter from '../src/server.js';
import { fixture, connect, testRoot, python, cli } from '../test-support/stdio.js';

test('empty-search presentation preserves the exact hint and all nine legacy conditional exclusions', () => {
  const message = '  CLI-provided query advice, preserved verbatim.\n';
  const warning = { severity: 'warning', code: 'SEARCH_QUERY_HINT', message };
  const base = { schema_version: '2.0', record_kind: 'result', status: 'ok', phase: 'searched',
    data: { matches: [], view_revision: 'r1', truncated: false }, diagnostics: [{ severity: 'info', code: 'OTHER_NOTE', message: 'Keep this too.' }, warning] };
  const presented = adapter.toolResponse('published-search', base);
  assert.equal(presented.structuredContent, base);
  assert.deepEqual(presented.content, [{ type: 'text', text: JSON.stringify(base) }, { type: 'text', text: message }]);
  assert.equal(presented.isError, undefined);
  for (const [operation, override] of [
    ['published-search', { data: { matches: [{ card_id: 'card-1' }] } }],
    ['published-search', { status: 'failed', phase: 'blocked' }],
    ['published-search', { diagnostics: [{ ...warning, code: 'OTHER_WARNING' }] }],
    ['published-search', { diagnostics: [{ ...warning, severity: 'error' }] }],
    ['published-search', { diagnostics: [{ ...warning, message: ' \n ' }] }],
    ['published-search', { diagnostics: [{ ...warning, message: 42 }] }],
    ['published-search', { diagnostics: [] }], ['published-search', { diagnostics: undefined }],
    ['source-resolve', { phase: 'resolved' }],
  ]) {
    const result = { ...base, ...override }, response = adapter.toolResponse(operation, result);
    assert.equal(response.structuredContent, result);
    assert.deepEqual(response.content, [{ type: 'text', text: JSON.stringify(result) }]);
  }
});

test('actual stdio empty search discovers its Schema and appends the CLI hint without a retry', async () => {
  const root = await fixture('search-presentation'), log = path.join(testRoot, 'hint-requests.jsonl'), wrapper = path.join(testRoot, 'hint-cli.cjs');
  await writeFile(wrapper, `const fs = require('node:fs'); const cp = require('node:child_process');
const input = fs.readFileSync(0, 'utf8'); const args = process.argv.slice(2);
fs.appendFileSync(${JSON.stringify(log)}, JSON.stringify({ args, input: input ? JSON.parse(input) : null })+'\\n');
const result = cp.spawnSync(${JSON.stringify(python)}, ['-B', ${JSON.stringify(cli)}, ...args], { input, env: process.env });
if (result.stdout) process.stdout.write(result.stdout); if (result.stderr) process.stderr.write(result.stderr);
process.exit(result.status === null ? 1 : result.status);
`);
  const session = await connect(root, { cli: { command: process.execPath, args: [wrapper] } });
  try {
    assert.ok((await session.client.listTools()).tools.some(tool => tool.name === 'knowledge_search'));
    const args = { query: 'how can you verify a nonexistent wireless protocol configuration and implementation', tags: ['current-release'], top_k: 10 };
    const response = await session.client.callTool({ name: 'knowledge_search', arguments: args });
    const result = response.structuredContent, hint = result.diagnostics.find(item => item.code === 'SEARCH_QUERY_HINT');
    assert.equal(result.status, 'ok'); assert.equal(result.phase, 'searched'); assert.deepEqual(result.data.matches, []);
    assert.equal(hint.severity, 'warning'); assert.ok(hint.message.trim());
    assert.deepEqual(response.content, [{ type: 'text', text: JSON.stringify(result) }, { type: 'text', text: hint.message }]);
    const searches = (await readFile(log, 'utf8')).trim().split('\n').map(JSON.parse).filter(row => row.args[0] === 'library' && row.args[1] === 'search');
    assert.equal(searches.length, 1); assert.deepEqual(searches[0].input, args);
  } finally { await session.close(); }
});
