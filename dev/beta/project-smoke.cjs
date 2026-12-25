'use strict';
// B07, after rebind + verify, before the fixture is changed by ingest or patrol.
// Only grant Q/R their expected library and extend P from A to A+B.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { configuration, checkDestination, checkSavedRoot, waitForShell } = require('./browser.cjs');
const { workspaceKey, findProject, projectDriver, scopeHeaders, checkLinks } = require('./projects.cjs');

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
    assert.equal(row.linkedLibraries ?? false, config.linkedLibraries);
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

function inspectProjects(snapshot, config, dualRevision) {
  assert.ok(!snapshot.pending, 'Assign the old global binding before this test');
  const [P, Q, R] = config.spaces.map(workspacePath => findProject(snapshot, { ...config, workspacePath }));
  assert.equal(new Set([P.id, Q.id, R.id]).size, 3);
  assert.equal(P.id, config.projectId);
  assert.equal(P.mainRevision, dualRevision || config.mainRevision);
  function candidate(row, target) {
    const library = row.candidates.find(c => c.id === target.libraryId);
    assert.ok(library, 'Required library missing in ' + row.id);
    checkSavedRoot(target, library.knowledgeRoot);
  }
  candidate(P, config.B);
  for (const [row, target] of [[P, config.A], [Q, config.B], [R, config.A]]) {
    assert.equal(Array.isArray(row.linkedIds), Boolean(config.linkedLibraries));
    if (row.linkedIds) {
      if (row === P && dualRevision) {
        checkLinks(row, [config.A.libraryId, config.B.libraryId]);
        candidate(P, config.A);
        continue;
      }
      checkLinks(row, row !== P && !row.candidates.length ? [] : [target.libraryId]);
    }
    if (row !== P && row.mainId === null && !row.candidates.length) continue;
    assert.equal(row.mainId, target.libraryId, 'Refusing to replace or adopt a different binding');
    candidate(row, target);
  }
  return { P, Q, R };
}

function allowedAdd(payload, approved) {
  return Boolean(approved && payload.action === 'add' && payload.projectId === approved.id
    && payload.expectedMain === null && payload.primary === !approved.linked
    && (!approved.linked || (payload.expectedRevision === null && payload.alias === ''))
    && payload.knowledgeRoot === approved.input);
}

function allowedAssociation(payload, approved) {
  return Boolean(approved && payload.action === 'associate' && payload.projectId === approved.id
    && payload.expectedMain === approved.main && payload.expectedRevision === approved.revision
    && Array.isArray(payload.libraryIds) && payload.libraryIds.length === approved.ids.length
    && approved.ids.every(id => payload.libraryIds.includes(id)));
}

// A missing index can trigger a POST before the first overview finishes.
// Permit one conditional publish for Q/B, or one explicit legacy click, never both.
function indexGuard(projectId, target) {
  let planned, sent;
  function arm(row, mode) {
    assert.ok(!sent, 'Refusing a second index request');
    assert.equal(row.id, projectId);
    assert.equal(row.mainId, target.libraryId);
    const library = row.candidates.find(c => c.id === target.libraryId);
    checkSavedRoot(target, library.knowledgeRoot);
    assert.ok(library.tag);
    planned = { mode, headers: scopeHeaders(row, target.libraryId), tag: library.tag };
  }
  function allow(req) {
    const permit = planned;
    planned = null;
    if (!permit || req.method() !== 'POST') return false;
    const actual = req.headers();
    if (actual['if-match'] !== permit.tag
      || !Object.entries(permit.headers).every(([key, value]) => actual[key.toLowerCase()] === value)) return false;
    if (permit.mode === 'initializeOnly') {
      if (!permit.headers['X-OpenFlow-Main-Revision']) return false;
      let body;
      try { body = req.postDataJSON(); } catch { return false; }
      if (body?.initializeOnly !== true || Object.keys(body).length !== 1) return false;
    } else if (permit.mode !== 'manual' || req.postData() !== null) return false;
    sent = { ...permit, req };
    return true;
  }
  async function finish(row) {
    assert.notEqual(planned?.mode, 'manual', 'Manual refresh did not issue a request');
    planned = null;
    if (!sent) return;
    const { req, headers, mode, tag } = sent;
    assert.equal(row.id, projectId);
    assert.equal(row.candidates.find(c => c.id === target.libraryId)?.tag, tag);
    assert.deepEqual(scopeHeaders(row, target.libraryId), headers);
    const response = await req.response();
    assert.equal(response?.status(), 200);
    const { ok, data } = await response.json();
    assert.equal(ok, true);
    assert.equal(data.root_id, target.rootId);
    assert.equal(data.binding_tag, tag);
    assert.match(data.view_revision, /^[a-f0-9]{32}$/u);
    return { mode, projectId, libraryId: target.libraryId, rootId: data.root_id,
      revision: headers['X-OpenFlow-Main-Revision'], viewRevision: data.view_revision };
  }
  return { arm, allow, finish };
}

function checkCard(label, sources, links) {
  const A = label === 'A';
  const docs = sources.map(item => item.split(/[\\/]/u).at(-1)).filter(name => /\.(?:md|pdf|docx)$/iu.test(name)).sort();
  assert.deepEqual(docs, A ? ['baseline-handbook.md', 'profile2-change.md'] : ['baseline-handbook.docx', 'profile2-change.pdf']);
  assert.deepEqual(links.sort(), A ? [] : ['tx-profile1-queue-admission', 'tx-profile2-queue-watermark']);
  return { docs, links };
}

// B07 uses the same two outgoing links in both the historical hash reader
// and the publication-scoped reader. Check their identity before comparing IDs.
function cardIds(hrefs, rootId, viewRevision) {
  return hrefs.map(href => {
    const legacy = href.startsWith('#knowledge-card=');
    const valid = value => typeof value === 'string' && !!value.trim() && value.length <= 256
      && !/[\u0000-\u001f\u007f]/u.test(value);
    assert.ok(href.length <= 4096 && !href.slice(1).includes('#'));
    decodeURIComponent(href);
    const url = legacy ? null : new URL(href);
    const params = legacy ? new URLSearchParams(href.slice(1)) : url.searchParams;
    const keys = new Set(['revision', 'anchor', 'paragraph']);
    if (legacy) {
      keys.add('knowledge-card').add('binding');
      assert.ok(valid(params.get('binding')));
    } else {
      assert.ok(url.protocol === 'knowledge:' && !url.username && !url.password && !url.port);
      assert.equal(url.host, rootId, 'Card link points to another library');
      assert.match(url.pathname, /^\/card\/[^/]+$/u);
    }
    for (const key of params.keys()) assert.ok(keys.delete(key), 'Duplicate or unexpected parameter ' + key);
    if (!legacy || params.has('revision')) assert.equal(params.get('revision'), viewRevision, 'Stale card link');
    if (params.has('anchor')) assert.ok(valid(params.get('anchor')));
    if (params.has('paragraph')) {
      assert.ok(!params.has('anchor') && /^[1-9]\d*$/u.test(params.get('paragraph'))
        && Number.isSafeInteger(Number(params.get('paragraph'))));
    }
    const id = legacy ? params.get('knowledge-card') : decodeURIComponent(url.pathname.slice('/card/'.length));
    assert.ok(valid(id));
    return id;
  });
}

const related = '.knowledge-card-markdown a:is([href^="#knowledge-card="],[href^="knowledge:" i])';
async function readLinks(detail, rootId, viewRevision) {
  const hrefs = await detail.locator(related)
    .evaluateAll(nodes => nodes.map(node => node.getAttribute('href')));
  return cardIds(hrefs, rootId, viewRevision);
}

async function readBusyCard(page, baseUrl, headers, label, rootId) {
  await page.locator('[data-knowledge-view=cards]').click();
  const search = page.locator('#knowledgeSearch');
  await search.fill('busy');
  const [request] = await Promise.all([page.waitForRequest(r => r.url() === baseUrl + '/api/knowledge/operation'
    && r.method() === 'POST' && r.postDataJSON()?.operation === 'cards' && r.postDataJSON()?.args?.query === 'busy'),
  search.press('Enter')]);
  for (const [header, value] of Object.entries(headers)) assert.equal(request.headers()[header.toLowerCase()], value);
  const viewRevision = request.postDataJSON().args.view_revision;
  assert.match(viewRevision, /^[a-f0-9]{32}$/u);
  await page.locator('#knowledgeCardList [data-card-id="' + busy + '"]').click();
  const detail = page.locator('#knowledgeCardDetail');
  await detail.locator('.knowledge-card-reader-title').filter({ hasText: 'Profile 1 对端 busy 确认握手' }).waitFor();
  const sources = await detail.locator('.knowledge-reference-title').allTextContents();
  const links = await readLinks(detail, rootId, viewRevision);
  const checked = checkCard(label, sources, [...links]);
  return { viewRevision, ...checked, opened: await openRelated(detail, links) };
}

async function openRelated(detail, links) {
  const opened = [];
  const titles = { 'tx-profile1-queue-admission': 'Profile 1 本机发送队列准入',
    'tx-profile2-queue-watermark': 'Profile 2 统一队列水位控制' };
  for (const [index, id] of links.entries()) {
    await detail.locator(related).nth(index).click();
    assert.ok(titles[id]);
    await detail.getByRole('heading', { name: titles[id], exact: true }).first().waitFor();
    const title = await detail.locator('.knowledge-card-reader-title').innerText();
    assert.equal(title, titles[id]);
    await detail.getByRole('button', { name: '返回上一张', exact: true }).click();
    await detail.locator('.knowledge-card-reader-title').filter({ hasText: 'Profile 1 对端 busy 确认握手' }).waitFor();
    opened.push(Object.keys(titles).find(key => titles[key] === title));
  }
  return opened.sort();
}

async function run(page, config, report, shot) {
  const { baseUrl, A, B } = config;
  const get = async (route, headers = {}, status = 200) => {
    const response = await page.request.get(baseUrl + route, { headers, maxRedirects: 0 });
    assert.equal(response.status(), status, route + ' returned ' + response.status());
    return response.json();
  };
  let approved, grant, dualRevision, guard;
  const errors = [];
  const state = async () => inspectProjects(await get(projects), config, dualRevision);
  await page.route(baseUrl + projects, route => {
    const req = route.request();
    if (req.method() === 'GET') return route.continue();
    if (req.method() === 'POST' && allowedAssociation(req.postDataJSON(), grant)) {
      grant = null;
      return route.continue();
    }
    if (req.method() !== 'POST' || !allowedAdd(req.postDataJSON(), approved)) return route.abort();
    approved = null;
    return route.continue();
  });
  await page.route(baseUrl + '/api/knowledge/refresh', route => {
    if (guard?.allow(route.request())) return route.continue();
    errors.push('Unexpected index request during ' + report.phase);
    return route.abort();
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
  guard = indexGuard(initial.Q.id, B);
  report.cardId = busy;
  report.projects = Object.fromEntries(Object.entries(initial).map(([name, row]) =>
    [name, { projectId: row.id, workspacePath: row.workspacePath }]));
  const p = driver(initial.P, A);

  async function visit(name, target, phase, preview = false) {
    report.phase = phase;
    const mayPublish = phase === 'Q-B' && name === 'Q' && target === B && !preview;
    const row = (await state())[name];
    if (preview) {
      await p.home();
      await page.locator('#kpCard-' + row.id + ' .kp-settings').click();
      const dialog = page.locator('#projectLibraryDialog[open]');
      if (row.linkedIds) await dialog.locator('[data-kp=preview][data-id="' + target.libraryId + '"]').click();
      else {
        await dialog.locator('[data-kp=choose][data-id="' + target.libraryId + '"]').click();
        await dialog.locator('[data-kp=preview]').click();
      }
    } else {
      const empty = !row.mainId && !row.linkedIds?.length;
      if (empty) {
        assert.ok(name === 'Q' || name === 'R');
        approved = { id: row.id, input: target.input, linked: config.linkedLibraries };
        if (row.linkedIds) grant = { id: row.id, main: null, revision: null, ids: [target.libraryId] };
      }
      if (dualRevision && name === 'P') {
        await p.home();
        await p.open(target);
      } else await driver(row, target).enter(mayPublish ? current => guard.arm(current, 'initializeOnly') : undefined);
      assert.ok(!approved && !grant);
      if (empty) report.added.push(name);
    }
    await page.locator('#knowledgeLayout').waitFor();
    const live = (await state())[name];
    const headers = scopeHeaders(live, target.libraryId, preview);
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
      const rejection = await get('/api/knowledge/intake', headers, 403);
      assert.equal(rejection.code, 'KNOWLEDGE_READ_ONLY');
      blocked = rejection.code;
    }
    // B can be a newly bound fixture without a published reader index. A
    // candidate is read-only, so only Q's verified main may initialize B.
    await page.locator('[data-knowledge-view=overview]').click();
    const ready = page.locator('#knowledgeOverview .knowledge-metrics');
    const unpublished = page.locator('#knowledgeOverview p, #knowledgeOverview .knowledge-index-notice h2')
      .filter({ hasText: '正式知识视图尚未发布' });
    await ready.or(unpublished).first().waitFor();
    if (await unpublished.isVisible()) {
      assert.ok(mayPublish, 'Expected a published library before opening this view: ' + phase);
      guard.arm(live, 'manual');
      await page.locator('#knowledgeRefresh').click();
      await ready.waitFor();
    }
    const published = mayPublish && await guard.finish(live);
    if (published) {
      report.initializedIndex = phase;
      report.indexRefresh = published;
    }
    const { viewRevision, ...actual } = await readBusyCard(page, baseUrl, headers, target === A ? 'A' : 'B', binding.rootId);
    if (published) assert.equal(viewRevision, published.viewRevision, 'Search did not use the published index');
    report.visits.push({ phase, projectId: live.id, libraryId: target.libraryId, rootId: binding.rootId, viewRevision,
      ...(live.linkedIds && { linkedIds: live.linkedIds, libraryRevision: live.candidates.find(c => c.id === target.libraryId).revision,
        execution: binding.execution.knowledgeRoot }),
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
  if (config.linkedLibraries) {
    await p.home();
    const ids = [A.libraryId, B.libraryId];
    grant = { id: final.P.id, main: A.libraryId, revision: final.P.mainRevision, ids };
    const dual = await p.associate(ids);
    assert.equal(grant, null);
    assert.ok(dual.mainRevision && dual.mainRevision !== final.P.mainRevision);
    dualRevision = dual.mainRevision;
    await visit('P', A, 'P-linked-A');
    await visit('P', B, 'P-linked-B');
    await page.reload({ waitUntil: 'domcontentloaded' });
    await waitForShell(page);
    await page.locator('.app-nav-button[data-app-view="knowledge"]').click();
    await visit('P', A, 'P-reloaded-A');
    const latest = await state();
    for (const id of ids) assert.deepEqual(scopeHeaders(latest.P, id), scopeHeaders(dual, id));
    for (const key of ['Q', 'R']) assert.deepEqual(scopeHeaders(latest[key]), scopeHeaders(bound[key]));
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

module.exports = { settings, inspectProjects, allowedAdd, allowedAssociation, indexGuard, checkCard, cardIds, readLinks, openRelated, readBusyCard, main };
if (require.main === module) main().catch(error => { console.error(error.message); process.exitCode = 1; });
