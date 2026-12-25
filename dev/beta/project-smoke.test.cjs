'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const { settings, inspectProjects, allowedAdd, allowedAssociation, indexGuard, checkCard, cardIds, main } = require('./project-smoke.cjs');
const { checkLinks, scopeHeaders } = require('./projects.cjs');
const { guard, permits } = require('./project-races.cjs');
const matrix = require('./project-matrix.cjs');

test('B07 accepts historical hashes and verifies the current grant and view for published links', () => {
  const ids = ['tx-profile1-queue-admission', 'tx-profile2-queue-watermark'];
  const root = 'a'.repeat(32), view = 'b'.repeat(32);
  const links = ids.map(id => 'knowledge://' + root + '/card/' + id + '?revision=' + view + '&anchor=%E9%98%9F');
  assert.deepEqual(cardIds(ids.map(id => '#knowledge-card=' + id + '&binding=old'), root, view), ids);
  assert.deepEqual(cardIds(links, root, view), ids);
  assert.throws(() => cardIds(links, view, view));
  assert.throws(() => cardIds(links, root, root));
  assert.throws(() => cardIds([links[0] + '&revision=' + view], root, view));
  for (const bad of ['&other=bad', '&paragraph=1', '&anchor=again', '#frag', '&x=%ZZ']) {
    assert.throws(() => cardIds([links[0] + bad], root, view), bad);
  }
  for (const bad of ['', '&binding=', '&binding=x&binding=y', '&binding=x&revision=stale']) {
    assert.throws(() => cardIds(['#knowledge-card=a' + bad], root, view), bad);
  }
});

function fixture(windows = false) {
  const root = windows ? 'W:\\week\\a\\library' : '/week/a/library';
  const otherRoot = windows ? 'W:\\week\\b\\library' : '/week/b/library';
  const spaces = windows ? ['D:\\P', 'D:\\Q', 'D:\\R'] : ['/P', '/Q', '/R'];
  const input = { baseUrl: 'http://127.0.0.1:19192', projectBinding: true, hubBinding: false, root, otherRoot,
    workspacePath: spaces[0], otherWorkspacePath: spaces[1], sharedWorkspacePath: spaces[2],
    cliVersion: '0.26.35', mcpVersion: '0.4.12', playwright: path.resolve('unused'),
    deployment: windows ? 'windows-ssh' : 'linux',
    ...(windows && { remoteRoot: '/week/a/library', otherRemoteRoot: '/week/b/library' }) };
  const A = { libraryId: 'lib-A', rootId: 'a'.repeat(32), mainRevision: 'r3' };
  const B = { libraryId: 'lib-B', rootId: 'b'.repeat(32), mainRevision: 'r2' };
  const proof = { projectId: 'P', ...A, assignedLegacy: false };
  const verify = { ...input, status: 'PASS', stage: 'verify', startedAt: '2026-12-01T12:03:00Z', finishedAt: '2026-12-01T12:04:00Z',
    versions: { cli: input.cliVersion, mcp: input.mcpVersion },
    projectProof: proof };
  const rebind = { ...verify, stage: 'rebind', startedAt: '2026-12-01T12:00:00Z', finishedAt: '2026-12-01T12:02:00Z',
    projectProof: { ...proof, visits: [{ ...A, mainRevision: 'r1' }, B, A, A] } };
  const snapshot = { pending: null, projects: [
    { id: 'P', workspacePath: spaces[0], mainId: A.libraryId, mainRevision: 'r3',
      candidates: [{ id: A.libraryId, knowledgeRoot: root }, { id: B.libraryId, knowledgeRoot: otherRoot }] },
    { id: 'Q', workspacePath: spaces[1], mainId: null, candidates: [] },
    { id: 'R', workspacePath: spaces[2], mainId: null, candidates: [] }
  ] };
  return { input, rebind, verify, snapshot };
}

test('matrix classifies nested roots by directory boundary, including UNC and mapped drive paths', () => {
  for (const windows of [false, true]) {
    const { input } = fixture(windows);
    const parent = windows ? '\\\\demo.test\\share\\set' : '/set';
    const join = windows ? path.win32.join : path.posix.join;
    const p = join(parent, 'P'), one = join(p, 'one');
    const cfg = { ...input, isolatedMatrix: true, linkedLibraries: true, workspacePath: p,
      mixedWorkspacePath: one, otherWorkspacePath: join(parent, 'Q'),
      ...(windows ? { canonicalRoot: join(one, 'A'), otherCanonicalRoot: join(p, 'one-more', 'B') }
        : { root: join(one, 'A'), otherRoot: join(p, 'one-more', 'B') }) };
    assert.equal(matrix.settings(cfg).spaces.M, one);
    assert.throws(() => matrix.settings({ ...cfg, isolatedMatrix: false }));
    assert.throws(() => matrix.settings({ ...cfg, otherWorkspacePath: join(parent, 'P', 'one-more') }));
    assert.throws(() => matrix.settings({ ...cfg, mixedWorkspacePath: p }));
    if (windows) assert.throws(() => matrix.settings({ ...cfg, canonicalRoot: undefined }));
  }
});

test('matrix distinguishes missing associations from two grants and detects stale conversation scope', () => {
  const a = { id: 'A', revision: 'ra', knowledgeRoot: '/inside' };
  const b = { id: 'B', revision: 'rb', knowledgeRoot: '/outside' };
  const row = { id: 'P', candidates: [a, b], mainId: null, linkedIds: [] };
  const empty = { projectId: 'P', status: 'unconfigured', binding: null };
  const both = { ...empty, libraries: [b, a] };
  const one = { projectId: 'P', status: 'configured', binding: a, libraryId: 'A', mainRevision: 'ra' };
  matrix.checkConversation(empty, row);
  assert.throws(() => matrix.checkConversation(one, row));
  row.linkedIds = ['A', 'B'];
  matrix.checkConversation(both, row);
  for (const wrong of [empty, one, { ...both, projectId: 'Q' },
    { ...both, libraries: [a, { ...b, revision: 'old' }] }, { ...both, libraries: [a, a] }]) {
    assert.throws(() => matrix.checkConversation(wrong, row));
  }
  row.mainId = 'A';
  row.linkedIds = ['A'];
  matrix.checkConversation(one, row);
  assert.throws(() => matrix.checkConversation({ ...one, binding: b }, row));
});

test('only the planned project action on the unchanged R can be released', () => {
  const row = { id: 'R', mainId: 'A', mainRevision: '1' };
  const target = { input: '/tmp/B', libraryId: 'B' };
  const clear = { action: 'clear', projectId: 'R', expectedMain: 'A', expectedRevision: '1' };
  assert.ok(permits(clear, { action: 'clear', row }));
  assert.ok(!permits(clear, null));
  assert.ok(!permits({ ...clear, expectedRevision: '0' }, { action: 'clear', row }));
  assert.ok(!permits({ ...clear, projectId: 'P' }, { action: 'clear', row }));
  const next = { action: 'select', row, target };
  const select = { ...clear, action: 'select', libraryId: 'B' };
  assert.ok(permits(select, next));
  assert.ok(!permits({ ...select, libraryId: 'C' }, next));
  const add = { ...clear, action: 'add', expectedMain: null, primary: true, alias: '', knowledgeRoot: '/tmp/B' };
  const empty = { action: 'add', row: { ...row, mainId: null }, target };
  assert.ok(permits(add, empty));
  assert.ok(!permits({ ...add, knowledgeRoot: '/tmp/X' }, empty));
  assert.ok(!permits({ ...add, action: 'remove' }, empty));
});

test('late reply replay refuses changed ownership, revisions and other deployments', () => {
  const { input, rebind, verify, snapshot } = fixture(true);
  const config = settings(input, rebind, verify);
  const rows = inspectProjects(snapshot, config);
  const smoke = { status: 'PASS', deployment: config.deployment, projects: {}, visits: [] };
  for (const [key, row] of Object.entries(rows)) {
    const { rootId, libraryId } = key === 'Q' ? config.B : config.A;
    Object.assign(row, { mainId: libraryId, mainRevision: 'initial-' + key });
    smoke.projects[key] = { projectId: key, workspacePath: row.workspacePath };
    smoke.visits.push({ projectId: key, mainRevision: row.mainRevision, libraryId, rootId });
  }
  assert.equal(guard(smoke, config, rows), 'R');
  for (const change of [{ deployment: 'linux' }, { status: 'FAIL' }]) {
    assert.throws(() => guard({ ...smoke, ...change }, config, rows));
  }
  for (const change of [{ id: 'X' }, { workspacePath: 'D:\\X' }, { mainRevision: 'later' },
    { mainId: config.B.libraryId }]) {
    assert.throws(() => guard(smoke, config, { ...rows, R: { ...rows.R, ...change } }));
  }
});

test('both deployments reuse the original P and allow only empty or correctly bound Q/R', () => {
  for (const windows of [true, false]) {
    const { input, rebind, verify, snapshot } = fixture(windows);
    const config = settings(input, rebind, verify);
    const { P, Q, R } = inspectProjects(snapshot, config);
    assert.equal(Q.mainId, null);
    Object.assign(Q, { mainId: config.B.libraryId, candidates: [P.candidates[1]] });
    Object.assign(R, { mainId: config.A.libraryId, candidates: [P.candidates[0]] });
    assert.equal(inspectProjects(snapshot, config).R.mainId, config.A.libraryId);
    const duplicate = windows ? input.workspacePath.toLowerCase() : input.workspacePath;
    assert.throws(() => settings({ ...input, otherWorkspacePath: duplicate }, rebind, verify));
    assert.throws(() => settings({ ...input, baseUrl: 'https://invalid.example:8080' }, rebind, verify));
    assert.throws(() => settings(input, { ...rebind, status: 'FAIL' }, verify));
    assert.throws(() => settings(input, rebind, { ...verify, startedAt: rebind.startedAt }));
    assert.throws(() => settings(input, rebind, { ...verify, root: input.otherRoot }));
  }
});

test('preflight refuses a pending assignment, stale P, absent B and nonempty foreign projects', () => {
  for (const mutate of [
    row => { row.pending = { knowledgeRoot: '/old' }; },
    row => { row.projects[0].mainRevision = 'other'; },
    row => { row.projects[0].candidates.pop(); },
    row => { row.projects[1].candidates.push({ id: 'unexpected' }); },
    row => { row.projects[2].mainId = 'lib-B'; },
    row => { row.projects[0].candidates[1].knowledgeRoot = '/foreign'; },
    row => { row.projects.push(row.projects[1]); },
  ]) {
    const { input, rebind, verify, snapshot } = fixture();
    mutate(snapshot);
    assert.throws(() => inspectProjects(snapshot, settings(input, rebind, verify)));
  }
});

test('only a scoped add to a still empty project may leave the page', () => {
  const approval = { id: 'Q', input: '/week/b/library' };
  const add = { action: 'add', projectId: 'Q', expectedMain: null, primary: true, knowledgeRoot: approval.input };
  assert.equal(allowedAdd(add, approval), true);
  assert.equal(allowedAdd(add), false);
  for (const change of [{ action: 'select' }, { projectId: 'R' }, { primary: false },
    { expectedMain: 'other' }, { expectedMain: undefined }, { knowledgeRoot: '/elsewhere' }]) {
    assert.equal(allowedAdd({ ...add, ...change }, approval), false);
  }
});

test('linked sets preserve individual grant revisions and cannot silently enter legacy mode', () => {
  const { input, rebind, verify, snapshot } = fixture();
  for (const item of [input, rebind, verify]) item.linkedLibraries = true;
  const config = settings(input, rebind, verify);
  const [p, q, r] = snapshot.projects;
  assert.throws(() => inspectProjects(snapshot, config));
  p.linkedIds = [p.mainId];
  q.linkedIds = []; r.linkedIds = [];
  p.candidates[0].revision = 'ga';
  inspectProjects(snapshot, config);
  const a = scopeHeaders(p);
  assert.equal(a['X-OpenFlow-Main-Revision'], 'ga');
  const b = config.B.libraryId;
  assert.throws(() => scopeHeaders(p, b));
  assert.equal(scopeHeaders(p, b, true)['X-OpenFlow-Main-Revision'], 'r3');
  p.mainId = null; p.linkedIds.push(b); p.mainRevision = 'r4'; p.candidates[1].revision = 'gb';
  inspectProjects(snapshot, config, 'r4');
  assert.throws(() => inspectProjects(snapshot, config));
  assert.throws(() => scopeHeaders(p));
  assert.deepEqual(scopeHeaders(p, config.A.libraryId), a);
  assert.equal(scopeHeaders(p, b)['X-OpenFlow-Main-Revision'], 'gb');
  assert.throws(() => scopeHeaders(p, b, true));
  assert.throws(() => checkLinks(p, [b, b]));
  delete p.candidates[1].revision;
  assert.throws(() => inspectProjects(snapshot, config, 'r4'));
});

test('new add is candidate-only, association is fenced to the planned exact set and revision', () => {
  const approval = { id: 'R', input: '/week/a', linked: true };
  const add = { action: 'add', projectId: 'R', expectedMain: null, expectedRevision: null,
    alias: '', primary: false, knowledgeRoot: approval.input };
  assert.ok(allowedAdd(add, approval));
  assert.ok(!allowedAdd({ ...add, primary: true }, approval));
  const grant = { id: 'P', main: 'A', revision: 'r1', ids: ['A', 'B'] };
  const change = { action: 'associate', projectId: 'P', expectedMain: 'A', expectedRevision: 'r1', libraryIds: ['B', 'A'] };
  assert.ok(allowedAssociation(change, grant));
  for (const edits of [{ expectedRevision: 'old' }, { projectId: 'Q' }, { libraryIds: ['A'] },
    { libraryIds: ['B', 'B'] }, { libraryIds: ['A', 'C'] }]) assert.ok(!allowedAssociation({ ...change, ...edits }, grant));
  const clear = { ...change, projectId: 'R', libraryIds: [] };
  const planned = { row: { id: 'R', mainId: 'A', linkedIds: ['A'], mainRevision: 'r1' }, action: 'associate' };
  assert.ok(permits(clear, planned));
  assert.ok(!permits({ ...clear, libraryIds: ['B'] }, planned));
});

function refreshFixture(windows = false, linked = true) {
  const { input, rebind, verify } = fixture(windows);
  const { B } = settings(input, rebind, verify);
  const tag = '"binding-b"';
  const row = { id: 'Q', mainId: B.libraryId, mainRevision: 'r2',
    ...(linked && { linkedIds: [B.libraryId] }),
    candidates: [{ id: B.libraryId, knowledgeRoot: B.input, tag, ...(linked && { revision: 'grant' }) }] };
  const headers = { 'x-openflow-project': 'Q', 'x-openflow-library': B.libraryId, 'if-match': tag,
    'x-openflow-main-revision': linked ? 'grant' : 'r2' };
  const data = { root_id: B.rootId, binding_tag: tag, view_revision: 'c'.repeat(32) };
  const request = ({ body = { initializeOnly: true }, patch = {} } = {}) => ({
    method: () => 'POST', headers: () => ({ ...headers, ...patch }),
    postData: () => body === null ? null : JSON.stringify(body), postDataJSON: () => body,
    response: async () => ({ status: () => 200, json: async () => ({ ok: true, data }) })
  });
  return { row, headers, data, request, guard: indexGuard('Q', B) };
}

test('automatic publication is scoped to the selected library grant and consumed once', async () => {
  for (const windows of [false, true]) {
    const { row, guard, request, data } = refreshFixture(windows);
    assert.equal(guard.allow(request()), false);
    assert.throws(() => guard.arm({ ...row, id: 'P' }, 'initializeOnly'));
    assert.throws(() => guard.arm({ ...row, linkedIds: [] }, 'initializeOnly'));
    guard.arm(row, 'initializeOnly');
    assert.equal(guard.allow(request()), true);
    assert.equal(guard.allow(request()), false);
    assert.throws(() => guard.arm(row, 'manual'));
    assert.deepEqual(await guard.finish(row), { mode: 'initializeOnly', projectId: 'Q', libraryId: 'lib-B',
      revision: 'grant', rootId: data.root_id, viewRevision: data.view_revision });
  }
});

test('wrong scope, stale grants, empty bodies and full rebuilds cannot use an automatic permit', () => {
  const { row, headers, guard, request } = refreshFixture();
  const attempts = [null, {}, { initializeOnly: false }, { initializeOnly: true, full: true }].map(body => ({ body }));
  for (const key of Object.keys(headers)) {
    for (const value of ['r2', undefined]) attempts.push({ patch: { [key]: value } });
  }
  for (const attempt of attempts) {
    guard.arm(row, 'initializeOnly');
    assert.equal(guard.allow(request(attempt)), false);
  }
});

test('published libraries do not refresh, and manual approval cannot silently turn into an automatic write', async () => {
  const { row, guard, request } = refreshFixture(false, false);
  guard.arm(row, 'initializeOnly');
  assert.equal(await guard.finish(row), undefined);
  assert.equal(guard.allow(request()), false);
  guard.arm(row, 'manual');
  assert.equal(guard.allow(request()), false);
  guard.arm(row, 'manual');
  assert.equal(guard.allow(request({ body: null })), true);
  assert.equal((await guard.finish(row)).mode, 'manual');
});

test('stale publication responses and revoked grants cannot certify the new view', async () => {
  for (const field of ['binding_tag', 'root_id', 'view_revision', 'revision']) {
    const { row, guard, request, data } = refreshFixture();
    guard.arm(row, 'initializeOnly');
    assert.ok(guard.allow(request()));
    if (field === 'revision') row.candidates[0].revision = 'changed';
    else data[field] = 'stale';
    await assert.rejects(guard.finish(row));
  }
});

test('same-ID and same-title fixtures are distinguished by sources and in-body links', () => {
  const a = ['docs-raw/specs/profile2-change.md', 'docs-raw/specs/baseline-handbook.md', '../code/tx_runtime.c'];
  const b = ['docs-raw/specs/baseline-handbook.docx', 'docs-raw/specs/profile2-change.pdf'];
  const links = ['tx-profile1-queue-admission', 'tx-profile2-queue-watermark'];
  checkCard('A', a, []);
  checkCard('B', b, links);
  assert.throws(() => checkCard('A', b, links));
  assert.throws(() => checkCard('A', a, links));
  assert.throws(() => checkCard('B', b, []));
});

test('missing prior evidence fails before launching, preserves the error, and cannot overwrite it', async t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'beta-b07-'));
  t.after(() => fs.rmSync(temp, { recursive: true }));
  const file = path.join(temp, 'candidate.json'), output = path.join(temp, 'result');
  fs.writeFileSync(file, JSON.stringify(fixture().input));
  await assert.rejects(main([file, output]), /rebind/u);
  const evidence = path.join(output, 'project-smoke.json');
  const receipt = JSON.parse(fs.readFileSync(evidence, 'utf8'));
  assert.equal(receipt.status, 'FAIL');
  assert.deepEqual(receipt.added, []);
  await assert.rejects(main([file, output]), { code: 'EEXIST' });
  assert.deepEqual(JSON.parse(fs.readFileSync(evidence, 'utf8')), receipt);
});
