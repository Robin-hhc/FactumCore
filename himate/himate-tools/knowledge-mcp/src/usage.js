import { randomUUID } from 'node:crypto';

export class UsageQueue {
  constructor(runner, origin) { this.runner = runner; this.origin = origin; this.pending = new Map(); this.incomplete = false; this.dropped = 0; }

  record(card) {
    if (this.origin === 'background') return;
    if (this.pending.size >= 1000) { this.dropped++; return; }
    const event = { event_id: `mcp-cache:${randomUUID()}`, type: 'cache_read', card_id: card.card_id, title: card.title, occurred_at: Date.now() };
    this.pending.set(event.event_id, event);
    if (!this.timer) this.timer = setTimeout(() => { this.timer = null; this.flush().catch(() => { this.incomplete = true; }); }, 50).unref();
  }

  async flush(signal) {
    if (this.flight) { await this.flight; if (!this.pending.size || this.incomplete) return; }
    if (!this.pending.size) return;
    const events = [...this.pending.values()].slice(0, 500);
    this.flight = (async () => {
      const result = await this.runner.run(['usage', 'sync'], { events }, signal);
      const acknowledged = result.status === 'ok' ? result.data.acknowledged_event_ids : null;
      if (Array.isArray(acknowledged)) for (const id of acknowledged) this.pending.delete(id);
      this.incomplete = !Array.isArray(acknowledged) || events.some(event => this.pending.has(event.event_id));
    })();
    try { await this.flight; } finally { this.flight = null; }
  }

  status() { return { state: this.incomplete || this.dropped ? 'incomplete' : this.pending.size ? 'pending' : 'complete', pending_events: this.pending.size, dropped_events: this.dropped }; }

  stop() {
    clearTimeout(this.timer);
    if (this.pending.size || this.incomplete || this.dropped) {
      this.incomplete = true;
      console.error(JSON.stringify({ code: 'KNOWLEDGE_USAGE_INCOMPLETE', ...this.status() }));
    }
  }
}
