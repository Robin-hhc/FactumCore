'use strict';
// B08 and B12 replay delivered links only. Observe the page's own requests:
// fetching a card or snapshot from the test would conceal a broken hover.
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { waitForShell } = require('./browser.cjs');

async function locateAnswer(page, id, answerId) {
  const pane = '[data-conversation-pane][data-conversation-id="' + id + '"]:visible iframe[data-conversation-view]:visible';
  if (!await page.locator(pane).isVisible()) {
    await page.locator('.conversation-item[data-conv-id="' + id + '"]:visible').first().click();
  }
  const frame = page.frameLocator(pane);
  const answer = frame.locator('#chatMessages .message[data-message-id="' + answerId + '"]');
  await answer.waitFor();
  const replies = frame.locator('#chatMessages .message:is([data-message-id="' + answerId
    + '"],[data-steer-of="' + answerId + '"])');
  return { replies, link: uri => replies.locator('a[data-knowledge-citation][href="' + uri + '"]:visible').last(),
    popup: frame.locator('#knowledgeCitationPreview[open]') };
}

// Count visible occurrences, not just unique destinations or enhanced anchors.
async function verifyDelivery(page, id, turn) {
  const message = turn.citations[0].message;
  const { replies } = await locateAnswer(page, id, message);
  const links = replies.locator('a[href]:visible');
  const observed = await links.evaluateAll(nodes => nodes.filter(a =>
    !a.closest('.tool-block,.thinking-block,.subagent-agent,.subagent-content-block,.of-ui-island,.message-reply-footer,pre,code,[hidden],[aria-hidden=true]'))
    .map(a => ({ uri: a.getAttribute('href'), title: a.innerText.trim(), decorated: a.hasAttribute('data-knowledge-citation') }))
    .filter(a => /^(?:knowledge:|#knowledge-card=)/iu.test(a.uri)));
  turn.answer.dom = observed;
  assert.deepEqual(observed.map(a => a.uri), turn.answer.links.map(c => c.uri), 'Rendered citations differ from answer ' + message);
  assert.ok(observed.every(a => a.decorated && a.title), 'Unusable citation in ' + message);
}

function excerptDigest(p) {
  if (typeof p.excerpt === 'string' && p.excerpt.trim()) {
    return createHash('sha256').update(p.excerpt.replace(/\s+/gu, ' ').trim()).digest('hex');
  }
  if (/^[a-f0-9]{64}$/u.test(p.excerptSha256)) return p.excerptSha256;
}

function checkPassage(item, queries) {
  if (!item.uri.includes('&paragraph=')) return;
  const excerpts = new Set(queries.filter(q => q.name === 'knowledge_read')
    .flatMap(q => q.passages || []).filter(p => p.uri === item.uri).map(excerptDigest));
  assert.ok(excerpts.size === 1 && !excerpts.has(undefined), 'Missing or ambiguous source text');
  assert.ok(excerpts.has(excerptDigest({ excerpt: item.passage })), 'Highlight differs from the original read');
}

async function openLatest(page, id, answerId, { label, uri }) {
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
  const item = { label, uri, message: answerId, highlights: 0, projectId: headers['x-openflow-project'], libraryId: headers['x-openflow-library'],
    libraryRevision: headers['x-openflow-main-revision'], rootId: data.root_id, revision: data.view_revision,
    card: await selected.getAttribute('data-card-id'), text: await detail.innerText() };
  return item;
}

function snapshotFor(url, id, message, uri) {
  return url.pathname === '/api/conversations/' + encodeURIComponent(id) + '/knowledge-snapshot'
    && url.searchParams.get('messageId') === message && url.searchParams.get('href') === uri;
}

function liveRead(request) {
  const { pathname } = new URL(request.url());
  if (pathname === '/api/knowledge/read-context') return true;
  if (pathname !== '/api/knowledge/operation' || request.method() !== 'POST') return false;
  return /^(?:published-)?read(?:-path)?$/u.test(request.postDataJSON()?.operation);
}

function checkSnapshot(uri, data, reads) {
  const target = new URL(uri);
  const card = decodeURIComponent(target.pathname.slice('/card/'.length));
  assert.equal(reads, 0, 'Hover read a live publication');
  assert.equal(data?.root_id, target.host, 'Snapshot belongs to another library');
  assert.equal(data.card_id, card, 'Wrong card in snapshot');
  assert.equal(data.view_revision, target.searchParams.get('revision'), 'Wrong snapshot revision');
  assert.ok(typeof data.body === 'string' && data.body.trim(), 'Missing snapshot body');
  return { rootId: data.root_id, card, revision: data.view_revision, reads };
}

async function hoverCitation(page, id, message, uri, snapshots, shot) {
  assert.match(uri, /^knowledge:\/\/[a-f0-9]{32}\/card\/[\w.%~-]+\?revision=[a-f0-9]{32}(?:&paragraph=[1-9]\d*)?$/u);
  const { link, popup } = await locateAnswer(page, id, message);
  let reads = 0;
  const observe = request => { if (liveRead(request)) reads++; };
  if (snapshots) page.on('request', observe);
  try {
    const [response] = await Promise.all([
      snapshots && page.waitForResponse(r => snapshotFor(new URL(r.url()), id, message, uri)
        && r.request().method() === 'GET'),
      link(uri).hover()
    ]);
    const content = popup.locator('[data-knowledge-citation-content]');
    if (snapshots) {
      assert.equal(response.status(), 200);
      // The fallback also has a latest-card button. Require the card's footer.
      const footer = content.locator('.of-ui-knowledge-card-actions');
      await footer.getByText('引用时快照', { exact: true }).waitFor();
      await footer.getByRole('button', { name: /查看最新知识卡/u }).waitFor();
    } else {
      await popup.getByText('打开完整知识卡').waitFor();
    }
    const passage = uri.includes('&paragraph=') ? await content.locator('[data-knowledge-cited-passage]').innerText() : null;
    const text = await content.innerText();
    await shot();
    await popup.locator('[data-knowledge-citation-close]').click();
    await page.mouse.move(12, 340);
    await popup.waitFor({ state: 'hidden' });
    const snapshot = snapshots && checkSnapshot(uri, (await response.json()).data, reads);
    return { message, uri, text, ...(passage && { passage }), ...(snapshot && { snapshot }) };
  } finally {
    if (snapshots) page.off('request', observe);
  }
}

async function withReader(config, run) {
  const { chromium } = require(config.playwright);
  const browser = await chromium.launch({ headless: true, executablePath: config.executablePath });
  try {
    const page = await browser.newPage({ viewport: { width: 1520, height: 940 }, locale: 'zh-CN', reducedMotion: 'reduce' });
    page.setDefaultTimeout(Math.min(config.timeoutMs, 45000));
    await page.addLocatorHandler(page.locator('[data-bootcamp-action=decline]'), b => b.click());
    await page.goto(config.baseUrl, { waitUntil: 'domcontentloaded' });
    await waitForShell(page);
    return await run(page);
  } finally { await browser.close(); }
}

module.exports = { withReader, locateAnswer, hoverCitation, verifyDelivery, checkPassage, excerptDigest, openLatest, liveRead, snapshotFor, checkSnapshot };
