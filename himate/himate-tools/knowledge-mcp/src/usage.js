import { randomInt, randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { waitForSharedFlight } from './request-context.js';

export class UsageQueue {
  constructor(runner, origin) { this.runner = runner; this.origin = origin; this.pending = new Map(); this.dropped = 0; this.paused = false; }

  record(card) {
    if (this.paused || this.origin === 'background') return;
    if (this.pending.size >= 1000) {
      if (++this.dropped === 1) console.error('KNOWLEDGE_USAGE_QUEUE_FULL: skipping excess cache reads');
      return;
    }
    const event = { event_id: `mcp-cache:${randomUUID()}`, type: 'cache_read', card_id: card.card_id, title: card.title, occurred_at: Date.now() };
    this.pending.set(event.event_id, event);
    this.schedule();
  }

  schedule() {
    if (!this.paused && !this.autoPaused && this.pending.size && !this.timer) {
      this.timer = setTimeout(() => {
        this.timer = null;
        this.flush().catch(() => console.error('KNOWLEDGE_USAGE_PENDING: cache reads queued for retry'));
      }, 50).unref();
    }
  }

  async flush(signal, timeout, drainDeadline) {
    signal?.throwIfAborted();
    // Several timer and request waiters can wake together. Only the first
    // may start the next batch; the rest must join its new flight.
    while (this.flight) {
      const synced = await waitForSharedFlight(this.flight, signal);
      if (!synced || !this.pending.size) return;
    }
    signal?.throwIfAborted();
    if (!this.pending.size) return;
    const events = [...this.pending.values()].slice(0, 500);
    this.flight = (async () => {
      let result = await this.runner.run(['usage', 'sync'], { events }, signal, timeout);
      // Concurrent callers of the same root share its usage database. During drain
      // retry only an explicit storage failure, through the same grant check.
      if (drainDeadline && result.status === 'error' && result.diagnostics?.length === 1
          && result.diagnostics[0].code === 'USAGE_UNAVAILABLE') {
        const pause = randomInt(50, 251);
        if (Date.now() + pause < drainDeadline) {
          await delay(pause, undefined, { signal });
          const remaining = drainDeadline - Date.now();
          if (remaining > 0 && !signal.aborted) {
            result = await this.runner.run(['usage', 'sync'], { events }, signal, remaining);
          }
        }
      }
      const acknowledged = result.status === 'ok' ? result.data.acknowledged_event_ids : null;
      const sent = new Set(events.map(event => event.event_id));
      const complete = Array.isArray(acknowledged) && acknowledged.length === sent.size
        && new Set(acknowledged).size === sent.size && acknowledged.every(id => sent.has(id));
      if (complete) for (const id of acknowledged) this.pending.delete(id);
      return complete;
    })();
    try { await this.flight; } finally { this.flight = null; }
  }

  status() { return { state: this.pending.size ? 'pending' : 'complete', pending_events: this.pending.size, dropped_events: this.dropped }; }

  pause() { this.paused = true; clearTimeout(this.timer); this.timer = null; }

  stopTimer() { this.autoPaused = true; clearTimeout(this.timer); this.timer = null; }

  resume() { this.paused = false; this.autoPaused = false; this.schedule(); }

  async drain(signal, { timeoutMs = 10000, maxBatches = 4 } = {}) {
    const deadline = Date.now() + timeoutMs;
    const controller = new AbortController();
    const abort = () => controller.abort();
    if (signal?.aborted) abort(); else signal?.addEventListener('abort', abort, { once: true });
    let timer;
    const drain = async () => {
      // A stopped business runner can interrupt the existing auto-sync. Retain
      // its event IDs and retry them within this drain's remaining budget.
      if (this.flight) await this.flight.catch(() => {});
      for (let batch = 0; this.pending.size && batch < maxBatches && Date.now() < deadline && !controller.signal.aborted; batch++) {
        const before = this.pending.size;
        await this.flush(controller.signal, Math.max(1, deadline - Date.now()), deadline);
        if (this.pending.size >= before) return false;
      }
      return !this.pending.size && !controller.signal.aborted;
    };
    let drained = false;
    try {
      drained = await Promise.race([drain().catch(() => false), new Promise(resolve => {
        timer = setTimeout(() => { abort(); resolve(false); }, timeoutMs);
      })]);
    } finally { clearTimeout(timer); signal?.removeEventListener('abort', abort); }
    return { drained, pending_events: this.pending.size };
  }

  stop() {
    this.pause();
    if (this.pending.size) {
      console.error(JSON.stringify({ code: 'KNOWLEDGE_USAGE_INCOMPLETE', ...this.status() }));
    }
  }
}
