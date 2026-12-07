import { performance } from 'node:perf_hooks';

const contexts = new WeakMap();

export class RequestBudget {
  constructor(executionMs, parentSignal) {
    if (!Number.isSafeInteger(executionMs) || executionMs <= 0 || executionMs > 2147483647) throw new Error('Invalid request execution budget.');
    this.deadline = performance.now() + executionMs;
    this.controller = new AbortController();
    this.signal = this.controller.signal;
    this.parentSignal = parentSignal;
    this.externalCancelled = false;
    this.timedOut = false;
    contexts.set(this.signal, this);
    this.onAbort = () => {
      if (this.signal.aborted) return;
      this.externalCancelled = true;
      this.controller.abort(parentSignal.reason);
    };
    this.timer = setTimeout(() => this.expire(), executionMs);
    if (parentSignal?.aborted) this.onAbort();
    else parentSignal?.addEventListener('abort', this.onAbort, { once: true });
  }

  expire() {
    if (this.signal.aborted) return;
    this.timedOut = true;
    this.controller.abort(Object.assign(new Error('Knowledge request execution budget expired.'), { code: 'KNOWLEDGE_REQUEST_TIMEOUT' }));
  }

  expired() {
    if (!this.externalCancelled && performance.now() >= this.deadline) this.expire();
    return this.timedOut;
  }

  dispose() {
    clearTimeout(this.timer);
    this.parentSignal?.removeEventListener('abort', this.onAbort);
    contexts.delete(this.signal);
  }
}

export function remainingStageTimeout(signal, stageMs) {
  const budget = contexts.get(signal);
  if (!budget) return stageMs;
  const remaining = Math.ceil(budget.deadline - performance.now());
  if (remaining <= 0) budget.expire();
  return Math.max(1, Math.min(stageMs, remaining));
}

// A request may join a background usage flight, but cancelling this waiter
// must neither wait indefinitely nor abort work owned by another request.
export async function waitForSharedFlight(flight, signal) {
  if (!signal) return flight;
  signal.throwIfAborted();
  return new Promise((resolve, reject) => {
    const finish = (callback, value) => { signal.removeEventListener('abort', abort); callback(value); };
    const abort = () => finish(reject, signal.reason || new DOMException('The operation was cancelled.', 'AbortError'));
    signal.addEventListener('abort', abort, { once: true });
    Promise.resolve(flight).then(value => finish(resolve, value), error => finish(reject, error));
  });
}
