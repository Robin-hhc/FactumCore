'use strict';

// B07, once per deployment on an empty disposable host. Only create / archive
// our own conversations via API. All scans, links and card reads use the UI.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { configuration, checkDestination, checkSavedRoot, waitForShell } = require('./browser.cjs');
const { workspaceKey, findProject, projectDriver, scopeHeaders, checkLinks } = require('./projects.cjs');
const { readBusyCard } = require('./project-smoke.cjs');

const projects = '/api/knowledge/projects';
const binding = '/api/knowledge/binding';
const dialog = '#projectLibraryDialog[open]';
const names = ['P', 'M', 'Q'];
const labels = ['A', 'B'];
const inside = { P: ['A', 'B'], M: ['A'], Q: [] };

function settings(input) {
  assert.equal(input.isolatedMatrix, true, 'Use an empty disposable matrix host');
  const config = configuration('rebind', input);
  assert.ok(config.linkedLibraries);
  const windows = config.deployment === 'windows-ssh';
  const api = windows ? path.win32 : path.posix;
  const key = p => workspaceKey(p, windows);
  const spaces = { P: input.workspacePath, M: input.mixedWorkspacePath, Q: input.otherWorkspacePath };
  const targets = { A: config.a, B: config.b };
  if (windows) {
    for (const p of [...Object.values(spaces), config.a.canonical, config.b.canonical]) {
      assert.match(p, /^\\\\[^\\]+\\[^\\]+\\/u, 'Provide full canonical UNC paths');
    }
  }
  const roots = labels.map(k => key(targets[k].canonical || targets[k].input));
  assert.equal(new Set([...Object.values(spaces).map(key), ...roots]).size, 5);
  for (const name of names) {
    const found = labels.filter((_, i) => {
      const relative = api.relative(key(spaces[name]), roots[i]);
      return !api.isAbsolute(relative) && relative.split(api.sep)[0] !== '..';
    });
    assert.deepEqual(found, inside[name], 'Wrong fixture layout for ' + name);
  }
  return { ...config, spaces, targets };
}

function checkConversation(state, row) {
  assert.equal(state.projectId, row.id);
  assert.equal(state.libraryId ?? null, row.mainId);
  if (row.mainId) {
    const candidate = row.candidates.find(c => c.id === row.mainId);
    assert.equal(state.status, 'configured');
    assert.equal(state.mainRevision, candidate.revision);
    assert.equal(state.binding.knowledgeRoot, candidate.knowledgeRoot);
  } else {
    assert.equal(state.status, 'unconfigured');
    assert.ok(!state.binding);
  }
  const expected = row.linkedIds.length > 1 ? row.linkedIds : [];
  assert.deepEqual((state.libraries || []).map(c => c.id).sort(), [...expected].sort());
  for (const c of state.libraries || []) {
    const match = row.candidates.find(x => x.id === c.id);
    assert.equal(c.revision, match.revision);
    assert.equal(c.knowledgeRoot, match.knowledgeRoot);
  }
}

async function run(page, config, report, save, shot) {
  const { baseUrl, targets, spaces } = config;
  const ids = {}, scans = {}, chats = {}, errors = [];
  const active = new Set();
  const labelFor = id => labels.find(k => ids[k] === id);
  const request = async (route, { method = 'GET', headers = {}, data, status = 200 } = {}) => {
    const response = await page.request.fetch(baseUrl + route, {
      method, headers: { Origin: baseUrl, ...headers }, data, maxRedirects: 0
    });
    assert.equal(response.status(), status, route + ' returned ' + response.status());
    return response.json();
  };
  const get = (route, headers, status) => request(route, { headers, status });
  const conversation = id => get(binding + '/configuration', { 'X-OpenFlow-Conversation-Id': id });
  const snapshot = async () => {
    const state = await get(projects);
    assert.ok(!state.pending);
    assert.equal(state.projects.length, active.size, 'Unexpected active project count');
    return Object.fromEntries([...active].map(k => [k, findProject(state, { ...config, workspacePath: spaces[k] })]));
  };
  const home = async () => {
    await page.goto(baseUrl, { waitUntil: 'domcontentloaded' });
    await waitForShell(page);
    await page.locator('.app-nav-button[data-app-view="knowledge"]').click();
    const back = page.locator('#knowledgeProjectsBack');
    await page.locator('#knowledgeProjectsBack:visible, #kpGrid:visible').first().waitFor();
    if (await back.isVisible()) await back.click();
    await page.locator('#kpGrid').waitFor();
    await page.locator('#knowledgeWorkspaceEnabled:checked:enabled').waitFor();
    const rows = await snapshot();
    await page.waitForFunction(n => document.querySelectorAll('#kpGrid .kp-card').length === n, active.size);
    if (!active.size) await page.locator('#kpGrid .kp-empty').waitFor();
    for (const row of Object.values(rows)) await page.locator('#kpCard-' + row.id).waitFor();
    return rows;
  };
  const create = async name => {
    const { conversation: chat } = await request('/api/conversations', { method: 'POST', data: {
      name: 'Beta matrix ' + name, workspacePath: spaces[name], aiMembers: ['coder'], preferredResponders: ['coder']
    } });
    assert.match(chat.id, /^[\w-]+$/u);
    (chats[name] ??= []).push(chat.id);
    report.conversations = chats;
    active.add(name);
  };
  const archive = async (name, archived) => {
    for (const id of chats[name]) {
      await request('/api/conversations/' + id + '/archive', { method: 'PATCH', data: { archived } });
    }
    if (archived) active.delete(name); else active.add(name);
    return home();
  };
  async function empty(count) {
    assert.equal(active.size, 0);
    const state = await get(binding + '/configuration');
    assert.ok(!state.binding && !state.libraries?.length && state.status === 'unconfigured');
    for (const id of Object.values(chats).flat()) {
      const hidden = await conversation(id);
      assert.ok(!hidden.projectId && !hidden.binding && !hidden.libraries?.length);
    }
    await shot('empty-' + count);
    report.empty.push(count);
  }

  // Restrict UI writes to the exact project and action under test. The two
  // disposable libraries must have published indexes before this read test.
  let expected;
  await page.route(baseUrl + projects, route => {
    const req = route.request();
    if (req.method() === 'GET') return route.continue();
    const body = req.postDataJSON();
    if (req.method() === 'POST' && expected && body.projectId === expected.projectId &&
        body.action === expected.action && body.knowledgeRoot === expected.root &&
        JSON.stringify(body.libraryIds?.slice().sort()) === JSON.stringify(expected.ids)) {
      expected = null;
      return route.continue();
    }
    errors.push('Unexpected project mutation');
    return route.abort();
  });
  await page.route(baseUrl + '/api/knowledge/refresh', route => {
    errors.push('Expected two published indexes');
    return route.abort();
  });
  const submit = async selector => {
    const [res] = await Promise.all([page.waitForResponse(r => r.url() === baseUrl + projects &&
      r.request().method() === 'POST'), page.locator(selector).click()]);
    assert.equal(expected, null);
    assert.equal(res.status(), 200);
    return res.json();
  };
  const driver = name => projectDriver({ page, config: { ...config, workspacePath: spaces[name] },
    get, submit, shot, checkSavedRoot });
  async function discover(name) {
    const row = (await home())[name];
    checkLinks(row, []);
    assert.equal(row.candidates.length, 0);
    for (const id of chats[name]) checkConversation(await conversation(id), row);
    report.projects[name] = { id: row.id, workspacePath: row.workspacePath };
    const card = '#kpCard-' + row.id;
    // D is the host's default workspace. Never scan it, even on a test host.
    scans[name] = null;
    if (name !== 'D') {
      expected = { projectId: row.id, action: 'scan' };
      const scan = await submit(card + ' [data-kp=scan]');
      assert.ok(scan.timedOut === false && scan.skipped === 0, 'Incomplete workspace scan');
      const found = scan.projects.find(p => p.id === row.id);
      checkLinks(found, []);
      assert.equal(found.candidates.length, inside[name].length);
      const key = p => workspaceKey(p, config.deployment === 'windows-ssh');
      for (const label of inside[name]) {
        const root = key(targets[label].canonical || targets[label].input);
        const item = found.candidates.find(c => key(c.knowledgeRoot) === root);
        assert.ok(item?.scanned, 'Library not discovered inside ' + name + ': ' + label);
        ids[label] ??= item.id;
        assert.equal(item.id, ids[label]);
      }
      scans[name] = found.candidates.map(c => labelFor(c.id)).sort();
    }
    for (const label of labels.filter(k => !scans[name]?.includes(k))) {
      await page.locator(card + ' [data-kp=external]').click();
      const root = targets[label].input;
      await page.locator('#kpDirectory').fill(root);
      expected = { projectId: row.id, action: 'add', root };
      const result = await submit(dialog + ' [data-kp=add]');
      const saved = result.projects.find(p => p.id === row.id);
      checkLinks(saved, []);
      checkSavedRoot(targets[label], saved.candidates.find(c => c.id === ids[label])?.knowledgeRoot);
      await page.locator(dialog + ' footer [data-kp=close]').click();
      await page.locator(dialog).waitFor({ state: 'hidden' });
    }
    assert.equal((await snapshot())[name].candidates.length, 2);
  }

  async function exercise(name, links) {
    const phase = [active.size, name, links.join('') || 'none'].join('-');
    report.phase = phase;
    save();
    const other = await snapshot();
    const row = other[name];
    const d = driver(name);
    await d.home();
    const wanted = links.map(k => ids[k]);
    if (wanted.length || row.linkedIds.length) {
      expected = { projectId: row.id, action: 'associate', ids: [...wanted].sort() };
      await d.associate(wanted);
    }
    const all = await snapshot();
    const live = all[name];
    checkLinks(live, wanted);
    const neutral = await get(binding + '/configuration');
    assert.ok(!neutral.binding && !neutral.libraries?.length, 'Leaked into an unscoped caller');
    const override = await get(binding + '/configuration', {
      'X-OpenFlow-Conversation-Id': chats[name][0], 'X-OpenFlow-Library': ids.B
    }, 403);
    assert.equal(override.code, 'KNOWLEDGE_PROJECT_OVERRIDE');
    for (const k of active) {
      if (name !== k) {
        assert.deepEqual(all[k].linkedIds, other[k].linkedIds);
        assert.equal(all[k].mainRevision, other[k].mainRevision);
      }
      for (const id of chats[k]) checkConversation(await conversation(id), all[k]);
    }
    for (const removed of row.linkedIds.filter(id => !wanted.includes(id))) {
      const stale = await get('/api/knowledge/intake', scopeHeaders(row, removed), 403);
      assert.equal(stale.code, 'KNOWLEDGE_READ_ONLY');
    }
    const entries = page.locator('#kpCard-' + row.id + ' [data-kp=open]');
    assert.deepEqual((await entries.evaluateAll(items => items.map(item => item.dataset.library))).sort(), [...wanted].sort());
    if (!wanted.length) {
      const denied = await get('/api/knowledge/intake', scopeHeaders(live, ids.A, true), 403);
      assert.equal(denied.code, 'KNOWLEDGE_READ_ONLY');
    }
    await shot(phase);
    const reads = [];
    for (const label of links) {
      const target = { ...targets[label], libraryId: ids[label] };
      await d.home();
      await d.open(target);
      const headers = scopeHeaders(live, ids[label]);
      const grant = await get(binding, headers);
      assert.equal(grant.status, 'ready', 'Library ' + label + ' failed: ' + (grant.code || grant.status));
      assert.equal(grant.projectId, live.id);
      assert.equal(grant.libraryId, ids[label]);
      assert.equal(grant.preview, false);
      assert.match(grant.rootId, /^[a-f0-9]{32}$/u);
      checkDestination(target, grant.binding.knowledgeRoot, grant.execution);
      const library = { id: grant.libraryId, rootId: grant.rootId,
        knowledgeRoot: grant.binding.knowledgeRoot, execution: grant.execution.knowledgeRoot };
      report.libraries[label] ??= library;
      assert.deepEqual(library, report.libraries[label]);
      await page.locator('#knowledgeLayout').waitFor();
      const card = await readBusyCard(page, baseUrl, headers, label, library.rootId);
      reads.push({ library: label, rootId: library.rootId, revision: headers['X-OpenFlow-Main-Revision'],
        execution: library.execution, cardId: 'tx-profile1-peer-busy', ...card });
      if (links.length === 2) await shot(phase + '-' + label);
    }
    const restored = (await snapshot())[name];
    checkLinks(restored, wanted);
    for (const id of wanted) assert.deepEqual(scopeHeaders(restored, id), scopeHeaders(live, id));
    report.cases.push({ active: [...active], project: name, links, scanned: scans[name],
      main: labelFor(live.mainId) ?? null, implicit: Boolean(live.mainId), reads });
    console.log(phase, reads.length);
    save();
  }

  page.on('pageerror', error => errors.push(error.message.slice(0, 160)));
  await page.addLocatorHandler(page.locator('[data-bootcamp-action=decline]'), button => button.click());
  await page.addLocatorHandler(page.locator('#knowledgeGuideSkip'), button => button.click());
  await home();
  await empty(0);
  // An ungrouped chat without an explicit folder still has an effective workspace.
  // Check inheritance before explicitly adding the two fixture paths later.
  const { conversation: ungrouped } = await request('/api/conversations', { method: 'POST', data: {
    name: 'Beta matrix default', aiMembers: ['coder']
  } });
  const defaultRows = (await get(projects)).projects;
  assert.equal(defaultRows.length, 1);
  checkLinks(defaultRows[0], []);
  checkConversation(await conversation(ungrouped.id), defaultRows[0]);
  spaces.D = defaultRows[0].workspacePath;
  chats.D = [ungrouped.id];
  await request('/api/conversations/' + ungrouped.id + '/archive', { method: 'PATCH', data: { archived: true } });
  report.defaultWithoutLinks = true;
  await snapshot();
  for (const count of [1, 3]) {
    if (count === 3) {
      for (const k of ['P', 'M']) await archive(k, false);
      for (const row of Object.values(await snapshot())) checkLinks(row, [ids.A, ids.B]);
    }
    for (const k of names) {
      if (count === 1) {
        report.phase = 'scan-' + k;
        await create(k);
        if (k === 'P') await create(k); // Two conversations, still one effective project.
        await discover(k);
      }
      await exercise(k, []);
      if (k !== 'Q') await exercise(k, ['A']);
      if (k !== 'P') await exercise(k, ['B']);
      if (count === 1 && k === 'P') {
        await archive(k, true);
        await empty(1);
        checkLinks((await archive(k, false))[k], [ids.A]);
      }
      await exercise(k, labels);
      if (count === 1 && k !== 'Q') {
        await archive(k, true);
        if (k === 'P') {
          await empty(2);
          await archive('D', false);
          await discover('D');
          await exercise('D', []);
          await exercise('D', ['A']);
          await exercise('D', labels);
          await archive('D', true);
        }
      }
    }
  }
  assert.notEqual(report.libraries.A.rootId, report.libraries.B.rootId);
  // Leave just M for the post-patrol comparison. Only archive conversations
  // created by this driver. Never change the ordinary weekly host.
  await archive('P', true);
  const { M } = await archive('Q', true);
  checkLinks(M, [ids.A, ids.B]);
  checkConversation(await conversation(chats.M[0]), M);
  assert.deepEqual(errors, []);
}

async function main([file, dir, ...extra] = process.argv.slice(2)) {
  assert.ok(file && dir && !extra.length, 'Usage: node project-matrix.cjs CONFIG.json NEW_EVIDENCE_DIR');
  const config = settings(JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/u, '')));
  fs.mkdirSync(dir);
  const report = { status: 'RUNNING', deployment: config.deployment, startedAt: new Date().toISOString(),
    projects: {}, libraries: {}, empty: [], cases: [] };
  const save = () => fs.writeFileSync(path.join(dir, 'matrix.json'), JSON.stringify(report, null, 2) + '\n', { mode: 0o600 });
  let browser, page;
  const shot = name => page.screenshot({ path: path.join(dir, name + '.png'), timeout: 10000 });
  try {
    const { chromium } = require(config.playwright);
    browser = await chromium.launch({ headless: true, executablePath: config.executablePath });
    page = await browser.newPage({ viewport: { width: 1520, height: 940 }, locale: 'zh-CN', reducedMotion: 'reduce' });
    page.setDefaultTimeout(Math.min(config.timeoutMs, 45000));
    await run(page, config, report, save, shot);
    report.status = 'PASS';
  } catch (error) {
    report.status = 'FAIL';
    report.error = error.message.slice(0, 600);
    if (page) await shot('failure').catch(() => {});
    throw error;
  } finally {
    report.finishedAt = new Date().toISOString();
    try { save(); } finally { await browser?.close(); }
  }
}

module.exports = { settings, checkConversation };
if (require.main === module) main().catch(error => { console.error(error); process.exitCode = 1; });
