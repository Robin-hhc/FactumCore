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

function scopeHeaders(project) {
  assert.ok(project?.mainId && project.candidates.some(c => c.id === project.mainId),
    'Project has no selected main library');
  return { 'X-OpenFlow-Project': project.id, 'X-OpenFlow-Library': project.mainId,
    ...(project.mainRevision && { 'X-OpenFlow-Main-Revision': project.mainRevision }) };
}

function projectDriver({ page, config, get, submit, shot, checkSavedRoot }) {
  let current, assignedLegacy = false;
  const local = selector => page.locator(selector);
  const click = s => local(s).click();
  const card = () => '#kpCard-' + current.id;
  const row = snapshot => findProject(snapshot, config);
  const main = p => p.candidates.find(c => c.id === p.mainId);
  const proof = rootId => ({ libraryId: current.mainId, rootId,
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

  async function add(target, label) {
    await click(card() + ' .kp-settings');
    await click(button('external'));
    await local('#kpDirectory').fill(target.input);
    await local('#kpPrimary').check();
    await shot(label + '-confirm');
    await edit('add', target);
  }

  async function open(target) {
    checkSavedRoot(target, main(current)?.knowledgeRoot);
    const before = scopeHeaders(current);
    await click(card() + ' h3 [data-kp=open]');
    await local('#knowledgeProjectsBack').waitFor();
    current = row(await get(projects));
    assert.deepEqual(scopeHeaders(current), before, 'Opening the project changed its main library');
  }

  async function enter() {
    const snapshot = await home();
    const { a, stage } = config;
    if (stage === 'cold' || stage === 'recover-fresh') {
      assert.ok(!snapshot.pending && !current.mainId, 'Expected a new project without a main library');
      await add(a, stage);
    } else if (['update', 'recover-saved'].includes(stage) && !config.previousProjectBinding) {
      assert.ok(snapshot.pending && !current.mainId, 'Expected unassigned legacy knowledge');
      checkSavedRoot(a, snapshot.pending.knowledgeRoot);
      await local(dialog + ' [name=destination][value="' + current.id + '"]').check();
      await shot('migration-confirm');
      await edit('confirm', a);
      assignedLegacy = true;
    } else {
      assert.ok(!snapshot.pending, 'Unexpected unassigned library in a project test');
    }
    await open(a);
  }

  async function switchTo(target, label) {
    await home();
    if (label === 'b-a') {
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
    enter, home, open, switchTo,
    headers: () => current?.mainId ? scopeHeaders(current) : {},
    proof(rootId) {
      initialId ??= current.mainId;
      return { projectId: current.id, ...proof(rootId), assignedLegacy };
    },
    visit: proof
  };
}

module.exports = { workspaceKey, findProject, scopeHeaders, projectDriver };
