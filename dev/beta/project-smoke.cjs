'use strict';
// B07, after rebind + verify, before the fixture is changed by ingest or patrol.
// Only the explicitly named empty Q/R projects may acquire a main, via the UI.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { configuration, checkDestination, checkSavedRoot, waitForShell } = require('./browser.cjs');
const { workspaceKey, findProject, projectDriver, scopeHeaders } = require('./projects.cjs');

const projects = '/api/knowledge/projects';
const busy = 'tx-profile1-peer-busy';
const read = file => JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/u, ''));

function settings(input, rebind, verify) {
  const config = configuration('rebind', input);
  assert.ok(config.projectBinding, 'Project smoke needs a project host');
  const spaces = [input.workspacePath, input.otherWorkspacePath, input.sharedWorkspacePath];
  assert.equal(new Set(spaces.map(x => workspaceKey(x, config.deployment === 'windows-ssh'))).size, 3,
    'Set three distinct P/Q/R workspace paths');
  for (const [row, stage] of [[rebind, 'rebind'], [verify, 'verify']]) {
    assert.ok(row.stage === stage && row.status === 'PASS' && row.projectBinding === true);
    assert.ok(Date.parse(row.startedAt) <= Date.parse(row.finishedAt), 'Missing completed stage: ' + stage);
    assert.equal(row.deployment, config.deployment);
    assert.equal(workspaceKey(row.workspacePath, input.deployment === 'windows-ssh'),
      workspaceKey(config.workspacePath, input.deployment === 'windows-ssh'));
    assert.equal(row.root, input.root);
    assert.deepEqual([row.versions.cli, row.versions.mcp], config.pair);
    if (input.remoteRoot) assert.equal(row.remoteRoot, config.a.execution);
  }
  assert.ok(Date.parse(verify.startedAt) >= Date.parse(rebind.finishedAt), 'Verify must follow rebind');
  assert.equal(rebind.otherRoot, input.otherRoot);
  if (input.otherRemoteRoot) assert.equal(rebind.otherRemoteRoot, config.b.execution);
  const { visits, ...proof } = rebind.projectProof;
  assert.deepEqual(proof, verify.projectProof, 'Different project binding on restart');
  const { projectId, libraryId, rootId, mainRevision } = proof;
  assert.match(libraryId, /^[\w-]+$/u);
  assert.match(visits[1]?.libraryId, /^[\w-]+$/u);
  assert.equal(visits.length, 4);
  for (const index of [0, 2, 3]) {
    assert.equal(visits[index].libraryId, libraryId);
    assert.equal(visits[index].rootId, rootId);
  }
  assert.match(rootId, /^[a-f0-9]{32}$/u);
  assert.match(visits[1].rootId, /^[a-f0-9]{32}$/u);
  assert.notEqual(rootId, visits[1].rootId);
  assert.notEqual(libraryId, visits[1].libraryId);
  return { ...config, projectId, mainRevision, spaces,
    A: { ...config.a, libraryId, rootId },
    B: { ...config.b, libraryId: visits[1].libraryId, rootId: visits[1].rootId } };
}

function inspectProjects(snapshot, config) {
  assert.ok(!snapshot.pending, 'Assign the old global binding before this test');
  const [P, Q, R] = config.spaces.map(workspacePath => findProject(snapshot, { ...config, workspacePath }));
  assert.equal(new Set([P.id, Q.id, R.id]).size, 3);
  assert.equal(P.id, config.projectId);
  assert.equal(P.mainRevision, config.mainRevision);
  function candidate(row, target) {
    const library = row.candidates.find(c => c.id === target.libraryId);
    assert.ok(library, 'Required library missing in ' + row.id);
    checkSavedRoot(target, library.knowledgeRoot);
  }
  candidate(P, config.B);
  for (const [row, target] of [[P, config.A], [Q, config.B], [R, config.A]]) {
    if (row !== P && row.mainId === null && !row.candidates.length) continue;
    assert.equal(row.mainId, target.libraryId, 'Refusing to replace or adopt a different binding');
    candidate(row, target);
  }
  return { P, Q, R };
}

function allowedAdd(payload, approved) {
  return Boolean(approved && payload.action === 'add' && payload.projectId === approved.id
    && payload.expectedMain === null && payload.primary === true && payload.knowledgeRoot === approved.input);
}

function allowedRefresh(headers, approved) {
  return Boolean(approved && approved['X-OpenFlow-Project'] && approved['X-OpenFlow-Library']
    && Object.entries(approved).every(([key, value]) => headers[key.toLowerCase()] === value));
}

function checkCard(label, sources, links) {
  const A = label === 'A';
  const docs = sources.map(item => item.split(/[\\/]/u).at(-1)).filter(name => /\.(?:md|pdf|docx)$/iu.test(name)).sort();
  assert.deepEqual(docs, A ? ['baseline-handbook.md', 'profile2-change.md'] : ['baseline-handbook.docx', 'profile2-change.pdf']);
  assert.deepEqual(links.sort(), A ? [] : ['tx-profile1-queue-admission', 'tx-profile2-queue-watermark']);
  return { docs, links };
}

async function run(page, config, report, shot) {
  const { baseUrl, A, B } = config;
  const get = async (route, headers = {}, status = 200) => {
    const response = await page.request.get(baseUrl + route, { headers, maxRedirects: 0 });
    assert.equal(response.status(), status, route + ' returned ' + response.status());
    return response.json();
  };
  const state = async () => inspectProjects(await get(projects), config);
  let approved, approvedRefresh;
  await page.route(baseUrl + projects, route => {
    const req = route.request();
    if (req.method() === 'GET') return route.continue();
    if (req.method() !== 'POST' || !allowedAdd(req.postDataJSON(), approved)) return route.abort();
    approved = null;
    return route.continue();
  });
  await page.route(baseUrl + '/api/knowledge/refresh', route => {
    const req = route.request();
    if (req.method() !== 'POST' || !allowedRefresh(req.headers(), approvedRefresh)) return route.abort();
    approvedRefresh = null;
    return route.continue();
  });
  const submit = async (selector, route) => {
    assert.equal(route, projects);
    const [response] = await Promise.all([page.waitForResponse(r => r.url() === baseUrl + route
      && r.request().method() === 'POST'), page.locator(selector).click()]);
    assert.equal(response.status(), 200);
    return response.json();
  };
  const driver = (row, target) => projectDriver({ page, get, submit, checkSavedRoot,
    shot: label => shot(report.phase + '-' + label),
    config: { ...config, a: target, workspacePath: row.workspacePath, stage: row.mainId ? 'verify' : 'cold' } });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message.slice(0, 160)));
  await page.addLocatorHandler(page.locator('[data-bootcamp-action=decline]'), button => button.click());
  await page.addLocatorHandler(page.locator('#knowledgeGuideSkip'), button => button.click());
  await page.goto(baseUrl, { waitUntil: 'domcontentloaded' });
  assert.equal(new URL(page.url()).origin, baseUrl);
  await waitForShell(page);
  await page.locator('.app-nav-button[data-app-view="knowledge"]').click();
  // The switch is hidden in an already open library. The driver uses Back
  // before selecting a project from the list.
  await page.locator('#knowledgeWorkspaceEnabled:checked:enabled:visible, #knowledgeProjectsBack:visible').first().waitFor();
  const initial = await state();
  report.cardId = busy;
  report.projects = Object.fromEntries(Object.entries(initial).map(([name, row]) =>
    [name, { projectId: row.id, workspacePath: row.workspacePath }]));
  const p = driver(initial.P, A);

  async function visit(name, target, phase, preview = false) {
    report.phase = phase;
    const row = (await state())[name];
    if (preview) {
      await p.home();
      await page.locator('#kpCard-' + row.id + ' .kp-settings').click();
      const dialog = page.locator('#projectLibraryDialog[open]');
      await dialog.locator('[data-kp=choose][data-id="' + target.libraryId + '"]').click();
      await dialog.locator('[data-kp=preview]').click();
    } else {
      if (!row.mainId) {
        assert.ok(name === 'Q' || name === 'R');
        approved = { id: row.id, input: target.input };
      }
      await driver(row, target).enter();
      assert.ok(!approved);
      if (!row.mainId) report.added.push(name);
    }
    await page.locator('#knowledgeLayout').waitFor();
    const live = (await state())[name];
    const headers = { ...scopeHeaders(live), 'X-OpenFlow-Library': target.libraryId };
    const binding = await get('/api/knowledge/binding', headers);
    assert.equal(binding.status, 'ready');
    assert.equal(binding.rootId, target.rootId);
    checkDestination(target, binding.binding.knowledgeRoot, binding.execution);
    assert.equal(binding.preview, preview);
    if (binding.projectId) assert.equal(binding.projectId, live.id);
    if (binding.libraryId) assert.equal(binding.libraryId, target.libraryId);
    assert.equal((await page.locator('#knowledgeWorkspaceTitle').innerText()).includes('仅浏览'), preview);
    let blocked;
    if (preview) {
      for (const token of ['knowledgeAddMaterial', 'knowledgeCaptureCode', 'knowledgeRefresh']) {
        assert.equal(await page.locator('#' + token).isVisible(), false);
      }
      const guard = await get('/api/knowledge/intake', headers, 403);
      assert.equal(guard.code, 'KNOWLEDGE_READ_ONLY');
      blocked = guard.code;
    }
    // B can be a newly bound fixture without a published reader index. A
    // candidate is read-only, so only Q's verified main may initialize B.
    await page.locator('[data-knowledge-view=overview]').click();
    const ready = page.locator('#knowledgeOverview .knowledge-metrics');
    const unpublished = page.locator('#knowledgeOverview p').filter({ hasText: '正式知识视图尚未发布' });
    await ready.or(unpublished).first().waitFor();
    if (await unpublished.isVisible()) {
      assert.ok(phase === 'Q-B' && live.mainId === B.libraryId && !preview,
        'Expected a published library before opening this view: ' + phase);
      approvedRefresh = headers;
      const [response] = await Promise.all([page.waitForResponse(r => r.url() === baseUrl + '/api/knowledge/refresh'
        && r.request().method() === 'POST'), page.locator('#knowledgeRefresh').click()]);
      assert.equal(response.status(), 200);
      assert.equal(approvedRefresh, null);
      assert.ok((await response.json()).data.view_revision);
      report.initializedIndex = phase;
      await ready.waitFor();
    }
    await page.locator('[data-knowledge-view=cards]').click();
    const search = page.locator('#knowledgeSearch');
    await search.fill('busy');
    const [request] = await Promise.all([page.waitForRequest(r => r.url() === baseUrl + '/api/knowledge/operation'
      && r.method() === 'POST' && r.postDataJSON()?.operation === 'cards' && r.postDataJSON()?.args?.query === 'busy'),
    search.press('Enter')]);
    for (const [header, value] of Object.entries(headers)) assert.equal(request.headers()[header.toLowerCase()], value);
    await page.locator('#knowledgeCardList [data-card-id="' + busy + '"]').click();
    const detail = page.locator('#knowledgeCardDetail');
    await detail.locator('.knowledge-card-reader-title').filter({ hasText: 'Profile 1 对端 busy 确认握手' }).waitFor();
    const sources = await detail.locator('.knowledge-reference-title').allTextContents();
    const links = await detail.locator('.knowledge-card-markdown a[href^="#knowledge-card="]')
      .evaluateAll(nodes => nodes.map(node => new URLSearchParams(node.hash.slice(1)).get('knowledge-card')));
    const actual = checkCard(target === A ? 'A' : 'B', sources, links);
    report.visits.push({ phase, projectId: live.id, libraryId: target.libraryId, rootId: binding.rootId,
      mainRevision: live.mainRevision, preview, blocked, ...actual });
    await shot(phase);
  }
  await visit('P', A, 'P-A');
  await visit('Q', B, 'Q-B');
  await visit('P', B, 'P-preview-B', true);
  await visit('R', A, 'R-A');
  const bound = await state();
  await visit('P', A, 'P-restored-A');
  await visit('P', B, 'P-preview-B-again', true);
  await visit('Q', B, 'Q-still-B');
  await visit('R', A, 'R-still-A');
  await visit('P', A, 'P-final-A');
  const final = await state();
  for (const key of ['P', 'Q', 'R']) {
    assert.deepEqual(scopeHeaders(final[key]), scopeHeaders(bound[key]));
    if (initial[key].mainId) assert.deepEqual(scopeHeaders(final[key]), scopeHeaders(initial[key]));
  }
  assert.deepEqual(errors, []);
}

async function main([file, dir, ...extra] = process.argv.slice(2)) {
  assert.ok(file && dir && !extra.length, 'Usage: node project-smoke.cjs candidate.json NEW_EVIDENCE_DIR');
  fs.mkdirSync(dir);
  const report = { status: 'RUNNING', startedAt: new Date().toISOString(), added: [], visits: [] };
  const output = path.join(dir, 'project-smoke.json');
  const save = () => fs.writeFileSync(output, JSON.stringify(report, null, 2) + '\n', { mode: 0o600 });
  let browser, page;
  const shot = async name => { save(); await page.screenshot({ path: path.join(dir, name + '.png'), timeout: 10000 }); };
  try {
    const stage = name => read(path.join(path.dirname(file), name, 'browser.json'));
    const config = settings(read(file), stage('rebind'), stage('verify'));
    report.deployment = config.deployment;
    const { chromium } = require(config.playwright);
    browser = await chromium.launch({ headless: true, executablePath: config.executablePath });
    page = await browser.newPage({ viewport: { width: 1520, height: 940 }, locale: 'zh-CN', reducedMotion: 'reduce' });
    page.setDefaultTimeout(Math.min(config.timeoutMs, 45000));
    await run(page, config, report, shot);
    report.status = 'PASS';
    console.log(output);
  } catch (error) {
    report.status = 'FAIL';
    report.error = error.message.slice(0, 1000);
    if (page) await shot('failure').catch(() => {});
    throw error;
  } finally {
    report.finishedAt = new Date().toISOString();
    try { save(); } finally { await browser?.close(); }
  }
}

module.exports = { settings, inspectProjects, allowedAdd, allowedRefresh, checkCard, main };
if (require.main === module) main().catch(error => { console.error(error.message); process.exitCode = 1; });
