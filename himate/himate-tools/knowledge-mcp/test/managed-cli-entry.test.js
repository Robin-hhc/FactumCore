import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { chmod, mkdir, mkdtemp, realpath, rm, symlink, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { loadConfiguration } from '../src/cli.js';

async function fixture(t) {
  const base = await realpath(await mkdtemp(path.join(os.tmpdir(), 'knowledge-managed-cli-')));
  const home = path.join(base, 'account');
  const root = path.join(base, 'library');
  const toolRoot = path.join(home, '.himate', 'knowledge');
  const marker = path.join(toolRoot, '.install.json');
  const oldEnvironment = Object.fromEntries(['HOME', 'USERPROFILE', 'PATH', 'KNOWLEDGE_MCP_CONFIG_JSON']
    .map(key => [key, process.env[key]]));
  t.after(async () => {
    for (const [key, value] of Object.entries(oldEnvironment)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    await rm(base, { recursive: true, force: true });
  });
  Object.assign(process.env, { HOME: home, USERPROFILE: home, PATH: '', KNOWLEDGE_MCP_CONFIG_JSON: '' });
  await mkdir(root);
  const write = async (file, data) => {
    await mkdir(path.dirname(file), { recursive: true });
    await writeFile(file, typeof data === 'string' ? data : JSON.stringify(data));
  };
  const install = async (prefix, version = '0.26.30', script = `// installed launcher ${version}`) => {
    const packageRoot = path.join(prefix, 'node_modules', '@himate', 'knowledge-cli');
    const launcher = 'distribution/npm/knowledge.js';
    const entry = path.join(packageRoot, launcher);
    await write(path.join(toolRoot, 'knowledge.py'), '# installed runtime');
    await write(path.join(toolRoot, 'runtime', 'manifest.json'), { version });
    await write(path.join(packageRoot, 'package.json'), { name: '@himate/knowledge-cli', version, bin: { knowledge: launcher } });
    await write(entry, script);
    await write(marker, { package: '@himate/knowledge-cli', version, packageRoot,
      launcherSha256: createHash('sha256').update(script).digest('hex') });
    return entry;
  };
  const addPathEntry = async () => {
    const bin = path.join(base, 'other-bin');
    const command = path.join(bin, process.platform === 'win32' ? 'knowledge.exe' : 'knowledge');
    await write(command, '# test command');
    await chmod(command, 0o755);
    process.env.PATH = bin;
    return command;
  };
  return { base, root, marker, install, write, addPathEntry, load: () => loadConfiguration(['--knowledge-root', root]) };
}

test('default MCP uses a verified npm launcher without PATH and rechecks the installation on startup', async t => {
  const f = await fixture(t);
  const first = await f.install(path.join(f.base, 'first-prefix'));
  const managed = await f.load();
  assert.deepEqual(managed.cli, { command: process.execPath, args: [first] });
  assert.equal(managed.managedCliVerified, true);

  const upgraded = await f.install(path.join(f.base, 'new-prefix'), '0.26.31');
  const fallback = await f.addPathEntry();
  assert.deepEqual((await f.load()).cli, { command: process.execPath, args: [upgraded] });

  await f.write(upgraded, '// changed launcher');
  const invalid = await f.load();
  assert.equal(invalid.cli, undefined);
  assert.equal(invalid.cliError.diagnostics[0].code, 'KNOWLEDGE_CLI_UNAVAILABLE');
  assert.match(invalid.cliError.diagnostics[0].message, /verified|checksum/iu);

  await f.write(f.marker, '{malformed');
  const corrupt = await f.load();
  assert.equal(corrupt.cli, undefined);
  assert.equal(corrupt.cliError.diagnostics[0].code, 'KNOWLEDGE_CLI_UNAVAILABLE');
  assert.match(corrupt.cliError.diagnostics[0].message, /verified/iu);

  process.env.KNOWLEDGE_MCP_CONFIG_JSON = JSON.stringify({ cli: { command: fallback, args: [] } });
  const explicit = await f.load();
  assert.deepEqual(explicit.cli, { command: fallback, args: [] });
  assert.equal(explicit.managedCliVerified, false);
});

test('unmanaged MCP still finds a PATH-only CLI without an installation marker', async t => {
  const f = await fixture(t);
  const command = await f.addPathEntry();
  assert.deepEqual((await f.load()).cli, { command, args: [] });
});

test('verified metadata cannot make an entry inside the library executable', async t => {
  const f = await fixture(t);
  const prefix = path.join(f.root, 'untrusted-prefix');
  await f.install(prefix);
  const alias = path.join(f.base, 'linked-prefix');
  await symlink(prefix, alias, process.platform === 'win32' ? 'junction' : 'dir');
  await f.install(alias);
  const blocked = await f.load();
  assert.equal(blocked.cli, undefined);
  assert.match(blocked.cliError.diagnostics[0].message, /outside the knowledge root/iu);
});

function bindingReply(knowledgeRoot, diagnostic) {
  return `
const assert = require('node:assert/strict');
assert.deepEqual(process.argv.slice(2), ['bind', '--show', '--json']);
console.log(JSON.stringify(${JSON.stringify({ schema_version: '2.0', record_kind: 'result',
    status: diagnostic ? 'blocked' : 'ok', phase: diagnostic ? 'blocked' : (knowledgeRoot ? 'bound' : 'unbound'),
    data: { knowledge_root: knowledgeRoot }, diagnostics: diagnostic ? [diagnostic] : [] })}));
process.exitCode = ${diagnostic ? 2 : 0};
`;
}

test('rootless MCP resolves a binding through the managed dispatcher with no CLI on PATH', async t => {
  const f = await fixture(t);
  const entry = await f.install(path.join(f.base, 'verified-rootless-prefix'), '0.26.31', bindingReply(f.root));
  const config = await loadConfiguration([]);
  assert.equal(config.root, f.root);
  assert.deepEqual(config.cli, { command: process.execPath, args: [entry] });
  assert.equal(config.managedCliVerified, true);
});

test('rootless MCP does not fall back to the working directory for unbound or stale CLI state', async t => {
  const f = await fixture(t);
  const prefix = path.join(f.base, 'rootless-binding-errors');
  await f.install(prefix, '0.26.31', bindingReply(null));
  await assert.rejects(loadConfiguration([]), { code: 'KNOWLEDGE_UNCONFIGURED' });
  await f.install(prefix, '0.26.31', bindingReply(f.root, {
    code: 'KNOWLEDGE_BOUND_ROOT_UNAVAILABLE', message: 'The bound knowledge root is unavailable.'
  }));
  await assert.rejects(loadConfiguration([]), { code: 'KNOWLEDGE_BOUND_ROOT_UNAVAILABLE' });
  await f.install(prefix, '0.26.31', bindingReply(path.join(f.base, 'library-unavailable')));
  await assert.rejects(loadConfiguration([]), { code: 'KNOWLEDGE_BOUND_ROOT_UNAVAILABLE' });
});

test('rootless MCP requires a managed or explicitly configured CLI before root discovery', async t => {
  const f = await fixture(t);
  await f.addPathEntry();
  await assert.rejects(loadConfiguration([]), { code: 'KNOWLEDGE_CLI_UNAVAILABLE' });
});
