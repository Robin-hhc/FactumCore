import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mkdir, writeFile, realpath, readFile, copyFile } from 'node:fs/promises';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { Client as LegacyClient } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport as LegacyTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
import { createHash } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';

import { packageRoot, cli, python, testRoot, environment, invoke, fixture, connect, panelOperations, actualCliVersion, assertPublishedCitation } from '../test-support/stdio.js';

test('large card citations precede the body in both MCP channels on live, cached and host path reads', async t => {
  const root = await fixture('citation-prefix', 'Aster retries. '.repeat(2400) + 'FULL-END');
  const session = await connect(root, { allowed_operations: panelOperations });
  t.after(() => session.close());
  for (const [name, args] of [
    ['knowledge_read', { card_id: 'shared' }],
    ['knowledge_read', { card_id: 'shared' }],
    ['knowledge_read_path', { path: 'knowledge/rules/shared.md' }],
  ]) {
    const response = await session.client.callTool({ name, arguments: args });
    assert.equal(response.structuredContent.status, 'ok');
    assertPublishedCitation(response);
    assert.match(response.structuredContent.data.body, /FULL-END/);
    assert.match(response.structuredContent.data.passages[0].citation_uri, /&paragraph=1$/);
  }
  const info = await session.client.callTool({ name: 'knowledge_system_info', arguments: {} });
  assert.equal(info.structuredContent.data.cache.hits, 2);
});

test('independent stdio discovery searches and reads actual CLI published facts', async () => {
  const root = await fixture('first');
  const session = await connect(root, { allowed_operations: panelOperations });
  try {
    const tools = (await session.client.listTools()).tools;
    assert.deepEqual(tools.map(tool => tool.name).sort(), ['knowledge_cards', 'knowledge_doctor', 'knowledge_graph', 'knowledge_overview', 'knowledge_read', 'knowledge_read_context', 'knowledge_read_path', 'knowledge_refresh', 'knowledge_search', 'knowledge_system_info', 'knowledge_usage_summary', 'knowledge_environment_check'].sort());
    assert.equal(tools.find(tool => tool.name === 'knowledge_search').inputSchema.additionalProperties, false);
    assert.equal(tools.find(tool => tool.name === 'knowledge_graph').inputSchema.properties.limit.maximum, 50);
    assert.equal((await session.client.callTool({ name: 'knowledge_graph', arguments: { card_id: 'shared', limit: 51 } })).isError, true);
    const call = async (name, args = {}) => (await session.client.callTool({ name, arguments: args })).structuredContent;
    const info = await call('knowledge_system_info');
    assert.equal(info.status, 'ok', JSON.stringify(info));
    assert.equal(info.data.contract, 'knowledge/1');
    assert.equal(info.data.cli.runtime_version, actualCliVersion());
    assert.match(info.data.cli.rules_digest, /^[a-f0-9]{64}$/);
    assert.equal(info.data.context.knowledge_root, root);
    assert.equal(info.data.context.execution_id, 'local:test');
    assert.match(info.data.context.root_id, /^[a-f0-9]{32}$/);
    assert.equal(info.data.context.root_id, createHash('sha256').update(`local:test\0${root}`).digest('hex').slice(0, 32));
    const overview = await call('knowledge_overview');
    assert.equal(overview.data.card_count, 3);
    const revision = overview.data.view_revision;
    assert.equal(info.data.context.view_revision, revision);
    const search = await call('knowledge_search', { query: 'Aster', tags: ['radio'], top_k: 3 });
    assert.equal(search.data.matches[0].card_id, 'shared');
    assert.equal(search.data.view_revision, revision);
    const read = await call('knowledge_read', { card_id: 'shared', view_revision: revision });
    assert.match(read.data.body, /Aster retries exactly 3 times/);
    assert.equal(read.data.code_ref[0].evidence_version, undefined);
    assert.equal(read.data.metadata.code_ref[0].evidence_version, undefined);
    assert.match(await readFile(path.join(root, 'knowledge/rules/shared.md'), 'utf8'), /internal-baseline/);
    assert.equal(read.data.citation_uri, `knowledge://${info.data.context.root_id}/card/shared?revision=${revision}`);
    assert.deepEqual(read.data.passages.map(p => [p.paragraph, p.excerpt]), [[1, 'Aster retries exactly 3 times.'], [2, 'Wait 10 ms between retries.'], [3, 'Final paragraph.']]);
    assert.equal(read.data.passages[1].citation_uri, `${read.data.citation_uri}&paragraph=2`);
    const cards = await call('knowledge_cards', { limit: 2 });
    assert.equal(cards.data.items.length, 2);
    assert.ok(cards.data.next_cursor);
    assert.equal((await call('knowledge_graph', { scope: 'global' })).data.view_revision, revision);
    assert.equal((await call('knowledge_refresh')).status, 'ok');
    assert.equal((await call('knowledge_read_context')).data.view_revision, revision);
  } finally { await session.close(); }
});

test('strict schemas reject target, usage and limit overrides; CLI errors stay explicit', async () => {
  const root = await fixture('boundaries');
  const session = await connect(root, { allowed_operations: panelOperations });
  try {
    for (const args of [{ query: 'Aster', knowledge_root: 'elsewhere' }, { query: 'Aster', usage_origin: 'background' }, { query: 'Aster', top_k: 31 }, { query: 'Aster', tags: [' '] }]) {
      const response = await session.client.callTool({ name: 'knowledge_search', arguments: args });
      assert.equal(response.isError, true);
    }
    const missing = await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'absent' } });
    assert.equal(missing.isError, true);
    assert.equal(missing.structuredContent.diagnostics[0].code, 'CARD_NOT_FOUND');
    assert.equal(missing.structuredContent.cli_exit_code, 2);
    const found = await session.client.callTool({ name: 'knowledge_read_path', arguments: { path: path.join(root, 'knowledge/rules/shared.md') } });
    assert.equal(found.structuredContent.data.card_id, 'shared');
    for (const target of ['../main/radio/retry.c', 'docs-raw/specs/aster.md', path.join(root, '../../main/radio/retry.c')]) {
      const denied = await session.client.callTool({ name: 'knowledge_read_path', arguments: { path: target } });
      assert.equal(denied.isError, true);
    }
  } finally { await session.close(); }
});

test('structured card links follow the published revision, even for a cached target read by path', async () => {
  const root = await fixture('card-ref');
  const session = await connect(root, { allowed_operations: panelOperations });
  const call = async (name, args = {}) => {
    const response = await session.client.callTool({ name, arguments: args });
    assert.ok(!response.isError, JSON.stringify(response.structuredContent.diagnostics));
    return response.structuredContent.data;
  };
  try {
    const base = await call('knowledge_read', { card_id: 'shared' });
    assert.deepEqual(base.backlinks, []); // the existing Markdown link is not a structured reference
    const source = path.join(root, 'knowledge/rules/link.md');
    const original = await readFile(source, 'utf8');
    await writeFile(source, original.replace('{"id":"link"', '{"id":"link","card_ref":[{"card_id":"shared"}]'));
    await call('knowledge_refresh');
    const readBase = () => call('knowledge_read_path', { path: path.join(root, 'knowledge/rules/shared.md') });
    const updated = await readBase();
    assert.notEqual(updated.view_revision, base.view_revision);
    assert.deepEqual(updated.backlinks, [{ card_id: 'link', title: 'Navigation' }]);
    assert.deepEqual((await readBase()).backlinks, updated.backlinks);
    const link = await call('knowledge_read', { card_id: 'link', view_revision: updated.view_revision });
    assert.deepEqual(link.card_ref, [{ card_id: 'shared', title: 'Aster retry' }]);
    assert.deepEqual(link.metadata.card_ref, [{ card_id: 'shared' }]);
    assert.equal(link.card_links[0].card_id, 'shared');
    assert.match(link.citation_uri, /\/card\/link\?revision=/);
    const graph = await call('knowledge_graph', { scope: 'global', view_revision: updated.view_revision });
    assert.deepEqual(graph.edges.filter(e => e.target === 'card/shared'), [
      { source: 'card/link', target: 'card/shared', kind: 'card_ref' },
    ]);
    await writeFile(source, original);
    await call('knowledge_refresh');
    assert.deepEqual((await readBase()).backlinks, []);
  } finally { await session.close(); }
});

test('same card IDs in different roots and changed revisions never return stale facts', async () => {
  const first = await fixture('root-a');
  const second = await fixture('root-b', 'Aster retries exactly 7 times.');
  const a = await connect(first, { allowed_operations: panelOperations }), b = await connect(second, { allowed_operations: panelOperations });
  try {
    const read = async session => (await session.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } })).structuredContent;
    const old = await read(a), other = await read(b);
    assert.match(old.data.body, /exactly 3 times/);
    assert.match(other.data.body, /exactly 7 times/);
    assert.notEqual(old.data.citation_uri.split('/')[2], other.data.citation_uri.split('/')[2]);
    const cardPath = path.join(first, 'knowledge/rules/shared.md');
    await writeFile(cardPath, (await readFile(cardPath, 'utf8')).replace('exactly 3 times', 'exactly 5 times'));
    const refresh = await a.client.callTool({ name: 'knowledge_refresh', arguments: {} });
    assert.notEqual(refresh.structuredContent.data.view_revision, old.data.view_revision);
    const stale = await a.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared', view_revision: old.data.view_revision } });
    assert.equal(stale.isError, true);
    assert.equal(stale.structuredContent.diagnostics[0].code, 'PANEL_REVISION_MISMATCH');
    assert.match((await read(a)).data.body, /exactly 5 times/);
    assert.match((await read(b)).data.body, /exactly 7 times/);
  } finally { await a.close(); await b.close(); }
});

test('legacy SDK client discovers and calls the same server', async () => {
  const root = await fixture('legacy');
  const session = await connect(root, {}, LegacyClient, LegacyTransport);
  try {
    assert.ok((await session.client.listTools()).tools.some(tool => tool.name === 'knowledge_read'));
    const response = await session.client.callTool({ name: 'knowledge_search', arguments: { query: 'Aster' } });
    assert.equal(response.structuredContent.data.matches[0].card_id, 'shared');
  } finally { await session.close(); }
});

test('missing CLI and actual doctor blocked status remain diagnosable over stdio', async () => {
  const root = await fixture('blocked');
  const unavailable = await connect(root, { cli: { command: path.join(testRoot, 'missing-cli.exe'), args: [] } });
  try {
    const response = await unavailable.client.callTool({ name: 'knowledge_system_info', arguments: {} });
    assert.equal(response.isError, true);
    assert.equal(response.structuredContent.status, 'blocked');
    assert.equal(response.structuredContent.data.cli.runtime_version, null);
    assert.equal(response.structuredContent.diagnostics[0].code, 'KNOWLEDGE_CLI_UNAVAILABLE');
  } finally { await unavailable.close(); }
  await writeFile(path.join(root, 'config.yml'), 'invalid: [config');
  const blocked = await connect(root, { allowed_operations: panelOperations });
  try {
    const response = await blocked.client.callTool({ name: 'knowledge_overview', arguments: {} });
    assert.equal(response.isError, true);
    assert.equal(response.structuredContent.status, 'blocked');
    assert.equal(response.structuredContent.phase, 'blocked');
    assert.equal(response.structuredContent.cli_exit_code, 3);
  } finally { await blocked.close(); }
});

test('trusted operation scope controls discovery and rejects in-root CLI entries', async () => {
  const root = await fixture('scope');
  const session = await connect(root, { allowed_operations: ['published-read'] });
  try { assert.deepEqual((await session.client.listTools()).tools.map(tool => tool.name).sort(), ['knowledge_read', 'knowledge_system_info']); }
  finally { await session.close(); }
  const inRoot = await connect(root, { cli: { command: python, args: [path.join(root, 'knowledge/rules/shared.md')] } });
  try {
    const response = await inRoot.client.callTool({ name: 'knowledge_read', arguments: { card_id: 'shared' } });
    assert.equal(response.isError, true);
    assert.equal(response.structuredContent.diagnostics[0].code, 'KNOWLEDGE_CLI_UNAVAILABLE');
  } finally { await inRoot.close(); }
});

test('CLI process faults keep stdout valid MCP and stderr separate; cancellation stops the CLI tree', async () => {
  const root = await fixture('process');
  const fake = path.join(testRoot, 'fault-cli.mjs');
  const marker = path.join(testRoot, 'process-pids.json');
  await writeFile(fake, `import { spawn } from 'node:child_process';
import { writeFileSync } from 'node:fs';
const args = process.argv.slice(2), mode = args[0];
const root = args[args.indexOf('--knowledge-root') + 1];
const envelope = data => ({ schema_version: '2.0', record_kind: 'result', status: 'ok', phase: 'ready', data, diagnostics: [] });
if (args.includes('doctor')) console.log(JSON.stringify(envelope({ knowledge_root: root, runtime_version: mode === 'incompatible' ? '9.0.0' : '0.26.21', rules_digest: '1'.repeat(64) })));
else if (mode === 'stall') {
  const child = spawn(process.execPath, ['-e', 'setInterval(() => {}, 1000)'], { stdio: 'ignore' });
  writeFileSync(${JSON.stringify(marker)}, JSON.stringify([process.pid, child.pid]));
  setInterval(() => {}, 1000);
} else if (mode === 'noise') { console.log('not JSON'); process.exitCode = 5; }
else if (mode === 'signal') { process.stdout.write(JSON.stringify(envelope({ sentinel: true })), () => process.kill(process.pid, 'SIGTERM')); }
else { console.error('CLI_STDERR_SENTINEL'); console.log(JSON.stringify(envelope({ sentinel: true }))); process.exitCode = 9; }
`);
  for (const [mode, code] of [['noise', 'KNOWLEDGE_CLI_PROTOCOL_ERROR'], ['incompatible', 'KNOWLEDGE_CLI_INCOMPATIBLE'], ['signal', 'KNOWLEDGE_CLI_TERMINATED'], ['valid', null]]) {
    const session = await connect(root, { cli: { command: process.execPath, args: [fake, mode] } });
    try {
      const response = await session.client.callTool({ name: 'knowledge_search', arguments: { query: 'Aster' } });
      assert.equal(response.isError, true);
      assert.equal(JSON.parse(response.content[0].text).status, response.structuredContent.status);
      assert.notEqual(response.structuredContent.status, 'ok');
      if (code) assert.equal(response.structuredContent.diagnostics[0]?.code, code);
      else {
        assert.equal(response.structuredContent.cli_exit_code, 9);
        assert.equal(response.structuredContent.data.sentinel, true);
        assert.match(session.stderr(), /CLI_STDERR_SENTINEL/);
      }
    } finally { await session.close(); }
  }
  const session = await connect(root, { cli: { command: process.execPath, args: [fake, 'stall'] } });
  const controller = new AbortController();
  try {
    const pending = session.client.callTool({ name: 'knowledge_search', arguments: { query: 'Aster' } }, { signal: controller.signal })
      .then(value => ({ value }), error => ({ error }));
    let pids;
    for (let i = 0; i < 200; i++) {
      try { pids = JSON.parse(await readFile(marker, 'utf8')); break; } catch { await delay(25); }
    }
    assert.equal(pids?.length, 2, 'External CLI process and descendant started');
    controller.abort();
    assert.ok((await pending).error, 'The MCP client observes cancellation');
    const alive = pid => { try { process.kill(pid, 0); return true; } catch { return false; } };
    for (let i = 0; i < 200 && pids.some(alive); i++) await delay(25);
    assert.deepEqual(pids.map(alive), [false, false], 'The actual CLI process tree stopped');
  } finally { await session.close(); }
});

test('failed OS tree-stop is explicit and blocks later calls instead of claiming cancellation completed', { skip: process.platform !== 'win32' }, async () => {
  const root = await fixture('stop-failure');
  const toolDir = path.join(testRoot, 'failing-os-tool');
  const marker = path.join(testRoot, 'stop-failure-pids.json');
  const fake = path.join(testRoot, 'stop-failure-cli.mjs');
  await mkdir(toolDir, { recursive: true });
  // An actual small OS executable rejects taskkill's argv. This injects failure only at the OS-tool boundary.
  await copyFile(path.join(process.env.SystemRoot, 'System32/whoami.exe'), path.join(toolDir, 'taskkill.exe'));
  await writeFile(fake, `import { spawn } from 'node:child_process'; import { writeFileSync } from 'node:fs';
const args=process.argv.slice(2), root=args[args.indexOf('--knowledge-root')+1];
if(args.includes('doctor')) console.log(JSON.stringify({schema_version:'2.0',record_kind:'result',status:'ok',phase:'ready',data:{knowledge_root:root,runtime_version:'0.26.21',rules_digest:'1'.repeat(64)},diagnostics:[]}));
else if(args.includes('overview')) console.log(JSON.stringify({schema_version:'2.0',record_kind:'result',status:'ok',phase:'listed',data:{view_revision:'r1'},diagnostics:[]}));
else { const child=spawn(process.execPath,['-e','setInterval(()=>{},1000)'],{stdio:'ignore'}); writeFileSync(${JSON.stringify(marker)},JSON.stringify([process.pid,child.pid])); setInterval(()=>{},1000); }
`);
  const session = await connect(root, { cli: { command: process.execPath, args: [fake] } }, Client, StdioClientTransport,
    { PATH: `${toolDir}${path.delimiter}${environment.PATH}` });
  let pids = [];
  try {
    const controller = new AbortController();
    const pending = session.client.callTool({ name: 'knowledge_search', arguments: { query: 'Aster' } }, { signal: controller.signal }).catch(error => error);
    for (let i = 0; i < 200; i++) { try { pids = JSON.parse(await readFile(marker, 'utf8')); break; } catch { await delay(25); } }
    assert.equal(pids.length, 2);
    controller.abort(); await pending;
    await delay(300);
    const response = await session.client.callTool({ name: 'knowledge_system_info', arguments: {} });
    assert.equal(response.isError, true);
    assert.equal(response.structuredContent.diagnostics[0]?.code, 'KNOWLEDGE_STOP_UNCONFIRMED');
  } finally {
    // Fault-injection recovery is test-owned, explicit and independent of the failed PATH tool.
    for (const pid of pids) spawnSync(path.join(process.env.SystemRoot, 'System32/taskkill.exe'), ['/pid', String(pid), '/t', '/f'], { windowsHide: true });
    await session.close();
  }
});

const csc = path.join(process.env.SystemRoot || 'C:/Windows', 'Microsoft.NET/Framework64/v4.0.30319/csc.exe');
test('stdin EOF shutdown is bounded when the actual OS stop tool hangs', { skip: process.platform !== 'win32' || !existsSync(csc) }, async () => {
  const root = await fixture('shutdown-deadline');
  const toolDir = path.join(testRoot, 'hanging-os-tool');
  const marker = path.join(testRoot, 'shutdown-cli-pid.json');
  const toolMarker = path.join(testRoot, 'shutdown-os-pid.txt');
  const source = path.join(toolDir, 'Hang.cs');
  const fake = path.join(testRoot, 'shutdown-cli.mjs');
  const configPath = path.join(testRoot, 'shutdown-config.json');
  await mkdir(toolDir, { recursive: true });
  await writeFile(source, `class Program { static void Main() { System.IO.File.WriteAllText(@"${toolMarker.replaceAll('"', '""')}", System.Diagnostics.Process.GetCurrentProcess().Id.ToString()); System.Threading.Thread.Sleep(60000); } }`);
  const compiled = spawnSync(csc, ['/nologo', `/out:${path.join(toolDir, 'taskkill.exe')}`, source], { encoding: 'utf8', windowsHide: true });
  assert.equal(compiled.status, 0, compiled.stdout + compiled.stderr);
  await writeFile(fake, `import { writeFileSync } from 'node:fs'; const args=process.argv.slice(2), root=args[args.indexOf('--knowledge-root')+1];
if(args.includes('doctor')) console.log(JSON.stringify({schema_version:'2.0',record_kind:'result',status:'ok',phase:'ready',data:{knowledge_root:root,runtime_version:'0.26.21',rules_digest:'1'.repeat(64)},diagnostics:[]}));
else {writeFileSync(${JSON.stringify(marker)},JSON.stringify(process.pid));setInterval(()=>{},1000);}`);
  await writeFile(configPath, JSON.stringify({ cli: { command: process.execPath, args: [fake] } }));
  const server = spawn(process.execPath, [process.env.KNOWLEDGE_MCP_TEST_ENTRY || path.join(packageRoot, 'bin/knowledge-mcp.js'), '--knowledge-root', root, '--config', configPath],
    { env: { ...environment, PATH: `${toolDir}${path.delimiter}${environment.PATH}` }, windowsHide: true });
  let stderr = '', stdout = '', cliPid, toolPid;
  server.stderr.on('data', data => { stderr += data; }); server.stdout.on('data', data => { stdout += data; });
  const exited = new Promise(resolve => server.once('exit', (code, signal) => resolve({ code, signal })));
  try {
    server.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2024-11-05', capabilities: {}, clientInfo: { name: 'shutdown-test', version: '1' } } }) + '\n');
    for (let i = 0; i < 200 && !stdout.includes('"id":1'); i++) await delay(25);
    assert.ok(stdout.includes('"id":1'), stdout);
    server.stdin.write(JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }) + '\n');
    server.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'knowledge_search', arguments: { query: 'Aster' } } }) + '\n');
    for (let i = 0; i < 200; i++) { try { cliPid = JSON.parse(await readFile(marker, 'utf8')); break; } catch { await delay(25); } }
    assert.ok(cliPid);
    const start = Date.now(); server.stdin.end();
    const result = await Promise.race([exited, delay(13000).then(() => null)]);
    assert.ok(result, 'The server exits within the public shutdown deadline plus scheduling allowance');
    assert.equal(result.code, 1);
    assert.ok(Date.now() - start < 13000);
    assert.match(stderr, /KNOWLEDGE_STOP_UNCONFIRMED/);
    for (const line of stdout.trim().split('\n')) assert.doesNotThrow(() => JSON.parse(line));
    toolPid = Number(await readFile(toolMarker, 'utf8'));
    assert.throws(() => process.kill(toolPid, 0), 'The hung OS helper was also stopped');
  } finally {
    for (const pid of [cliPid, toolPid, server.pid].filter(Boolean)) spawnSync(path.join(process.env.SystemRoot, 'System32/taskkill.exe'), ['/pid', String(pid), '/t', '/f'], { windowsHide: true });
  }
});
