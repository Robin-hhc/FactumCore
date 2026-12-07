import test from 'node:test';
import assert from 'node:assert/strict';
import { setTimeout as delay } from 'node:timers/promises';
import { RequestBudget, remainingStageTimeout, waitForSharedFlight } from '../src/request-context.js';
import { UsageQueue } from '../src/usage.js';

test('sequential stages share one execution deadline and dispose its listener/timer', async () => {
  const budget = new RequestBudget(80);
  try {
    assert.equal(remainingStageTimeout(budget.signal, 20), 20);
    await delay(30);
    assert.ok(remainingStageTimeout(budget.signal, 1000) <= 60);
    await assert.rejects(delay(100, undefined, { signal: budget.signal }), { name: 'AbortError' });
    assert.equal(budget.expired(), true);
    assert.equal(budget.signal.reason.code, 'KNOWLEDGE_REQUEST_TIMEOUT');
  } finally { budget.dispose(); }
});

test('caller cancellation keeps its own reason instead of becoming a deadline failure', async () => {
  const parent = new AbortController(), reason = new Error('User cancelled');
  const budget = new RequestBudget(1000, parent.signal);
  try {
    parent.abort(reason);
    assert.equal(budget.signal.reason, reason);
    assert.equal(budget.expired(), false);
    assert.equal(budget.externalCancelled, true);
  } finally { budget.dispose(); }
});

test('an expired request cannot start a new stage', async () => {
  const budget = new RequestBudget(10);
  try {
    await delay(20);
    assert.equal(remainingStageTimeout(budget.signal, 30000), 1);
    assert.equal(budget.signal.aborted, true);
  } finally { budget.dispose(); }
});

test('cancelling a shared-flight waiter leaves the original background work intact', async () => {
  let finish;
  const flight = new Promise(resolve => { finish = resolve; });
  const budget = new RequestBudget(20);
  try {
    await assert.rejects(waitForSharedFlight(flight, budget.signal), { code: 'KNOWLEDGE_REQUEST_TIMEOUT' });
    let done = false;
    flight.then(() => { done = true; });
    await Promise.resolve();
    assert.equal(done, false);
    finish('durable ACK');
    assert.equal(await flight, 'durable ACK');
  } finally { budget.dispose(); }
});

test('usage flush cancels only the joined request while its background ACK remains valid', async () => {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const requests = [];
  const queue = new UsageQueue({ async run(_words, request) {
    requests.push(request);
    await gate;
    return { status: 'ok', data: { acknowledged_event_ids: request.events.map(event => event.event_id) } };
  } }, 'tool');
  queue.record({ card_id: 'card', title: 'Card' }); queue.stopTimer();
  const background = queue.flush();
  const budget = new RequestBudget(20);
  try {
    await assert.rejects(queue.flush(budget.signal), { code: 'KNOWLEDGE_REQUEST_TIMEOUT' });
    assert.equal(queue.status().pending_events, 1);
    assert.equal(requests.length, 1);
    release(); await background;
    assert.equal(queue.status().pending_events, 0);
    assert.equal(requests.length, 1);
  } finally { release(); await background; budget.dispose(); queue.stop(); }
});
