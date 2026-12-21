'use strict';
// Optional B07 replay on the isolated, idle R project after project-smoke.
// Only hold real replies. Server-side project changes go through the two pages.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { settings, inspectProjects, checkCard, allowedAssociation } = require('./project-smoke.cjs');
const { checkLinks, selectLinks } = require('./projects.cjs');
const { checkSavedRoot, waitForShell } = require('./browser.cjs');
const read = file => JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/u, ''));
const dialog = '#projectLibraryDialog[open]';
const button = key => dialog + ' [data-kp="' + key + '"]';

function guard(smoke, config, rows) {
  assert.ok(smoke.status === 'PASS' && smoke.deployment === config.deployment);
  for (const key of ['P', 'Q', 'R']) {
    assert.equal(rows[key].id, smoke.projects[key].projectId);
    assert.equal(rows[key].workspacePath, smoke.projects[key].workspacePath);
    const visit = smoke.visits.findLast(v => v.projectId === rows[key].id);
    const target = key === 'Q' ? config.B : config.A;
    if (key === 'P' && config.linkedLibraries) checkLinks(rows.P, [config.A.libraryId, config.B.libraryId]);
    else assert.equal(rows[key].mainId, target.libraryId);
    assert.equal(visit.libraryId, target.libraryId);
    assert.equal(visit.rootId, target.rootId);
    assert.ok(visit.mainRevision && visit.mainRevision === rows[key].mainRevision);
    if (config.linkedLibraries) assert.equal(rows[key].candidates.find(c => c.id === visit.libraryId).revision,
      visit.libraryRevision);
  }
  return rows.R.id;
}

function permits(payload, next) {
  if (!next || payload.action !== next.action || payload.projectId !== next.row.id) return false;
  if (next.action === 'scan') return true;
  if (next.action === 'associate') return Boolean(next.row.linkedIds) && allowedAssociation(payload,
    { id: next.row.id, main: next.row.mainId, revision: next.row.mainRevision, ids: next.target ? [next.target.libraryId] : [] });
  if (payload.expectedMain !== next.row.mainId || payload.expectedRevision !== next.row.mainRevision) return false;
  if (next.action === 'clear') return Boolean(next.row.mainId);
  if (next.action === 'select') return payload.libraryId === next.target.libraryId;
  return next.action === 'add' && !next.row.mainId && payload.knowledgeRoot === next.target.input
    && payload.primary === !next.row.linkedIds && payload.alias === '';
}

async function run(browser, config, smoke, dir) {
  const { baseUrl, A, B } = config;
  const url = baseUrl + '/api/knowledge/projects';
  const context = await browser.newContext({ viewport: { width: 1500, height: 950 }, reducedMotion: 'reduce' });
  context.setDefaultTimeout(Math.min(config.timeoutMs, 45000));
  const state = async () => {
    const response = await context.request.get(url, { maxRedirects: 0 });
    assert.equal(response.status(), 200);
    return response.json();
  };
  const dual = config.linkedLibraries && smoke.visits.findLast(v => v.phase === 'P-reloaded-A')?.mainRevision;
  const initial = inspectProjects(await state(), config, dual);
  const id = guard(smoke, config, initial);
  const card = '#kpCard-' + id;
  const saved = async () => (await state()).projects.find(p => p.id === id);
  const errors = [];
  let approval;
  await context.route(url, async route => {
    const request = route.request();
    if (request.method() === 'GET') return route.continue();
    const next = approval;
    approval = undefined;
    if (request.method() !== 'POST' || !permits(request.postDataJSON(), next)) {
      errors.push('Unexpected project mutation');
      return route.abort();
    }
    if (!next.gate) return route.continue();
    let response;
    try { response = await route.fetch({ maxRedirects: 0 }); }
    catch (error) { next.reject(error); return route.abort(); }
    next.accept(response);
    await next.gate;
    await route.fulfill({ response });
  });
  const open = async () => {
    const page = await context.newPage();
    page.on('pageerror', error => errors.push(error.message));
    await page.addLocatorHandler(page.locator('[data-bootcamp-action=decline]'), l => l.click());
    await page.addLocatorHandler(page.locator('#knowledgeGuideSkip'), l => l.click());
    await page.goto(baseUrl, { waitUntil: 'domcontentloaded' });
    assert.equal(new URL(page.url()).origin, baseUrl);
    await waitForShell(page);
    await page.click('.app-nav-button[data-app-view="knowledge"]');
    await page.waitForSelector(card);
    return page;
  };
  const evidence = (name, result) => fs.writeFileSync(path.join(dir, name + '.json'),
    JSON.stringify({ status: 'PASS', projectId: id, at: new Date().toISOString(), ...result }, null, 2) + '\n',
    { flag: 'wx', mode: 0o600 });
  const p = await open();
  const shot = name => p.screenshot({ path: path.join(dir, name + '.png') });
  const manage = page => page.click(card + ' .kp-settings');
  async function held(action, during) {
    let release, accept, reject, timer;
    const gate = new Promise(resolve => { release = resolve; });
    const server = new Promise((resolve, fail) => { accept = resolve; reject = fail; });
    const match = request => request.method() === 'POST' && request.url() === url
      && request.postDataJSON().action === action && request.postDataJSON().projectId === id;
    try {
      await manage(p);
      const row = await saved();
      assert.equal(row.mainId, A.libraryId);
      assert.equal(row.mainRevision, initial.R.mainRevision);
      if (action === 'associate') await selectLinks(p, []);
      approval = { row, action, gate, accept, reject };
      timer = setTimeout(() => reject(new Error('No response for ' + action)), 30000);
      const [reply] = await Promise.all([server, p.click(button(action))]);
      assert.equal(reply.status(), 200);
      await during(await reply.json());
      const completed = p.waitForResponse(r => match(r.request()));
      release();
      await (await completed).finished();
      if (action === 'clear') await p.locator(dialog + ' #kpScanStatus').filter({ hasText: '项目主库已更换' }).waitFor();
      else await p.waitForFunction(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)))));
    } finally {
      clearTimeout(timer);
      release();
      approval = undefined;
    }
  }
  const choose = async (page, target, expected) => {
    const row = await saved();
    assert.equal(row.mainId, expected.mainId);
    assert.equal(row.mainRevision, expected.mainRevision);
    const candidate = row.candidates.find(c => c.id === target.libraryId);
    const action = candidate ? row.linkedIds ? 'associate' : 'select' : 'add';
    await manage(page);
    if (candidate) {
      checkSavedRoot(target, candidate.knowledgeRoot);
      if (row.linkedIds) await selectLinks(page, [target.libraryId]);
      else await page.click(button('choose') + '[data-id="' + target.libraryId + '"]');
    } else {
      assert.equal(target, B);
      await page.click(button('external'));
      await page.fill('#kpDirectory', target.input);
      if (!row.linkedIds) await page.check('#kpPrimary');
    }
    approval = { row, action, target };
    const [response] = await Promise.all([page.waitForResponse(r => r.url() === url
      && r.request().method() === 'POST' && r.request().postDataJSON().action === action), page.click(button(action))]);
    assert.equal(response.status(), 200);
    if (!candidate && row.linkedIds) {
      const added = await saved();
      checkLinks(added, []);
      checkSavedRoot(target, added.candidates.find(c => c.id === target.libraryId).knowledgeRoot);
      await selectLinks(page, [target.libraryId]);
      approval = { row: added, action: 'associate', target };
      const [reply] = await Promise.all([page.waitForResponse(r => r.url() === url
        && r.request().method() === 'POST' && r.request().postDataJSON().action === 'associate'), page.click(button('associate'))]);
      assert.equal(reply.status(), 200);
    }
    assert.equal((await saved()).mainId, target.libraryId);
    if (!candidate && !row.linkedIds) await page.click(dialog + ' footer [data-kp=close]');
    await page.locator(dialog).waitFor({ state: 'hidden' });
  };
  const title = card + (config.linkedLibraries ? ' .kp-libs [data-kp=open]' : ' .kp-binding strong');
  const pathOn = (page, target) => page.waitForFunction(([title, value]) =>
    document.querySelector(title)?.title === value, [title, target]);
  try {
    const alert = p.locator('#kpStatus[role=alert]');
    let first;
    await held('scan', async () => {
      await p.click(dialog + ' footer [data-kp=close]');
      await p.evaluate(link => window.OpenFlowAppShell.openKnowledge(link), {
        projectId: id, view: 'cards', rootId: '0'.repeat(32), cardId: smoke.cardId
      });
      first = await alert.innerText();
      assert.match(first, /未找到来源知识库/u);
      await shot('held-scan');
    });
    assert.equal(await alert.innerText(), first);
    await p.click('#knowledgeProjects [data-kp=retry]');
    await alert.filter({ hasText: first }).waitFor();
    await p.click('#knowledgeProjects [data-kp=home]');
    await p.waitForSelector(card);
    assert.equal((await saved()).mainRevision, initial.R.mainRevision);
    assert.deepEqual(errors, []);
    evidence('lateScan', { before: first, after: first, retry: true });
    const q = await open();
    let switched;
    await held(config.linkedLibraries ? 'associate' : 'clear', async reply => {
      const cleared = reply.projects.find(row => row.id === id);
      assert.ok(!cleared.mainId);
      assert.ok(!(await saved()).mainId);
      if (config.linkedLibraries) {
        checkLinks(cleared, []);
        await q.waitForSelector(card + ' .kp-libs [data-kp=manage]');
      } else await q.waitForSelector(card + ' h3 [data-kp=manage]');
      await choose(q, B, cleared);
      switched = await saved();
      const target = switched.candidates.find(c => c.id === B.libraryId).knowledgeRoot;
      checkSavedRoot(B, target);
      await Promise.all([pathOn(p, target), pathOn(q, target)]);
    });
    const after = await saved();
    assert.equal(after.mainRevision, switched.mainRevision);
    for (const page of [p, q]) checkSavedRoot(B, await page.getAttribute(title, 'title'));
    assert.doesNotMatch(await p.locator('body').innerText(), /已取消项目主库/u);
    await shot('after-clear');
    if (await p.locator(dialog).isVisible()) await p.click(dialog + ' footer [data-kp=close]');
    await p.click(card + (config.linkedLibraries ? ' [data-kp=open][data-library="' + B.libraryId + '"]' : ' h3 [data-kp=open]'));
    await p.click('[data-knowledge-view=cards]');
    await p.click('#knowledgeCardList [data-card-id="' + smoke.cardId + '"]');
    const detail = p.locator('#knowledgeCardDetail');
    await detail.locator('.knowledge-card-reader-title').filter({ hasText: 'Profile 1 对端 busy 确认握手' }).waitFor();
    const sources = await detail.locator('.knowledge-reference-title').allTextContents();
    const links = await detail.locator('.knowledge-card-markdown a[href^="#knowledge-card="]')
      .evaluateAll(nodes => nodes.map(node => new URLSearchParams(node.hash.slice(1)).get('knowledge-card')));
    const actual = checkCard('B', sources, links);
    await shot('late-edit-card');
    await p.click('#knowledgeProjectsBack');
    await choose(q, A, switched);
    const final = inspectProjects(await state(), config, dual);
    await pathOn(p, final.R.candidates.find(c => c.id === A.libraryId).knowledgeRoot);
    assert.equal(final.Q.mainRevision, initial.Q.mainRevision);
    if (config.linkedLibraries) {
      const grant = row => row.candidates.find(c => c.id === A.libraryId).revision;
      assert.notEqual(grant(initial.R), grant(final.R));
      assert.deepEqual(final.P.linkedIds, initial.P.linkedIds);
      assert.equal(grant(initial.P), grant(final.P));
    }
    assert.deepEqual(errors, []);
    evidence('lateEdit', { before: initial.R.mainRevision, selectedB: switched.mainRevision,
      afterRelease: after.mainRevision, restoredA: final.R.mainRevision, ...actual });
  } catch (error) {
    await shot('failure').catch(() => {});
    throw error;
  }
}

async function main([file, smokeFile, dir, ...extra] = process.argv.slice(2)) {
  assert.ok(dir && !extra.length, 'Usage: project-races.cjs candidate.json project-smoke.json NEW_EVIDENCE_DIR');
  const stage = key => read(path.join(path.dirname(file), key, 'browser.json'));
  const config = settings(read(file), stage('rebind'), stage('verify'));
  fs.mkdirSync(dir);
  const browser = await require(config.playwright).chromium.launch({ headless: true, executablePath: config.executablePath });
  try { await run(browser, config, read(smokeFile), dir); }
  finally { await browser.close(); }
}

module.exports = { guard, permits };
if (require.main === module) main().catch(error => { console.error(error); process.exitCode = 1; });
