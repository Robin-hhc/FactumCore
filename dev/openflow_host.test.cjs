'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { loadConfig, environment } = require('./openflow_host.cjs');

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'factum-host-config-'));
  t.after(() => fs.rmSync(root, { recursive: true }));
  const config = { schemaVersion: 1, site: path.join(root, 'site'), home: path.join(root, 'hosts/cold'), data: path.join(root, 'hosts/cold/data'), executionHome: path.join(root, 'account'), python: path.join(root, 'python.exe'), toolkit: path.join(root, 'account/.himate/knowledge'), npmBin: path.join(root, process.platform === 'win32' ? 'npm-prefix' : 'npm-prefix/bin'), codexLauncher: path.join(root, 'codex.js'), host: '127.0.0.1', port: 58880, stateFile: path.join(root, 'hosts/process.json'), stopFile: path.join(root, 'hosts/stop') };
  for (const file of [path.join(config.site, 'src/master/master.js'), config.python, config.codexLauncher, path.join(config.toolkit, 'knowledge.py')]) {
    fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, '');
  }
  const filename = path.join(root, 'launch.json');
  const write = () => fs.writeFileSync(filename, JSON.stringify(config));
  write();
  return { config, filename, write };
}

function dshFixture(t) {
  const f = fixture(t);
  const launcher = path.join(path.dirname(f.filename), process.platform === 'win32' ? 'dsh.cmd' : 'dsh');
  fs.unlinkSync(f.config.codexLauncher);
  delete f.config.codexLauncher;
  fs.writeFileSync(launcher, '');
  f.config.dshLauncher = launcher;
  f.write();
  return f;
}

test('DSH alone starts with a frozen launcher and private discovery home, even before Knowledge installation', t => {
  const f = dshFixture(t);
  f.config.allowMissingKnowledgeTools = true;
  fs.unlinkSync(path.join(f.config.toolkit, 'knowledge.py'));
  f.write();
  const inherited = { DSH_HOME: 'shared', DSH_CLI_PATH: 'old', DEEPSEEK_API_KEY: 'fixture-only' };
  const host = loadConfig(f.filename);
  const env = environment(host, inherited);
  assert.equal(env.DSH_CLI_PATH, f.config.dshLauncher);
  assert.equal(env.DSH_HOME, path.join(host.home, 'platform-data', 'dsh'));
  assert.equal(env.DEEPSEEK_API_KEY, inherited.DEEPSEEK_API_KEY);
  assert.equal(inherited.DSH_HOME, 'shared');
  assert.equal(env.CODEX_CLI_PATH, undefined);
  assert.equal(env.CODEX_HOME, undefined);
  fs.writeFileSync(path.join(host.site, 'src/master/master.js'), `
    const assert = require('node:assert/strict');
    assert.ok(require('node:fs').statSync(process.env.DSH_HOME).isDirectory());
    assert.equal(process.env.DSH_CLI_PATH, ${JSON.stringify(f.config.dshLauncher)});
  `);
  const res = spawnSync(process.execPath, [require.resolve('./openflow_host.cjs'), f.filename],
    { encoding: 'utf8', env: { ...process.env, ...inherited } });
  assert.equal(res.status, 0, res.stderr);
  assert.ok(!fs.readFileSync(host.stateFile, 'utf8').includes('fixture-only'));
});

test('reject missing, ambiguous or relative launcher paths without silently changing harness', t => {
  const f = dshFixture(t);
  f.config.codexLauncher = process.execPath; f.write();
  assert.throws(() => loadConfig(f.filename), /either dshLauncher/);
  delete f.config.codexLauncher;
  f.config.dshLauncher = 'dsh'; f.write();
  assert.throws(() => loadConfig(f.filename), /dshLauncher must be an absolute path/);
  f.config.dshLauncher = path.join(path.dirname(f.filename), 'nonexistent'); f.write();
  assert.throws(() => loadConfig(f.filename), /ENOENT/);
  delete f.config.dshLauncher; f.write();
  assert.throws(() => loadConfig(f.filename), /dshLauncher must be an absolute path/);
  const old = fixture(t);
  assert.equal(environment(loadConfig(old.filename), {}).CODEX_CLI_PATH, old.config.codexLauncher);
});

function runFixture(t) {
  const f = fixture(t), root = path.dirname(f.filename), run = path.join(root, 'runs/cold-1');
  const work = path.join(run, 'work');
  fs.mkdirSync(work, { recursive: true });
  const lab = { schema_version: 1, owner_id: 'owned-test' };
  fs.writeFileSync(path.join(root, 'lab.json'), JSON.stringify(lab));
  fs.writeFileSync(path.join(run, 'run.json'), JSON.stringify({ ...lab, run_id: 'cold-1', run_dir: run }));
  f.config.home = path.join(work, 'cell/app');
  f.config.data = path.join(f.config.home, 'data');
  f.write();
  return { ...f, work, run };
}

test('only registered runs isolate scratch paths and retain an explicit in-run npm cache', t => {
  const f = runFixture(t), config = loadConfig(f.filename);
  const cache = path.join(f.work, 'cell/account/npm-cache');
  const inherited = { TMP: 'old', TMPDIR: 'old', temp: 'old', NPM_CONFIG_CACHE: cache,
    npm_config_cache: 'other', PIP_CACHE_DIR: path.dirname(f.filename), Factum_Run_Token: 'private' };
  const platform = path.join(config.home, 'platform-data');
  const env = environment(config, inherited);
  for (const key of ['TMP', 'TEMP', 'TMPDIR']) assert.equal(env[key], path.join(platform, 'tmp'));
  assert.equal(env.NPM_CONFIG_CACHE, cache);
  assert.equal(environment(config, { npm_config_cache: cache }).NPM_CONFIG_CACHE, cache);
  assert.equal(env.PIP_CACHE_DIR, path.join(platform, 'pip-cache'));
  assert.equal(env.npm_config_cache, undefined);
  assert.equal(env.Factum_Run_Token, undefined);
  assert.equal(fs.existsSync(config.home), false);
  fs.writeFileSync(path.join(f.run, 'run.json'), '{}');
  const unrelated = environment(loadConfig(f.filename), inherited);
  assert.equal(unrelated.TMPDIR, 'old');
  assert.equal(unrelated.PIP_CACHE_DIR, inherited.PIP_CACHE_DIR);
  assert.equal(unrelated.Factum_Run_Token, undefined);
});

test('launched run creates local scratch directories and strips the controller token from process.env', t => {
  const f = runFixture(t);
  fs.writeFileSync(path.join(f.config.site, 'src/master/master.js'), `
    const keys = ['TMP', 'TEMP', 'TMPDIR', 'NPM_CONFIG_CACHE', 'PIP_CACHE_DIR'];
    const dirs = keys.map(key => process.env[key]);
    for (const dir of dirs) require('node:assert')(require('node:fs').statSync(dir).isDirectory());
    console.log(JSON.stringify({dirs, leaked: Object.keys(process.env).some(k => /^FACTUM_RUN_TOKEN$/i.test(k))}));
  `);
  const env = { ...process.env, FACTUM_RUN_TOKEN: 'controller', factum_run_token: 'lower', npm_config_cache: 'old' };
  const result = spawnSync(process.execPath, [path.join(__dirname, 'openflow_host.cjs'), f.filename],
    { env, encoding: 'utf8', timeout: 10000 });
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(JSON.parse(result.stdout), { leaked: false,
    dirs: ['tmp', 'tmp', 'tmp', 'npm-cache', 'pip-cache'].map(name => path.join(f.config.home, 'platform-data', name)) });
});

test('registered run rejects redirected temporary directories and explicit cache ancestors', t => {
  const f = runFixture(t), config = loadConfig(f.filename);
  const target = path.join(f.work, 'target');
  fs.mkdirSync(target);
  const alias = path.join(config.home, 'platform-data/tmp');
  fs.mkdirSync(path.dirname(alias), { recursive: true });
  fs.symlinkSync(target, alias, process.platform === 'win32' ? 'junction' : 'dir');
  assert.throws(() => loadConfig(f.filename), /cannot use directory links/);
  assert.throws(() => environment(config, { NPM_CONFIG_CACHE: path.join(alias, 'npm') }), /cannot use directory links/);
  assert.deepEqual(fs.readdirSync(target), []);
});

test('public check validates resources without creating or resetting host data', t => {
  const f = fixture(t);
  const result = spawnSync(process.execPath, [__dirname+'/openflow_host.cjs', f.filename, '--check'], { encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(JSON.parse(result.stdout).status, 'valid');
  assert.equal(fs.existsSync(f.config.home), false);
  assert.equal(fs.existsSync(f.config.stateFile), false);
});

test('a lab fixture cannot discover the development checkout but its own Git repo still works', t => {
  const f = fixture(t);
  const base = path.dirname(f.filename);
  const host = loadConfig(f.filename);
  const workspace = path.join(host.home, 'sample');
  fs.mkdirSync(workspace, { recursive: true });
  const git = (cwd, args, env = process.env) => spawnSync('git', args, { cwd, env, encoding: 'utf8' });
  assert.equal(git(base, ['init', '--quiet']).status, 0);
  const prior = path.join(base, 'other');
  const inherited = { ...process.env, GIT_CEILING_DIRECTORIES: prior };
  const before = environment(host, inherited).GIT_CEILING_DIRECTORIES.split(path.delimiter);
  assert.equal(before.at(-1), prior);
  assert(!before.includes(base));
  fs.writeFileSync(path.join(base, 'lab.json'), '{}');
  const env = environment(host, inherited);
  assert.equal(env.GIT_CEILING_DIRECTORIES, [base, prior].join(path.delimiter));
  assert.equal(git(workspace, ['rev-parse', '--show-toplevel'], env).status, 128);
  assert.equal(git(workspace, ['init', '--quiet'], env).status, 0);
  const local = git(workspace, ['rev-parse', '--show-toplevel'], env);
  assert.equal(local.status, 0, local.stderr);
  assert.equal(fs.realpathSync(local.stdout.trim()), fs.realpathSync(workspace));
});

test('explicit cold-install mode can launch without inventing a Knowledge toolkit', t => {
  const f = fixture(t);
  fs.unlinkSync(path.join(f.config.toolkit, 'knowledge.py'));
  f.config.allowMissingKnowledgeTools = true; f.write();
  const result = spawnSync(process.execPath, [__dirname+'/openflow_host.cjs', f.filename, '--check'], { encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(fs.existsSync(path.join(f.config.toolkit, 'knowledge.py')), false);
  assert.equal(fs.existsSync(f.config.home), false);
});

test('cold-install mode rejects nonboolean values and a legacy toolkit override', t => {
  const f = fixture(t);
  for (const value of [null, 'true', 'false', 0, 1, {}, []]) {
    f.config.allowMissingKnowledgeTools = value; f.write();
    assert.throws(() => loadConfig(f.filename), /allowMissingKnowledgeTools must be a boolean/);
  }
  f.config.allowMissingKnowledgeTools = true;
  f.config.legacyKnowledgeOverride = true; f.write();
  assert.throws(() => loadConfig(f.filename), /Cold installation cannot use a legacy toolkit override/);
});

test('shared runtime retains independent OpenFlow data and removes inherited instance tokens', t => {
  const f = fixture(t);
  fs.writeFileSync(path.join(path.dirname(f.filename), 'lab.json'), '{}');
  const config = loadConfig(f.filename);
  const inherited = { PATH: 'original', CODEX_HOME: path.join(path.dirname(f.filename), 'oauth'), OPENFLOW_DB_PATH: 'wrong-db', OPENFLOW_ASK_INTERNAL_TOKEN: 'wrong-token',
    FACTUM_RUN_TOKEN: 'private', TMPDIR: 'existing-temp', NPM_CONFIG_CACHE: 'existing-cache' };
  const first = environment(config, inherited);
  const second = environment({ ...config, home: config.home+'2', data: config.data+'2', port: 58881 }, inherited);
  assert.equal(first.HOME, second.HOME);
  assert.equal(first.NPM_CONFIG_PREFIX, config.npmPrefix);
  assert.equal(first.NPM_CONFIG_PREFIX, second.NPM_CONFIG_PREFIX);
  assert.notEqual(first.DATA_DIR, second.DATA_DIR);
  assert.notEqual(first.LOCALAPPDATA, second.LOCALAPPDATA);
  assert.notEqual(first.APPDATA, second.APPDATA);
  assert.notEqual(first.XDG_STATE_HOME, second.XDG_STATE_HOME);
  assert.equal(path.relative(config.home, first.LOCALAPPDATA).startsWith('..'), false);
  assert.equal(first.CODEX_HOME, inherited.CODEX_HOME);
  assert.equal(first.OPENFLOW_DB_PATH, undefined);
  assert.equal(first.OPENFLOW_ASK_INTERNAL_TOKEN, undefined);
  assert.equal(first.FACTUM_RUN_TOKEN, undefined);
  assert.equal(first.TMPDIR, inherited.TMPDIR);
  assert.equal(first.NPM_CONFIG_CACHE, inherited.NPM_CONFIG_CACHE);
});

test('real npm global prefix remains the selected account despite isolated APPDATA', t => {
  const npmEntry = path.join(path.dirname(process.execPath), process.platform === 'win32' ? '.' : '../lib',
    'node_modules/npm/bin/npm-cli.js');
  if (!fs.existsSync(npmEntry)) { t.skip('Registered Node has no adjacent npm CLI'); return; }
  const f = fixture(t), config = loadConfig(f.filename);
  const root = path.dirname(f.filename);
  for (const name of ['user.npmrc', 'global.npmrc']) fs.writeFileSync(path.join(root, name), '');
  const env = environment(config, { ...process.env,
    NPM_CONFIG_USERCONFIG: path.join(root, 'user.npmrc'), NPM_CONFIG_GLOBALCONFIG: path.join(root, 'global.npmrc'),
    NPM_CONFIG_CACHE: path.join(root, 'npm-cache') });
  const result = spawnSync(process.execPath, [npmEntry, 'prefix', '--global', '--update-notifier=false'],
    { env, cwd: root, encoding: 'utf8', windowsHide: true, timeout: 10000 });
  assert.equal(result.status, 0, result.stderr);
  const expected = process.platform === 'win32' ? config.npmBin : path.dirname(config.npmBin);
  assert.equal(path.resolve(result.stdout.trim()), expected);
  assert.equal(env.APPDATA, path.join(config.home, 'platform-data/roaming'));
});

test('selected npm prefix replaces all inherited casing variants', t => {
  const f = fixture(t), config = loadConfig(f.filename);
  const env = environment(config, { NPM_CONFIG_PREFIX: 'old-account', npm_config_prefix: 'lower-account',
    Npm_Config_Prefix: 'mixed-account', SSH_AUTH_SOCK: 'preserved-agent' });
  assert.deepEqual(Object.keys(env).filter(key => /^npm_config_prefix$/i.test(key)), ['NPM_CONFIG_PREFIX']);
  assert.equal(env.NPM_CONFIG_PREFIX, process.platform === 'win32' ? config.npmBin : path.dirname(config.npmBin));
  assert.equal(env.SSH_AUTH_SOCK, 'preserved-agent');
});

for (const override of [undefined, false]) {
  test(`installed-tool default does not pin legacy toolkit or Python (override=${override})`, t => {
    const f = fixture(t);
    if (override !== undefined) f.config.legacyKnowledgeOverride = override;
    f.write();
    const config = loadConfig(f.filename);
    const env = environment(config, { PATH: 'original', SSH_AUTH_SOCK: 'existing-agent',
      HIMATE_KNOWLEDGE_NPM_REGISTRY: 'http://127.0.0.1:14873',
      OPENFLOW_KNOWLEDGE_TOOLKIT_ROOT: 'unrelated-toolkit', OPENFLOW_KNOWLEDGE_PYTHON: 'unrelated-python',
      openflow_knowledge_toolkit_root: 'lower-toolkit', OpenFlow_Knowledge_Python: 'mixed-python', openflow_home: 'wrong-home' });
    assert.equal(env.OPENFLOW_KNOWLEDGE_TOOLKIT_ROOT, undefined);
    assert.equal(env.OPENFLOW_KNOWLEDGE_PYTHON, undefined);
    assert.equal(env.openflow_knowledge_toolkit_root, undefined);
    assert.equal(env.OpenFlow_Knowledge_Python, undefined);
    assert.equal(env.openflow_home, undefined);
    assert.equal(env.HIMATE_KNOWLEDGE_PYTHON, config.python);
    assert.equal(env.HOME, config.executionHome);
    assert.equal(env.USERPROFILE, config.executionHome);
    assert.deepEqual(env.PATH.split(path.delimiter).slice(0, 3),
      [config.npmBin, path.dirname(config.python), path.dirname(process.execPath)]);
    assert.equal(env.SSH_AUTH_SOCK, 'existing-agent');
    assert.equal(env.HIMATE_KNOWLEDGE_NPM_REGISTRY, 'http://127.0.0.1:14873');
    assert.equal(fs.existsSync(config.home), false);
  });
}

test('public launcher clears mixed-case legacy pins before entering the owned program', t => {
  const f = fixture(t), observed = path.join(f.config.site, 'observed-environment.json');
  fs.writeFileSync(path.join(f.config.site, 'src/master/master.js'),
    `require('node:fs').writeFileSync(${JSON.stringify(observed)},JSON.stringify({legacyKeys:Object.keys(process.env).filter(key=>/^OPENFLOW_KNOWLEDGE_(?:TOOLKIT_ROOT|PYTHON)$/i.test(key)),python:process.env.HIMATE_KNOWLEDGE_PYTHON,npmPrefix:process.env.NPM_CONFIG_PREFIX,prefixKeys:Object.keys(process.env).filter(key=>/^npm_config_prefix$/i.test(key))}));`);
  const env = { ...process.env };
  for (const key of Object.keys(env)) if (/^OPENFLOW_/i.test(key) || /^npm_config_prefix$/i.test(key)) delete env[key];
  Object.assign(env, { openflow_knowledge_toolkit_root: 'lower-toolkit', OpenFlow_Knowledge_Python: 'mixed-python',
    npm_config_prefix: 'lower-account', Npm_Config_Prefix: 'mixed-account' });
  const result = spawnSync(process.execPath, [__dirname+'/openflow_host.cjs', f.filename], { env, encoding: 'utf8', timeout: 10000 });
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(JSON.parse(fs.readFileSync(observed, 'utf8')), { legacyKeys: [], python: f.config.python,
    npmPrefix: process.platform === 'win32' ? f.config.npmBin : path.dirname(f.config.npmBin), prefixKeys: ['NPM_CONFIG_PREFIX'] });
});

test('explicit legacy override retains configured toolkit and Python without inheriting another host', t => {
  const f = fixture(t); f.config.legacyKnowledgeOverride = true; f.write();
  const config = loadConfig(f.filename);
  const env = environment(config, { OPENFLOW_KNOWLEDGE_TOOLKIT_ROOT: 'unrelated-toolkit', OPENFLOW_KNOWLEDGE_PYTHON: 'unrelated-python' });
  assert.equal(env.OPENFLOW_KNOWLEDGE_TOOLKIT_ROOT, config.toolkit);
  assert.equal(env.OPENFLOW_KNOWLEDGE_PYTHON, config.python);
  assert.equal(env.HIMATE_KNOWLEDGE_PYTHON, config.python);
  assert.equal(env.OPENFLOW_HOME, config.home);
  assert.equal(env.DATA_DIR, config.data);
});

test('legacy override must be an actual boolean, and default mode still validates the frozen toolkit', t => {
  const f = fixture(t);
  for (const value of [null, 'true', 'false', 0, 1, {}, []]) {
    f.config.legacyKnowledgeOverride = value; f.write();
    assert.throws(() => loadConfig(f.filename), /legacyKnowledgeOverride must be a boolean/);
  }
  delete f.config.legacyKnowledgeOverride; f.write();
  fs.unlinkSync(path.join(f.config.toolkit, 'knowledge.py'));
  assert.throws(() => loadConfig(f.filename), /ENOENT|Required file is missing/);
});

test('rejects data outside the host and an overlapping program directory', t => {
  const f = fixture(t);
  f.config.data = path.join(path.dirname(f.filename), 'outside'); f.write();
  assert.throws(() => loadConfig(f.filename), /data must be inside/);
  f.config.data = path.join(f.config.home, 'data'); f.config.home = f.config.site; f.config.data = path.join(f.config.home, 'data'); f.write();
  assert.throws(() => loadConfig(f.filename), /must be separate/);
});

test('an explicit isolated migration source preserves program-side historical data', t => {
  const f = fixture(t);
  f.config.legacyRoot = path.join(path.dirname(f.filename), 'empty-install');
  fs.mkdirSync(f.config.legacyRoot); f.write();
  const env = environment(loadConfig(f.filename));
  assert.equal(env.OPENFLOW_LEGACY_SOURCE, undefined);
  assert.equal(env.OPENFLOW_LEGACY_ROOT, f.config.legacyRoot);
  f.config.legacyRoot = f.config.site; f.write();
  assert.throws(() => loadConfig(f.filename), /must be separate/);
});

test('rejects unexpected network exposure and relative resources', t => {
  const f = fixture(t);
  f.config.host = '0.0.0.0'; f.write(); assert.throws(() => loadConfig(f.filename), /127.0.0.1/);
  f.config.host = '127.0.0.1'; f.config.python = 'python'; f.write(); assert.throws(() => loadConfig(f.filename), /python must be an absolute/);
});

test('control files cannot overwrite existing host data or runtime configuration', t => {
  const f = fixture(t);
  f.config.stateFile = path.join(f.config.data, 'settings.json'); f.write();
  assert.throws(() => loadConfig(f.filename), /Control files must be separate/);
  f.config.stateFile = f.filename; f.write();
  assert.throws(() => loadConfig(f.filename), /Control files must be separate/);
});

for (const location of ['home', 'data', 'control', 'platform']) {
  test(`rejects a linked ${location} path without changing its target`, t => {
    const f = fixture(t);
    const target = path.join(path.dirname(f.filename), 'other-host');
    fs.mkdirSync(target);
    fs.writeFileSync(path.join(target, 'preserve.txt'), 'existing user state');
    const alias = location === 'control' ? path.join(path.dirname(f.filename), 'controls')
      : location === 'platform' ? path.join(f.config.home, 'platform-data') : f.config[location];
    fs.mkdirSync(path.dirname(alias), { recursive: true });
    try { fs.symlinkSync(target, alias, process.platform === 'win32' ? 'junction' : 'dir'); }
    catch (error) { if (error.code === 'EPERM') { t.skip('Directory link permission unavailable'); return; } throw error; }
    if (location === 'control') f.config.stateFile = path.join(alias, 'process.json');
    f.write();
    assert.throws(() => loadConfig(f.filename), /cannot use directory links/);
    assert.equal(fs.readFileSync(path.join(target, 'preserve.txt'), 'utf8'), 'existing user state');
  });
}
