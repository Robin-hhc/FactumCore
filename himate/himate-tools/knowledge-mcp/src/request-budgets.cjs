'use strict';

// One distribution owns request arithmetic. Clients consume requests_ms and
// must not reinterpret the main CLI-stage values as whole RPC deadlines.
const REQUEST_BUDGET_VERSION = 1;
const TIMEOUTS = Object.freeze({ read_ms: 30000, refresh_ms: 120000, environment_ms: 900000, shutdown_ms: 10000 });
const HEALTH_CHECK_ATTEMPTS = 2;
const USAGE_REPORT_BATCHES = 4;
const RESPONSE_ALLOWANCE_MS = 1000;
const MAX_TIMEOUT_MS = 2147483647;

function validMs(value) { return Number.isSafeInteger(value) && value > 0 && value <= MAX_TIMEOUT_MS; }
function unavailable() {
  return Object.assign(new Error('Knowledge MCP must advertise a complete version-1 request budget directory.'), {
    code: 'KNOWLEDGE_REQUEST_BUDGET_UNAVAILABLE'
  });
}

function executionBudgetMs(operation, mainStageMs, timeouts = TIMEOUTS) {
  if (!validMs(mainStageMs) || !['read_ms', 'refresh_ms', 'environment_ms', 'shutdown_ms'].every(key => validMs(timeouts[key]))) throw unavailable();
  const read = timeouts.read_ms;
  if (operation === 'prepare-update') return timeouts.shutdown_ms;
  // Native manifest/path/cache validation consumes the same shared deadline;
  // reserve one read stage for it rather than assuming filesystem work is free.
  const nativeFiles = read;
  if (operation === 'environment-check') return nativeFiles + read;
  if (operation === 'environment-install') return nativeFiles + read + timeouts.environment_ms;
  const health = HEALTH_CHECK_ATTEMPTS * read;
  if (operation === 'doctor') return nativeFiles + health;
  if (operation === 'system-info') return nativeFiles + health + read;
  let prerequisite = 0;
  if (operation === 'published-read' || operation === 'published-read-path' || operation === 'refresh') prerequisite = read;
  // A flush may await an existing background batch before sending its own.
  if (operation === 'usage-summary' || operation === 'usage-sync') prerequisite = 2 * read;
  if (operation === 'usage-export' || operation === 'usage-upload' || operation === 'usage-settings') prerequisite = USAGE_REPORT_BATCHES * 2 * read + read;
  // Compatibility lookup precedes the main scan only for selected reprocesses.
  if (operation === 'ingest-scan') prerequisite = timeouts.refresh_ms;
  return nativeFiles + health + prerequisite + mainStageMs;
}

function requestBudgetMs(operation, mainStageMs, timeouts = TIMEOUTS) {
  const total = executionBudgetMs(operation, mainStageMs, timeouts) + timeouts.shutdown_ms + RESPONSE_ALLOWANCE_MS;
  if (!validMs(total)) throw unavailable();
  return total;
}

function requestBudgetDirectory(operations, stageTimeout, timeouts = TIMEOUTS) {
  return Object.fromEntries(operations.map(operation => [operation, requestBudgetMs(operation, stageTimeout(operation), timeouts)]));
}

function directory(info) {
  const timeouts = info?.timeouts;
  const values = timeouts?.requests_ms;
  const operations = info?.operations;
  if (timeouts?.request_budget_version !== REQUEST_BUDGET_VERSION || !values || Array.isArray(values)
      || typeof values !== 'object' || !operations || Array.isArray(operations) || typeof operations !== 'object'
      || !Object.keys(operations).length || Object.keys(operations).some(operation => !Object.hasOwn(values, operation) || !validMs(values[operation]))
      || Object.values(values).some(value => !validMs(value))) throw unavailable();
  return values;
}

function readRequestBudget(info, operation) {
  const values = directory(info);
  if (!Object.hasOwn(info.operations, operation) || !Object.hasOwn(values, operation)) throw unavailable();
  return values[operation];
}

function maxRequestBudget(info) {
  const values = directory(info);
  return Math.max(...Object.keys(info.operations).map(operation => values[operation]));
}

const DISCOVERY_REQUEST_MS = requestBudgetMs('system-info', TIMEOUTS.read_ms);
module.exports = { REQUEST_BUDGET_VERSION, TIMEOUTS, HEALTH_CHECK_ATTEMPTS, USAGE_REPORT_BATCHES,
  RESPONSE_ALLOWANCE_MS, DISCOVERY_REQUEST_MS, executionBudgetMs, requestBudgetMs, requestBudgetDirectory,
  readRequestBudget, maxRequestBudget };
