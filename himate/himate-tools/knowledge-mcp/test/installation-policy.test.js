import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { createInstallationPolicy } = require('../src/installation-policy.cjs');
const policy = createInstallationPolicy();
const features = { managedUpdates: 1, requestBudgets: 1 };
const options = { cliVersion: '0.26.25', requiredFeatures: features };
const candidate = (version, source, range = '>=0.26.21 <0.27.0', supported = features) => ({
  version, source, entry: '/' + source + '/' + version + '/bin/knowledge-mcp.js',
  packageJson: { name: '@himate/knowledge-mcp', version, bin: { 'knowledge-mcp': 'bin/knowledge-mcp.js' },
    knowledgeCompatibility: { contract: 'knowledge/1', cli: { version: '0.26.25', range }, ...supported } }
});

test('compatible managed and bundled candidates select the newest without downgrading', () => {
  for (const [managed, baseline, expected] of [
    ['0.4.4', '0.4.3', 'managed'], ['0.4.3', '0.4.4', 'bundled'], ['0.4.3', '0.4.3', 'managed']
  ]) assert.equal(policy.select({ ...options, managed: candidate(managed, 'managed'), baseline: candidate(baseline, 'bundled') }).source, expected);
});

test('an incompatible managed installation permits a compatible PATH fallback', () => {
  const managed = candidate('0.4.4', 'managed', '>=0.27.0 <0.28.0');
  assert.equal(policy.needsPathCandidate(managed, options), true);
  const selected = policy.select({ ...options, managed, baseline: candidate('0.4.3', 'path') });
  assert.equal(selected.source, 'path');
  assert.equal(selected.compatible, true);
  assert.equal(selected.installed.length, 2);
});

test('a compatible managed installation keeps its normal PATH-independent priority', () => {
  assert.equal(policy.needsPathCandidate(candidate('0.4.3', 'managed'), options), false);
});

test('a CLI-compatible old adapter lacking request budgets is diagnostic only', () => {
  const managed = candidate('0.4.2', 'managed', undefined, { managedUpdates: 1 });
  const selected = policy.select({ ...options, managed });
  assert.equal(selected.selected, managed);
  assert.equal(selected.compatible, false);
  assert.equal(selected.requirementsMet, false);
  assert.equal(policy.needsPathCandidate(managed, options), true);
  assert.equal(policy.pairedRelease(managed.packageJson, options), null);
});

test('missing CLI preserves diagnosis but does not report a ready compatible pair', () => {
  const selected = policy.select({ requiredFeatures: features, managed: candidate('0.4.4', 'managed'), baseline: candidate('0.4.3', 'bundled') });
  assert.equal(selected.source, 'managed');
  assert.equal(selected.compatible, false);
});

test('invalid or foreign contracts never become diagnostic fallbacks', () => {
  const foreign = candidate('0.4.9', 'managed');
  foreign.packageJson.knowledgeCompatibility.contract = 'other/1';
  assert.equal(policy.select({ ...options, managed: foreign }).selected, null);
  assert.equal(policy.select().source, null);
  assert.equal(policy.supportsCli(candidate('0.4.3', 'path', 'garbage').packageJson, '0.26.25'), false);
});

test('fixed releases require verifiable metadata and every required feature', () => {
  const pkg = candidate('0.4.3', 'managed').packageJson;
  assert.equal(policy.pairedRelease(pkg, options), pkg.knowledgeCompatibility);
  for (const change of [{ name: 'other' }, { bin: {} }, { version: '0.4.3-beta' },
    { knowledgeCompatibility: { ...pkg.knowledgeCompatibility, requestBudgets: 0 } }]) {
    assert.equal(policy.pairedRelease({ ...pkg, ...change }, options), null);
  }
});

test('a newer CLI in the supported range stays ready, while malformed pair metadata cannot', () => {
  const managed = candidate('0.4.3', 'managed');
  assert.equal(policy.select({ managed, cliVersion: '0.26.99' }).compatible, true);
  assert.equal(policy.select({ managed, cliVersion: '0.27.0' }).compatible, false);
  for (const cli of [{ version: '0.26.25' }, { version: 'bad', range: '>=0.26.21 <0.27.0' },
    { version: '0.25.1', range: '>=0.26.21 <0.27.0' }]) {
    const invalid = { ...managed, packageJson: { ...managed.packageJson,
      knowledgeCompatibility: { ...managed.packageJson.knowledgeCompatibility, cli } } };
    assert.equal(policy.select({ ...options, managed: invalid }).compatible, false);
    assert.equal(policy.needsPathCandidate(invalid, options), true);
  }
});

test('the policy factory is self-contained in a fresh function scope', () => {
  const isolated = Function('return (' + createInstallationPolicy.toString() + ')()')();
  assert.equal(isolated.select({ ...options, managed: candidate('0.4.3', 'managed') }).source, 'managed');
});
