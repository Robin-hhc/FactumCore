import test from 'node:test';
import assert from 'node:assert/strict';
import { setImmediate as turn } from 'node:timers/promises';
import { createSearch, supportsSearchInitialization } from '../src/search.js';
import { RequestBudget } from '../src/request-context.js';

const blocked = (code, data = {}) => ({ status: 'error', data, diagnostics: [{ code }] });
const missing = blocked('PANEL_VIEW_UNAVAILABLE', { index_state: 'missing' });
const ready = () => ({ status: 'ok', data: { view_revision: 'published' } });
const searchArgs = { query: 'busy', tags: ['A', 'B'], top_k: 3 };

function target({ first = missing, reindex = async () => ready(), writer = () => false, overview = ready,
                  replay = () => ({ status: 'ok', data: { ...ready().data, matches: [] } }) } = {}) {
  const active = new Set(), calls = [];
  const search = createSearch({
    origin: 'tool', timeouts: { read_ms: 100 }, active,
    runner: { async run(words, request) {
      calls.push([words.join(' '), request]);
      if (words[0] === 'workflow') return { status: 'ok', data: { executing: writer() } };
      return calls.some(([key]) => key === 'refresh' || key === 'overview') ? replay() : first;
    } },
    cache: { async publication(signal, force) { assert.equal(force, true); calls.push(['overview']); return overview(); } },
    async refresh(args, signal) { calls.push(['refresh', args]); return reindex(signal); }
  });
  return { active, calls, run: (signal = new AbortController().signal, args = searchArgs) => search(args, signal, true) };
}

test('healthy, pinned, empty and denied reads have no publication work or extra query', async () => {
  assert.equal(supportsSearchInitialization('0.26.42'), false);
  assert.equal(supportsSearchInitialization('0.26.43'), true);
  for (const first of [ready(), blocked('PANEL_REVISION_MISMATCH'), blocked('KNOWLEDGE_CLI_TERMINATED'),
    blocked('PANEL_VIEW_UNAVAILABLE', { index_state: 'empty' }), blocked('KNOWLEDGE_STOP_UNCONFIRMED'),
    { ...missing, cli_signal: 'SIGKILL' },
    { ...missing, diagnostics: [...missing.diagnostics, { code: 'KNOWLEDGE_CLI_TERMINATED' }] }]) {
    const t = target({ first });
    assert.equal(await t.run(), first);
    assert.equal(t.calls.length, 1);
  }
  const pinned = target();
  assert.equal(await pinned.run(undefined, { ...searchArgs, view_revision: 'old' }), missing);
  assert.equal(pinned.calls.length, 1);
});

test('no more than one guarded write and one replay, preserving search attribution and honoring failed replay', async () => {
  for (const replay of [() => missing, () => ({ status: 'ok', data: { ...ready().data, matches: [] } })]) {
    const t = target({ replay });
    const result = await t.run();
    const search = ['library search --usage-origin tool', searchArgs];
    assert.deepEqual(t.calls, [search, ['refresh', { initialize_only: true }], search]);
    assert.deepEqual(result, replay());
    assert.equal(t.active.size, 0);
  }
});

test('another publisher is observed until done without new writes, pending and claimed work fail immediately', async () => {
  let running = true;
  const busy = blocked('KNOWLEDGE_INGEST_BUSY', { executing: true });
  const other = target({ reindex: async () => busy, writer: () => { const state = running; running = false; return state; } });
  assert.equal((await other.run()).status, 'ok');
  assert.equal(other.calls.filter(([key]) => key === 'refresh').length, 1);
  assert.equal(other.calls.filter(([key]) => key === 'workflow status').length, 2);
  for (const state of ['pending', 'active', 'recovery_required']) {
    const denied = blocked('KNOWLEDGE_INGEST_BUSY', { state, executing: false });
    const t = target({ reindex: async () => denied });
    assert.equal(await t.run(), denied);
    assert.equal(t.calls.length, 2);
  }
  const transient = target({ first: blocked('PANEL_VIEW_UNAVAILABLE', { index_state: 'unavailable' }) });
  assert.equal((await transient.run()).status, 'ok');
  assert.equal(transient.calls.some(([key]) => key === 'refresh'), false);
});

test('a stopped publisher leaves the current index diagnosis, never an obsolete lock or a second write', async () => {
  for (const latest of [missing, blocked('PANEL_VIEW_UNAVAILABLE', { index_state: 'unavailable' })]) {
    const t = target({ reindex: async () => blocked('KNOWLEDGE_INGEST_BUSY', { executing: true }),
      overview: () => latest });
    assert.equal(await t.run(), latest);
    assert.deepEqual(t.calls.map(([name]) => name),
      ['library search --usage-origin tool', 'refresh', 'workflow status', 'overview']);
  }
});

test('cancel one waiter without killing the other or replaying the cancelled query', async () => {
  let release, publishing;
  const t = target({ reindex: signal => new Promise(resolve => { publishing = signal; release = resolve; }) });
  const abort = new AbortController();
  const one = t.run(abort.signal), two = t.run(undefined, { query: 'other' });
  await turn();
  assert.equal(t.active.size, 1);
  abort.abort();
  await assert.rejects(one, { name: 'AbortError' });
  assert.equal(publishing.aborted, false);
  release(ready());
  assert.equal((await two).status, 'ok');
  assert.equal(t.calls.length, 4);
  assert.deepEqual(t.calls.at(-1)[1], { query: 'other' });
  assert.equal(t.active.size, 0);
});

test('deadline cancels the last waiter, later retry after a timeout is independent', async () => {
  const budget = new RequestBudget(40);
  let cancelled = false;
  const t = target({ reindex: async signal => {
    if (cancelled) return ready();
    return new Promise(resolve => signal.addEventListener('abort', () => {
      cancelled = true;
      resolve(blocked('KNOWLEDGE_CANCELLED'));
    }, { once: true }));
  } });
  try { await assert.rejects(t.run(budget.signal), { code: 'KNOWLEDGE_REQUEST_TIMEOUT' }); }
  finally { budget.dispose(); }
  await turn();
  assert.equal(cancelled, true);
  assert.equal(t.active.size, 0);
  // The cancelled attempt did not publish. Start the simulated CLI cold again.
  t.calls.length = 0;
  assert.equal((await t.run()).status, 'ok');
});
