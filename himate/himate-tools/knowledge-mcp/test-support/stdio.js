import assert from 'node:assert/strict';
import { mkdir, writeFile, realpath } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';

export const packageRoot = fileURLToPath(new URL('..', import.meta.url));
export const cli = process.env.KNOWLEDGE_TEST_CLI || path.resolve(packageRoot, '../knowledge-cli/knowledge.py');
export const python = process.env.KNOWLEDGE_TEST_PYTHON;
export const testRoot = process.env.KNOWLEDGE_MCP_TEST_ROOT;
// Host/UI catalog, independent of the default model tools.
export const panelOperations = ['system-info', 'read-context', 'overview', 'cards', 'graph', 'published-search', 'published-read', 'published-read-path', 'refresh', 'doctor', 'usage-summary', 'environment-check'];
if (!python || !testRoot) throw new Error('Set KNOWLEDGE_TEST_PYTHON and KNOWLEDGE_MCP_TEST_ROOT to isolated registered resources');
export const environment = { ...process.env, HOME: path.join(testRoot, 'account'), USERPROFILE: path.join(testRoot, 'account'),
  LOCALAPPDATA: path.join(testRoot, 'account/local'), APPDATA: path.join(testRoot, 'account/roaming'),
  PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' };
delete environment.PYTHONPATH;

let discoveredCliVersion;
export function assertPublishedCitation(response) {
  const { data } = response.structuredContent;
  assert.ok(data.citation_uri.startsWith('knowledge://'));
  assert.ok(data.citation_markdown.includes(data.citation_uri));
  assert.deepEqual(JSON.parse(response.content[0].text), response.structuredContent);
  for (const text of [response.content[0].text, JSON.stringify(response.structuredContent)]) {
    const body = text.indexOf('"body":');
    assert.ok(body > 0);
    for (const value of [data.citation_uri, data.citation_markdown]) {
      const encoded = JSON.stringify(value);
      assert.ok(text.slice(0, Math.min(body, 2048)).includes(encoded), 'Complete reference expected before the card body');
    }
  }
}

export function actualCliVersion() {
  if (discoveredCliVersion) return discoveredCliVersion;
  const result = spawnSync(python, ['-B', cli, '--version'], {
    encoding: 'utf8', env: environment, timeout: 30000, windowsHide: true,
  });
  assert.equal(result.status, 0, result.stderr + result.stdout);
  const matched = /^knowledge (\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?)$/u.exec(result.stdout.trim());
  assert.ok(matched, 'The configured real CLI must report its version');
  discoveredCliVersion = matched[1];
  return discoveredCliVersion;
}

export function invoke(root, words, request = {}) {
  const result = spawnSync(python, ['-B', cli, ...words, '--knowledge-root', root, '--json', '--input', '-'], {
    input: JSON.stringify(request), encoding: 'utf8', env: environment, timeout: 30000,
  });
  assert.equal(result.status, 0, result.stderr + result.stdout);
  return JSON.parse(result.stdout);
}

export async function fixture(name, fact = 'Aster retries exactly 3 times.', retries = 3) {
  const root = path.join(testRoot, name, 'himate', 'knowledge');
  await mkdir(environment.HOME, { recursive: true });
  for (const dir of ['docs-raw/specs', 'knowledge/rules', 'governance', '../../main/radio']) await mkdir(path.join(root, dir), { recursive: true });
  await writeFile(path.join(root, 'config.yml'), "schema_version: '2.0'\nworkspace_id: mcp-fixture\ncode_root: ../../main\nmodules:\n- path: radio\n");
  await writeFile(path.join(root, 'governance/sources.lock.yaml'), "schema_version: '2.0'\nresources: []\nsnapshots: []\n");
  for (const name of ['aster', 'boron']) {
    await writeFile(path.join(root, `docs-raw/specs/${name}.md`), `# ${name}\n\n${fact}\n`);
    invoke(root, ['source', 'register'], { path: `docs-raw/specs/${name}.md`, source_id: `doc-${name}` });
  }
  await writeFile(path.join(root, '../../main/radio/retry.c'), `int retry_limit(void) {\n    return ${retries};\n}\n`);
  invoke(root, ['source', 'register'], { kind: 'code', path: 'main/radio/retry.c', source_id: 'code-retry' });
  for (const [id, body] of Object.entries({ shared: `# Aster retry\n\n${fact}\n\n## Timing\n\nWait 10 ms between retries.\n\n- Lists do not count.\n\nFinal paragraph.\n`, peer: '# Peer\n\nBoron is independent.\n', link: '# Navigation\n\n[Retry](shared.md).\n' })) {
    await writeFile(path.join(root, `knowledge/rules/${id}.md`), `---\n${JSON.stringify({ id, tags: ['radio'], doc_ref: [{ doc_id: id === 'peer' ? 'doc-boron' : 'doc-aster', line_start: 1, line_end: 3 }], code_ref: id === 'shared' ? [{ code_id: 'code-retry', line_start: 1, line_end: 3, symbol: 'retry_limit', evidence_version: 'internal-baseline' }] : [] })}\n---\n${body}`);
  }
  invoke(root, ['maintain', 'reindex']);
  return realpath(root);
}

export async function connect(root, extraConfig = {}, clientClass = Client, transportClass = StdioClientTransport, extraEnvironment = {}) {
  const configPath = path.join(root, `../../mcp-${randomUUID()}.json`);
  await writeFile(configPath, JSON.stringify({ cli: { command: python, args: ['-B', cli] }, execution_id: 'local:test', ...extraConfig }));
  const transport = new transportClass({ command: process.execPath,
    args: [process.env.KNOWLEDGE_MCP_TEST_ENTRY || path.join(packageRoot, 'bin/knowledge-mcp.js'),
      ...(extraConfig.knowledge_roots ? [] : ['--knowledge-root', root]), '--config', configPath],
    cwd: root, env: { ...environment, ...extraEnvironment }, stderr: 'pipe' });
  let stderr = '';
  transport.stderr?.on('data', data => { stderr += data; });
  const client = new clientClass({ name: 'independent-knowledge-test', version: '1.0.0' });
  try { await client.connect(transport); }
  catch (error) { await client.close(); error.message += `\n${stderr}`; throw error; }
  return { client, transport, configPath, stderr: () => stderr, close: () => client.close() };
}
