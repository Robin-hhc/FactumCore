import { setTimeout as delay } from 'node:timers/promises';
import { supportsCliVersion } from './cli.js';
import { waitForSharedFlight } from './request-context.js';

export const supportsSearchInitialization = version => supportsCliVersion(version) && Number(version.split('.')[2]) >= 43;
const has = (result, code) => result.diagnostics?.some(item => item.code === code);

// A reader is bound to exactly one trusted root. Share publication, never a
// caller's query, usage event, cancellation signal or selected revision.
export function createSearch({ runner, cache, origin, timeouts, refresh, active }) {
  let flight;

  async function initialize(signal) {
    if (!flight) {
      const controller = new AbortController();
      const current = { controller, waiters: 0 };
      current.promise = refresh({ initialize_only: true }, controller.signal).finally(() => {
        active.delete(current.promise);
        if (flight === current) flight = undefined;
      });
      active.add(current.promise);
      flight = current;
    }
    const current = flight;
    current.waiters++;
    try { return await waitForSharedFlight(current.promise, signal); }
    finally {
      if (--current.waiters === 0 && flight === current) {
        flight = undefined;
        current.controller.abort();
      }
    }
  }

  // Another process (including the workbench) may be publishing. Never spin
  // on reindex. Only wait while a writer actually holds this root's lock.
  async function observeWriter(signal) {
    let interval = 250;
    for (;;) {
      signal.throwIfAborted();
      const status = await runner.run(['workflow', 'status'], {}, signal, timeouts.read_ms);
      if (status.status !== 'ok') return status;
      if (!status.data.executing) break;
      await delay(interval, undefined, { signal });
      // A probe starts a CLI process. Back off on large libraries and keep
      // the caller's shared deadline rather than granting each probe 120s.
      interval = Math.min(5000, interval * 2);
    }
    // If the writer stopped before committing, return the current diagnosis.
    return cache.publication(signal, true);
  }

  return async function search(args, signal, authorized) {
    const run = () => runner.run(['library', 'search', '--usage-origin', origin], args, signal, timeouts.read_ms);
    const first = await run();
    if (!authorized || args.view_revision || first.status === 'ok' || first.cli_signal ||
        has(first, 'KNOWLEDGE_CLI_TERMINATED') || has(first, 'KNOWLEDGE_STOP_UNCONFIRMED') ||
        (!has(first, 'PANEL_VIEW_UNAVAILABLE') && !has(first, 'PANEL_VIEW_BUSY'))) return first;
    signal.throwIfAborted();
    let published;
    if (has(first, 'PANEL_VIEW_UNAVAILABLE') && first.data?.index_state === 'missing') {
      published = await initialize(signal);
      if ((has(published, 'KNOWLEDGE_INGEST_BUSY') && published.data?.executing) ||
          has(published, 'KNOWLEDGE_CONTEXT_CHANGED')) published = await observeWriter(signal);
    } else if (first.data?.index_state === 'unavailable' || has(first, 'PANEL_VIEW_BUSY')) {
      // A transient SQLite journal can make the first read inconclusive.
      // This branch can only observe an existing publication, never write.
      published = await observeWriter(signal);
    } else return first;
    if (published.status !== 'ok') return published;
    signal.throwIfAborted();
    return run();
  };
}
