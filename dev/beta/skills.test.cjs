'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { execFileSync } = require('node:child_process');
const path = require('node:path');
const { candidateFiles, candidateStart, collect, inspect, validate, verifiedQuery } = require('./skills.cjs');
const routes = require('./routes.json');
const query = 'hs-knowledge-query';
const git = (...args) => execFileSync('git', args, { cwd: path.resolve(__dirname, '../..'), encoding: 'utf8' }).trim();
const blob = git('rev-parse', 'HEAD:himate/himate-skills/skills/' + query + '/SKILL.md');
const prepared = '2026-12-01T12:00:00Z';
const manifest = { prepared, sources: { factumcore: { tree: git('rev-parse', 'HEAD^{tree}') } }, skills: { [query]: blob } };
const candidate = candidateFiles(manifest.skills);
const source = git('cat-file', 'blob', blob).replace(/\r?\n/gu, '\r\n');
const invocation = { id: 'call1', aiId: 'coder', status: 'succeeded', startedAt: '2026-12-01T12:02:00Z',
    finishedAt: '2026-12-01T12:02:05Z' };
const current = { stage: 'update', status: 'PASS', startedAt: '2026-12-01T12:00:30Z', finishedAt: '2026-12-01T12:01:00Z' };
const read = { type: 'tool', toolName: 'Command', status: 'success', resultRef: 'ref1',
    toolParams: { command: 'Get-Content "skills\\hs-knowledge-query\\SKILL.md"' } };
const uri = 'knowledge://alpha/card/sample';
function mcp(toolName, phase, data) {
    return { type: 'tool', status: 'success', mcpIdentity: { serverName: 'openflow-knowledge', toolName },
        result: { status: 'ok', phase, data } };
}
const hit = mcp('knowledge_search', 'searched', { matches: [{ card_id: 'sample' }] });
const card = mcp('knowledge_read', 'read', { card_id: 'sample', body: 'A fact', citation_uri: uri + '?revision=abc' });
function reply(blocks, extra = {}) {
    return { id: 'msg1', senderType: 'ai', senderId: 'coder', invocationId: invocation.id,
        content: '[card](' + uri + '?revision=abc&paragraph=1)', blocks, ...extra };
}

test('full resultRef text must contain the complete candidate Skill, not a name or preview', async () => {
    for (const output of ['name: ' + query, source.slice(0, -10), source.replace('description:', 'old-description:')]) {
        const row = await inspect([reply([{ ...read, resultPreview: source }])], () => output, candidate, [invocation]);
        assert.deepEqual(row.reads, []);
    }
    const matched = await inspect([reply([{ children: [read] }])], () => 'output\n' + source + '\n', candidate, [invocation]);
    assert.equal(matched.reads[0].blob, blob);
    assert.equal(matched.reads[0].role, 'coder');
    assert.ok(!JSON.stringify(matched).includes('description:'));
});

test('same-call query must retrieve and cite a real hit from Knowledge MCP', async () => {
    const inspectQuery = async rows => verifiedQuery(await inspect(rows, () => source, candidate,
        [invocation, { ...invocation, id: 'other' }]));
    assert.equal(await inspectQuery([reply([read, hit, card])]), true);
    assert.equal(await inspectQuery([reply([hit, card])]), false);
    assert.equal(await inspectQuery([reply([read, hit, card], { content: 'knowledge://wrong/card/sample' })]), false);
    assert.equal(await inspectQuery([reply([read, hit]), reply([card], { invocationId: 'other' })]), false);
    assert.equal(await inspectQuery([reply([read, hit, card], { senderId: 'reviewer' })]), false);
    assert.equal(await inspectQuery([reply([read, hit, card], { senderType: 'user' })]), false);
    const empty = mcp('knowledge_search', 'searched', { matches: [] });
    const foreign = { ...hit, mcpIdentity: { ...hit.mcpIdentity, serverName: 'unrelated' } };
    const failed = { ...hit, result: { ...hit.result, status: 'failed' } };
    for (const invalid of [empty, foreign, failed, { ...hit, status: 'error' }]) {
        assert.equal(await inspectQuery([reply([read, invalid, card])]), false);
    }
});

test('a reviewer read in L cannot substitute for the independent reviewer in P', async () => {
    const proof = ['setup', 'maintain', 'capture', 'commit'].map(group => ({ group,
        reads: [{ skill: 'hs-knowledge-' + group, role: 'coder' }] }));
    proof.push({ group: 'query', ...await inspect([reply([read, hit, card])], () => source, candidate, [invocation]) });
    for (const group of ['ingest', 'lint']) {
        const nodes = Object.entries(routes['hs-knowledge-' + group]);
        proof.push({ group, reads: nodes.map(([, [skill, role]]) => ({ skill, role })),
            exits: nodes.flatMap(([node, [, , exits]]) => Object.keys(exits).map(exitId => ({ node, exitId }))) });
    }
    const expected = [...new Set(proof.flatMap(row => row.reads.map(r => r.skill)))];
    assert.equal(validate(proof, expected).status, 'PASS');
    proof.find(row => row.group === 'ingest').reads.find(r => r.role === 'reviewer').role = 'coder';
    assert.ok(validate(proof, expected).missing.some(x => x.includes('ingest: lint_view')));
    proof[0].reads = [];
    assert.ok(validate(proof, expected).missing.includes('hs-knowledge-setup'));
});

test('upgrade requires the current update receipt and excludes older conversations even with a new answer', async t => {
    assert.equal(candidateStart(manifest, current), Date.parse(current.finishedAt));
    assert.throws(() => candidateStart(manifest, { ...current, status: 'FAIL' }));
    assert.throws(() => candidateStart(manifest, { ...current, startedAt: '2026-11-30T11:00:00Z' }));
    let createdAt = Date.parse(prepared) + 1;
    const requested = [];
    const server = http.createServer((req, res) => {
        const url = new URL(req.url, 'http://localhost');
        requested.push(url.pathname);
        const send = data => { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(data)); };
        if (req.method !== 'GET') { res.writeHead(405).end(); return; }
        if (url.pathname.endsWith('/conv_query')) send({ conversation: { id: 'conv_query', createdAt } });
        else if (url.pathname.endsWith('/messages')) send({ messagesPage: { total: 2 }, messages:
            url.searchParams.get('offset') === '0' ? [{ id: 'u', senderType: 'user' }] : [reply([read, hit, card])] });
        else if (url.pathname === '/api/invocations') send({ pagination: { totalPages: 2 }, records:
            url.searchParams.get('page') === '2' ? [invocation] : [{ ...invocation, id: 'other' }] });
        else if (url.pathname.endsWith('/openflow-ask-user')) send({ requests: [] });
        else if (url.pathname.endsWith('/tool-results/ref1')) send({ result: source });
        else res.writeHead(404).end();
    });
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    t.after(() => server.close());
    const run = () => collect('http://127.0.0.1:' + server.address().port, manifest, { query: ['conv_query'] }, current);
    await assert.rejects(run(), /fresh candidate conversation/u);
    createdAt = Date.parse(current.finishedAt) + 1;
    const report = await run();
    assert.equal(report.status, 'INCOMPLETE'); // Only query was sent to this fixture.
    assert.equal(report.sessions[0].calls, 2);
    assert.equal(verifiedQuery(report.sessions[0]), true);
    assert.equal(requested.filter(p => p.endsWith('/messages')).length, 2);
    assert.equal(report.sessions[0].reads[0].blob, blob);
});
