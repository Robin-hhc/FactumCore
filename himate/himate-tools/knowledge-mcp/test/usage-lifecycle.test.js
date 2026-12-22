import test from 'node:test';
import assert from 'node:assert/strict';
import { UsageQueue } from '../src/usage.js';

test('concurrent waiters send each newly queued batch exactly once', async () => {
  let releaseFirst, active = 0, peak = 0;
  const batches = [];
  const queue = new UsageQueue({ async run(_words, { events }) {
    batches.push(events.map(event => event.card_id));
    peak = Math.max(peak, ++active);
    if (batches.length === 1) await new Promise(resolve => { releaseFirst = resolve; });
    else await new Promise(resolve => setImmediate(resolve));
    active--;
    return { status: 'ok', data: { acknowledged_event_ids: events.map(event => event.event_id) } };
  } }, 'tool');
  queue.stopTimer();
  queue.record({ card_id: 'one' });
  const first = queue.flush();
  queue.record({ card_id: 'two' });
  const followers = Array.from({ length: 8 }, () => queue.flush());
  releaseFirst();
  await Promise.all([first, ...followers]);
  assert.equal(peak, 1);
  assert.deepEqual(batches, [['one'], ['two']]);
  assert.equal(queue.status().state, 'complete');
});

test('drain retries a busy local store once, preserving the batch and deadline', async () => {
  const attempts = [];
  const queue = new UsageQueue({ async run(_words, { events }, signal, timeout) {
    attempts.push({ events: structuredClone(events), timeout, signal });
    if (attempts.length === 1) return { status: 'error', diagnostics: [{ code: 'USAGE_UNAVAILABLE' }] };
    return { status: 'ok', data: { acknowledged_event_ids: events.map(event => event.event_id) } };
  } }, 'tool');
  queue.stopTimer();
  queue.record({ card_id: 'shared' });
  assert.equal((await queue.drain()).drained, true);
  assert.equal(attempts.length, 2);
  assert.deepEqual(attempts[0].events, attempts[1].events);
  assert.equal(attempts[0].signal, attempts[1].signal);
  assert.ok(attempts[1].timeout > 0 && attempts[1].timeout < attempts[0].timeout);
});

test('drain cannot loop or retry after revocation, timeout or cancellation', async () => {
  for (const [code, budget, abort, expected] of [
    ['USAGE_UNAVAILABLE', 10000, false, 2],
    ['KNOWLEDGE_CONFIGURATION_CHANGED', 10000, false, 1],
    ['KNOWLEDGE_ROOT_MISMATCH', 10000, false, 1],
    ['USAGE_UNAVAILABLE', 25, false, 1],
    ['USAGE_UNAVAILABLE', 10000, true, 1],
  ]) {
    const controller = new AbortController();
    let attempts = 0;
    const queue = new UsageQueue({ async run() {
      attempts++;
      if (abort) controller.abort();
      return { status: 'error', diagnostics: [{ code }] };
    } }, 'tool');
    queue.stopTimer();
    queue.record({ card_id: 'shared' });
    const result = await queue.drain(controller.signal, { timeoutMs: budget });
    assert.equal(result.drained, false);
    assert.equal(result.pending_events, 1);
    assert.equal(attempts, expected, code);
  }
});

test('a paused usage queue drains every retained batch before an update', async () => {
  const batches = [];
  const queue = new UsageQueue({ async run(words, input) {
    assert.deepEqual(words, ['usage', 'sync']);
    batches.push(input.events);
    return { status: 'ok', data: { acknowledged_event_ids: input.events.map(event => event.event_id) } };
  } }, 'tool');
  try {
    for (let index = 0; index < 750; index++) queue.record({ card_id: 'frozen-card', title: 'Frozen card' });
    queue.pause();
    const drained = await queue.drain();
    assert.deepEqual(batches.map(events => events.length), [500, 250]);
    assert.equal(new Set(batches.flat().map(event => event.event_id)).size, 750);
    assert.deepEqual(drained, { drained: true, pending_events: 0, coverage_incomplete: false, acknowledged_incomplete: false });
    queue.record({ card_id: 'late-card' });
    assert.equal(queue.status().pending_events, 0);
  } finally { queue.stop(); }
});

for (const kind of ['duplicate', 'unrelated', 'partial']) {
  test(`a ${kind} event acknowledgment preserves the complete batch for an exact retry`, async () => {
    const batches = [];
    let malformed = true;
    const queue = new UsageQueue({ async run(_words, input) {
      batches.push(input.events);
      const ids = input.events.map(event => event.event_id);
      const wrong = kind === 'duplicate' ? [ids[0], ids[0]] : kind === 'unrelated' ? [ids[0], 'unrelated'] : [ids[0]];
      return { status: 'ok', data: { acknowledged_event_ids: malformed ? wrong : ids } };
    } }, 'tool');
    try {
      queue.record({ card_id: 'a' }); queue.record({ card_id: 'b' }); queue.pause();
      assert.equal((await queue.drain()).drained, false);
      assert.equal(queue.status().pending_events, 2);
      malformed = false;
      assert.equal((await queue.drain()).drained, true);
      assert.deepEqual(batches[1], batches[0]);
    } finally { queue.stop(); }
  });
}

test('overflow remains incomplete and must be durably acknowledged before update readiness', async () => {
  const inputs = [];
  const queue = new UsageQueue({ async run(_words, input) {
    inputs.push(input);
    return { status: 'ok', data: { acknowledged_event_ids: input.events.map(event => event.event_id),
      ...(input.incomplete ? { acknowledged_incomplete: true } : {}) } };
  } }, 'tool');
  try {
    for (let index = 0; index < 1001; index++) queue.record({ card_id: 'frozen-card' });
    queue.pause();
    assert.deepEqual(await queue.drain(), { drained: true, pending_events: 0, coverage_incomplete: true, acknowledged_incomplete: true });
    assert.deepEqual(inputs.map(input => input.events.length), [500, 500, 0]);
    assert.deepEqual(inputs[2], { events: [], incomplete: true });
    assert.equal(queue.status().state, 'incomplete');
    await queue.drain();
    assert.equal(inputs.length, 3);
  } finally { queue.stop(); }
});

test('a missing durable gap acknowledgment blocks readiness and is retried', async () => {
  let acknowledge = false;
  let gapCalls = 0;
  const queue = new UsageQueue({ async run(_words, input) {
    if (input.incomplete) gapCalls++;
    return { status: 'ok', data: { acknowledged_event_ids: input.events.map(event => event.event_id),
      ...(input.incomplete && acknowledge ? { acknowledged_incomplete: true } : {}) } };
  } }, 'tool');
  try {
    for (let index = 0; index < 1001; index++) queue.record({ card_id: 'card' });
    queue.pause();
    assert.equal((await queue.drain()).drained, false);
    assert.equal(queue.status().pending_events, 0);
    acknowledge = true;
    assert.equal((await queue.drain()).drained, true);
    assert.equal(gapCalls, 2);
  } finally { queue.stop(); }
});

test('a lost response preserves event identity until a complete retry', async () => {
  const inputs = [];
  let loseResponse = true;
  const queue = new UsageQueue({ async run(_words, input) {
    inputs.push(input.events);
    if (loseResponse) throw new Error('The CLI committed but its response was lost');
    return { status: 'ok', data: { acknowledged_event_ids: input.events.map(event => event.event_id) } };
  } }, 'tool');
  try {
    queue.record({ card_id: 'card' }); queue.pause();
    assert.equal((await queue.drain()).drained, false);
    assert.equal(queue.status().pending_events, 1);
    loseResponse = false;
    assert.equal((await queue.drain()).drained, true);
    assert.deepEqual(inputs[1], inputs[0]);
  } finally { queue.stop(); }
});

test('draining retries a previously in-flight synchronization whose response is lost', async () => {
  const inputs = [];
  let loseResponse;
  const queue = new UsageQueue({ async run(_words, input) {
    inputs.push(input.events);
    if (inputs.length === 1) await new Promise((_resolve, reject) => { loseResponse = reject; });
    return { status: 'ok', data: { acknowledged_event_ids: input.events.map(event => event.event_id) } };
  } }, 'tool');
  try {
    queue.record({ card_id: 'card' }); queue.pause();
    const original = queue.flush().catch(() => {});
    const draining = queue.drain();
    loseResponse(new Error('The previous process stopped before its ACK arrived'));
    await original;
    assert.equal((await draining).drained, true);
    assert.equal(queue.status().pending_events, 0);
    assert.deepEqual(inputs[1], inputs[0]);
  } finally { queue.stop(); }
});

test('a stalled drain is bounded and keeps unacknowledged events available', async () => {
  const queue = new UsageQueue({ async run(_words, _input, signal) {
    await new Promise(resolve => signal.addEventListener('abort', resolve, { once: true }));
    return { status: 'blocked', data: {} };
  } }, 'tool');
  try {
    queue.record({ card_id: 'card' }); queue.pause();
    const beginning = Date.now();
    assert.equal((await queue.drain(undefined, { timeoutMs: 20 })).drained, false);
    assert.ok(Date.now() - beginning < 1000);
    assert.equal(queue.status().pending_events, 1);
  } finally { queue.stop(); }
});
