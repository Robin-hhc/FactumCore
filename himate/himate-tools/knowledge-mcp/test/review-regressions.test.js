import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mkdir, rename, writeFile, utimes } from 'node:fs/promises';
import path from 'node:path';
import { UsageQueue } from '../src/usage.js';
import { ReadCache } from '../src/cache.js';
import { failure } from '../src/cli.js';
import { fixture, connect, testRoot } from '../test-support/stdio.js';

test('a parallel first publisher may create artifacts during doctor, but a root or configuration replacement is rejected', async () => {
  for (const change of ['artifacts', 'replace', 'config']) {
    const root = path.join(testRoot, 'doctor-first-' + change);
    const runtime = root + '-tool';
    await mkdir(root, { recursive: true });
    await mkdir(path.join(runtime, 'runtime'), { recursive: true });
    await writeFile(path.join(runtime, 'runtime/manifest.json'), '{"assets":{}}');
    let checks = 0;
    const cache = new ReadCache({ root }, {}, async () => {
      if (++checks === 1) {
        if (change === 'artifacts') {
          await mkdir(path.join(root, 'artifacts'));
          await utimes(root, new Date(1000), new Date(1000));
        } else if (change === 'replace') {
          await rename(root, root + '-old');
          await mkdir(root);
        } else await writeFile(path.join(root, 'config.yml'), 'workspace_id: replaced');
      }
      return { status: 'ok', phase: 'ready', data: { tool_root: runtime, runtime_version: '0.26.43' } };
    });
    const result = await cache.health();
    if (change === 'artifacts') assert.equal(result.status, 'ok', JSON.stringify(result.diagnostics));
    else assert.equal(result.diagnostics[0].code, 'KNOWLEDGE_CONTEXT_CHANGED');
  }
});

test('acknowledging a bounded queue never clears evidence that one of 1001 reads was dropped', async () => {
  const accepted = [];
  const queue = new UsageQueue({ async run(_words, request) {
    accepted.push(...request.events);
    return { status: 'ok', data: { acknowledged_event_ids: request.events.map(event => event.event_id) } };
  } }, 'tool');
  try {
    for (let i = 0; i < 1001; i++) queue.record({ card_id: 'shared', title: 'Known card' });
    await queue.flush(); await queue.flush();
    assert.equal(accepted.length, 1000);
    assert.equal(queue.status().pending_events, 0);
    assert.equal(queue.status().state, 'incomplete');
    assert.equal(queue.status().dropped_events, 1);
  } finally { queue.stop(); }
});

test('public environment check preserves the legal unavailable stage and its diagnostic', async () => {
  const root = await fixture('unavailable');
  const entry = path.join(testRoot, 'unavailable-cli.mjs');
  await writeFile(entry, `console.log(JSON.stringify({status:'unavailable',toolkit_version:'0.26.21',dependencies:[],diagnostics:[{code:'PIP_MISSING',message:'Fixture interpreter has no pip'}]}));process.exitCode=3;`);
  const session = await connect(root, { cli: { command: process.execPath, args: [entry] }, allowed_operations: ['environment-check'] });
  try {
    const response = await session.client.callTool({ name: 'knowledge_environment_check', arguments: {} });
    assert.equal(response.isError, true);
    assert.equal(response.structuredContent.phase, 'unavailable');
    assert.equal(response.structuredContent.data.status, 'unavailable');
    assert.equal(response.structuredContent.diagnostics[0].code, 'PIP_MISSING');
  } finally { await session.close(); }
});

test('initial health cannot certify newly discovered files with an older doctor success', async () => {
  const root = path.join(testRoot, 'discovery/root');
  const runtime = path.join(testRoot, 'discovery/tool');
  await mkdir(root, { recursive: true });
  await mkdir(path.join(runtime, 'runtime/governance/specs'), { recursive: true });
  const manifest = path.join(runtime, 'runtime/manifest.json');
  await writeFile(manifest, JSON.stringify({ version: '0.26.21', assets: {} }));
  let probes = 0;
  const cache = new ReadCache({ root }, {}, async () => {
    probes++;
    if (probes > 1) return failure('KNOWLEDGE_CLI_INCOMPATIBLE', 'The replacement runtime is incompatible.', 'blocked');
    // The first doctor already verified the old bytes. A runtime switch happens before file discovery.
    await writeFile(manifest, JSON.stringify({ version: '9.0.0', assets: { 'runtime/governance/framework.lock.yaml': {} } }));
    await writeFile(path.join(runtime, 'runtime/governance/framework.lock.yaml'), JSON.stringify({ files: { new_rule: { path: 'runtime/governance/specs/new.yaml' } } }));
    await writeFile(path.join(runtime, 'runtime/governance/specs/new.yaml'), 'replacement: incompatible\n');
    return { status: 'ok', phase: 'ready', data: { tool_root: runtime, runtime_version: '0.26.21' } };
  });
  const result = await cache.health();
  assert.equal(result.status, 'blocked');
  assert.equal(result.diagnostics[0].code, 'KNOWLEDGE_CLI_INCOMPATIBLE');
  assert.equal(probes, 2);
});

test('cancelled timed-out and transient failed overviews are retryable without index changes', async () => {
  for (const code of ['KNOWLEDGE_CANCELLED', 'KNOWLEDGE_CLI_TIMEOUT', 'TEMPORARY_CLI_FAILURE']) {
    const root = path.join(testRoot, code);
    await mkdir(path.join(root, 'artifacts'), { recursive: true });
    await writeFile(path.join(root, 'artifacts/knowledge.sqlite'), 'unchanged publication file state');
    let calls = 0;
    const cache = new ReadCache({ root }, { async run() {
      calls++;
      return calls === 1 ? failure(code, 'The first read failed.')
        : { status: 'ok', phase: 'listed', data: { view_revision: 'known-revision' } };
    } }, async () => {});
    assert.equal((await cache.publication()).diagnostics[0].code, code);
    assert.equal((await cache.publication()).data.view_revision, 'known-revision');
    assert.equal((await cache.publication()).data.view_revision, 'known-revision');
    assert.equal(calls, 2, `${code}: retry failure once, then reuse only the successful result`);
  }
});
