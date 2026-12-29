import { spawn } from 'node:child_process';
import { readFile, realpath, stat, access } from 'node:fs/promises';
import { constants } from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { createHash } from 'node:crypto';
import managedCli from './managed-cli.cjs';
import requestBudgets from './request-budgets.cjs';
import { remainingStageTimeout } from './request-context.js';

export const CONTRACT = 'knowledge/1';
export const PROJECTION = 'reading-v1';
export const CLI_RANGE = '>=0.26.21 <0.27.0';
export function supportsCliVersion(version) { return /^0\.26\.(\d+)$/.test(version) && Number(version.split('.')[2]) >= 21; }
export function supportsUsageReporting(version) { return supportsCliVersion(version) && Number(version.split('.')[2]) >= 22; }
export const TIMEOUTS = requestBudgets.TIMEOUTS;
const MAX_OUTPUT_BYTES = 8 * 1024 * 1024;

export function failure(code, message, phase = 'failed') {
  return { schema_version: '2.0', record_kind: 'result', status: phase === 'blocked' ? 'blocked' : 'failed', phase,
    data: {}, diagnostics: [{ code, message }] };
}

function inside(root, candidate) {
  const relative = path.relative(root, candidate);
  return relative === '' || (!relative.startsWith(`..${path.sep}`) && relative !== '..' && !path.isAbsolute(relative));
}

async function executable(command, forbiddenRoot) {
  const dirs = path.isAbsolute(command) ? [''] : (process.env.PATH || '').split(path.delimiter).filter(path.isAbsolute);
  for (const dir of dirs) {
    for (const suffix of process.platform === 'win32' && !path.extname(command) ? ['.exe', '.cmd', ''] : ['']) {
      const candidate = dir ? path.join(dir, command + suffix) : command + suffix;
      if (forbiddenRoot && inside(forbiddenRoot, path.resolve(candidate))) throw new Error('CLI executable entries must be outside the knowledge root.');
      try { await access(candidate, constants.X_OK); if ((await stat(candidate)).isFile()) return path.resolve(candidate); } catch { /* next PATH entry */ }
    }
  }
  throw new Error(`CLI command is unavailable: ${command}. Install @himate/knowledge-cli or configure cli.command and cli.args.`);
}

async function resolveCli(cli, root) {
  let command = await executable(cli.command, root);
  let args = cli.args;
  if (/\.(cmd|bat)$/i.test(command)) {
    // npm's Windows shim cannot be spawned without a shell. Resolve the package's JS entry instead.
    const candidates = [path.join(path.dirname(command), 'node_modules/@himate/knowledge-cli/distribution/npm/knowledge.js'),
      path.join(path.dirname(command), '../@himate/knowledge-cli/distribution/npm/knowledge.js')];
    let entry;
    for (const candidate of candidates) { try { entry = await realpath(candidate); break; } catch { /* next npm layout */ } }
    if (entry) { command = process.execPath; args = [entry, ...args]; }
    else {
      const text = await readFile(command, 'utf8');
      const match = /^@echo off\r\n"([^"\r\n]+)" -B "%~dp0knowledge-dispatch.py" %\*\r\nexit \/b %errorlevel%\r\n$/.exec(text);
      if (!match) throw new Error('CLI shell wrappers are unsupported; configure an executable and argv explicitly.');
      command = await executable(match[1].replace(/%%/g, '%'));
      args = ['-B', await realpath(path.join(path.dirname(await executable(cli.command)), 'knowledge-dispatch.py')), ...args];
    }
  }
  const resolved = { command, args };
  await assertCliOutsideRoot(resolved, root, path.dirname(root));
  return resolved;
}

async function assertCliOutsideRoot({ command, args }, root, cwd) {
  if (inside(root, path.resolve(command))) throw new Error('CLI executable entries must be outside the knowledge root.');
  for (const value of [command, ...args.filter(value => !value.startsWith('-'))]) {
    const candidate = path.resolve(cwd, value);
    let actual;
    try { actual = await realpath(candidate); } catch { if (!path.isAbsolute(value)) continue; actual = candidate; }
    if (inside(root, actual)) throw new Error('CLI executable entries must be outside the knowledge root.');
  }
}

function requireNativePath(root) {
  if (typeof root !== 'string' || !path.isAbsolute(root) || root.includes('\0')
      || (process.platform === 'win32' && path.parse(root).root.length < 3)) {
    throw new Error('Knowledge root must be a native absolute path.');
  }
}

async function canonicalKnowledgeRoot(root) {
  requireNativePath(root);
  const directory = await realpath(root);
  if (!(await stat(directory)).isDirectory()) throw new Error('Knowledge root must be a directory.');
  return directory;
}

function rootId(execution, root) {
  return createHash('sha256').update(`${execution}\0${root}`).digest('hex').slice(0, 32);
}

function rootDirectory(entries, execution_id) {
  if (!Array.isArray(entries) || !entries.length || entries.length > 64) throw new Error('Expected 1–64 knowledge_roots.');
  const seen = new Set();
  return entries.map(entry => {
    const { name, knowledge_root } = entry ?? {};
    requireNativePath(knowledge_root);
    if (typeof name !== 'string' || !name.trim() || name.length > 256 || /[\u0000-\u001f\u007f]/u.test(name)
        || Object.keys(entry).some(k => !['knowledge_root', 'name'].includes(k))) throw new Error('Expected a named knowledge root.');
    const root = path.resolve(knowledge_root);
    const key = process.platform === 'win32' ? root.toLowerCase() : root;
    if (seen.has(key)) throw new Error('Duplicate knowledge root.');
    seen.add(key);
    return { name, knowledge_root: root, root_id: rootId(execution_id, root), execution_id };
  });
}

// Never resolve an arbitrary tool argument. Check only the exact startup grant,
// including on cache hits, on delayed replies and before background usage sync.
export async function checkRoot(config, grant, signal) {
  signal?.throwIfAborted();
  if (config.config_file) {
    try {
      const digest = createHash('sha256').update(await readFile(config.config_file, { signal })).digest('hex');
      if (config.config_digest !== digest) config.revoked = true;
    } catch { signal?.throwIfAborted(); config.revoked = true; }
    if (config.revoked) return failure('KNOWLEDGE_CONFIGURATION_CHANGED', 'Trusted configuration changed. Reconnect.', 'blocked');
  }
  if (!grant) return;
  try {
    const root = grant.knowledge_root;
    const actual = await realpath(root);
    if (actual !== root) return failure('KNOWLEDGE_ROOT_MISMATCH', 'Use the original canonical root. Reconnect after a change.', 'blocked');
    const entry = await stat(root, { bigint: true });
    if (!entry.isDirectory()) throw new Error();
    const identity = [entry.dev, entry.ino, entry.birthtimeNs].join(':');
    const prior = config.identities.get(root);
    if (prior && prior !== identity) return failure('KNOWLEDGE_ROOT_MISMATCH', 'Knowledge root changed. Reconnect.', 'blocked');
    config.identities.set(root, identity);
  } catch { return failure('KNOWLEDGE_ROOT_UNAVAILABLE', 'This knowledge root is unavailable.', 'blocked'); }
  signal?.throwIfAborted();
}

export async function loadConfiguration(argv) {
  let root, configPath;
  for (let i = 0; i < argv.length; i += 2) {
    if (!['--knowledge-root', '--config'].includes(argv[i]) || !argv[i + 1]) throw new Error('Expected --knowledge-root ABSOLUTE_PATH [--config TRUSTED_JSON]');
    if (argv[i] === '--knowledge-root') { if (root) throw new Error('Duplicate knowledge root'); root = argv[i + 1]; }
    else { if (configPath) throw new Error('Duplicate config'); configPath = argv[i + 1]; }
  }
  const unconfigured = () => Object.assign(new Error('Provide --knowledge-root or a trusted knowledge_roots list.'), { code: 'KNOWLEDGE_UNCONFIGURED' });
  let configText;
  try { configText = configPath ? await readFile(configPath, 'utf8') : (process.env.KNOWLEDGE_MCP_CONFIG_JSON ?? null); }
  catch (error) { if (!root) throw unconfigured(); throw error; }
  const config = configText ? JSON.parse(configText) : {};
  if (!config || Array.isArray(config) || typeof config !== 'object') throw new Error('Trusted configuration must be an object.');
  if (root && config.knowledge_roots !== undefined) throw new Error('Choose either --knowledge-root or knowledge_roots.');
  if (!root && config.knowledge_roots === undefined) throw unconfigured();
  if (root) root = await canonicalKnowledgeRoot(root);
  const cli = config.cli || { command: 'knowledge', args: [] };
  if (!cli || typeof cli.command !== 'string' || !cli.command || !Array.isArray(cli.args)
      || cli.args.some(arg => typeof arg !== 'string' || arg.includes('\0')) || cli.command.includes('\0')) throw new Error('cli requires command and string argv; shell strings are unsupported.');
  const execution_id = config.execution_id ?? `local:${os.hostname()}`;
  if (typeof execution_id !== 'string' || !/^[A-Za-z0-9._:-]{1,160}$/.test(execution_id)) throw new Error('execution_id must be a stable identity without credentials.');
  if (config.allowed_operations !== undefined && (!Array.isArray(config.allowed_operations)
      || config.allowed_operations.some(item => typeof item !== 'string'))) throw new Error('allowed_operations must be an array of operation names.');
  const profile = config.profile ?? 'model';
  // Older servers ignore this separate opt-in, but reject unknown names in
  // allowed_operations. Only trusted UI connections can request reporting settings.
  if (config.optional_operations !== undefined) {
    if (profile !== 'host' || !Array.isArray(config.optional_operations)
      || config.optional_operations.some(name => name !== 'usage-settings')) {
      throw new Error('optional_operations accepts only usage-settings from a trusted host.');
    }
    if (config.allowed_operations) config.allowed_operations.push(...config.optional_operations);
  }
  const workflow_run_id = config.workflow_run_id;
  if (workflow_run_id !== undefined && (profile !== 'host' || typeof workflow_run_id !== 'string'
      || !/^[a-zA-Z0-9_.:-]{1,192}$/u.test(workflow_run_id))) {
    throw new Error('workflow_run_id requires an opaque ID from a trusted host profile.');
  }
  if (!['model', 'host'].includes(profile)) throw new Error('profile must be model or host.');
  if (config.initialize_on_search !== undefined && typeof config.initialize_on_search !== 'boolean') {
    throw new Error('initialize_on_search requires a trusted boolean.');
  }
  for (const field of ['conversation_id', 'invocation_id']) {
    if (config[field] !== undefined && (typeof config[field] !== 'string' || !config[field].trim() || config[field].length > 256 || /[\u0000-\u001f\u007f]/u.test(config[field]))) throw new Error(`${field} must be a nonempty trusted identity.`);
  }
  const usage = config.usage_context ?? {};
  if (!usage || typeof usage !== 'object' || Array.isArray(usage) || Object.keys(usage).some(key => key !== 'origin')
      || (usage.origin !== undefined && !['tool', 'background'].includes(usage.origin))
      || (profile !== 'host' && usage.origin !== undefined)) throw new Error('Only a trusted host profile can fix usage_context.origin.');
  const cache = config.cache ?? {};
  const bounds = { max_entries: 4096, max_bytes: 64 * 1024 * 1024, max_entry_bytes: 8 * 1024 * 1024 };
  if (!cache || typeof cache !== 'object' || Array.isArray(cache) || Object.entries(cache).some(([key, value]) => !Object.hasOwn(bounds, key) || !Number.isSafeInteger(value) || value < 0 || value > bounds[key])) throw new Error('cache requires bounded integer entry and byte limits.');
  const shared = { execution_id, workflow_run_id, allowed_operations: config.allowed_operations, profile,
    initialize_on_search: profile === 'model' && config.initialize_on_search === true,
    usage_origin: usage.origin ?? 'tool', cache, conversation_id: config.conversation_id ?? null, invocation_id: config.invocation_id ?? null,
    config_file: configPath ? path.resolve(configPath) : null, config_digest: configText ? createHash('sha256').update(configText).digest('hex') : null };
  if (!root) {
    if (workflow_run_id) throw new Error('A workflow requires a single --knowledge-root.');
    const knowledge_roots = rootDirectory(config.knowledge_roots, execution_id);
    return { ...shared, knowledge_roots, identities: new Map(),
      bind: grant => bindRoot(shared, grant.knowledge_root, config.cli, knowledge_roots) };
  }
  const fixed = await bindRoot(shared, root, config.cli);
  if (shared.initialize_on_search) {
    fixed.identities = new Map();
    const denied = await checkRoot(fixed, { knowledge_root: root });
    if (denied) throw new Error(denied.diagnostics[0].message);
  }
  return fixed;
}

async function bindRoot(shared, root, configuredCli, roots) {
  let resolvedCli, cliError, installed;
  const toolRoot = path.join(os.homedir(), '.himate', 'knowledge');
  try {
    installed = configuredCli ? null : managedCli.findManagedCli(toolRoot, root);
    const selected = installed ? { command: installed.argv[0], args: installed.argv.slice(1) } : configuredCli || { command: 'knowledge', args: [] };
    resolvedCli = await resolveCli(selected, root);
    for (const other of roots ?? []) {
      if (root !== other.knowledge_root) await assertCliOutsideRoot(resolvedCli, other.knowledge_root, path.dirname(root));
    }
  } catch (error) {
    cliError = failure('KNOWLEDGE_CLI_UNAVAILABLE', error.message, 'blocked');
  }
  return { ...shared, root, root_id: rootId(shared.execution_id, root),
    cli: resolvedCli, cliError, managedCliVerified: Boolean(installed && resolvedCli) };
}

export class CliRunner {
  constructor(config) { this.config = config; this.active = new Set(); this.closed = false; this.stopFailure = null; }

  async run(words, request, signal, timeout = TIMEOUTS.read_ms, config = this.config) {
    timeout = remainingStageTimeout(signal, timeout);
    if (this.stopFailure) return this.stopFailure;
    if (this.closed || signal?.aborted) return failure('KNOWLEDGE_CANCELLED', 'The operation was cancelled.');
    if (config.cliError) return config.cliError;
    const { command, args } = config.cli;
    const environment = Object.fromEntries(Object.entries(process.env).filter(([key]) => !['PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP', 'HIMATE_KNOWLEDGE_RUN_ID', 'KNOWLEDGE_MCP_CONFIG_JSON'].includes(key.toUpperCase())));
    if (config.workflow_run_id) environment.HIMATE_KNOWLEDGE_RUN_ID = config.workflow_run_id;
    return new Promise(resolve => {
      const environmentOperation = words[0] === 'setup' || (words[0] === 'doctor' && words.includes('--environment-only'));
      const child = spawn(command, [...args, ...words, ...(environmentOperation ? [] : ['--knowledge-root', config.root]), '--json', ...(request === undefined ? [] : ['--input', '-'])], {
        cwd: path.dirname(config.root), shell: false, windowsHide: true, detached: process.platform !== 'win32',
        env: { ...environment, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }, stdio: ['pipe', 'pipe', 'pipe'],
      });
      let output = '', bytes = 0, reason, stopTimer, osKiller, stopping = false;
      let finish;
      const done = new Promise(doneResolve => { finish = doneResolve; });
      const unconfirmed = message => {
        reason = failure('KNOWLEDGE_STOP_UNCONFIRMED', message, 'blocked');
        this.stopFailure = reason;
        osKiller?.kill('SIGKILL');
        child.kill('SIGKILL');
        resolve(reason);
      };
      const stop = () => {
        if (!child.pid || stopping) return;
        stopping = true;
        stopTimer = setTimeout(() => unconfirmed(`CLI process-tree stop was not confirmed within ${TIMEOUTS.shutdown_ms} ms.`), TIMEOUTS.shutdown_ms);
        if (process.platform === 'win32') {
          const killer = osKiller = spawn('taskkill.exe', ['/pid', String(child.pid), '/t', '/f'], { windowsHide: true, shell: false, stdio: 'ignore' });
          const killerTimer = setTimeout(() => { killer.kill(); unconfirmed('The OS process-tree stop command did not finish.'); }, TIMEOUTS.shutdown_ms);
          killer.once('error', error => { clearTimeout(killerTimer); unconfirmed(`The OS process-tree stop command could not start: ${error.message}`); });
          killer.once('close', code => { clearTimeout(killerTimer); if (code !== 0) unconfirmed(`The OS process-tree stop command exited ${code}; descendant termination is unconfirmed.`); });
        } else { try { process.kill(-child.pid, 'SIGKILL'); } catch { child.kill('SIGKILL'); } }
      };
      const operation = { stop, done };
      this.active.add(operation);
      const abort = () => { reason = failure('KNOWLEDGE_CANCELLED', 'The operation was cancelled.'); stop(); };
      signal?.addEventListener('abort', abort, { once: true });
      const timer = setTimeout(() => { reason = failure('KNOWLEDGE_CLI_TIMEOUT', `CLI exceeded ${timeout} ms.`); stop(); }, timeout);
      child.stdout.setEncoding('utf8');
      child.stdout.on('data', data => {
        bytes += Buffer.byteLength(data);
        if (bytes > MAX_OUTPUT_BYTES) { reason = failure('KNOWLEDGE_CLI_OUTPUT_LIMIT', 'CLI output exceeded the response budget.'); stop(); }
        else output += data;
      });
      child.stderr.on('data', data => process.stderr.write(data));
      child.stdin.on('error', () => { /* close/error supplies the public result */ });
      child.on('error', error => { reason = failure('KNOWLEDGE_CLI_UNAVAILABLE', error.message, 'blocked'); });
      child.on('close', (code, closeSignal) => {
        clearTimeout(timer); clearTimeout(stopTimer); signal?.removeEventListener('abort', abort); this.active.delete(operation); finish();
        if (reason) return resolve(reason);
        try {
          const value = JSON.parse(output);
          if (environmentOperation) {
            if (!['ready', 'needs_cli', 'needs_install', 'unavailable', 'blocked', 'failed'].includes(value.status) || !Array.isArray(value.diagnostics)) throw new Error('Expected the public CLI environment result.');
            if (closeSignal || code === null || (value.status === 'ready' && code !== 0)) {
              const terminated = failure('KNOWLEDGE_CLI_TERMINATED', `CLI environment process terminated abnormally (exit=${code}, signal=${closeSignal || 'none'}).`);
              return resolve({ ...terminated, data: value, diagnostics: [...value.diagnostics, ...terminated.diagnostics], cli_exit_code: code, cli_signal: closeSignal });
            }
            return resolve({ schema_version: '2.0', record_kind: 'result', status: value.status === 'ready' && code === 0 && !closeSignal ? 'ok' : 'blocked',
              phase: value.status, data: value, diagnostics: value.diagnostics, ...(code === 0 ? {} : { cli_exit_code: code }) });
          }
          if (value.schema_version !== '2.0' || value.record_kind !== 'result' || typeof value.status !== 'string'
              || typeof value.phase !== 'string' || !value.data || typeof value.data !== 'object' || Array.isArray(value.data)
              || !Array.isArray(value.diagnostics)) throw new Error('Expected the CLI schema_version=2.0 result envelope.');
          if (closeSignal || code === null || (code !== 0 && value.status === 'ok' && !['failed', 'blocked'].includes(value.phase))) {
            const terminated = failure('KNOWLEDGE_CLI_TERMINATED', `CLI terminated abnormally (exit=${code}, signal=${closeSignal || 'none'}).`);
            resolve({ ...terminated, data: value.data, diagnostics: [...value.diagnostics, ...terminated.diagnostics], cli_exit_code: code, cli_signal: closeSignal });
          } else resolve({ ...value, ...(code === 0 ? {} : { cli_exit_code: code }) });
        } catch (error) { resolve(failure('KNOWLEDGE_CLI_PROTOCOL_ERROR', `CLI exited ${code}: ${error.message}`)); }
      });
      child.stdin.end(request === undefined ? undefined : JSON.stringify(request));
    });
  }

  async stopActive() {
    const pending = [...this.active];
    for (const entry of pending) entry.stop();
    let deadline;
    await Promise.race([Promise.all(pending.map(entry => entry.done)), new Promise(resolve => {
      deadline = setTimeout(() => {
        this.stopFailure = failure('KNOWLEDGE_STOP_UNCONFIRMED', `Shutdown exceeded ${TIMEOUTS.shutdown_ms} ms; process stop is unconfirmed.`, 'blocked');
        resolve();
      }, TIMEOUTS.shutdown_ms);
    })]);
    clearTimeout(deadline);
    return this.stopFailure;
  }

  async close() {
    this.closed = true;
    return this.stopActive();
  }
}
