'use strict';

// The program and execution account are reusable. Every host owns its own
// OpenFlow state; this launcher never resets a binding or conversation store.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

function inside(child, parent) {
  const relative = path.relative(parent, child);
  return relative === '' || (!path.isAbsolute(relative) && relative !== '..' && !relative.startsWith(`..${path.sep}`));
}

function rejectLinkedAncestors(filename) {
  for (let current = filename; ; current = path.dirname(current)) {
    try {
      if (fs.lstatSync(current).isSymbolicLink()) throw new Error(`Writable host paths cannot use directory links: ${current}`);
    } catch (error) { if (error.code !== 'ENOENT') throw error; }
    if (path.dirname(current) === current) break;
  }
}

function nearestLab(home) {
  for (let dir = home; dir !== path.dirname(dir); dir = path.dirname(dir)) {
    if (['hosts', 'runs'].includes(path.basename(dir)) && fs.existsSync(path.join(path.dirname(dir), 'lab.json'))) {
      return path.dirname(dir);
    }
  }
}

function registeredWork(home) {
  const root = nearestLab(home);
  if (!root) return;
  const [area, id, name] = path.relative(root, home).split(path.sep);
  if (area !== 'runs' || !id || name !== 'work') return;
  const run = path.join(root, area, id);
  const registry = path.join(root, 'lab.json'), manifest = path.join(run, 'run.json');
  if (!fs.existsSync(manifest)) return;
  rejectLinkedAncestors(registry);
  rejectLinkedAncestors(manifest);
  const lab = JSON.parse(fs.readFileSync(registry, 'utf8'));
  const row = JSON.parse(fs.readFileSync(manifest, 'utf8'));
  if (lab.schema_version === 1 && row.schema_version === 1 && lab.owner_id && row.owner_id === lab.owner_id
      && row.run_id === id && row.run_dir === run) return path.join(run, 'work');
}

function stripInherited(env, runWork) {
  // Environment names are case-insensitive on Windows. The cleanup token is
  // private to the controller, including when it starts a persistent host.
  for (const key of Object.keys(env)) {
    if (/^OPENFLOW_|^(?:NPM_CONFIG_PREFIX|FACTUM_RUN_TOKEN)$/i.test(key)
        || (runWork && /^(?:TMP|TEMP|TMPDIR|NPM_CONFIG_CACHE|PIP_CACHE_DIR)$/i.test(key))) delete env[key];
  }
}

function loadConfig(filename) {
  const config = JSON.parse(fs.readFileSync(filename, 'utf8').replace(/^\uFEFF/, ''));
  if (config.schemaVersion !== 1) throw new Error('Expected host config schemaVersion 1');
  if (config.legacyKnowledgeOverride !== undefined && typeof config.legacyKnowledgeOverride !== 'boolean') {
    throw new Error('legacyKnowledgeOverride must be a boolean');
  }
  if (config.allowMissingKnowledgeTools !== undefined && typeof config.allowMissingKnowledgeTools !== 'boolean') {
    throw new Error('allowMissingKnowledgeTools must be a boolean');
  }
  if (config.allowMissingKnowledgeTools === true && config.legacyKnowledgeOverride === true) {
    throw new Error('Cold installation cannot use a legacy toolkit override');
  }
  // A DSH-only host needs no Codex install. Existing explicit Codex fixtures
  // still launch without DSH, including old-version compatibility cells.
  if (config.dshLauncher !== undefined && (config.codexLauncher !== undefined || config.codexHome !== undefined)) {
    throw new Error('Choose either dshLauncher or a legacy Codex configuration');
  }
  const launcher = config.codexLauncher === undefined ? 'dshLauncher' : 'codexLauncher';
  for (const name of ['site', 'home', 'data', 'executionHome', 'python', 'toolkit', 'npmBin', launcher, 'stateFile', 'stopFile']) {
    if (typeof config[name] !== 'string' || !path.isAbsolute(config[name])) throw new Error(`${name} must be an absolute path`);
    config[name] = path.resolve(config[name]);
  }
  if (process.platform !== 'win32' && path.basename(config.npmBin) !== 'bin') {
    throw new Error('npmBin must be the selected npm prefix/bin directory on this platform');
  }
  config.npmPrefix = process.platform === 'win32' ? config.npmBin : path.dirname(config.npmBin);
  if (config.host !== '127.0.0.1') throw new Error('Local development hosts must bind 127.0.0.1');
  if (!Number.isInteger(config.port) || config.port < 1024 || config.port > 65535) throw new Error('Expected an explicit local port from 1024 to 65535');
  if (!inside(config.data, config.home) || config.data === config.home) throw new Error('data must be inside its host home');
  if (inside(config.home, config.site) || inside(config.site, config.home) || inside(config.home, config.executionHome) || inside(config.executionHome, config.home)) {
    throw new Error('Program, OpenFlow home and execution account must be separate');
  }
  if (!inside(config.toolkit, config.executionHome)) throw new Error('toolkit must belong to the selected execution account');
  const controlRoot = path.dirname(path.resolve(filename));
  for (const file of [config.stateFile, config.stopFile]) {
    if (!inside(file, controlRoot) || inside(file, config.home) || inside(file, config.executionHome) || inside(file, config.site) || file === path.resolve(filename)) {
      throw new Error('Control files must be separate from program, account and host data');
    }
  }
  if (config.stateFile === config.stopFile) throw new Error('State and stop files must be different');
  config.runWork = registeredWork(config.home);
  const platformDirs = ['local', 'roaming', 'state'];
  if (config.runWork) platformDirs.push('tmp', 'npm-cache', 'pip-cache');
  if (config.dshLauncher) platformDirs.push('dsh');
  for (const writable of [config.home, config.data, config.stateFile, config.stopFile,
    ...platformDirs.map(name => path.join(config.home, 'platform-data', name))]) rejectLinkedAncestors(writable);
  for (const file of [path.join(config.site, 'src/master/master.js'), config.python, config[launcher],
    ...(config.allowMissingKnowledgeTools === true ? [] : [path.join(config.toolkit, 'knowledge.py')])]) {
    if (!fs.statSync(file).isFile()) throw new Error(`Required file is missing: ${file}`);
  }
  if (config.codexHome && !path.isAbsolute(config.codexHome)) throw new Error('codexHome must be absolute');
  if (config.legacyRoot) {
    if (!path.isAbsolute(config.legacyRoot) || !fs.statSync(config.legacyRoot).isDirectory()) throw new Error('legacyRoot must be an existing absolute directory');
    if ([config.site, config.home, config.executionHome].some(root => inside(config.legacyRoot, root) || inside(root, config.legacyRoot))) {
      throw new Error('Explicit migration source must be separate from program, account and host');
    }
  }
  return config;
}

function environment(config, inherited = process.env) {
  const env = { ...inherited };
  // A standalone fixture under an in-repository lab must not inherit its outer Git checkout.
  const lab = nearestLab(config.home);
  const prior = env.GIT_CEILING_DIRECTORIES || '';
  if (lab && !prior.split(path.delimiter).includes(lab)) {
    env.GIT_CEILING_DIRECTORIES = prior ? lab + path.delimiter + prior : lab;
  }
  stripInherited(env, config.runWork);
  if (config.dshLauncher) {
    env.DSH_CLI_PATH = config.dshLauncher;
    env.DSH_HOME = path.join(config.home, 'platform-data', 'dsh');
  } else {
    env.CODEX_HOME = config.codexHome || inherited.CODEX_HOME || path.join(os.homedir(), '.codex');
    env.CODEX_CLI_PATH = config.codexLauncher;
  }
  if (config.runWork) {
    const platform = path.join(config.home, 'platform-data');
    env.TMPDIR = env.TMP = env.TEMP = path.join(platform, 'tmp');
    for (const [key, name] of [['NPM_CONFIG_CACHE', 'npm-cache'], ['PIP_CACHE_DIR', 'pip-cache']]) {
      // Weekly installs may already specify a private account cache in this work tree.
      const prior = inherited[key] ?? inherited[key.toLowerCase()];
      env[key] = prior && path.isAbsolute(prior) && inside(prior, config.runWork)
        ? path.resolve(prior) : path.join(platform, name);
      rejectLinkedAncestors(env[key]);
    }
  }
  Object.assign(env, {
    NODE_ENV: 'production', HOST: config.host, PORT: String(config.port),
    OPENFLOW_HOME: config.home, DATA_DIR: config.data, OPENFLOW_LEGACY_SOURCE: 'none',
    USERPROFILE: config.executionHome, HOME: config.executionHome,
    LOCALAPPDATA: path.join(config.home, 'platform-data', 'local'),
    APPDATA: path.join(config.home, 'platform-data', 'roaming'),
    XDG_STATE_HOME: path.join(config.home, 'platform-data', 'state'),
    HIMATE_KNOWLEDGE_PYTHON: config.python,
    NPM_CONFIG_PREFIX: config.npmPrefix,
    PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1',
    PATH: [config.npmBin, path.dirname(config.python), path.dirname(process.execPath), inherited.PATH || inherited.Path || ''].join(path.delimiter)
  });
  // The normal MCP path discovers installed tools in the selected account.
  // Legacy toolkit/Python overrides select a different product branch and are
  // reserved for explicit CLI-only or old-path compatibility acceptance.
  if (config.legacyKnowledgeOverride === true) {
    env.OPENFLOW_KNOWLEDGE_TOOLKIT_ROOT = config.toolkit;
    env.OPENFLOW_KNOWLEDGE_PYTHON = config.python;
  }
  if (config.legacyRoot) {
    delete env.OPENFLOW_LEGACY_SOURCE;
    env.OPENFLOW_LEGACY_ROOT = config.legacyRoot;
  }
  return env;
}

function start(config, filename, beforeMaster) {
  if (fs.existsSync(config.stopFile)) throw new Error('Host has a stop marker; inspect it before restarting');
  if (fs.existsSync(config.stateFile)) {
    const previous = JSON.parse(fs.readFileSync(config.stateFile, 'utf8'));
    if (Number.isInteger(previous.pid) && previous.pid > 0) {
      try { process.kill(previous.pid, 0); throw new Error('Recorded host PID is still alive; verify the existing instance'); }
      catch (error) { if (error.code !== 'ESRCH') throw error; }
    }
  }
  const resolved = environment(config);
  stripInherited(process.env, config.runWork);
  Object.assign(process.env, resolved);
  const runDirs = config.runWork ? [resolved.TMPDIR, resolved.NPM_CONFIG_CACHE, resolved.PIP_CACHE_DIR] : [];
  if (config.dshLauncher) runDirs.push(resolved.DSH_HOME);
  for (const directory of [config.home, config.data, config.executionHome, process.env.LOCALAPPDATA, process.env.APPDATA, process.env.XDG_STATE_HOME, path.dirname(config.stateFile), ...runDirs]) fs.mkdirSync(directory, { recursive: true });
  process.chdir(config.site);
  const state = { schemaVersion: 1, pid: process.pid, status: 'starting', config: path.resolve(filename), url: `http://${config.host}:${config.port}`, home: config.home, startedAt: new Date().toISOString() };
  const save = () => fs.writeFileSync(config.stateFile, JSON.stringify(state, null, 2));
  beforeMaster?.();
  save();
  const application = require(path.join(config.site, 'src/master/master.js'));
  const timer = setInterval(() => {
    if (!fs.existsSync(config.stopFile)) return;
    clearInterval(timer);
    state.status = 'stopping'; save();
    if (typeof application.shutdown !== 'function') throw new Error('OpenFlow has no graceful shutdown entry');
    void application.shutdown(0);
  }, 500);
  timer.unref();
  void Promise.resolve(application).then(() => { state.status = 'running'; save(); });
  process.once('exit', () => { state.status = 'stopped'; state.stoppedAt = new Date().toISOString(); save(); });
}

if (require.main === module) {
  const [filename, option, ...extra] = process.argv.slice(2);
  if (!filename || extra.length || (option && option !== '--check')) {
    console.error('Usage: node dev/openflow_host.cjs <config.json> [--check]');
    process.exitCode = 2;
  } else {
    try {
      const config = loadConfig(filename);
      if (option === '--check') console.log(JSON.stringify({ status: 'valid', site: config.site, home: config.home, data: config.data, executionHome: config.executionHome, port: config.port }));
      else start(config, filename);
    } catch (error) { console.error(error.message); process.exitCode = 2; }
  }
}

module.exports = { loadConfig, environment, start };
