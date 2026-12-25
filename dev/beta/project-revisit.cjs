'use strict';

// Read an already delivered answer. Never ask the model, rebind, or mutate a library.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { allMessages, allInvocations } = require('../acceptance/openflow.cjs');
const { withReader, openLatest, hoverCitation, verifyDelivery, checkPassage } = require('./citation-hover.cjs');
const { settings, checkConversation } = require('./project-matrix.cjs');
const { candidateFiles, deliveredText, inspectLinked, withReceipts, readReceipts } = require('./skills.cjs');
const question = require('./cases.json').B12.contrastPrompt;
const read = file => JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/u, ''));
const cardId = 'tx-profile1-peer-busy';

function targetsFor(matrix, projects, scope) {
  assert.equal(matrix.status, 'PASS');
  assert.equal(projects.length, 1, 'Only matrix project M should remain active');
  const [project] = projects;
  assert.equal(project.id, matrix.projects.M.id);
  assert.equal(project.workspacePath, matrix.projects.M.workspacePath);
  assert.equal(project.mainId, null);
  assert.equal(project.linkedIds.length, 2);
  checkConversation(scope, project);
  const both = matrix.cases.find(row => row.project === 'M' && row.active.length === 3 && row.links.length === 2);
  return ['A', 'B'].map(label => {
    const lib = matrix.libraries[label];
    const visit = both.reads.find(r => r.library === label);
    assert.ok(project.linkedIds.includes(lib.id));
    const candidate = project.candidates.find(c => c.id === lib.id);
    assert.equal(candidate.knowledgeRoot, lib.knowledgeRoot);
    assert.equal(candidate.revision, visit.revision, 'Grant changed after matrix');
    assert.equal(visit.rootId, lib.rootId);
    assert.equal(visit.cardId, cardId);
    assert.match(visit.viewRevision, /^[0-9a-f]{32}$/u);
    return { phase: label, projectId: project.id, libraryId: lib.id, libraryRevision: visit.revision,
      rootId: lib.rootId, execution: lib.execution, viewRevision: visit.viewRevision };
  });
}

function checkPreview(label, text) {
  const has = n => new RegExp('(?:^|[^0-9])' + n + '\\s*(?:ms|毫秒)', 'iu').test(text);
  // A can describe the updated code alone. The contrast answer must explain both thresholds.
  if (label !== 'A') assert.ok(has(80), 'Missing 80 ms for ' + label);
  assert.equal(has(84), label !== 'B', 'Wrong post-patrol content for ' + label);
}

async function preview(page, id, answerId, proof, shot, snapshots = false) {
  const results = [];
  for (const label of ['A', 'B', 'A']) {
    const origin = proof.origins[label === 'A' ? 0 : 1];
    const uri = proof.turns[0].citations.find(c => origin.uris.includes(c.uri)
      && c.uri.startsWith('knowledge://' + origin.rootId + '/card/' + cardId + '?revision=' + origin.revision)).uri;
    const item = await hoverCitation(page, id, answerId, uri, snapshots, () => shot(results.length));
    if (snapshots) checkPassage(item, proof.turns[0].queries);
    checkPreview(label, item.text);
    results.push({ label, ...item });
  }
  assert.equal(results[0].text, results[2].text);
  return results;
}

function checkLatest(origin, item) {
  for (const key of ['projectId', 'libraryId', 'libraryRevision', 'rootId', 'revision', 'card']) {
    assert.equal(item[key], origin[key], 'Wrong latest-card ' + key + ' for ' + item.label);
  }
  assert.ok(origin.uris.includes(item.uri), 'Latest card must be opened from the cited URI');
  checkPreview(item.label, item.text);
}

async function main(cell) {
  const config = settings(read(path.join(cell, 'matrix-config.json')));
  assert.equal(path.basename(cell), config.deployment + '-cold');
  const manifest = read(path.join(cell, '../sources.json'));
  const matrix = read(path.join(cell, 'project-matrix/matrix.json'));
  assert.equal(matrix.deployment, config.deployment);
  assert.equal(manifest.cases.B12.contrastPrompt, question);
  assert.equal(typeof manifest.nativeRequests, 'boolean');
  assert.equal(typeof manifest.citationSnapshots, 'boolean');
  assert.deepEqual(config.pair, [manifest.candidate.cli, manifest.candidate.mcp]);
  const id = matrix.conversations.M[0];
  assert.match(id, /^conv_[\w-]+$/u);
  const get = async (route, headers) => {
    const res = await fetch(config.baseUrl + '/api/' + route, { headers, redirect: 'error', signal: AbortSignal.timeout(60000) });
    assert.equal(res.status, 200, route);
    return res.json();
  };
  const scope = async () => targetsFor(matrix, (await get('knowledge/projects')).projects,
    await get('knowledge/binding/configuration', { 'X-OpenFlow-Conversation-Id': id }));
  const targets = await scope();
  const ctx = { config };
  const { messages: rows } = await allMessages(ctx, id);
  const messages = withReceipts(rows, id, readReceipts(cell));
  const calls = await allInvocations(ctx, id);
  assert.ok(calls.length && calls.every(c => c.status === 'succeeded'), 'Incomplete model calls');
  const resultFor = async ref => (await get('conversations/' + id + '/tool-results/' + encodeURIComponent(ref))).result;
  const proof = await inspectLinked(messages, resultFor, candidateFiles(manifest.skills), calls,
    targets, manifest.nativeRequests, [question], cardId);
  const turn = proof.turns[0];
  const call = calls.find(c => c.id === turn.invocation);
  const startedAt = new Date(call.startedAt).toISOString();
  assert.ok(Date.parse(startedAt) >= Date.parse(matrix.finishedAt), 'Use a new answer after the matrix');
  const message = messages.find(m => m.id === turn.citations[0].message);
  assert.match(message.id, /^[\w-]+$/u);
  const answer = deliveredText(message);
  checkPreview('answer', answer);
  const output = path.join(cell, 'project-revisit');
  fs.mkdirSync(output);
  await withReader(config, async page => {
    if (manifest.citationSnapshots) await verifyDelivery(page, id, turn);
    const hover = await preview(page, id, message.id, proof,
      i => page.screenshot({ path: path.join(output, 'preview-' + i + '.png') }), manifest.citationSnapshots);
    const latest = [];
    if (manifest.citationSnapshots) {
      for (const [index, origin] of proof.origins.entries()) {
        if (index) await page.locator('.app-nav-button[data-app-view="conversation"]').click();
        const item = await openLatest(page, id, message.id, hover[index]);
        checkLatest(origin, item);
        await page.screenshot({ path: path.join(output, 'latest-' + item.label + '.png') });
        latest.push(item);
      }
    }
    assert.deepEqual(await scope(), targets);
    const report = { status: 'PASS', deployment: config.deployment, id, startedAt,
      finishedAt: new Date().toISOString(), question, answer, hover, latest, ...proof };
    fs.writeFileSync(path.join(output, 'revisit.json'), JSON.stringify(report, null, 2) + '\n', { flag: 'wx', mode: 0o600 });
  });
}

module.exports = { targetsFor, checkPreview, checkLatest, preview };
if (require.main === module) main(process.argv[2]).catch(error => { console.error(error.message); process.exitCode = 1; });
