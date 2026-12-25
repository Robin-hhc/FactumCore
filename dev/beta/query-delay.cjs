'use strict';
// Isolated weekly host. Only B08 additionally holds one library's query
// resolution. Never change the host checkout, SSH configuration or SMB mounts.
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

function isolated(host) {
  assert.ok(host.runWork && host.stateFile.startsWith(host.runWork + path.sep) && !host.legacyRoot
    && !host.legacyKnowledgeOverride, 'Require a registered, isolated run');
}

// Capture the already dispatched, message-bound response before a CLI may
// spill its copy to disk. Never change an MCP result or re-read the card.
function observeReads(host, optional = false) {
  isolated(host);
  const service = name => require(path.join(host.site, 'src/services/knowledge-' + name + '.js'));
  const api = service('read-observation');
  if (optional && typeof api.observeGatewayRead !== 'function') return; // older B08 candidates
  const { knowledgeReadTurn } = service('snapshots');
  const { gatewayReceipt } = require('./skills.cjs');
  const original = api.observeGatewayRead;
  assert.ok(typeof original === 'function' && typeof knowledgeReadTurn === 'function');
  const file = host.stateFile + '.reads.jsonl';
  assert.notEqual(file, host.stopFile);
  const fd = fs.openSync(file, 'wx', 0o600);
  api.observeGatewayRead = request => {
    const result = original(request);
    try {
      const { info, name, args, conversationId, invocationId } = request;
      const turn = knowledgeReadTurn(info);
      if (turn && !turn.privateAiId && turn.event.convId === conversationId && turn.event.invocationId === invocationId
          && name && ['published-read', 'published-search'].some(op => name === info.operations?.[op])) {
        const receipt = gatewayReceipt(turn.event, name, args, request.result);
        if (receipt) fs.writeSync(fd, JSON.stringify(receipt) + '\n');
      }
    } catch {
      console.warn('Weekly knowledge read evidence unavailable');
    }
    return result;
  };
}

function launch(file, candidate) {
  const host = loadConfig(file);
  isolated(host);
  if (candidate === '--observe') return start(host, file, () => observeReads(host));
  const input = JSON.parse(fs.readFileSync(candidate, 'utf8').replace(/^\uFEFF/u, ''));
  assert.equal(input.deployment, process.platform === 'win32' ? 'windows-ssh' : 'linux');
  const identify = selectRoot(input, host.port);
  const marker = host.stateFile + '.hold-b';
  assert.ok(![marker, host.stateFile + '.query.jsonl'].includes(host.stopFile), 'Conflicting stop marker');
  assert.ok(!fs.existsSync(marker), 'Unexpected existing B marker');
  start(host, file, () => {
    if (fs.existsSync(path.join(host.site, 'src/services/knowledge-read-observation.js'))) observeReads(host, true);
    const api = require(path.join(host.site, 'src/services/knowledge-mcp-service.js'));
    const fd = fs.openSync(host.stateFile + '.query.jsonl', 'wx', 0o600);
    install(api, identify, marker, row => fs.writeSync(fd, JSON.stringify(row) + '\n'));
  });
}

module.exports = { selectRoot, install, observeReads };
if (require.main === module) launch(...process.argv.slice(2));
