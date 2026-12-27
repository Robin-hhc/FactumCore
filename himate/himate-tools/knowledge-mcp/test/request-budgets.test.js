import test from 'node:test';
import assert from 'node:assert/strict';
import budgets from '../src/request-budgets.cjs';

const { TIMEOUTS, DISCOVERY_REQUEST_MS, requestBudgetMs, requestBudgetDirectory,
  readRequestBudget, maxRequestBudget } = budgets;

test('request budgets include every bounded prerequisite and the stop/response tail', () => {
  const expected = {
    'system-info': [30000, 131000], 'doctor': [30000, 101000],
    'published-search': [30000, 131000], // 120s shared execution, stop and reply allowance
    'published-read': [30000, 161000], 'published-read-path': [30000, 161000],
    'refresh': [120000, 251000], 'environment-check': [30000, 71000],
    'environment-install': [900000, 971000], 'ingest-scan': [630000, 851000],
    'usage-summary': [30000, 191000], 'usage-sync': [30000, 191000],
    'usage-export': [120000, 491000], 'usage-upload': [120000, 491000],
    'source-extract': [630000, 731000], 'prepare-update': [10000, 21000]
  };
  for (const [operation, [main, total]] of Object.entries(expected)) {
    assert.equal(requestBudgetMs(operation, main), total, operation);
  }
  assert.equal(DISCOVERY_REQUEST_MS, expected['system-info'][1]);
  assert.equal(Object.isFrozen(TIMEOUTS), true);
});

test('only exposed operations are advertised and clients read the exact total without a margin', () => {
  const operations = { 'system-info': 'knowledge_system_info', 'source-extract': 'knowledge_source_extract' };
  const requests_ms = requestBudgetDirectory(Object.keys(operations), operation => operation === 'source-extract' ? 630000 : 30000);
  const info = { operations, timeouts: { request_budget_version: 1, requests_ms } };
  assert.deepEqual(Object.keys(requests_ms), Object.keys(operations));
  assert.equal(readRequestBudget(info, 'source-extract'), 731000);
  assert.equal(maxRequestBudget(info), 731000);
  assert.throws(() => readRequestBudget(info, 'published-read'), { code: 'KNOWLEDGE_REQUEST_BUDGET_UNAVAILABLE' });
});

test('missing, malformed and partially advertised request budgets require an updated MCP', () => {
  const operations = { 'system-info': 'knowledge_system_info', 'published-read': 'knowledge_read' };
  const good = { request_budget_version: 1, requests_ms: { 'system-info': 131000, 'published-read': 161000 } };
  for (const timeouts of [undefined, {}, { ...good, request_budget_version: 2 },
    { ...good, requests_ms: { 'system-info': 131000 } },
    ...[0, -1, NaN, Infinity, 1.5, 2147483648, '161000'].map(value => ({ ...good, requests_ms: { ...good.requests_ms, 'published-read': value } }))]) {
    assert.throws(() => readRequestBudget({ operations, timeouts }, 'published-read'), { code: 'KNOWLEDGE_REQUEST_BUDGET_UNAVAILABLE' });
    assert.throws(() => maxRequestBudget({ operations, timeouts }), { code: 'KNOWLEDGE_REQUEST_BUDGET_UNAVAILABLE' });
  }
});
