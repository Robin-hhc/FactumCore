'use strict';
// B08 and B12 replay delivered links only. Observe the page's own requests:
// fetching a card or snapshot from the test would conceal a broken hover.
const assert = require('node:assert/strict');
const { waitForShell } = require('./browser.cjs');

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
    if (uri.includes('&paragraph=')) await content.locator('[data-knowledge-cited-passage]').first().waitFor();
    const text = await content.innerText();
    await shot();
    await popup.locator('[data-knowledge-citation-close]').click();
    await page.mouse.move(12, 340);
    await popup.waitFor({ state: 'hidden' });
    const snapshot = snapshots && checkSnapshot(uri, (await response.json()).data, reads);
    return { message, uri, text, ...(snapshot && { snapshot }) };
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

module.exports = { withReader, locateAnswer, hoverCitation, liveRead, snapshotFor, checkSnapshot };
