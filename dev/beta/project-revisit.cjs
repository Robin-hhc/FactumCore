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
  // A can describe the updated code alone. The contrast answer must explain both thresholds.
  if (label !== 'A') assert.ok(has(80), 'Missing 80 ms for ' + label);
  assert.equal(has(84), label !== 'B', 'Wrong post-patrol content for ' + label);
}

async function locateAnswer(page, id, answerId) {
  const pane = '[data-conversation-pane][data-conversation-id="' + id + '"]:visible iframe[data-conversation-view]:visible';
  if (!await page.locator(pane).isVisible()) {
    await page.locator('.conversation-item[data-conv-id="' + id + '"]:visible').first().click();
  }
  const frame = page.frameLocator(pane);
  const answer = frame.locator('#chatMessages .message[data-message-id="' + answerId + '"]');
  await answer.waitFor();
  return { link: uri => answer.locator('a[data-knowledge-citation][href="' + uri + '"]').last(),
    popup: frame.locator('#knowledgeCitationPreview[open]') };
}

async function preview(page, id, answerId, proof, shot, snapshots = false) {
  await page.addLocatorHandler(page.locator('[data-bootcamp-action=decline]'), b => b.click());
  await waitForShell(page);
  const { link, popup } = await locateAnswer(page, id, answerId);
  const results = [];
  for (const label of ['A', 'B', 'A']) {
    const origin = proof.origins[label === 'A' ? 0 : 1];
    const uri = proof.turns[0].citations.find(c => origin.uris.includes(c.uri)
      && c.uri.startsWith('knowledge://' + origin.rootId + '/card/' + cardId + '?revision=' + origin.revision)).uri;
    assert.match(uri, /^knowledge:\/\/[a-f0-9]{32}\/card\/tx-profile1-peer-busy\?revision=[a-f0-9]{32}(?:&paragraph=[1-9]\d*)?$/u);
    await link(uri).hover();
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

function checkLatest(origin, item) {
  for (const key of ['projectId', 'libraryId', 'libraryRevision', 'rootId', 'revision', 'card']) {
    assert.equal(item[key], origin[key], 'Wrong latest-card ' + key + ' for ' + item.label);
  }
  assert.ok(origin.uris.includes(item.uri), 'Latest card must be opened from the cited URI');
  checkPreview(item.label, item.text);
}

async function openLatest(page, id, answerId, origin, { label, uri }) {
  const { link, popup } = await locateAnswer(page, id, answerId);
  await link(uri).click();
  const button = popup.locator('[data-knowledge-citation-content] .of-ui-knowledge-card-actions')
    .getByRole('button', { name: /查看最新知识卡/u });
  // Navigation reloads the published overview even when the card reader can
  // reuse a cached body. Observe the page's actual request, never read it for the page.
  const [overview] = await Promise.all([page.waitForResponse(r => r.frame() === page.mainFrame()
    && new URL(r.url()).pathname === '/api/knowledge/operation' && r.request().method() === 'POST'
    && r.request().postDataJSON()?.operation === 'overview'), button.click()]);
  assert.equal(overview.status(), 200);
  const headers = overview.request().headers();
  const { data } = await overview.json();
  const selected = page.locator('#knowledgeCardList [data-card-id][aria-current="true"]');
  await selected.waitFor();
  const detail = page.locator('#knowledgeCardDetail .knowledge-card-markdown');
  await detail.waitFor();
  assert.equal(await detail.locator('[data-knowledge-cited-passage]').count(), 0, 'Old paragraph applied to latest');
  const item = { label, uri, projectId: headers['x-openflow-project'], libraryId: headers['x-openflow-library'],
    libraryRevision: headers['x-openflow-main-revision'], rootId: data.root_id, revision: data.view_revision,
    card: await selected.getAttribute('data-card-id'), text: await detail.innerText() };
  checkLatest(origin, item);
  return item;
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
  checkPreview('answer', answer);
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
    const latest = [];
    if (manifest.citationSnapshots) {
      for (const [index, origin] of proof.origins.entries()) {
        if (index) await page.locator('.app-nav-button[data-app-view="conversation"]').click();
        const item = await openLatest(page, id, message.id, origin, hover[index]);
        await page.screenshot({ path: path.join(output, 'latest-' + item.label + '.png') });
        latest.push(item);
      }
    }
    assert.deepEqual(await scope(), targets);
    const report = { status: 'PASS', deployment: config.deployment, id, startedAt,
      finishedAt: new Date().toISOString(), question, answer, hover, latest, ...proof };
    fs.writeFileSync(path.join(output, 'revisit.json'), JSON.stringify(report, null, 2) + '\n', { flag: 'wx', mode: 0o600 });
  } finally { await browser.close(); }
}

module.exports = { targetsFor, checkPreview, checkLatest, preview, openLatest };
if (require.main === module) main(process.argv[2]).catch(error => { console.error(error.message); process.exitCode = 1; });
