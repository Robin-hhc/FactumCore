import { stat, lstat, readFile } from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { parse as parseYaml } from 'yaml';
import { failure, TIMEOUTS } from './cli.js';
import requestBudgets from './request-budgets.cjs';

export const CACHE_DEFAULTS = Object.freeze({ max_entries: 128, max_bytes: 8 * 1024 * 1024, max_entry_bytes: 2 * 1024 * 1024 });
const ok = value => value.status === 'ok' && !value.cli_exit_code && !['failed', 'blocked'].includes(value.phase);

async function stamp(paths) {
  const values = await Promise.all([...new Set(paths)].sort().map(async file => {
    try {
      const value = await stat(file, { bigint: true });
      // A different first reader can create artifacts/ while doctor runs.
      // Track the directory itself and the actual config files independently.
      if (value.isDirectory()) return [file, value.dev, value.ino, value.birthtimeNs, value.mode].map(String);
      return [file, value.dev, value.ino, value.size, value.mtimeNs, value.ctimeNs].map(String);
    }
    catch (error) { return [file, error.code]; }
  }));
  return createHash('sha256').update(JSON.stringify(values)).digest('hex');
}

async function indexStamp(paths) {
  const directories = new Set(paths.map(file => path.dirname(file)));
  const values = await Promise.all([...new Set([...paths, ...directories])].sort().map(async file => {
    try {
      const value = await lstat(file, { bigint: true });
      const identity = [file, value.dev, value.ino, value.mode, value.isSymbolicLink()];
      // Directory contents (usage files, journals, etc.) are not publication
      // changes. Watch directory identity without following a symlink/junction.
      return { identity: (directories.has(file) ? identity : [...identity, value.size, value.mtimeNs, value.ctimeNs]).map(String), linked: value.isSymbolicLink() };
    } catch (error) { return { identity: [file, error.code], linked: false }; }
  }));
  return { stamp: createHash('sha256').update(JSON.stringify(values.map(value => value.identity))).digest('hex'),
    linked: values.some(value => value.linked) };
}

function relativeFile(root, value) {
  if (typeof value !== 'string' || !value || value.includes('\\') || value.includes(':')) return null;
  const target = path.resolve(root, value);
  const relative = path.relative(root, target);
  return relative === '..' || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative) ? null : target;
}

async function runtimeFiles(root, signal) {
  if (!root || !path.isAbsolute(root)) return [];
  const manifest = path.join(root, 'runtime/manifest.json');
  const paths = [manifest];
  try {
    const data = JSON.parse(await readFile(manifest, { encoding: 'utf8', signal }));
    for (const file of Object.keys(data.entrypoints || {})) paths.push(relativeFile(root, file));
    for (const file of Object.keys(data.files || {})) paths.push(relativeFile(path.join(root, 'runtime'), file));
    for (const file of Object.keys(data.assets || {})) {
      const asset = relativeFile(root, file);
      if (!asset) continue;
      paths.push(asset);
      if (file === 'runtime/governance/framework.lock.yaml') {
        const framework = parseYaml(await readFile(asset, { encoding: 'utf8', signal }));
        for (const value of Object.values(framework.files || {})) paths.push(relativeFile(root, value.path));
      }
    }
  } catch { signal?.throwIfAborted(); /* The public CLI reports invalid or unavailable manifests. */ }
  return paths.filter(Boolean).slice(0, 4096);
}

// Health and publication stamps belong to one directory. Card memory and
// eviction order belong to the connection, even when many libraries are hot.
export class CardStore {
  constructor(limits) {
    this.limits = { ...CACHE_DEFAULTS, ...limits };
    this.entries = new Map(); this.bytes = 0;
    this.hits = 0; this.misses = 0; this.evictions = 0;
  }

  clear(root) {
    for (const [key, entry] of this.entries) {
      if (entry.root !== root) continue;
      this.entries.delete(key);
      this.bytes -= entry.bytes;
    }
  }

  get(key) {
    const entry = this.entries.get(key);
    if (!entry) { this.misses++; return null; }
    this.entries.delete(key); this.entries.set(key, entry); this.hits++;
    return structuredClone(entry.result);
  }

  put(root, key, result) {
    const bytes = Buffer.byteLength(JSON.stringify(result));
    if (!this.limits.max_entries || bytes > this.limits.max_entry_bytes || bytes > this.limits.max_bytes) return;
    const previous = this.entries.get(key);
    if (previous) { this.entries.delete(key); this.bytes -= previous.bytes; }
    while (this.entries.size && (this.entries.size >= this.limits.max_entries || this.bytes + bytes > this.limits.max_bytes)) {
      const first = this.entries.keys().next().value; this.bytes -= this.entries.get(first).bytes; this.entries.delete(first); this.evictions++;
    }
    this.entries.set(key, { root, result: structuredClone(result), bytes }); this.bytes += bytes;
  }

  summary() { return { ...this.limits, entries: this.entries.size, bytes: this.bytes, hits: this.hits, misses: this.misses, evictions: this.evictions }; }
}

export class ReadCache {
  constructor(config, runner, probe, timeouts = TIMEOUTS, store = new CardStore(config.cache)) {
    this.config = config; this.runner = runner; this.probe = probe;
    this.readTimeout = timeouts.read_ms;
    this.store = store; this.generation = 0;
    this.healthPaths = [config.root, ...(config.cli ? [config.cli.command, ...config.cli.args.filter(path.isAbsolute)] : [])];
    for (let current = config.root; ; current = path.dirname(current)) {
      this.healthPaths.push(path.join(current, 'config.yml'));
      if (path.dirname(current) === current) break;
    }
    this.indexPaths = ['artifacts/knowledge.sqlite', 'artifacts/knowledge.sqlite-wal'].map(file => path.join(config.root, file));
  }

  invalidate() { this.store.clear(this.config.root); this.published = null; this.generation++; }

  async health(signal, force = false) {
    signal?.throwIfAborted();
    if (this.runner.stopFailure) return this.runner.stopFailure;
    if (this.config.config_file) {
      let digest;
      try { digest = createHash('sha256').update(await readFile(this.config.config_file, { signal })).digest('hex'); } catch { signal?.throwIfAborted(); /* unavailable configuration */ }
      if (digest !== this.config.config_digest) { this.invalidate(); return failure('KNOWLEDGE_CONFIGURATION_CHANGED', 'Trusted startup configuration changed. Reconnect the server.', 'blocked'); }
    }
    const before = await stamp(this.healthPaths);
    signal?.throwIfAborted();
    if (!force && this.healthy?.stamp === before) return this.healthy.result;
    this.invalidate(); this.healthy = null;
    for (let attempt = 0; attempt < requestBudgets.HEALTH_CHECK_ATTEMPTS; attempt++) {
      const watched = this.healthPaths;
      const verificationBefore = attempt === 0 ? before : await stamp(watched);
      const result = await this.probe(signal);
      if (!ok(result)) return result;
      const files = await runtimeFiles(result.data.tool_root, signal);
      signal?.throwIfAborted();
      if (!files.length) return result;
      if (verificationBefore !== await stamp(watched)) return failure('KNOWLEDGE_CONTEXT_CHANGED', 'CLI or workspace changed during its health check. Retry.');
      const expanded = [...new Set([...watched, ...files, ...(result.data.config_path ? [result.data.config_path] : [])])];
      const discovered = expanded.some(file => !watched.includes(file));
      this.healthPaths = expanded;
      if (discovered) continue;
      this.healthy = { stamp: verificationBefore, result };
      return result;
    }
    return failure('KNOWLEDGE_CONTEXT_CHANGED', 'Runtime file discovery changed during verification. Retry.');
  }

  async publication(signal, force = false) {
    signal?.throwIfAborted();
    const before = await indexStamp(this.indexPaths);
    signal?.throwIfAborted();
    if (before.linked) { this.invalidate(); return failure('UNSAFE_PATH', 'Published index files and their direct directory must not be symbolic links or junctions.'); }
    if (!force && this.published?.stamp === before.stamp) return this.published.result;
    this.invalidate();
    const result = await this.runner.run(['library', 'overview'], {}, signal, this.readTimeout);
    const after = await indexStamp(this.indexPaths);
    if (after.linked) { this.invalidate(); return failure('UNSAFE_PATH', 'Published index files and their direct directory must not be symbolic links or junctions.'); }
    if (before.stamp !== after.stamp) return failure('KNOWLEDGE_CONTEXT_CHANGED', 'The published view changed while being read. Retry.');
    if (ok(result) && (typeof result.data.view_revision !== 'string' || !result.data.view_revision)) return failure('KNOWLEDGE_CLI_PROTOCOL_ERROR', 'Published overview did not provide a view_revision.');
    if (ok(result)) this.published = { stamp: before.stamp, result };
    return result;
  }

  ticket() { return { generation: this.generation, index: this.published?.stamp, health: this.healthy?.stamp }; }

  async valid(ticket, signal) {
    const index = await indexStamp(this.indexPaths);
    signal?.throwIfAborted();
    const valid = !index.linked && ticket.generation === this.generation && ticket.index === index.stamp
      && (!ticket.health || ticket.health === await stamp(this.healthPaths));
    if (!valid) this.invalidate();
    return valid;
  }

  key(context, cardId) { return JSON.stringify([context.root_id, context.execution_id, context.view_revision, context.projection_version, cardId]); }

  get(key) { return this.store.get(key); }
  put(key, result) { this.store.put(this.config.root, key, result); }
  summary() { return this.store.summary(); }
}
