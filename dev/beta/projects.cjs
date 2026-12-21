'use strict';

// Project selection and edits use the same controls as the user. The project
// list is read independently so a stale page cannot certify its own binding.
const assert = require('node:assert/strict');
const path = require('node:path');
const projects = '/api/knowledge/projects';
const dialog = '#projectLibraryDialog[open]';
const button = action => dialog + ' [data-kp="' + action + '"]';

function workspaceKey(value, windows) {
  const api = windows ? path.win32 : path.posix;
  assert.ok(typeof value === 'string' && api.isAbsolute(value) && !/[\0\r\n]/u.test(value),
    'Set workspacePath to the project workspace on the OpenFlow host');
  if (windows) assert.match(value, /^(?:[a-z]:[\\/]|[\\/]{2}[^\\/]+[\\/][^\\/]+)/iu);
  const normalized = api.normalize(value);
  assert.notEqual(normalized, api.parse(normalized).root, 'Refusing a filesystem root as a project');
  return windows ? normalized.replace(/[\\/]$/u, '').toLowerCase() : normalized.replace(/\/$/u, '');
}

function findProject(list, config) {
  const windows = config.deployment === 'windows-ssh';
  const key = workspaceKey(config.workspacePath, windows);
  const rows = list.projects.filter(p => workspaceKey(p.workspacePath, windows) === key);
  assert.equal(rows.length, 1, 'Create a conversation with the exact test workspace before opening Knowledge');
  assert.match(rows[0].id, /^[\w-]+$/u);
  return rows[0];
}

function checkLinks(project, expected) {
  assert.ok(Array.isArray(project.linkedIds), 'Missing project associations');
  assert.deepEqual([...project.linkedIds].sort(), [...new Set(expected)].sort(), 'Unexpected project associations');
  assert.equal(project.mainId, expected.length === 1 ? expected[0] : null);
  for (const id of expected) {
    assert.match(id, /^[\w-]+$/u);
    assert.ok(project.candidates.find(c => c.id === id)?.revision, 'Missing library grant revision');
  }
}

async function selectLinks(page, ids) {
  const boxes = page.locator(dialog + ' [name=kpLink]');
  await boxes.first().waitFor();
  const available = await boxes.evaluateAll(list => list.map(el => el.value));
  for (const id of ids) assert.ok(available.includes(id), 'Missing library in association dialog');
  for (const [i, id] of available.entries()) await boxes.nth(i).setChecked(ids.includes(id));
}

function scopeHeaders(project, libraryId = project.mainId, preview = false) {
  const library = project.candidates.find(c => c.id === libraryId);
  assert.ok(library && libraryId, 'Project has no selected library');
  if (project.linkedIds) {
    assert.equal(project.linkedIds.includes(libraryId), !preview, 'Incorrect library access mode');
    if (!preview) assert.ok(library.revision, 'Missing library grant revision');
  } else assert.equal(project.mainId === libraryId, !preview);
  const revision = project.linkedIds && library.revision || project.mainRevision;
  return { 'X-OpenFlow-Project': project.id, 'X-OpenFlow-Library': libraryId,
    ...(revision && { 'X-OpenFlow-Main-Revision': revision }) };
}

function projectDriver({ page, config, get, submit, shot, checkSavedRoot }) {
  let current, selected, assignedLegacy = false;
  const local = selector => page.locator(selector);
  const click = s => local(s).click();
  const card = () => '#kpCard-' + current.id;
  const row = snapshot => {
    const p = findProject(snapshot, config);
    assert.equal(Array.isArray(p.linkedIds), Boolean(config.linkedLibraries), 'Wrong project UI capability');
    if (p.linkedIds) checkLinks(p, p.linkedIds);
    return p;
  };
  const main = p => p.candidates.find(c => c.id === p.mainId);
  const proof = rootId => ({ libraryId: selected, rootId,
    ...(current.linkedIds && { linkedIds: current.linkedIds,
      libraryRevision: scopeHeaders(current, selected)['X-OpenFlow-Main-Revision'] }),
    ...(current.mainRevision && {mainRevision:current.mainRevision}) });

  async function home() {
    if (await local('#knowledgeProjectsBack').isVisible()) await click('#knowledgeProjectsBack');
    await local('#kpGrid').waitFor();
    const snapshot = await get(projects);
    const project = row(snapshot);
    if (current) assert.equal(project.id, current.id);
    current = project;
    await local(card()).waitFor();
    return snapshot;
  }

  async function edit(action, target) {
    const result = await submit(button(action), projects);
    current = row(result);
    checkSavedRoot(target, main(current)?.knowledgeRoot);
    if (action === 'confirm') assert.equal(result.pending, null, 'Old binding was not assigned');
    if (action === 'add') await click(dialog + ' footer [data-kp=close]');
    await local(dialog).waitFor({ state: 'hidden' });
  }

  async function associate(ids) {
    assert.ok(current.linkedIds);
    if (!await local(dialog).isVisible()) await click(card() + ' .kp-settings');
    await selectLinks(page, ids);
    const previous = current;
    current = row(await submit(button('associate'), projects));
    checkLinks(current, ids);
    for (const id of ids.filter(id => previous.linkedIds.includes(id))) {
      assert.deepEqual(scopeHeaders(current, id), scopeHeaders(previous, id), 'Unchanged grant rotated');
    }
    await local(dialog).waitFor({ state: 'hidden' });
    return current;
  }

  async function add(target, label) {
    await click(card() + ' .kp-settings');
    await click(button('external'));
    await local('#kpDirectory').fill(target.input);
    if (!current.linkedIds) await local('#kpPrimary').check();
    await shot(label + '-confirm');
    if (!current.linkedIds) return edit('add', target);
    const old = current;
    current = row(await submit(button('add'), projects));
    checkLinks(current, old.linkedIds);
    // U04 may already have registered B as a candidate before the replay.
    const added = current.candidates.filter(c => {
      try { checkSavedRoot(target, c.knowledgeRoot); return true; } catch { return false; }
    });
    assert.equal(added.length, 1, 'Expected exactly one candidate at the saved path');
    checkSavedRoot(target, added[0].knowledgeRoot);
    await associate([added[0].id]);
  }

  async function open(target) {
    selected = target.libraryId || current.mainId;
    checkSavedRoot(target, current.candidates.find(c => c.id === selected)?.knowledgeRoot);
    const before = scopeHeaders(current, selected);
    const prior = current;
    await click(card() + (current.linkedIds ? ' [data-kp=open][data-library="' + selected + '"]' : ' h3 [data-kp=open]'));
    await local('#knowledgeProjectsBack').waitFor();
    current = row(await get(projects));
    assert.deepEqual(scopeHeaders(current, selected), before, 'Opening the project changed its library');
    if (prior.linkedIds) {
      checkLinks(current, prior.linkedIds);
      assert.equal(current.mainRevision, prior.mainRevision);
    }
  }

  async function enter(beforeOpen) {
    const snapshot = await home();
    const { a, stage } = config;
    if (stage === 'cold' || stage === 'recover-fresh') {
      assert.ok(!snapshot.pending && !current.mainId && !current.linkedIds?.length, 'Expected an empty project');
      await add(a, stage);
    } else if (['update', 'recover-saved'].includes(stage) && !config.previousProjectBinding) {
      assert.ok(snapshot.pending && !current.mainId && !current.linkedIds?.length, 'Expected unassigned legacy knowledge');
      checkSavedRoot(a, snapshot.pending.knowledgeRoot);
      await local(dialog + ' [name=destination][value="' + current.id + '"]').check();
      await shot('migration-confirm');
      await edit('confirm', a);
      assignedLegacy = true;
    } else {
      assert.ok(!snapshot.pending, 'Unexpected unassigned library in a project test');
    }
    beforeOpen?.(current);
    await open(a);
  }

  async function switchTo(target, label) {
    await home();
    if (current.linkedIds && label !== 'a-b') {
      const original = current.candidates.find(c => c.id === initialId);
      checkSavedRoot(target, original?.knowledgeRoot);
      await associate([initialId]);
    } else if (label === 'b-a') {
      const original = current.candidates.find(c => c.id === initialId);
      assert.ok(original, 'Original library disappeared after switching');
      checkSavedRoot(target, original.knowledgeRoot);
      await click(card() + ' .kp-settings');
      await click(button('choose') + '[data-id="' + original.id + '"]');
      await edit('select', target);
    } else await add(target, label);
    await open(target);
  }

  let initialId;
  return {
    enter, home, open, switchTo, associate,
    headers: () => selected ? scopeHeaders(current, selected) : {},
    proof(rootId) {
      initialId ??= current.mainId;
      return { projectId: current.id, ...proof(rootId), assignedLegacy };
    },
    visit: proof
  };
}

module.exports = { workspaceKey, findProject, scopeHeaders, projectDriver, checkLinks, selectLinks };
