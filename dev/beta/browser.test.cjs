'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { configuration, checkDestination, checkOffer, checkRecoveryPlan, checkRecoveryRequests,
  checkHubRead, checkUsageMetric, setupProof, prepareManualUpdate, measureUpdate, waitForShell, main } = require('./browser.cjs');
const { findProject, scopeHeaders, workspaceKey } = require('./projects.cjs');

test('host startup cannot race the first Knowledge navigation, legacy shell still works', async () => {
  const vm = require('node:vm');
  const page = { waitForFunction: callback => {
    const ready = window => vm.runInNewContext('(' + callback.toString() + ')()', { window });
    const shell = { OpenFlowAppShell: {} };
    assert.equal(ready({}), false);
    assert.equal(ready(shell), true);
    for (const state of [false, true]) {
      assert.equal(ready({ ...shell, OpenFlowHost: { isReady: () => state } }), state);
    }
  } };
  await waitForShell(page);
});

test('upgrade cases preserve legacy discovery and disable modern auto-install only when active', async () => {
  const calls = [];
  let split = false;
  let checked = true;
  const local = selector => ({
    count: async () => Number(split && selector === '#knowledgeEnvironmentMcpCurrent'),
    waitFor: async () => assert.ok(split && (!selector.includes(':not(:checked)') || !checked)),
    isChecked: async () => checked
  });
  const submit = async (...args) => {
    calls.push(args);
    checked = false;
    return { settings: { autoUpdate: checked, autoCheck: true } };
  };
  assert.equal(await prepareManualUpdate(local, submit), '#knowledgeEnvironmentCheckUpdates');
  assert.equal(calls.length, 0);
  split = true;
  assert.equal(await prepareManualUpdate(local, submit), '#knowledgeEnvironmentRecheck');
  assert.equal(await prepareManualUpdate(local, submit), '#knowledgeEnvironmentRecheck');
  assert.deepEqual(calls, [['#knowledgeEnvironmentAutoCheck', '/api/knowledge/environment/updates/settings', 200, 'PUT']]);
  checked = true;
  await assert.rejects(prepareManualUpdate(local, async () => ({ settings: { autoUpdate: true } })), /not saved/u);
  await assert.rejects(prepareManualUpdate(local, async () => ({
    settings: { autoUpdate: false }, job: { status: 'running' }
  })), /already started/u);
});

test('new libraries have no usage history, but loading or error is not an empty result', () => {
  checkUsageMetric('not_recorded', '—');
  checkUsageMetric('ready', '1,200');
  checkUsageMetric('partial', '0');
  for (const state of ['loading', 'error', 'ready', 'partial']) {
    assert.throws(() => checkUsageMetric(state, '—'));
  }
});

const linux = { baseUrl: 'http://127.0.0.1:59165/', deployment: 'linux', root: '/sandbox/a/library',
  otherRoot: '/sandbox/b/library', cliVersion: '0.26.32', mcpVersion: '0.4.9', playwright: __dirname };
const ssh = { ...linux, root: 'Y:/a/library', otherRoot: 'Y:/b/library', deployment: 'windows-ssh',
  remoteRoot: linux.root, otherRemoteRoot: linux.otherRoot };
const installed = ['0.26.30', '0.4.7'];
const expected = [linux.cliVersion, linux.mcpVersion];
const offer = { executionLabel: 'SSH · lab', currentVersion: installed[0], currentMcpVersion: installed[1],
  status: 'available', targetVersion: expected[0], targetMcpVersion: expected[1], checkId: 'test' };

test('manual stages require a loopback host and the correct per-stage inputs', () => {
  assert.equal(configuration('verify', linux).baseUrl, 'http://127.0.0.1:59165');
  assert.equal(configuration('cold', linux).hubBinding, true);
  assert.equal(configuration('rebind', { ...ssh, hubBinding: false }).hubBinding, false);
  assert.throws(() => configuration('verify', { ...ssh, hubBinding: 'false' }));
  assert.deepEqual(configuration('update', { ...ssh, previousCliVersion: installed[0],
    previousMcpVersion: installed[1] }).previous, installed);
  assert.throws(() => configuration('update', ssh));
  assert.throws(() => configuration('cold', { ...ssh, remoteRoot: undefined }));
  assert.throws(() => configuration('rebind', { ...linux, otherRoot: '/sandbox/a/library/' }));
  assert.throws(() => configuration('rebind', { ...ssh, otherRemoteRoot: linux.root }));
  for (const baseUrl of ['http://team-host:80', 'http://user:pass@localhost:8910', 'http://localhost:7777/user']) {
    assert.throws(() => configuration('cold', { ...linux, baseUrl }));
  }
});

test('project hosts require the actual workspace and distinguish a legacy upgrade', () => {
  const config = { ...linux, projectBinding:true, workspacePath:'/sandbox/project',
    previousCliVersion:installed[0], previousMcpVersion:installed[1] };
  assert.equal(configuration('cold', config).hubBinding, false);
  for (const patch of [{workspacePath:undefined}, {workspacePath:'/'}, {workspacePath:'relative'},
    {hubBinding:true}, {projectBinding:'true'}]) assert.throws(() => configuration('cold', {...config,...patch}));
  for (const stage of ['recover-saved','update']) {
    assert.throws(() => configuration(stage, config));
    for (const previousProjectBinding of [true,false]) {
      assert.equal(configuration(stage, {...config,previousProjectBinding}).previousProjectBinding, previousProjectBinding);
    }
  }
  assert.notEqual(workspaceKey('/src/Wifi',false), workspaceKey('/src/wifi',false));
  assert.equal(workspaceKey('Z:/src/Wifi/',true),workspaceKey('z:\\src\\wifi',true));
  assert.throws(() => workspaceKey('C:folder', true));
});

test('two projects sharing a root must keep distinct project and main revision headers', () => {
  const config = { deployment:'linux', workspacePath:'/work/p' };
  const p = {id:'p',workspacePath:'/work/p',mainId:'x',candidates:[{id:'x'}],mainRevision:'one'};
  const r = {...p,id:'r',workspacePath:'/work/r',mainRevision:'two'};
  const list = {projects:[r,p]};
  assert.equal(findProject(list, config),p);
  assert.throws(() => findProject(list, {...config,workspacePath:'/work/P'}));
  assert.throws(() => findProject({projects:[p,p]},config));
  assert.deepEqual(scopeHeaders(p),{'X-OpenFlow-Project':'p','X-OpenFlow-Library':'x','X-OpenFlow-Main-Revision':'one'});
  assert.notDeepEqual(scopeHeaders(r),scopeHeaders(p));
  assert.throws(() => scopeHeaders({...p,mainId:'removed'}));
  assert.throws(() => scopeHeaders({...p,mainId:null}));
});

test('project recovery is a single saved-library update even on the first project visit', () => {
  const saved = { reloads:0, setup:0, checks:0, candidate:0, saved:1 };
  for (const stage of ['recover-saved','recover-fresh']) {
    checkRecoveryRequests(stage,saved,true);
    for (const key of Object.keys(saved)) {
      assert.throws(() => checkRecoveryRequests(stage,{...saved,[key]:saved[key]+1},true));
    }
    assert.throws(() => checkRecoveryRequests(stage,{...saved,saved:0,candidate:1,checks:2},true));
  }
});

test('update timing separates the server interval and the user-visible end, without comparing absolute clocks', () => {
  const job={startedAt:'2026-12-01T00:00:00.000Z',completedAt:'2026-12-01T00:00:05.507Z'};
  assert.deepEqual(measureUpdate(job,6810),{jobMs:5507,readyMs:6810});
  for (const elapsed of [NaN,Infinity,-1,153]) assert.throws(() => measureUpdate(job,elapsed));
  assert.throws(() => measureUpdate({...job,completedAt:undefined},7000));
  assert.throws(() => measureUpdate({...job,completedAt:'2026-11-28T00:00:00Z'},7000));
});

test('Hub registration alone cannot prove the selected project can read its own library', async () => {
  const current={id:'X',tag:'"ETag-X"',mode:'local',execution:'/a/library'};
  const server={name:'openflow-knowledge',bindingPlaceholder:true,status:'not_configured',runtimeEligible:false};
  const data={contract:'knowledge/1',root_id:'X',binding_tag:current.tag,knowledge_root:current.execution};
  const read = (config, result, state='项目未选择', count='0 个') => checkHubRead(async route => route==='/api/mcp/status'
    ? {enabled:true,servers:[config]} : {status:'ok',data:result},current,state,count,true);
  await read(server,data);
  const scoped = {...server, name:'knowledge-mcp', bindingScope:'project'};
  const label = '— 按项目启用 · 打开知识库查看各项目的绑定和环境';
  assert.equal((await read(scoped, data, label, null)).bindingScope, 'project');
  await assert.rejects(read(scoped, data, '待配置', null));
  await assert.rejects(read(scoped, data, label, '0 个'));
  await assert.rejects(read(scoped, {...data,root_id:'Y'}, label, null));
  await assert.rejects(read({...server,status:'disabled'},data));
  for (const patch of [{root_id:'Y'},{binding_tag:'"other"'},{knowledge_root:'/b/library'}]) {
    await assert.rejects(read(server,{...data,...patch}));
  }
});

test('same library name on a different execution endpoint does not qualify as a successful bind', () => {
  const { a, b } = configuration('rebind', ssh);
  const unc = '\\\\test-host\\test-share\\a\\library';
  const remote = { mode: 'ssh_mcp', knowledgeRoot: linux.root };
  checkDestination(a, unc, remote);
  checkDestination(a, 'y:\\A\\library\\', remote);
  checkDestination(configuration('cold', linux).a, linux.root, { mode: 'local', knowledgeRoot: linux.root });
  assert.throws(() => checkDestination(b, unc, remote));
  assert.throws(() => checkDestination(a, unc, { ...remote, mode: 'local' }));
  assert.throws(() => checkDestination(a, unc, { ...remote, knowledgeRoot: '/real/a/library' }));
  assert.throws(() => checkDestination(a, '\\\\test-host\\test-share\\ab\\library', remote));
  assert.throws(() => checkDestination({ ...a, canonical: '\\\\other\\share\\a\\library' }, unc, remote));
});

test('both recovery paths start with an exact CLI version and no managed MCP, even when CLI is current', () => {
  for (const stage of ['recover-saved', 'recover-fresh']) {
    assert.throws(() => configuration(stage, ssh), /installed CLI/u);
    for (const previousCliVersion of ['0.26.22', expected[0]]) {
      for (const source of [ssh, linux]) {
        const config = configuration(stage, { ...source, previousCliVersion, previousMcpVersion: installed[1] });
        assert.deepEqual(config.recovery, [previousCliVersion, null]);
        assert.equal(config.previous, false);
        const { checkId, ...offerFields } = offer;
        const update = { ...offerFields, currentVersion: previousCliVersion, currentMcpVersion: null,
          executionLabel: source === ssh ? offer.executionLabel : '本机 · 当前账户' };
        if (stage === 'recover-saved') {
          assert.ok(checkOffer({ ...update, checkId }, config.recovery, expected, config.a.mode));
          assert.throws(() => checkOffer(update, config.recovery, expected, config.a.mode));
          continue;
        }
        const check = { status: 'needs_setup', execution: source === ssh ? 'ssh' : 'local',
          knowledgeRoot: source.root, remoteRoot: source.remoteRoot, update, checkId };
        checkRecoveryPlan(check, config);
        for (const patch of [{ checkId: undefined }, { status: 'ready' }, { execution: 'unknown' },
          { knowledgeRoot: source.otherRoot }, { remoteRoot: linux.otherRoot }, { update: undefined },
          { update: { ...update, currentMcpVersion: installed[1] } }, { update: { ...update, blockedReason: 'busy' } },
          { update: { ...update, targetMcpVersion: '1.2.3' } }]) {
          assert.throws(() => checkRecoveryPlan({ ...check, ...patch }, config));
        }
      }
    }
  }
});

test('recovery rejects page reloads, setup sessions, skipped automatic rechecks and duplicate updates', () => {
  const saved = { saved: 1, candidate: 0, checks: 0, reloads: 0, setup: 0 };
  const fresh = { ...saved, saved: 0, candidate: 1, checks: 2 };
  for (const [stage, expected] of [['recover-saved', saved], ['recover-fresh', fresh]]) {
    checkRecoveryRequests(stage, expected);
    for (const [key, count] of Object.entries(expected)) {
      assert.throws(() => checkRecoveryRequests(stage, { ...expected, [key]: count + 1 }));
      if (count > 0) assert.throws(() => checkRecoveryRequests(stage, { ...expected, [key]: count - 1 }));
    }
  }
});

test('Hub without rebinding needs a live read of the selected Linux root even before its first probe', async () => {
  const pending = '● 已绑定 · 待检查', ready = '✓ 已就绪 · 会话按需启用', legacy = '✓ 已绑定 · 会话按需启用';
  for (const config of [linux, ssh]) {
    const current = { ...configuration('rebind', config).b, id: 'root-b', tag: '"binding-b"' };
    const server = { name: 'knowledge-mcp', executionMode: current.mode, status: 'configured',
      configured: true, runtimeEligible: true, available: false };
    const data = { contract: 'knowledge/1', root_id: current.id, binding_tag: current.tag, knowledge_root: linux.otherRoot };
    const request = (entry = server, context = data) => async (route, headers) => {
      if (route === '/api/mcp/status') return { enabled: true, servers: [entry] };
      assert.equal(route, '/api/knowledge/read-context');
      assert.deepEqual(headers, { 'If-Match': current.tag });
      return { status: 'ok', data: context };
    };
    const placeholder = { ...server, name: 'openflow-knowledge', bindingPlaceholder: true };
    for (const [entry, state, count] of [[server, pending, '0 个'], [placeholder, legacy, '0 个'],
      [{ ...server, probe: { status: 'success' } }, ready, '2 个']]) {
      const proof = await checkHubRead(request(entry), current, state, count);
      assert.equal(proof.readContextRootId, current.id);
      assert.equal(proof.executionMode, current.mode);
    }
    for (const patch of [{ binding_tag: '"old"' }, { root_id: 'root-a' }, { knowledge_root: linux.root }, { contract: null }]) {
      await assert.rejects(checkHubRead(request(server, { ...data, ...patch }), current, pending, '0 个'));
    }
    for (const patch of [{ executionMode: 'unknown' }, { runtimeEligible: false }, { status: 'disabled' },
      { configured: false }, { probe: { status: 'failed' } }]) {
      await assert.rejects(checkHubRead(request({ ...server, ...patch }), current, pending, '0 个'));
    }
    await assert.rejects(checkHubRead(request(), { ...current, tag: null }, pending, '0 个'), /ETag/u);
    await assert.rejects(checkHubRead(request(), current, ready, '0 个'));
    for (const state of [legacy, '✕ 检查失败 · timeout', '未就绪', '已关闭']) {
      await assert.rejects(checkHubRead(request(), current, state, '2 个'));
    }
  }
});

test('allow checked paired or single-component upgrades, no install when already current', () => {
  assert.equal(checkOffer(offer, installed, expected, 'ssh_mcp'), true);
  assert.equal(checkOffer({ ...offer, targetVersion: installed[0] }, installed, [installed[0], expected[1]], 'ssh_mcp'), true);
  assert.equal(checkOffer({ ...offer, targetMcpVersion: undefined }, installed, [expected[0], installed[1]], 'ssh_mcp'), true);
  const current = { status: 'current', currentVersion: expected[0], currentMcpVersion: expected[1], executionLabel: '本机 · 当前账户' };
  assert.equal(checkOffer(current, expected, expected, 'local'), false);
  for (const conflict of [{ executionLabel: '本机' }, { blockedReason: 'busy' }, { checkId: null },
    { currentMcpVersion: null }, { status: 'current' }, { targetVersion: '0.26.33' }, { targetMcpVersion: '0.4.12' }]) {
    assert.throws(() => checkOffer({ ...offer, ...conflict }, installed, expected, 'ssh_mcp'));
  }
});

test('setup receipt requires a successful invocation, Skill read and installer call on the chosen endpoint', () => {
  const calls = [{ id: 'i1', status: 'succeeded' }];
  const read = { type: 'tool', status: 'success', toolName: 'Command', toolParams: { command: 'cat hs-knowledge-setup/SKILL.md' } };
  const run = { type: 'tool', status: 'success', toolName: 'ssh-mcp-server/ssh_exec',
    toolParams: { command: 'node skills/hs-knowledge-setup/scripts/setup.cjs install --with-mcp' } };
  const trace = [{ blocks: [{ children: [read, run] }] }];
  const proof = setupProof(calls, trace, 'ssh_mcp');
  assert.throws(() => setupProof(calls, trace, 'local'));
  assert.equal(proof.tools.length, 2);
  assert.ok(!JSON.stringify(proof).includes('--with-mcp'));
  assert.throws(() => setupProof([], trace, 'ssh_mcp'));
  assert.throws(() => setupProof([{ status: 'failed' }], trace, 'ssh_mcp'));
  assert.throws(() => setupProof(calls, [{ blocks: [run] }], 'ssh_mcp'));
  assert.throws(() => setupProof(calls, [{ blocks: [read, { ...run, status: 'error' }] }], 'ssh_mcp'));
  const local = [{ contentBlocks: [read, { ...run, toolName: 'Command' }] }];
  assert.throws(() => setupProof(calls, local, 'ssh_mcp'));
  setupProof(calls, local, 'local');
});

test('a failed stage records bounded diagnostics and refuses to overwrite its evidence', async t => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'beta-browser-'));
  const output = path.join(base, 'stage'), file = path.join(base, 'config.json');
  t.after(() => {
    fs.unlinkSync(path.join(output, 'browser.json'));
    fs.unlinkSync(file);
    fs.rmdirSync(output);
    fs.rmdirSync(base);
  });
  fs.writeFileSync(file, JSON.stringify(linux));
  await assert.rejects(main(['update', file, output]));
  const evidence = fs.readFileSync(path.join(output, 'browser.json'), 'utf8');
  assert.equal(JSON.parse(evidence).status, 'FAIL');
  await assert.rejects(main(['cold', file, output]), { code: 'EEXIST' });
  assert.equal(fs.readFileSync(path.join(output, 'browser.json'), 'utf8'), evidence);
});
