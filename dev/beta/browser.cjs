'use strict';

// node dev/beta/browser.cjs cold|update|rebind|verify|recover-saved|recover-fresh CONFIG.json NEW_EVIDENCE_DIR
// The runner owns the isolated host, test registry and test data. All mutations
// below are browser clicks. There is no API shortcut to install or bind.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');
const { allInvocations, allMessages } = require('../acceptance/openflow.cjs');
const { workspaceKey, projectDriver } = require('./projects.cjs');

const binding = '/api/knowledge/binding';
const environment = '/api/knowledge/environment';
const updates = environment + '/updates';
const hub = '.skill-hub-detail-pane:visible';
const hubRow = '.skill-hub-row:is([data-mcp-server-id="knowledge-mcp"],[data-mcp-server-id="openflow-knowledge"]) .skill-hub-row-select';
const stages = ['cold', 'update', 'rebind', 'verify', 'recover-saved', 'recover-fresh'];

function configuration(stage, config) {
  assert.ok(stages.includes(stage), 'Expected ' + stages.join(', '));
  const url = new URL(config.baseUrl);
  assert.ok(['http:', 'https:'].includes(url.protocol) && ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
    && url.href === url.origin + '/' && url.port, 'Use the isolated loopback host or loopback proxy with an explicit port');
  assert.ok(['linux', 'windows-ssh'].includes(config.deployment), 'Unknown deployment');
  const ssh = config.deployment === 'windows-ssh';
  const projectBinding = config.projectBinding ?? false;
  const linkedLibraries = config.linkedLibraries ?? false;
  assert.equal(typeof linkedLibraries, 'boolean');
  assert.ok(!linkedLibraries || projectBinding, 'Linked libraries require a project host');
  assert.equal(typeof projectBinding, 'boolean');
  if (projectBinding) {
    workspaceKey(config.workspacePath, ssh);
    if (['update', 'recover-saved'].includes(stage)) assert.equal(typeof config.previousProjectBinding, 'boolean');
    assert.notEqual(config.hubBinding, true, 'A project library is managed on the Knowledge page');
  }
  assert.ok(config.hubBinding === undefined || typeof config.hubBinding === 'boolean', 'hubBinding must be a boolean');
  const pair = (cli, mcp) => {
    for (const version of [cli, mcp]) assert.match(version, /^\d+\.\d+\.\d+$/u, 'Expected paired npm versions');
    return [cli, mcp];
  };
  function target(input, remote, canonical) {
    const api = ssh ? path.win32 : path.posix;
    assert.ok(typeof input === 'string' && api.isAbsolute(input) && !/[\0\r\n]/u.test(input), 'Expected absolute library path');
    if (ssh) assert.match(input, /^(?:[a-z]:[\\/]|[\\/]{2}[^\\/]+[\\/][^\\/]+)/iu, 'Expected mapped or UNC path');
    const execution = ssh ? remote : input;
    assert.ok(typeof execution === 'string' && execution.startsWith('/') && !/[\0\r\n]/u.test(execution),
      'Expected absolute Linux root (remoteRoot and otherRemoteRoot for windows-ssh)');
    if (canonical) assert.ok(ssh && api.isAbsolute(canonical), 'Invalid canonical Windows root');
    return { input, canonical, execution: normalized(execution), mode: ssh ? 'ssh_mcp' : 'local' };
  }
  const a = target(config.root, config.remoteRoot, config.canonicalRoot);
  const b = stage === 'rebind' && target(config.otherRoot, config.otherRemoteRoot, config.otherCanonicalRoot);
  if (b) {
    assert.notEqual(a.execution, b.execution, 'Rebind requires two different Linux roots');
    assert.notEqual(normalized(a.input, ssh), normalized(b.input, ssh), 'Rebind requires two different host paths');
  }
  const timeoutMs = config.timeoutMs ?? 1200000;
  assert.ok(Number.isSafeInteger(timeoutMs) && timeoutMs > 0 && timeoutMs <= 2147483647, 'Invalid timeoutMs');
  assert.ok(path.isAbsolute(config.playwright), 'playwright must be an absolute local module path');
  if (config.executablePath) assert.ok(path.isAbsolute(config.executablePath), 'Expected absolute Chromium executable path');
  const recovery = stage.startsWith('recover-');
  if (recovery) assert.match(config.previousCliVersion, /^\d+\.\d+\.\d+$/u, 'Specify the installed CLI before recovery');
  return { stage, baseUrl: url.origin, a, b, hubBinding: !projectBinding && config.hubBinding !== false,
    projectBinding, linkedLibraries, workspacePath: config.workspacePath, previousProjectBinding: config.previousProjectBinding,
    deployment: config.deployment, pair: pair(config.cliVersion, config.mcpVersion),
    recovery: recovery && [config.previousCliVersion, null],
    previous: stage === 'update' && pair(config.previousCliVersion, config.previousMcpVersion),
    playwright: config.playwright, executablePath: config.executablePath, timeoutMs };
}

function normalized(value, windows = false) {
  const api = windows ? path.win32 : path.posix;
  const result = api.normalize(value).replace(/[\\/]$/u, '');
  assert.ok(result && result !== api.parse(value).root.replace(/[\\/]$/u, ''), 'A drive or filesystem root is not a test library');
  return windows ? result.toLowerCase() : result;
}

// Windows may persist a mapped path as UNC. Check the full Linux destination
// as well as the host path, then require the exact saved path in both UIs.
function checkDestination(target, saved, execution) {
  assert.equal(execution.mode, target.mode);
  assert.equal(normalized(execution.knowledgeRoot), target.execution);
  checkSavedRoot(target, saved);
}

function checkSavedRoot(target, saved) {
  const windows = target.mode === 'ssh_mcp';
  const actual = normalized(saved, windows);
  const expected = normalized(target.canonical || target.input, windows);
  if (windows && !target.canonical && /^[a-z]:\\/u.test(expected) && actual.startsWith('\\\\')) {
    assert.ok(actual.endsWith(expected.slice(2)), 'UNC path does not match mapped directory');
  } else assert.equal(actual, expected);
}

function checkOffer(update, current, desired, mode) {
  assert.deepEqual([update.currentVersion, update.currentMcpVersion], current, 'Unexpected installed pair');
  assert.match(update.executionLabel, mode === 'ssh_mcp' ? /^SSH\b/u : /^本机/u);
  const changed = current.some((version, i) => desired[i] !== version);
  assert.equal(update.status, changed ? 'available' : 'current', 'Unexpected update status');
  if (changed) {
    assert.ok(update.checkId && !update.blockedReason, 'Update is not authorized or still blocked');
    assert.deepEqual([update.targetVersion || current[0], update.targetMcpVersion || current[1]], desired,
      'Refusing to click update for a different pair');
  }
  return changed;
}

const versionText = ([cli, mcp]) => 'CLI ' + cli + ' · MCP ' + (mcp ?? '未安装');

// Weekly upgrade cases must keep the actual approval in the browser. Older hosts
// use this same checkbox for discovery only, which must be left enabled.
async function prepareManualUpdate(local, submit) {
  const split = Boolean(await local('#knowledgeEnvironmentMcpCurrent').count());
  if (split) {
    const toggle = '#knowledgeEnvironmentAutoCheck';
    await local(toggle + ':enabled').waitFor({ state: 'visible' });
    if (await local(toggle).isChecked()) {
      const result = await submit(toggle, updates + '/settings', 200, 'PUT');
      assert.equal(result.settings?.autoUpdate, false, 'Manual approval mode was not saved');
      assert.notEqual(result.job?.status, 'running', 'An update already started before the manual approval case');
      await local(toggle + ':enabled:not(:checked)').waitFor({ state: 'visible' });
    }
  }
  return split ? '#knowledgeEnvironmentRecheck' : '#knowledgeEnvironmentCheckUpdates';
}

function checkRecoveryPlan(check, config) {
  const { a, pair, recovery } = config;
  assert.equal(check.status, 'needs_setup');
  assert.equal(check.execution, a.mode === 'ssh_mcp' ? 'ssh' : 'local');
  checkDestination(a, check.knowledgeRoot, { mode: check.remoteRoot ? 'ssh_mcp' : 'local',
    knowledgeRoot: check.remoteRoot || check.knowledgeRoot });
  // Candidate update approval belongs to the binding check, not a saved library.
  assert.ok(checkOffer({ ...check.update, checkId: check.checkId }, recovery, pair, a.mode));
}

function checkRecoveryRequests(stage, requests, projectBinding = false) {
  const fresh = stage === 'recover-fresh' && !projectBinding;
  assert.deepEqual(requests, { reloads: 0, setup: 0, checks: fresh ? 2 : 0, candidate: fresh ? 1 : 0, saved: fresh ? 0 : 1 },
    'Expected one direct update without reload, setup session or manual rebind');
}

function checkUsageMetric(state, text) {
  if (state === 'not_recorded') assert.equal(text, '—');
  else {
    assert.ok(['ready', 'partial'].includes(state), 'Usage summary unavailable');
    assert.match(text, /^\d[\d,]*$/u, 'Invalid search metric');
  }
}

// Older Hub versions can show zero tools until the on-demand server is probed.
// Require a live MCP read against the checked binding, including after A → B.
async function checkHubRead(get, current, state, count, projectBinding = false) {
  const status = await get('/api/mcp/status');
  const server = status.servers.find(item => item.name === 'knowledge-mcp' || item.name === 'openflow-knowledge');
  // Hub has no active project. Only the scoped live read can prove its library.
  assert.ok(status.enabled && server && server.enabled !== false && server.status !== 'disabled',
    'Knowledge MCP is not registered or enabled');
  if (projectBinding && server.bindingScope === 'project') {
    assert.match(state, /按项目启用/u);
    assert.doesNotMatch(state, /待配置|未配置|连接失败/u);
    assert.equal(count, null, 'Global Hub must not show a tool count for a project binding');
  } else if (!projectBinding) {
    assert.ok(server.configured && server.runtimeEligible
      && ['configured', 'running'].includes(server.status), 'Knowledge MCP is not available to the runtime');
    assert.equal(server.executionMode, current.mode);
    assert.notEqual(server.probe?.status, 'failed', 'Knowledge MCP probe failed');
    const label = state.replace(/^[✓●]\s*/u, '');
    if (server.bindingPlaceholder) assert.match(label, /^已绑定(?: · 会话按需启用)?$/u);
    else if (label !== '已绑定 · 待检查') {
      assert.match(label, /^(?:已就绪(?: · 会话按需启用)?|运行中(?: · 已发现 \d+ 个工具)?)$/u);
      assert.match(count, /^[1-9]\d* 个$/u);
    }
  }
  assert.ok(current.tag, 'Missing binding ETag');
  const result = await get('/api/knowledge/read-context', { 'If-Match': current.tag });
  assert.equal(result.status, 'ok');
  assert.equal(result.data.contract, 'knowledge/1');
  assert.equal(result.data.binding_tag, current.tag);
  assert.equal(result.data.root_id, current.id);
  assert.equal(result.data.knowledge_root, current.execution);
  return { server: server.name, bindingScope: server.bindingScope, state, count,
    executionMode: current.mode, readContextRootId: result.data.root_id };
}

function setupProof(invocations, messages, mode) {
  assert.ok(invocations.length && invocations.every(row => row.status === 'succeeded'), 'Setup did not finish successfully');
  const tools = [];
  function collect(blocks) {
    for (const block of blocks || []) {
      if (block.type === 'tool' || block.toolName) {
        const input = JSON.stringify(block.toolParams || block.arguments || {});
        tools.push({ name: block.toolName || block.name, status: block.status,
          skill: /hs-knowledge-setup[\\/]+SKILL\.md/iu.test(input),
          install: /setup\.cjs\b.*?\binstall\b/isu.test(input) });
      }
      collect(block.children);
      collect(block.blocks);
    }
  }
  for (const message of messages) collect(message.contentBlocks || message.blocks);
  const successful = tools.filter(tool => tool.status === 'success');
  assert.ok(successful.some(tool => tool.skill), 'No successful setup Skill read');
  const installs = successful.filter(tool => tool.install);
  assert.ok(installs.length && installs.every(tool => /ssh_exec/iu.test(tool.name) === (mode === 'ssh_mcp')),
    'No successful installer command on expected execution side');
  return { invocations: invocations.map(({ id, status, startedAt, finishedAt }) => ({ id, status, startedAt, finishedAt })), tools };
}

async function exercise(page, config, report, dir, save) {
  const { baseUrl, stage, pair, a, b } = config;
  const local = selector => page.locator(selector);
  const click = selector => local(selector).click();
  const visible = selector => local(selector).waitFor({ state: 'visible' });
  const note = (event, detail = {}) => {
    report.steps.push({ event, at: new Date().toISOString(), ...detail });
    save();
  };
  const shot = name => page.screenshot({ path: path.join(dir, name + '.png') });
  let project;
  const get = async (route, headers) => {
    if (project && route.startsWith('/api/knowledge/') && route !== '/api/knowledge/projects') {
      headers = { ...project.headers(), ...headers };
    }
    const response = await page.request.get(baseUrl + route, { maxRedirects: 0, headers });
    assert.equal(response.status(), 200, 'GET ' + route + ': ' + response.status());
    const data = await response.json();
    if (route === binding) data.etag = response.headers().etag;
    return data;
  };
  const submit = async (selector, route, status = 200, method = 'POST') => {
    const begin = Date.now();
    const [response] = await Promise.all([page.waitForResponse(r =>
      r.url() === baseUrl + route && r.request().method() === method), click(selector)]);
    const payload = await response.json();
    note('submit', { route, http: response.status(), status: payload.status, code: payload.code,
      diagnostics: payload.diagnostics?.map(d => d.code), elapsedMs: Date.now() - begin });
    assert.equal(response.status(), status, method + ' ' + route + ': ' + response.status());
    return payload;
  };
  const pageNav = '.app-nav-button[data-app-view="knowledge"]';
  if (config.projectBinding) project = projectDriver({ page, config, get, submit, shot, checkSavedRoot });
  async function navigate(where) {
    if (where === 'hub') {
      if (!await local(hubRow + '[aria-pressed="true"]').isVisible()) {
        await click('#hubNavBtn');
        await click('#mcpHubBtn');
        await click(hubRow);
        await visible(hubRow + '[aria-pressed="true"]');
      }
    } else {
      if (!await local('#knowledgeWorkspace').isVisible()) await click(pageNav);
      await visible('#knowledgeWorkspace');
      // Entering a project hides the home-page switch. Its back button is
      // the navigation landmark there, including when tools are missing.
      if (project) await local('#knowledgeWorkspaceEnabled:enabled:visible, #knowledgeProjectsBack:visible').first().waitFor();
      else await visible('#knowledgeWorkspaceEnabled:enabled');
    }
  }

  async function checkedBinding(target) {
    const data = await get(binding);
    assert.equal(data.status, 'ready', 'Binding unavailable: ' + (data.code || data.status));
    const saved = data.binding.knowledgeRoot;
    checkDestination(target, saved, data.execution);
    assert.ok(data.rootId, 'Missing root identity');
    note('binding', { saved, rootId: data.rootId, execution: data.execution.knowledgeRoot, mode: data.execution.mode });
    return { saved, id: data.rootId, tag: data.etag, execution: target.execution, mode: target.mode };
  }

  async function checkWorkspace(current) {
    await visible('#knowledgeLayout');
    await local('#knowledgeBindingIdentity').filter({ hasText: current.saved }).waitFor();
    const identity = await local('#knowledgeBindingIdentity').innerText();
    assert.ok(identity === current.saved || identity.startsWith(current.saved + ' · '), 'Knowledge page shows a stale binding');
  }

  async function checkBoth(current, label) {
    await navigate('page');
    if (project && !await local('#knowledgeProjectsBack').isVisible()) {
      await project.home();
      await project.open({ ...a, input: current.saved, canonical: undefined });
    }
    await checkWorkspace(current);
    await shot(label + '-page');
    await navigate('hub');
    if (!config.hubBinding) {
      // Baselines without Hub rebinding expose a connection state only.
      const detail = local(hub + ' .mcp-hub-connection-value').first();
      await detail.filter({ hasNotText: /正在检查/u }).waitFor();
      assert.equal(await local(hub + ' [data-mcp-bind-knowledge]').count(), 0, 'Source has Hub binding, check hubBinding');
      const counter = local(hub + ' .mcp-hub-frame-count:visible');
      const count = await counter.count() ? await counter.first().innerText() : null;
      const proof = await checkHubRead(get, current, (await detail.innerText()).trim(), count, config.projectBinding);
      // A previous project host may still expose the legacy, global status.
      if (project && stage === 'verify') {
        assert.equal(proof.bindingScope, 'project', 'Missing project-scoped Knowledge MCP in the candidate Hub');
        await visible(hub + ' [data-mcp-open-knowledge]');
      }
      note('hub-availability', { label, ...proof });
      await shot(label + '-hub');
      return;
    }
    await visible(hub + ' [data-mcp-bind-knowledge]');
    const details = local(hub + ' .mcp-hub-metadata');
    const directory = details.locator('.skill-hub-ref-line').filter({ hasText: '知识库目录' }).locator('.mcp-hub-source');
    await directory.filter({ hasText: current.saved }).waitFor();
    assert.equal(await directory.innerText(), current.saved);
    assert.match(await details.locator('.mcp-hub-execution-mode').innerText(), a.mode === 'ssh_mcp' ? /SSH MCP/u : /宿主本地/u);
    note('both-views', { label, directory: current.saved });
    await shot(label + '-hub');
  }

  async function select(target, where, label) {
    await navigate(where);
    if (where === 'hub') await click(hub + ' [data-mcp-bind-knowledge]');
    else if (stage !== 'cold' && stage !== 'recover-fresh') await click('#knowledgeChangeBinding');
    await local('#knowledgeProjectRoot').fill(target.input);
    await shot(label + '-confirm');
    return submit('#knowledgeConfirmBinding', binding + '/check');
  }

  async function cold() {
    const existing = await get(binding + '/configuration');
    assert.equal(existing.status, project ? 'configured' : 'unconfigured');
    let check;
    if (project) {
      checkSavedRoot(a, existing.binding.knowledgeRoot);
      // Opening the panel can prepare the repair automatically. Never click
      // Start until the returned plan and its execution target were verified.
      const planned = page.waitForResponse(r => r.url() === baseUrl + binding + '/repair'
        && r.request().method() === 'POST');
      const [response] = await Promise.all([planned, (async () => {
        await click('#knowledgeEnvironmentOpen');
        await visible('#knowledgeEnvironment[open]');
        await visible('#knowledgeEnvironmentRepair:enabled');
        const action = local('#knowledgeEnvironmentRepair');
        if ((await action.innerText()).includes('在会话中修复')) await action.click();
      })()]);
      assert.equal(response.status(), 200);
      check = await response.json();
    } else check = await select(a, 'page', 'cold');
    assert.equal(check.status, 'needs_setup');
    assert.ok(check.planned?.includes('install_cli') && check.planned.includes('install_mcp'), 'Not a cold installation');
    assert.equal(check.execution, a.mode === 'ssh_mcp' ? 'ssh' : 'local');
    assert.ok(check.repairable && check.checkId, 'Setup plan cannot be installed');
    checkDestination(a, check.knowledgeRoot, { mode: check.remoteRoot ? 'ssh_mcp' : 'local',
      knowledgeRoot: check.remoteRoot || check.knowledgeRoot });
    await visible(project ? '#knowledgeEnvironmentRepair:enabled' : '#knowledgeBindingSetup[open]');
    await shot('cold-missing');
    if (project) assert.equal((await local('#knowledgeEnvironmentRepair').innerText()).trim(), '开始修复');
    const job = await submit(project ? '#knowledgeEnvironmentRepair:enabled' : '#knowledgeBindingSetupStart', binding + '/setup', 202);
    assert.ok(job.setupId && job.conversationId && job.status === 'running');
    assert.equal(job.setupId, check.checkId, 'Setup job does not belong to the checked directory');
    const id = job.conversationId;
    assert.match(id, /^[\w-]+$/u);
    report.conversationId = id;
    report.setupId = job.setupId;
    note('setup-start', { planned: check.planned });
    const route = binding + '/setup/' + encodeURIComponent(job.setupId);
    for (;;) {
      const task = await get(route);
      assert.equal(task.setupId, job.setupId);
      assert.equal(task.conversationId, id);
      if (task.status === 'ready') break;
      assert.equal(task.status, 'running', 'Setup failed: ' + (task.code || task.status));
      const asks = (await get('/api/conversations/' + id + '/openflow-ask-user')).requests;
      assert.ok(!asks?.some(r => r.status === 'pending'), 'Setup waiting for user input, inspect the isolated conversation');
      await delay(2500);
    }
    const [invocations, messages] = await Promise.all([allInvocations({ config }, id), allMessages({ config }, id)]);
    note('setup-ready', setupProof(invocations, messages.messages, a.mode));
    await shot('cold-finished');
    await navigate('page');
    if (project) {
      await project.home();
      await project.open(a);
    }
  }

  async function rebind(initial) {
    const back = config.hubBinding ? 'hub' : 'page';
    const visits = project && [project.visit(initial.id)];
    for (const [where, target, label] of [['page', b, 'a-b'], [back, a, 'b-a'], ['page', a, 'a-a']]) {
      note('rebind', { where, label });
      if (project) {
        await navigate('page');
        await project.switchTo(target, label);
      } else {
        const result = await select(target, where, label);
        assert.equal(result.status, 'ready');
        assert.equal(result.binding?.status, 'ready');
      }
      if (where === 'hub') await local('#knowledgeHubBinding').waitFor({ state: 'hidden' });
      const current = await checkedBinding(target);
      if (project) visits.push(project.visit(current.id));
      if (target === a) assert.equal(current.id, initial.id);
      else assert.notEqual(current.id, initial.id, 'Library B reused the original root identity');
      await checkBoth(current, label);
    }
    if (project) report.projectProof = { ...project.proof(initial.id), visits };
  }

  let updateCheck;
  async function verifyDisplayedPair(column, pair) {
    const cli = await local('#knowledgeEnvironmentUpdate' + column).innerText();
    if (updateCheck === '#knowledgeEnvironmentRecheck') {
      const mcp = await local('#knowledgeEnvironmentMcp' + column).innerText();
      assert.deepEqual([cli, mcp], [pair[0], pair[1] ?? '未安装']);
    } else assert.equal(cli, versionText(pair));
  }

  async function inspectPair(current, target, checkedHealth = false) {
    // A saved library may already offer migration on opening the dialog.
    // Follow that offer directly, or use Check updates when automatic checks are off.
    await visible(updateCheck + ':enabled');
    const offered = current[1] === null && await local('#knowledgeEnvironmentUpdateCli:enabled').isVisible();
    // On the combined control, the health check already requested a fresh offer.
    const checked = checkedHealth && updateCheck === '#knowledgeEnvironmentRecheck';
    let { update } = offered || checked ? await get(updates) : await submit(updateCheck, updates + '/check', 202);
    while (update.status === 'checking' || (update.status === 'available' && update.blockedReason)) {
      await delay(1500);
      ({ update } = await get(updates));
    }
    note('versions', { status: update.status, cli: update.currentVersion, mcp: update.currentMcpVersion,
      targetCli: update.targetVersion, targetMcp: update.targetMcpVersion });
    const changed = checkOffer(update, current, target, a.mode);
    await visible(updateCheck + ':enabled');
    await verifyDisplayedPair('Current', current);
    if (changed) {
      await visible('#knowledgeEnvironmentUpdateCli:enabled');
      await verifyDisplayedPair('Target', target);
      await shot('update-offer');
    } else assert.equal(await local('#knowledgeEnvironmentUpdateCli').isVisible(), false);
    return changed;
  }

  async function updatePackages() {
    const started = performance.now();
    const { job } = await submit('#knowledgeEnvironmentUpdateCli', updates, 202);
    assert.ok(job.id && ['running', 'completed'].includes(job.status), 'Missing update job');
    report.jobId = job.id;
    // Observe the UI concurrently. A later forced recheck must not mask a
    // missing completion event. Use the host's own clock for job duration.
    const [current, readyMs] = await Promise.all([
      (async () => {
        let state = job;
        while (state.status === 'running') {
          if (report.steps.at(-1)?.phase !== state.phase) note('updating', {
            phase: state.phase, elapsedMs: Math.round(performance.now() - started)
          });
          await delay(1500);
          state = (await get(updates)).job;
          assert.equal(state?.id, job.id, 'Update job changed during polling');
        }
        assert.equal(state.status, 'completed', 'Update failed: ' + (state.error?.code || state.status));
        return state;
      })(),
      project && observeUpdate(local, config.timeoutMs).then(() => Math.round(performance.now() - started))
    ]);
    assert.equal(current.report?.status, 'ready');
    assert.deepEqual([current.report.toolkit_version, current.report.mcp_version], pair);
    if (project) {
      report.updateTiming = measureUpdate(current, readyMs);
      note('update-ready', report.updateTiming);
      await shot('update-ready');
    }
    if (!config.recovery || await local('#knowledgeEnvironment[open]').isVisible()) {
      await visible(updateCheck + ':enabled');
    }
    if (!config.recovery) await inspectPair(pair, pair);
  }

  async function openEnvironment() {
    await navigate('page');
    await click('#knowledgeEnvironmentOpen');
    await visible('#knowledgeEnvironment[open]');
    updateCheck = await prepareManualUpdate(local, submit);
    if (!await local('#knowledgeEnvironmentDetails').evaluate(el => el.open)) await click('#knowledgeEnvironmentDetails > summary');
  }

  async function recover() {
    // Metadata remains readable before the MCP can serve /binding or doctor.
    const existing = await get(binding + '/configuration');
    const saved = stage === 'recover-saved';
    assert.equal(existing.status, saved || project ? 'configured' : 'unconfigured');
    report.previous = { cli: config.recovery[0], mcp: null };
    if (saved || project) {
      checkSavedRoot(a, existing.binding.knowledgeRoot);
      await local('#knowledgeBindingFeedback:visible, #knowledgeViewStatus:visible, #knowledgeToolbarEnvironment[data-state=failed]:visible').first().waitFor();
      await shot('saved-unavailable');
      await openEnvironment();
      await inspectPair(config.recovery, pair);
      await updatePackages();
      if (await local('#knowledgeEnvironment[open]').isVisible()) await click('#knowledgeEnvironmentClose');
    } else {
      const check = await select(a, 'page', stage);
      checkRecoveryPlan(check, config);
      await visible('#knowledgeBindingSetup[open]');
      const versions = await local('#knowledgeBindingSetupTarget dd').allTextContents();
      assert.deepEqual(versions.slice(-2), [versionText(config.recovery), versionText(pair)]);
      assert.equal(await local('#knowledgeBindingSetupStart').innerText(), '更新');
      await shot('first-update-offer');
      const [recheck] = await Promise.all([
        page.waitForResponse(r => [baseUrl + binding + '/check', baseUrl + binding + '/repair'].includes(r.url())
          && r.request().method() === 'POST', { timeout: config.timeoutMs }),
        submit('#knowledgeBindingSetupStart', binding + '/update', 202).then(job => {
          assert.equal(job.setupId, check.checkId);
          assert.ok(job.status === 'running' && !job.conversationId);
          report.setupId = job.setupId;
          note('binding-update', { previous: report.previous });
        })
      ]);
      assert.equal(recheck.url(), baseUrl + binding + '/check', 'Automatic binding fell back to repair');
      assert.equal(recheck.status(), 200);
      const result = await recheck.json();
      assert.equal(result.status, 'ready');
      assert.equal(result.binding.status, 'ready');
      note('automatic-binding-check', { status: result.status });
    }
    // Observe the real page before triggering any recheck. A manual refresh used
    // to mask an old error and leave the user stuck on the directory form.
    const recent = local('#knowledgeOverview .knowledge-recent-card').first();
    await recent.waitFor();
    assert.equal(await local('#knowledgeBindingView').isVisible(), false);
    assert.equal(await local('#knowledgeBindingSetup').isVisible(), false);
    assert.equal(await local('#knowledgeViewStatus').isVisible(), false, 'Workspace still shows an error');
    const current = await checkedBinding(a);
    if (saved) assert.equal(current.saved, existing.binding.knowledgeRoot);
    await checkWorkspace(current);
    await shot('automatic-recovery');
    const title = await recent.locator('.knowledge-recent-title').innerText();
    assert.ok(title.trim(), 'Recovered workspace needs a published card');
    await recent.click();
    await local('#knowledgeCardDetail .knowledge-card-reader-title').filter({ hasText: title }).waitFor();
    await shot('recovered-card');
    return current;
  }

  async function checkEnvironment(initial) {
    await visible('#knowledgeLayout');
    await openEnvironment();
    const installed = config.previous || pair;
    // Fetch the live doctor result even when the dialog restores an earlier task.
    const doctor = async cli => {
      // Let the opening check finish before listening for this explicit request.
      await visible('#knowledgeEnvironmentRecheck:enabled');
      const check = await submit('#knowledgeEnvironmentRecheck', environment + '/check');
      assert.equal(check.status, 'ready');
      assert.equal(check.toolkit_version, cli);
      await visible('#knowledgeEnvironmentRecheck:enabled');
      assert.equal((await local('#knowledgeEnvironmentToolkit').innerText()).split(' · ')[0], cli);
    };
    await doctor(installed[0]);
    const changed = await inspectPair(installed, pair, true);
    if (config.previous) report.previous = { cli: installed[0], mcp: installed[1] };
    if (changed) {
      await updatePackages();
      await doctor(pair[0]);
      assert.deepEqual(await checkedBinding(a), initial, 'Upgrade changed the selected library');
    }
    assert.equal(report.installs, config.recovery ? 1 : Number(changed), 'Unexpected number of install requests');
    report.versions = { cli: pair[0], mcp: pair[1] };
    await shot('environment');
    await click('#knowledgeEnvironmentClose');
  }

  async function probe() {
    const button = local(hub + ' button[data-mcp-probe-action="confirm"]:visible').first();
    const server = await button.getAttribute('data-mcp-server-id');
    assert.ok(['knowledge-mcp', 'openflow-knowledge'].includes(server));
    await button.click();
    const response = await submit(hub + ' [data-mcp-probe-action="start"]', '/api/mcp/servers/' + server + '/probe');
    assert.equal(response.success, true);
    const tools = response.tools.map(tool => tool.name);
    for (const name of ['knowledge_search', 'knowledge_read']) assert.ok(tools.includes(name), 'Missing ' + name);
    await local('.mcp-hub-probe-head:visible').filter({ hasText: '探测完成' }).first().waitFor();
    note('hub-probe', { server, tools });
    await shot('probe');
  }

  async function views() {
    await navigate('page');
    if (project) {
      await project.home();
      await project.open(a);
    }
    const overview = '#knowledgeOverview .knowledge-metrics';
    await click('[data-knowledge-view="overview"]');
    await visible(overview);
    // A recovered library may have no usage history. Loading and errors also
    // show a dash, so only accept it with the explicit not_recorded state.
    const usage = local('#knowledgeOverview .knowledge-usage');
    await local('#knowledgeOverview .knowledge-usage:is([data-state="not_recorded"],[data-state="ready"],[data-state="partial"])').waitFor();
    const state = await usage.getAttribute('data-state');
    checkUsageMetric(state, await usage.locator('[data-usage-metric="searches"]').innerText());
    const counts = await local(overview + ' strong').allTextContents();
    assert.ok(counts.length >= 3 && counts.every(n => /^\d+$/u.test(n)));
    await shot('overview');
    await click('[data-knowledge-view="cards"]');
    if (Number(counts[0])) {
      const first = local('#knowledgeCardList [data-card-id]').first();
      const title = await first.locator('.knowledge-card-entry-title').innerText();
      await first.click();
      await local('#knowledgeCardDetail .knowledge-card-reader-title').filter({ hasText: title }).waitFor();
    } else await local('#knowledgeCardList').filter({ hasText: '没有符合条件的知识卡' }).waitFor();
    await shot('cards');
    await click('[data-knowledge-view="graph"]');
    const graph = local('#knowledgeGraphStats').filter({ hasText: /\d+ 个节点|还没有可显示的关系节点/u });
    await graph.waitFor();
    note('basic-views', { counts, usage: state, graph: await graph.innerText() });
    await shot('graph');
  }

  let browserErrors = 0;
  const requests = { reloads: 0, setup: 0, checks: 0, candidate: 0, saved: 0 };
  report.installs = 0;
  page.on('pageerror', () => browserErrors++);
  page.on('request', req => {
    if (req.method() !== 'POST') return;
    if (req.url() === baseUrl + updates) requests.saved++;
    if (req.url() === baseUrl + binding + '/update') requests.candidate++;
    if (req.url() === baseUrl + binding + '/setup') requests.setup++;
    if (req.url() === baseUrl + binding + '/check') requests.checks++;
    report.installs = requests.saved + requests.candidate;
  });
  await page.addLocatorHandler(local('[data-bootcamp-action="decline"]'), button => button.click());
  await page.addLocatorHandler(local('#knowledgeGuideSkip'), button => button.click());
  await page.goto(baseUrl, { waitUntil: 'domcontentloaded' });
  assert.equal(new URL(page.url()).origin, baseUrl, 'Unexpected OpenFlow host');
  await waitForShell(page);
  if (config.recovery) page.on('request', req => {
    if (req.isNavigationRequest() && req.frame() === page.mainFrame()) requests.reloads++;
  });
  await navigate('page');
  const toggle = local('#knowledgeWorkspaceEnabled');
  if (stage === 'cold' || stage === 'recover-fresh') {
    if (!await toggle.isChecked()) {
      assert.equal(await local('#knowledgeSavedBinding').isVisible(), false, 'Cold install found a previous binding');
      await click('#knowledgeEnable');
      await visible('#knowledgeWorkspaceEnabled:checked:enabled');
    }
  }
  assert.ok(await toggle.isChecked(), 'Knowledge did not stay enabled');
  if (project) await project.enter();
  if (stage === 'cold') await cold();
  const initial = config.recovery ? await recover() : await checkedBinding(a);
  if (project) report.projectProof = project.proof(initial.id);
  await checkEnvironment(initial);
  if (stage === 'rebind') await rebind(initial);
  else {
    await checkBoth(initial, stage);
    if (stage === 'verify' || config.recovery) {
      if (config.hubBinding) await probe();
      await views();
    }
  }
  if (config.recovery) {
    note('recovery-requests', requests);
    checkRecoveryRequests(stage, requests, config.projectBinding);
    report.automaticRecovery = true;
  }
  assert.equal(browserErrors, 0, 'Uncaught page errors');
}

async function main(args = process.argv.slice(2)) {
  const [stage, file, dir] = args;
  if (args.length !== 3) throw Error('Usage: node browser.cjs ' + stages.join('|') + ' CONFIG.json NEW_EVIDENCE_DIR');
  fs.mkdirSync(path.dirname(path.resolve(dir)), { recursive: true });
  fs.mkdirSync(dir);
  const output = path.join(dir, 'browser.json');
  const report = { stage, status: 'RUNNING', startedAt: new Date().toISOString(), steps: [] };
  const save = () => fs.writeFileSync(output, JSON.stringify(report, null, 2) + '\n', { mode: 0o600 });
  save();
  let browser, page, timeout;
  try {
    const config = configuration(stage, JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/u, '')));
    report.deployment = config.deployment;
    report.hubBinding = config.hubBinding;
    report.projectBinding = config.projectBinding;
    report.linkedLibraries = config.linkedLibraries;
    if (config.projectBinding) report.workspacePath = config.workspacePath;
    report.root = config.a.input;
    if (config.b) report.otherRoot = config.b.input;
    if (config.a.mode === 'ssh_mcp') {
      report.remoteRoot = config.a.execution;
      if (config.b) report.otherRemoteRoot = config.b.execution;
    }
    report.mode = config.a.mode;
    const { chromium } = require(config.playwright);
    browser = await chromium.launch({ headless: true, executablePath: config.executablePath });
    report.chromium = browser.version();
    page = await browser.newPage({ viewport: { width: 1520, height: 940 }, locale: 'zh-CN', reducedMotion: 'reduce' });
    page.setDefaultTimeout(Math.min(config.timeoutMs, 180000));
    await Promise.race([exercise(page, config, report, dir, save), new Promise((_, reject) => {
      timeout = setTimeout(() => reject(Error('Browser stage timeout. Inspect any active setup conversation or update before retrying.')), config.timeoutMs);
    })]);
    report.status = 'PASS';
  } catch (error) {
    report.status = 'FAIL';
    report.error = error.message.slice(0, 1000);
    await page?.screenshot({ path: path.join(dir, 'failure.png'), timeout: 5000 }).catch(() => {});
    throw error;
  } finally {
    clearTimeout(timeout);
    report.finishedAt = new Date().toISOString();
    try { save(); } finally { await browser?.close(); }
  }
  console.log(JSON.stringify({ stage, status: report.status, output }));
}

async function waitForShell(page) {
  // The shell exists before startup finishes selecting a saved conversation.
  // Earlier hosts did not expose the startup-ready signal.
  await page.waitForFunction(() => !!window.OpenFlowAppShell
    && (!window.OpenFlowHost?.isReady || window.OpenFlowHost.isReady()));
}

async function observeUpdate(local, timeout) {
  // The healthy summary hides the progress row on the project host. Demand
  // both the verified-install signal and a visible ready state.
  const verified = local('#knowledgeEnvironmentStatus').filter({ hasText: '知识环境已更新并验证' });
  await verified.waitFor({ state: 'attached', timeout });
  const healthy = local('#knowledgeEnvironmentSummary:visible').filter({ hasText: /^环境可用$/u });
  const restored = local('body:has(#knowledgeEnvironment:not([open])) #knowledgeOverview .knowledge-recent-card:visible');
  await verified.and(local(':visible')).or(healthy).or(restored).first().waitFor({ state: 'visible', timeout });
}

function measureUpdate(job, readyMs) {
  const jobMs = Date.parse(job.completedAt) - Date.parse(job.startedAt);
  assert.ok(Number.isFinite(jobMs) && jobMs >= 0 && Number.isFinite(readyMs) && readyMs >= jobMs,
    'Invalid job or visible completion timing');
  return { jobMs, readyMs };
}

module.exports = { configuration, checkDestination, checkSavedRoot, checkOffer, checkRecoveryPlan, checkRecoveryRequests, checkUsageMetric, measureUpdate,
  checkHubRead, setupProof, prepareManualUpdate, waitForShell, observeUpdate, main };
if (require.main === module) main().catch(error => { console.error(error.message); process.exitCode = 1; });
