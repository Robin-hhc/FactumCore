'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { selectRoot, install } = require('./query-delay.cjs');

const input = {
  baseUrl: 'http://127.0.0.1:58123', deployment: 'linux', projectBinding: true, linkedLibraries: true,
  workspacePath: '/work', root: '/work/A', otherRoot: '/work/B', playwright: process.execPath,
  cliVersion: '1.0.0', mcpVersion: '1.0.0'
};
const win = { ...input, deployment: 'windows-ssh', workspacePath: 'Z:/work', root: 'Z:/work/A',
  otherRoot: 'Y:/B', otherCanonicalRoot: '//host/share/B', remoteRoot: input.root, otherRemoteRoot: input.otherRoot };

function temp(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'beta-B08-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('only the exact B path or its declared Windows alias may stall', () => {
  assert.equal(selectRoot(input, 58123)('/work/b'), undefined);
  const identify = selectRoot(win, 58123);
  assert.equal(identify('y:/b'), 'B');
  assert.equal(identify('\\\\HOST\\share\\B\\'), 'B');
  assert.equal(identify('Y:/B/child'), undefined);
  assert.equal(identify('Y:/BB'), undefined);
  assert.equal(identify('invalid'), undefined);
  assert.equal(identify('z:/work/a'), 'A');
  assert.throws(() => selectRoot(input, 58124));
  for (const invalid of [{ previousCliVersion: '0.1.0' }, { linkedLibraries: false }, { canonicalRoot: 'Y:/b' }]) {
    assert.throws(() => selectRoot({ ...win, ...invalid }, 58123));
  }
});

test('one paused discovery cannot hold A, workflow reads or the next turn after release', async t => {
  const marker = path.join(temp(t), 'marker');
  const events = [], reached = [];
  const api = { createKnowledgeMcpService: ({ legacyService }) => ({
    openMultiQuery: ({ roots }) => Promise.all(roots.map(root => legacyService.resolveMcpTarget(root))),
    openWorkflowSession: call => legacyService.resolveMcpTarget(call.root)
  }) };
  install(api, selectRoot(input, 58123), marker, row => events.push(row));
  const service = api.createKnowledgeMcpService({ legacyService: { resolveMcpTarget(root) { reached.push(root); return root; } } });
  const controller = new AbortController();
  const call = { queryServer: 'knowledge-mcp', invocationId: 'one', signal: controller.signal };
  fs.writeFileSync(marker, '');
  const pending = service.openMultiQuery({ ...call, roots: [input.otherRoot, input.root] });
  try {
    controller.abort();
    assert.equal(await service.openWorkflowSession({ root: input.otherRoot }), input.otherRoot);
    assert.equal(await service.openWorkflowSession({ ...call, invocationId: 'next', root: input.root }), input.root);
    assert.deepEqual(reached, [input.root, input.otherRoot, input.root]);
    assert.deepEqual(events.map(r => r.event), ['resolve', 'held', 'resolve', 'resolve']);
  } finally { fs.unlinkSync(marker); }
  assert.deepEqual(await pending, [input.otherRoot, input.root]);
  assert.equal(events.at(-1).event, 'released');
  assert.equal(events.at(-1).invocationId, 'one');
  assert.equal(await service.openWorkflowSession({ ...call, root: input.otherRoot }), input.otherRoot);
  assert.equal(events.filter(r => r.event === 'held').length, 1);
});

test('launcher rejects unregistered hosts and loads the test service only after isolation', t => {
  const dir = temp(t), run = path.join(dir, 'runs', 'test'), work = path.join(run, 'work');
  const site = path.join(work, 'site'), config = path.join(work, 'launch.json'), candidate = path.join(work, 'candidate.json');
  const stateFile = path.join(work, 'state');
  const launch = (arg = candidate) => spawnSync(process.execPath, [require.resolve('./query-delay.cjs'), config, arg],
    { encoding: 'utf8', timeout: 5000 });
  const home = path.join(work, 'app'), executionHome = path.join(work, 'account');
  fs.mkdirSync(path.join(site, 'src/master'), { recursive: true });
  fs.mkdirSync(path.join(site, 'src/services'));
  fs.writeFileSync(config, JSON.stringify({ schemaVersion: 1, site, home, data: path.join(home, 'data'),
    executionHome, toolkit: path.join(executionHome, 'tools'), python: process.execPath, codexLauncher: process.execPath,
    npmBin: path.join(executionHome, 'bin'), allowMissingKnowledgeTools: true,
    host: '127.0.0.1', port: 58123, stateFile, stopFile: path.join(work, 'stop') }));
  fs.writeFileSync(candidate, JSON.stringify(process.platform === 'win32' ? win : input));
  fs.writeFileSync(path.join(site, 'src/services/knowledge-mcp-service.js'),
    "if (process.env.OPENFLOW_HOME !== " + JSON.stringify(home) + ") throw Error('not isolated');" +
    "exports.createKnowledgeMcpService = ({legacyService}) => ({openMultiQuery(){},openWorkflowSession:c=>legacyService.resolveMcpTarget(c.root)});");
  fs.writeFileSync(path.join(site, 'src/master/master.js'),
    "require('../services/knowledge-mcp-service').createKnowledgeMcpService({legacyService:{resolveMcpTarget(){}}})" +
    ".openWorkflowSession({queryServer:'mcp', invocationId:'probe',root:" + JSON.stringify(process.platform === 'win32' ? win.root : input.root) + "});");
  const lab = { schema_version: 1, owner_id: 'test' };
  fs.writeFileSync(path.join(dir, 'lab.json'), JSON.stringify(lab));
  assert.match(launch().stderr, /Require a registered/);
  fs.writeFileSync(path.join(run, 'run.json'), JSON.stringify({ ...lab, run_id: 'test', run_dir: run }));
  const result = launch();
  assert.equal(result.status, 0, result.stderr);
  assert.equal(JSON.parse(fs.readFileSync(stateFile + '.query.jsonl', 'utf8')).library, 'A');
  assert.equal(JSON.parse(fs.readFileSync(stateFile, 'utf8')).status, 'stopped');
  fs.writeFileSync(path.join(site, 'src/services/knowledge-read-observation.js'),
    'exports.observeGatewayRead = r => r.result;');
  fs.writeFileSync(path.join(site, 'src/services/knowledge-snapshots.js'),
    'exports.knowledgeReadTurn = info => info.turn;');
  fs.writeFileSync(path.join(site, 'src/master/master.js'), `
    const { observeGatewayRead } = require('../services/knowledge-read-observation');
    const info = {operations:{'published-read':'knowledge_read'},turn:{event:{
      convId:'conv1',invocationId:'inv1',messageId:'msg1',aiId:'coder'}}};
    const result = {structuredContent:{schema_version:'2.0',status:'ok',phase:'read',
      data:{card_id:'a',body:'PRIVATE BODY',citation_uri:'knowledge://card',passages:[]}}};
    const req = {name:'knowledge_read',args:{card_id:'a',extra:'PRIVATE INPUT'},
      conversationId:'conv1',invocationId:'inv1',result,info};
    if (observeGatewayRead(req) !== result) throw Error('changed result');
    observeGatewayRead({...req,invocationId:'other'});
    observeGatewayRead({...req,result:{...result,isError:true}});
    info.turn.privateAiId='coder'; observeGatewayRead(req);
  `);
  const watcher = launch('--observe');
  assert.equal(watcher.status, 0, watcher.stderr);
  const log = fs.readFileSync(stateFile + '.reads.jsonl', 'utf8');
  assert.equal(JSON.parse(log).messageId, 'msg1');
  assert.doesNotMatch(log, /PRIVATE/);
});
