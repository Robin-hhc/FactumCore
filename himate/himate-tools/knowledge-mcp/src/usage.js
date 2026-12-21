import { randomInt, randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { waitForSharedFlight } from './request-context.js';

export class UsageQueue {
  constructor(runner, origin) { this.runner = runner; this.origin = origin; this.pending = new Map(); this.incomplete = false; this.dropped = 0; this.paused = false; this.gapAcknowledged = false; }

  record(card) {
    if (this.paused || this.origin === 'background') return;
    if (this.pending.size >= 1000) { this.dropped++; return; }
    const event = { event_id: `mcp-cache:${randomUUID()}`, type: 'cache_read', card_id: card.card_id, title: card.title, occurred_at: Date.now() };
    this.pending.set(event.event_id, event);
    this.schedule();
  }

  schedule() {
    if (!this.paused && !this.autoPaused && this.pending.size && !this.timer) this.timer = setTimeout(() => { this.timer = null; this.flush().catch(() => { this.incomplete = true; }); }, 50).unref();
  }

  async flush(signal, timeout, drainDeadline) {
    signal?.throwIfAborted();
    // Several timer and request waiters can wake together. Only the first
    // may start the next batch; the rest must join its new flight.
    while (this.flight) {
      await waitForSharedFlight(this.flight, signal);
      if (!this.pending.size || this.incomplete) return;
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
      this.incomplete = !complete;
    })();
    try { await this.flight; } finally { this.flight = null; }
  }

  status() { return { state: this.incomplete || this.dropped ? 'incomplete' : this.pending.size ? 'pending' : 'complete', pending_events: this.pending.size, dropped_events: this.dropped }; }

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
      if (this.pending.size || controller.signal.aborted) return false;
      if ((this.incomplete || this.dropped) && !this.gapAcknowledged) {
        if (Date.now() >= deadline) return false;
        const result = await this.runner.run(['usage', 'sync'], { events: [], incomplete: true }, controller.signal, Math.max(1, deadline - Date.now()));
        const ids = result.status === 'ok' ? result.data.acknowledged_event_ids : null;
        if (!Array.isArray(ids) || ids.length || result.data.acknowledged_incomplete !== true) return false;
        this.gapAcknowledged = true;
      }
      return true;
    };
    let drained = false;
    try {
      drained = await Promise.race([drain().catch(() => false), new Promise(resolve => {
        timer = setTimeout(() => { abort(); resolve(false); }, timeoutMs);
      })]);
    } finally { clearTimeout(timer); signal?.removeEventListener('abort', abort); }
    return { drained, pending_events: this.pending.size,
      coverage_incomplete: this.incomplete || this.dropped > 0, acknowledged_incomplete: this.gapAcknowledged };
  }

  stop() {
    this.pause();
    if (this.pending.size || (this.incomplete || this.dropped) && !this.gapAcknowledged) {
      this.incomplete = true;
      console.error(JSON.stringify({ code: 'KNOWLEDGE_USAGE_INCOMPLETE', ...this.status() }));
    }
  }
}
