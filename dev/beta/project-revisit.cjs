'use strict';

// Read an already delivered answer. Never ask the model, rebind, or mutate a library.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { allMessages, allInvocations } = require('../acceptance/openflow.cjs');
const { waitForShell } = require('./browser.cjs');
const { settings, checkConversation } = require('./project-matrix.cjs');
const { candidateFiles, deliveredText, inspectLinked } = require('./skills.cjs');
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
  assert.ok(has(80) && has(84) === (label === 'A'), 'Wrong post-patrol content for ' + label);
}

async function preview(page, id, answerId, proof, shot, snapshots = false) {
  await page.addLocatorHandler(page.locator('[data-bootcamp-action=decline]'), b => b.click());
  await waitForShell(page);
  const pane = '[data-conversation-pane][data-conversation-id="' + id + '"]:visible iframe[data-conversation-view]:visible';
  if (!await page.locator(pane).isVisible()) {
    await page.locator('.conversation-item[data-conv-id="' + id + '"]:visible').first().click();
  }
  const frame = page.frameLocator(pane);
  const answer = frame.locator('#chatMessages .message[data-message-id="' + answerId + '"]');
  await answer.waitFor();
  const results = [];
  for (const label of ['A', 'B', 'A']) {
    const origin = proof.origins[label === 'A' ? 0 : 1];
    const uri = proof.turns[0].citations.find(c => origin.uris.includes(c.uri)
      && c.uri.startsWith('knowledge://' + origin.rootId + '/card/' + cardId + '?revision=' + origin.revision)).uri;
    assert.match(uri, /^knowledge:\/\/[a-f0-9]{32}\/card\/tx-profile1-peer-busy\?revision=[a-f0-9]{32}(?:&paragraph=[1-9]\d*)?$/u);
    const link = answer.locator('a[data-knowledge-citation][href="' + uri + '"]').last();
    await link.hover();
    const popup = frame.locator('#knowledgeCitationPreview[open]');
    const content = popup.locator('[data-knowledge-citation-content]');
    if (snapshots) {
      // The no-snapshot fallback also has a latest-card button. Require the
      // displayed card's own footer, never infer support from a passing hover.
      const footer = content.locator('.of-ui-knowledge-card-actions');
      await footer.getByText('引用时快照', { exact: true }).waitFor();
      await footer.getByRole('button', { name: /查看最新知识卡/u }).waitFor();
    } else {
      await popup.getByText('打开完整知识卡').waitFor();
    }
    if (uri.includes('&paragraph=')) await content.locator('[data-knowledge-cited-passage]').first().waitFor();
    const text = await content.innerText();
    checkPreview(label, text);
    await shot(results.length);
    results.push({ label, uri, text });
    await popup.locator('[data-knowledge-citation-close]').click();
    await page.mouse.move(12, 340);
    await popup.waitFor({ state: 'hidden' });
  }
  assert.equal(results[0].text, results[2].text);
  return results;
}

async function main(cell) {
  const config = settings(read(path.join(cell, 'matrix-config.json')));
  assert.equal(path.basename(cell), config.deployment + '-cold');
  const manifest = read(path.join(cell, '../sources.json'));
  const matrix = read(path.join(cell, 'project-matrix/matrix.json'));
  assert.equal(matrix.deployment, config.deployment);
  assert.equal(manifest.cases.B12.contrastPrompt, question);
  assert.equal(typeof manifest.nativeRequests, 'boolean');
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
  const { messages } = await allMessages(ctx, id);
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
  checkPreview('A', answer);
  const output = path.join(cell, 'project-revisit');
  fs.mkdirSync(output);
  const { chromium } = require(config.playwright);
  const browser = await chromium.launch({ headless: true, executablePath: config.executablePath });
  try {
    const page = await browser.newPage({ viewport: { width: 1520, height: 940 }, locale: 'zh-CN', reducedMotion: 'reduce' });
    page.setDefaultTimeout(Math.min(config.timeoutMs, 45000));
    await page.goto(config.baseUrl, { waitUntil: 'domcontentloaded' });
    const hover = await preview(page, id, message.id, proof,
      i => page.screenshot({ path: path.join(output, 'preview-' + i + '.png') }), manifest.citationSnapshots);
    assert.deepEqual(await scope(), targets);
    const report = { status: 'PASS', deployment: config.deployment, id, startedAt,
      finishedAt: new Date().toISOString(), question, answer, hover, ...proof };
    fs.writeFileSync(path.join(output, 'revisit.json'), JSON.stringify(report, null, 2) + '\n', { flag: 'wx', mode: 0o600 });
  } finally { await browser.close(); }
}

module.exports = { targetsFor, checkPreview, preview };
if (require.main === module) main(process.argv[2]).catch(error => { console.error(error.message); process.exitCode = 1; });
