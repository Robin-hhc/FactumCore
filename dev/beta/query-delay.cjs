'use strict';
// B08 only. Hold one candidate library's query resolution in this test
// process. Never change the host checkout, SSH configuration or SMB mounts.
const assert = require('node:assert/strict');
const { AsyncLocalStorage } = require('node:async_hooks');
const fs = require('node:fs');
const path = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');
const { loadConfig, start } = require('../openflow_host.cjs');
const { configuration } = require('./browser.cjs');
const { workspaceKey } = require('./projects.cjs');

function selectRoot(input, port) {
  const c = configuration('rebind', input);
  assert.ok(c.linkedLibraries && !Object.hasOwn(input, 'previousCliVersion') && new URL(c.baseUrl).port === String(port),
    'Use the linked cold candidate on the launch port');
  const key = value => workspaceKey(value, input.deployment === 'windows-ssh');
  const aliases = target => new Set([target.input, target.canonical].filter(Boolean).map(key));
  const a = aliases(c.a), b = aliases(c.b);
  assert.ok([...a].every(p => !b.has(p)), 'A and B share an alias');
  return root => {
    let id;
    try { id = key(root); } catch { return; } // Let OpenFlow diagnose an unrelated invalid path.
    return a.has(id) ? 'A' : b.has(id) ? 'B' : undefined;
  };
}

function install(api, identify, marker, log) {
  const scope = new AsyncLocalStorage();
  const create = api.createKnowledgeMcpService;
  api.createKnowledgeMcpService = options => {
    const legacy = options.legacyService;
    if (!legacy?.resolveMcpTarget) return create(options);
    const resolve = async (root, ...args) => {
      const call = scope.getStore();
      const library = call && identify(root);
      if (library) {
        const event = name => log({ event: name, library, invocationId: call.invocationId, at: new Date().toISOString() });
        event('resolve');
        if (library === 'B' && fs.existsSync(marker)) {
          event('held');
          const end = Date.now() + 60000;
          // Model a filesystem call that cannot be interrupted by cancellation.
          while (fs.existsSync(marker) && Date.now() < end) await sleep(50);
          event(fs.existsSync(marker) ? 'expired' : 'released');
        }
      }
      return legacy.resolveMcpTarget(root, ...args);
    };
    const service = create({ ...options, legacyService: { ...legacy, resolveMcpTarget: resolve } });
    for (const name of ['openMultiQuery', 'openWorkflowSession']) {
      const open = service[name];
      assert.equal(typeof open, 'function');
      service[name] = call => call?.queryServer ? scope.run(call, () => open(call)) : open(call);
    }
    return service;
  };
}

function launch(file, candidate) {
  const host = loadConfig(file);
  assert.ok(host.runWork && host.stateFile.startsWith(host.runWork + path.sep) && !host.legacyRoot
    && !host.legacyKnowledgeOverride, 'Require a registered, isolated run');
  const input = JSON.parse(fs.readFileSync(candidate, 'utf8').replace(/^\uFEFF/u, ''));
  assert.equal(input.deployment, process.platform === 'win32' ? 'windows-ssh' : 'linux');
  const identify = selectRoot(input, host.port);
  const marker = host.stateFile + '.hold-b';
  assert.ok(![marker, host.stateFile + '.query.jsonl'].includes(host.stopFile), 'Conflicting stop marker');
  assert.ok(!fs.existsSync(marker), 'Unexpected existing B marker');
  start(host, file, () => {
    const api = require(path.join(host.site, 'src/services/knowledge-mcp-service.js'));
    const fd = fs.openSync(host.stateFile + '.query.jsonl', 'wx', 0o600);
    install(api, identify, marker, row => fs.writeSync(fd, JSON.stringify(row) + '\n'));
  });
}

module.exports = { selectRoot, install };
if (require.main === module) launch(...process.argv.slice(2));
