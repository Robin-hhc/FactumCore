import test from 'node:test';
import assert from 'node:assert/strict';
import { chmod, mkdir, realpath, symlink, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { loadConfiguration } from '../src/cli.js';
import { fixture, connect, testRoot, python, cli, actualCliVersion } from '../test-support/stdio.js';

test('POSIX configured and PATH symlink commands retain their logical invocation path while root checks resolve targets', { skip: process.platform === 'win32' }, async () => {
  const root = await fixture('posix-entry'), bin = path.join(testRoot, 'logical-bin'), alias = path.join(bin, 'knowledge-venv');
  await mkdir(bin, { recursive: true }); await symlink(python, alias);
  const config = path.join(testRoot, 'logical-command.json');
  const load = async command => {
    await writeFile(config, JSON.stringify({ cli: { command, args: ['-B', cli] } }));
    return loadConfiguration(['--knowledge-root', root, '--config', config]);
  };
  assert.notEqual(await realpath(alias), alias, 'Fixture must actually be a symlink');
  assert.deepEqual((await load(alias)).cli, { command: alias, args: ['-B', cli] });
  const oldPath = process.env.PATH;
  try {
    process.env.PATH = bin + path.delimiter + oldPath;
    assert.deepEqual((await load('knowledge-venv')).cli, { command: alias, args: ['-B', cli] });
  } finally { process.env.PATH = oldPath; }
  const forbidden = path.join(root, 'internal-command'), outsideAlias = path.join(bin, 'internal-alias');
  await writeFile(forbidden, '#!/bin/sh\nexit 1\n'); await chmod(forbidden, 0o755); await symlink(forbidden, outsideAlias);
  const rejected = await load(outsideAlias);
  assert.equal(rejected.cli, undefined); assert.match(rejected.cliError.diagnostics[0].message, /outside the knowledge root/u);
});

test('Windows npm and HiMate cmd entries still resolve to explicit argv and call the real CLI over stdio', { skip: process.platform !== 'win32' }, async () => {
  const root = await fixture('windows-entry'), npmBin = path.join(testRoot, 'npm-bin'), himateBin = path.join(testRoot, 'himate-bin');
  const npmEntry = path.join(npmBin, 'node_modules/@himate/knowledge-cli/distribution/npm/knowledge.js');
  await mkdir(path.dirname(npmEntry), { recursive: true }); await mkdir(himateBin, { recursive: true });
  const npmCommand = path.join(npmBin, 'knowledge.cmd'), himateCommand = path.join(himateBin, 'knowledge.cmd');
  await writeFile(npmCommand, '@echo off\r\necho This shell shim must not execute.\r\nexit /b 99\r\n');
  await writeFile(npmEntry, `const {spawnSync}=require('node:child_process'); const r=spawnSync(${JSON.stringify(python)},['-B',${JSON.stringify(cli)},...process.argv.slice(2)],{stdio:'inherit',env:process.env});process.exit(r.status===null?1:r.status);`);
  const dispatch = path.join(himateBin, 'knowledge-dispatch.py');
  await writeFile(dispatch, `import runpy, sys\nsys.argv[0] = ${JSON.stringify(cli)}\nrunpy.run_path(sys.argv[0], run_name='__main__')\n`);
  await writeFile(himateCommand, `@echo off\r\n"${python.replace(/%/gu, '%%')}" -B "%~dp0knowledge-dispatch.py" %*\r\nexit /b %errorlevel%\r\n`);
  for (const [command, expectedCommand, expectedArgs] of [[npmCommand, process.execPath, [await realpath(npmEntry)]], [himateCommand, path.resolve(python), ['-B', await realpath(dispatch)]]]) {
    const config = path.join(testRoot, `entry-${path.basename(path.dirname(command))}.json`);
    await writeFile(config, JSON.stringify({ cli: { command, args: [] } }));
    const resolved = await loadConfiguration(['--knowledge-root', root, '--config', config]);
    assert.equal(resolved.cli.command, expectedCommand); assert.deepEqual(resolved.cli.args, expectedArgs);
    const session = await connect(root, { cli: { command, args: [] } });
    try {
      const result = (await session.client.callTool({ name: 'knowledge_system_info', arguments: {} })).structuredContent;
      assert.equal(result.status, 'ok', JSON.stringify(result)); assert.equal(result.data.cli.runtime_version, actualCliVersion());
    } finally { await session.close(); }
  }
});
