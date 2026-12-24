'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { execFileSync } = require('node:child_process');
const path = require('node:path');
const { candidateFiles, candidateStart, collect, inspect, inspectMulti, inspectLinked, validate, verifiedQuery, queryLinks } = require('./skills.cjs');
const { checkPreview, checkLatest, targetsFor } = require('./project-revisit.cjs');
const { liveRead, snapshotFor, checkSnapshot } = require('./citation-hover.cjs');
const routes = require('./routes.json');
const cases = require('./cases.json');
const query = 'hs-knowledge-query';
const git = (...args) => execFileSync('git', args, { cwd: path.resolve(__dirname, '../..'), encoding: 'utf8' }).trim();
const blob = git('rev-parse', 'HEAD:himate/himate-skills/skills/' + query + '/SKILL.md');
const prepared = '2026-12-01T12:00:00Z';
const manifest = { prepared, sources: { factumcore: { tree: git('rev-parse', 'HEAD^{tree}') } }, skills: { [query]: blob } };
const candidate = candidateFiles(manifest.skills);
const source = git('cat-file', 'blob', blob).replace(/\r?\n/gu, '\r\n');
const invocation = { id: 'call1', aiId: 'coder', triggerMessageId: 'u', status: 'succeeded', startedAt: '2026-12-01T12:02:00Z',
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
const card = mcp('knowledge_read', 'read', { card_id: 'sample', body: 'A fact', citation_uri: uri + '?revision=abc',
    passages: [{ citation_uri: uri + '?revision=abc&paragraph=1' }] });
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
    assert.equal(await inspectQuery([reply([read, card, hit])]), false);
    for (const content of ['[old](' + uri + '?revision=old)', '[missing](' + uri + '?revision=abc&paragraph=8)',
        '[other](knowledge://wrong/card/sample?revision=abc)', uri + '?revision=abc', '`[code](' + uri + '?revision=abc)`']) {
        assert.equal(await inspectQuery([reply([read, hit, card], { content })]), false, content);
    }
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

test('one verified card cannot cover an unread card or a fabricated passage', async () => {
    const uri = 'knowledge://alpha/card/other?revision=abc';
    const extra = mcp('knowledge_read', 'read', { card_id: 'other', body: 'More facts', citation_uri: uri });
    const check = async (blocks, content, prior = []) => verifiedQuery(await inspect([
        reply(prior, { invocationId: 'other' }), reply([read, hit, card, ...blocks], { content: cited + ' ' + content })
    ], () => source, candidate, [invocation, { ...invocation, id: 'other' }]));
    const link = '[other](' + uri + ')';
    assert.equal(await check([extra], link + ' ' + link), true);
    assert.equal(await check([], '`' + link + '` [site](https://example.org)'), true);
    assert.equal(await check([], link), false);
    assert.equal(await check([], link, [extra]), false);
    assert.equal(await check([{ ...extra, status: 'error' }], link), false);
    assert.equal(await check([{ ...extra, truncated: true }], link), false);
    assert.equal(await check([extra], link.replace('abc', 'old')), false);
    assert.equal(await check([extra], link.replace('abc', 'abc&paragraph=1')), false);
});

test('delivery accepts literal Markdown link destinations, including GFM cells, without decoding rewritten URIs', async () => {
    const link = reply([]).content;
    const citations = async content => (await inspect([reply([], { content })], null, candidate, [invocation]))
        .citations.map(c => c.uri);
    const passage = card.result.data.passages[0].citation_uri;
    assert.deepEqual(await citations('| 证据 | 结论 |\n| --- | --- |\n| ' +
        link.replace('card]', '\\[TX\\]\\(spec.md\\) \\| AC]') + ' | 80 |'), [passage]);
    assert.deepEqual(await citations('> - ' + link), [passage]);
    for (const text of [link.replace('&', '\\&'), '<' + passage + '>', '[x][ref]\n\n[ref]: ' + passage,
        link.replace('[card]', '[]'), '\\' + link, '`' + link + '`', '!' + link, '![' + link + '](img.png)',
        '    ' + link, '~~~md\n' + link + '\n~~~', '<!-- ' + link + ' -->', '示例 <!-- ' + link + ' -->']) {
        assert.deepEqual(await citations(text), [], text);
    }
});

test('B12 requires the sole mixed workspace, fresh grants and distinct preview bodies', () => {
    const libraries = { A: { id: 'a', knowledgeRoot: '/in/A', rootId: 'a'.repeat(32) },
        B: { id: 'b', knowledgeRoot: '/out/B', rootId: 'b'.repeat(32) } };
    const candidates = Object.values(libraries).map(c => ({ ...c, revision: 'grant' }));
    const project = { id: 'M', workspacePath: '/in', mainId: null, linkedIds: ['a', 'b'], candidates };
    const scope = { projectId: 'M', status: 'unconfigured', libraries: candidates };
    const reads = ['B', 'A'].map(library => ({ library, rootId: libraries[library].rootId, revision: 'grant',
        viewRevision: '1'.repeat(32), cardId: 'tx-profile1-peer-busy', execution: libraries[library].knowledgeRoot }));
    const matrix = { status: 'PASS', projects: { M: project }, libraries,
        cases: [{ project: 'M', active: ['P', 'Q', 'M'], links: ['A', 'B'], reads }] };
    assert.deepEqual(targetsFor(matrix, [project], scope).map(t => t.libraryId), ['a', 'b']);
    assert.throws(() => targetsFor(matrix, [project, project], scope));
    assert.throws(() => targetsFor(matrix, [project], { ...scope, projectId: 'Q' }));
    reads[0].revision = 'stale';
    assert.throws(() => targetsFor(matrix, [project], scope));
    checkPreview('A', '84 ms');
    checkPreview('A', '80 ms / 84毫秒');
    checkPreview('B', '80ms');
    checkPreview('answer', '80 ms / 84 ms');
    assert.throws(() => checkPreview('answer', '84 ms'));
    assert.throws(() => checkPreview('answer', '80 ms'));
    assert.throws(() => checkPreview('B', '80 ms / 84 ms'));
    assert.throws(() => checkPreview('A', '80 ms / 184 ms'));
});

test('B12 latest card needs the original grant, published view, selected card and rendered threshold', () => {
    const rootId = 'a'.repeat(32), revision = '1'.repeat(32), card = 'tx-profile1-peer-busy';
    const uri = 'knowledge://' + rootId + '/card/' + card + '?revision=' + revision;
    const expected = { projectId: 'M', libraryId: 'a', libraryRevision: 'grant', rootId, revision, card };
    const origin = { ...expected, uris: [uri] };
    const item = { ...expected, label: 'A', uri, text: '84 ms' };
    checkLatest(origin, item);
    for (const field of [...Object.keys(expected), 'uri', 'text']) {
        assert.throws(() => checkLatest(origin, { ...item, [field]: 'other' }));
    }
});

test('B08 and B12 prove native or single project-wide search and retain both exact links', async t => {
    const targets = ['A', 'B'].map(id => ({ phase: 'P-linked-' + id, projectId: 'P', libraryId: id,
        rootId: id.toLowerCase().repeat(32), execution: '/linux/' + id, libraryRevision: 'grant-' + id }));
    const smoke = { status: 'PASS', visits: targets, projects: { P: { projectId: 'P' } }, cardId: 'tx-profile1-peer-busy' };
    const calls = cases.B08.multiPrompts.map((_, i) => ({ ...invocation, id: 'turn' + i, triggerMessageId: 'u' + i }));
    function rows(native) {
        const links = targets.map(t => '[busy](knowledge://' + t.rootId + '/card/' + smoke.cardId + '?revision=same)');
        const first = [read];
        const aggregate = mcp('knowledge_search', 'searched', { matches: [], searched: 2, total: 2, failures: [] });
        if (!native) first.push({ ...aggregate, toolParams: { query: 'busy' } });
        for (const t of targets) {
            const meta = { view_revision: 'same', root_id: t.rootId, knowledge_root: t.execution,
                context: { root_id: t.rootId, knowledge_root: t.execution, execution_id: 'ssh-1' },
                ...(!native && { library_id: t.libraryId }) };
            const target = native ? { knowledge_root: t.execution } : { library_id: t.libraryId };
            const search = mcp('knowledge_search', 'searched', { ...meta, matches: [{ card_id: smoke.cardId }] });
            const result = mcp('knowledge_read', 'read', { ...meta, card_id: smoke.cardId, body: 'busy',
                citation_uri: 'knowledge://' + t.rootId + '/card/' + smoke.cardId + '?revision=same' });
            if (native) first.push({ ...search, toolParams: { ...target, query: 'busy' } });
            else aggregate.result.data.matches.push({ card_id: smoke.cardId, library_id: t.libraryId,
                root_id: t.rootId, view_revision: 'same' });
            first.push({ ...result, toolParams: { ...target, card_id: smoke.cardId, view_revision: 'same' } });
        }
        return cases.B08.multiPrompts.flatMap((content, i) => [
            { id: 'u' + i, senderType: 'user', content },
            reply(i === 0 ? first : i === 1 ? [{ type: 'tool', status: 'success', toolName: 'Command' }] : [],
                { invocationId: calls[i].id, id: 'm' + i, content: links.join(' ') })]);
    }
    const check = (input, native) => inspectMulti(input, () => source, candidate, calls, smoke, native);
    function extraRead(input) {
        const extra = structuredClone(input[1].blocks[2]);
        extra.toolParams.card_id = extra.result.data.card_id = 'other';
        extra.result.data.citation_uri = extra.result.data.citation_uri.replace(smoke.cardId, 'other');
        return extra;
    }
    for (const native of [true, false]) {
        assert.equal((await check(rows(native), native)).mode, native ? 'native' : 'aggregate');
        const contrast = rows(native).slice(0, 2);
        contrast[0].content = cases.B12.contrastPrompt;
        const after = visits => inspectLinked(contrast, () => source, candidate, calls, visits, native,
            [cases.B12.contrastPrompt], smoke.cardId);
        assert.equal((await after(targets)).turns.length, 1);
        contrast[1].content += ' [other](' + extraRead(contrast).result.data.citation_uri + ')';
        await assert.rejects(after(targets), /Unverified citation/);
        contrast[1].blocks.push(extraRead(contrast));
        assert.equal((await after(targets)).turns.length, 1);
        await assert.rejects(after([{ ...targets[0], viewRevision: 'outdated' }, targets[1]]));
        await assert.rejects(check(contrast, native));
        // Codex through the OpenFlow gateway records an MCP envelope in toolParams.
        const wrapped = rows(native);
        for (const b of wrapped[1].blocks.slice(1)) {
            b.toolParams = { ...b.mcpIdentity, arguments: b.toolParams, status: 'in_progress' };
        }
        assert.equal((await check(wrapped, native)).mode, native ? 'native' : 'aggregate');
        const firstRead = wrapped[1].blocks[2].toolParams;
        Object.assign(firstRead, firstRead.arguments);
        firstRead.arguments = wrapped[1].blocks.at(-1).toolParams.arguments;
        await assert.rejects(check(wrapped, native));
        await assert.rejects(check(rows(native), !native));
        for (const index of [1, 3, 5]) {
            const input = rows(native);
            const extra = extraRead(input);
            for (let i = index; i <= 5; i += 2) input[i].content += ' [other](' + extra.result.data.citation_uri + ')';
            await assert.rejects(check(input, native), /Unverified citation/);
            input[index].blocks.push(extra);
            assert.equal((await check(input, native)).origins.length, 2);
            extra.result.data.context.root_id = targets[1].rootId;
            await assert.rejects(check(input, native), /Unverified citation/);
        }
        for (const mutate of [
            r => { r[1].blocks[3] = r[1].blocks[1]; },
            r => { r[1].blocks.at(-1).toolParams = r[1].blocks[2].toolParams; },
            r => { r[1].blocks.at(-1).toolParams.view_revision = 'old'; },
            r => { r[1].blocks.at(-1).result.data.context.knowledge_root = '/linux/A'; },
            r => { r[3].blocks = []; },
            r => { r[3].content = r[3].content.split(' ')[0]; },
            r => { r[5].content = r[5].content.replace('[busy]', '![busy]'); },
            r => { r[5].content = '~~~md\n' + r[5].content + '\n~~~'; },
            r => { r[5].content = r[5].content.replace('same', 'old'); }
        ]) {
            const input = rows(native);
            mutate(input);
            await assert.rejects(check(input, native));
        }
    }
    const legacy = rows(false);
    for (const b of legacy[1].blocks.slice(2)) {
        delete b.result.data.knowledge_root;
        delete b.result.data.context;
    }
    assert.equal((await check(legacy, false)).mode, 'aggregate');
    // Older adapters may identify the root without declaring an execution ID.
    // A supplied path or ID must still agree with the selected library.
    const partial = structuredClone(legacy);
    partial[1].blocks[2].result.data.context = { root_id: targets[0].rootId };
    partial[1].blocks[3].result.data.context = { knowledge_root: targets[1].execution };
    assert.equal((await check(partial, false)).mode, 'aggregate');
    for (const context of [{ root_id: targets[0].rootId }, { knowledge_root: targets[0].execution },
        { root_id: null }, { knowledge_root: null }]) {
        const input = structuredClone(legacy);
        input[1].blocks.at(-1).result.data.context = context;
        await assert.rejects(check(input, false), /Missing scoped search/);
    }
    for (const native of [true, false]) {
        const input = rows(native).slice(0, 2);
        input[0].content = cases.B12.contrastPrompt;
        const after = () => inspectLinked(input, () => source, candidate, calls, targets, native,
            [cases.B12.contrastPrompt], smoke.cardId);
        const receipt = input[1].blocks.at(-1).result.data;
        receipt.execution_id = 'ssh-1';
        assert.equal((await after()).origins[1].executionId, 'ssh-1');
        for (const other of ['ssh-2', '', null, 1]) {
            receipt.execution_id = other;
            await assert.rejects(after(), /Missing scoped search/);
        }
        delete receipt.execution_id;
        for (const invalid of ['', null, 1]) {
            receipt.context.execution_id = invalid;
            await assert.rejects(after(), /Missing scoped search/);
        }
    }
    // Cold B08. The same normal answer must not stand in for a real partial response.
    function timeout() {
        const input = rows(false).slice(0, 2);
        input[0].content = cases.B08.partialPrompt;
        const message = input[1];
        const search = message.blocks[1].result.data;
        search.matches.pop();
        search.searched = 1;
        search.failures = [{ library_id: targets[1].libraryId, reason: 'timeout' }];
        message.blocks.pop();
        message.content = message.content.split(' ')[0];
        return input;
    }
    const inspectPartial = input => inspectMulti(input, () => source, candidate, calls, smoke, false, true);
    const observed = await inspectPartial(timeout());
    assert.deepEqual(observed.origins.map(o => o.libraryId), [targets[0].libraryId]);
    assert.equal(observed.turns[0].searchAttempts, 1);
    const healthy = timeout();
    const extra = extraRead(healthy);
    healthy[1].content += ' [other](' + extra.result.data.citation_uri + ')';
    await assert.rejects(inspectPartial(healthy), /Unverified citation/);
    healthy[1].blocks.push(extra);
    assert.equal((await inspectPartial(healthy)).origins.length, 1);
    for (const change of [
        (s, m) => { m.blocks.push({ ...m.blocks[1], status: 'error' }); },
        (s, m) => { m.blocks.push(rows(false)[1].blocks.at(-1)); },
        (s, m) => { m.content = rows(false)[1].content; },
        (s, m) => { m.blocks[1].toolParams.library_id = targets[0].libraryId; },
        s => { s.failures = []; },
        s => { s.failures[0].library_id = targets[0].libraryId; },
        s => { s.failures[0].reason = 'unavailable'; },
        s => { s.searched = 2; },
        s => { s.total = 1; },
        s => { s.matches[0].view_revision = 'other'; }
    ]) {
        const input = timeout();
        change(input[1].blocks[1].result.data, input[1]);
        await assert.rejects(inspectPartial(input));
    }
    await t.test('only a shared cold candidate requires an independent partial session from P', async ctx => {
        const server = http.createServer((req, res) => {
            const { pathname, searchParams } = new URL(req.url, 'http://localhost');
            const id = searchParams.get('convId') || pathname.split('/')[3];
            const slow = id === 'conv_partial';
            const send = data => res.end(JSON.stringify(data));
            if (pathname.endsWith('/messages')) {
                const messages = slow ? timeout() : rows(false);
                if (slow) messages[1].invocationId = 'partial';
                send({ messages, messagesPage: { total: messages.length } });
            } else if (pathname.endsWith('/invocations')) {
                send({ records: slow ? [{ ...calls[0], id: 'partial' }] : calls, pagination: { totalPages: 1 } });
            } else if (pathname.endsWith('/openflow-ask-user')) send({ requests: [] });
            else if (pathname.endsWith('/tool-results/ref1')) send({ result: source });
            else send({ conversation: { id, createdAt: Date.parse(current.finishedAt) + 1, workspacePath: '/P' } });
        });
        await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
        ctx.after(() => server.close());
        const config = { ...manifest, projectBinding: { candidate: true }, linkedLibraries: { candidate: true },
            sharedQuery: true, nativeRequests: false };
        const verified = { stage: 'verify', status: 'PASS', projectBinding: true,
            projectProof: { rootId: targets[0].rootId, projectId: 'P' } };
        const sessions = { multiQuery: ['conv_full'] };
        const run = upgrade => collect('http://127.0.0.1:' + server.address().port, config, sessions,
            upgrade, verified, { ...smoke, projects: { P: { projectId: 'P', workspacePath: '/P' } } });
        await assert.rejects(run(), /slow-library conversation/);
        assert.equal((await run(current)).sessions.length, 1);
        sessions.partialQuery = ['conv_full'];
        await assert.rejects(run(), /duplicate conversation/);
        sessions.partialQuery = ['conv_partial'];
        const proof = await run();
        assert.deepEqual(proof.sessions.map(s => [s.group, s.origins.length]), [['multiQuery', 2], ['partialQuery', 1]]);
    });
    const retry = rows(false);
    const empty = structuredClone(retry[1].blocks[1]);
    empty.result.data.matches = [];
    empty.toolParams.query = 'unknown';
    retry[1].blocks.splice(1, 0, empty);
    assert.equal((await check(retry, false)).mode, 'aggregate');
    empty.toolParams.library_id = 'A';
    await assert.rejects(check(retry, false));
    for (const mutate of [
        s => { s.toolParams.library_id = 'A'; },
        s => { s.toolParams.knowledge_root = null; },
        s => { delete s.toolParams; },
        s => { s.result.data.searched = 1; },
        s => { s.result.data.total = 3; },
        s => { s.result.data.failures = [{ library_id: 'B', reason: 'timeout' }]; },
        s => { s.result.data.matches[1].library_id = 'A'; },
        s => { delete s.result.data.matches[1].view_revision; s.result.data.view_revision = 'same'; },
        (s, blocks) => {
            // Two keyword searches each hitting only one library must not be stitched together.
            const copy = structuredClone(s);
            copy.result.data.matches.shift();
            s.result.data.matches.pop();
            blocks.splice(2, 0, copy);
        }
    ]) {
        const input = rows(false);
        mutate(input[1].blocks[1], input[1].blocks);
        await assert.rejects(check(input, false));
    }
});

test('MCP envelopes, JSON text and deferred results keep their failure semantics', async () => {
    const run = async (transform, search = hit.result) => {
        const rows = [reply([read, { ...hit, result: transform(search) }, { ...card, resultRef: 'card' }])];
        return verifiedQuery(await inspect(rows, ref => ref === 'card' ? transform(card.result) : source,
            candidate, [invocation]));
    };
    for (const wrap of [
        value => JSON.stringify(value),
        value => ({ structuredContent: value }),
        value => ({ structuredContent: value, content: [{ type: 'text', text: '{truncated' }] }),
        value => JSON.stringify({ structured_content: value }),
        value => ({ content: [{ type: 'text', text: JSON.stringify(value) }] }),
    ]) assert.equal(await run(wrap), true);
    for (const invalid of [
        value => ({ isError: true, structuredContent: value }),
        value => ({ is_error: true, structured_content: value }),
        value => ({ structuredContent: { ...value, status: 'failed' }, content: [{ type: 'text', text: JSON.stringify(value) }] }),
        value => ({ structuredContent: { ...value, cli_exit_code: 1 } }),
        value => ({ truncated: true, structuredContent: value }),
        value => ({ structuredContent: { ...value, truncated: true } }),
        value => ({ ...value, data: { ...value.data, truncated: true } }),
        () => ({ content: [{ type: 'text', text: '{truncated' }] }),
        value => JSON.stringify(value).slice(0, -3),
    ]) assert.equal(await run(invalid), false);
    const linked = { ...card, truncated: true, resultRef: 'original', resultPreview: 'cut off' };
    const stored = ref => ref === 'original' ? card.result : source;
    const verify = async entry => verifiedQuery(await inspect([reply([read, hit, entry])], stored, candidate, [invocation]));
    assert.equal(await verify(linked), true);
    assert.equal(await verify({ ...linked, resultRef: undefined }), false);
});

const mainRoot = '0123456789abcdef0123456789abcdef';

async function auditRows(change = () => {}) {
    const skill = 'hs-knowledge-maintain';
    const files = candidateFiles({ [skill]: git('rev-parse', 'HEAD:himate/himate-skills/skills/' + skill + '/SKILL.md') });
    const load = { ...read, toolParams: { command: 'cat skills/' + skill + '/SKILL.md' } };
    const context = { root_id: mainRoot };
    const clear = mcp('knowledge_maintain_audit', 'passed', { findings: [], context });
    const source = { source_id: 'doc-001', path: 'docs-raw/specs/weekly.md' };
    const failed = { status: 'failed', phase: 'failed', cli_exit_code: 1,
        data: { findings: [{ code: 'SOURCE_MISSING', ...source }] } };
    const gap = { ...clear, status: 'error', resultRef: 'missing' };
    const linked = { ...mcp('knowledge_source_list', 'listed', { context, source, cards: [{ id: 'generated-card' }] }),
        toolParams: { arguments: { source_id: source.source_id } } };
    const turns = [[load, clear], [load, gap, linked], [load, clear]];
    change({ turns, failed, gap, linked });
    return Promise.all(turns.map(async (tools, i) => {
        const call = { ...invocation, id: 'audit' + i };
        const messages = [{ senderType: 'user', id: 'u' }, reply(tools, { invocationId: call.id })];
        const result = ref => ref === 'missing' ? { isError: true, structuredContent: failed } : files(skill).body;
        return { group: 'maintain', createdAt: i, ...await inspect(messages, result, files, [call], true) };
    }));
}

test('B13 requires actual ordinary MCP audits before, during and after hiding the cited original', async () => {
    const accepted = rows => !validate(rows, ['hs-knowledge-maintain'], mainRoot).missing.some(s => s.startsWith('B13'));
    const rows = await auditRows();
    assert.equal(accepted(rows), true);
    assert.deepEqual(rows[1].audit.cards, ['generated-card']);
    assert.equal(accepted(rows.slice(0, 2)), false);
    assert.equal(accepted([rows[0], rows[1], rows[0]]), false);
    assert.equal(accepted(rows.toReversed()), false);
    rows[1].reads[0].invocation = 'foreign';
    assert.equal(accepted(rows), false);
    for (const change of [
        ({ turns }) => turns[0].pop(),
        ({ turns }) => turns[1].shift(),
        ({ gap }) => { gap.mcpIdentity.serverName = 'unrelated'; },
        ({ gap }) => { delete gap.mcpIdentity; gap.toolName = 'Command'; },
        ({ failed }) => { failed.phase = 'blocked'; },
        ({ failed }) => { failed.data.findings[0].code = 'SOURCE_UNAVAILABLE'; },
        ({ failed }) => { failed.data.findings[0].path = 'docs-raw/other.md'; },
        ({ linked }) => { linked.toolParams.arguments.source_id = 'other'; },
        ({ linked }) => { linked.result.data.source.source_id = 'other'; },
        ({ linked }) => { linked.result.data.cards = []; },
        ({ linked }) => { linked.result.data.context.root_id = 'b'.repeat(32); },
    ]) assert.equal(accepted(await auditRows(change)), false, String(change));
});

test('project query ties the actual citation, card and revision to the verified main', async () => {
    const base = 'knowledge://' + mainRoot + '/card/%E5%8D%8F%E8%AE%AE%3Aretry?revision=v%202%2Fa';
    const check = async link => {
        const key = '协议:retry';
        const [question, message] = exchange('B09', { cardId: key });
        message.blocks[2].result.data = { card_id: key, view_revision: 'v 2/a', citation_uri: link, body: 'SIRIUS-BETA' };
        message.content = '[source](' + link + ')';
        return verifiedQuery(await inspect([question, message], () => source, candidate, [invocation]), mainRoot);
    };
    assert.equal(await check(base), true);
    assert.equal(await check(base + '&paragraph=2'), true);
    for (const wrong of [base.replace(mainRoot, 'b'.repeat(32)), base.replace(mainRoot, mainRoot + '@other'),
        base.replace('%3A', '%3Bx'), base.replace('v%20', 'old%20'), base + '&paragraph=0', base + '&revision=2',
        base + '&paragraph=9007199254740992']) assert.equal(await check(wrong), false, wrong);
});

const agent = { type: 'tool', toolName: 'Agent', toolId: 'agent-1' };
const childTool = { type: 'tool', toolName: 'Read', subagentRootToolId: agent.toolId };
const content = value => ({ type: 'content', content: value });
const cited = reply([]).content;
async function hasDelivery(parts, key = 'blocks') {
    const msg = reply([], { [key]: [read, hit, card, agent, ...parts] });
    return verifiedQuery(await inspect([msg], () => source, candidate, [invocation]));
}

test('a tool owned by the Agent can interrupt a visible link without ending the main answer', async () => {
    for (const key of ['blocks', 'contentBlocks']) {
        const pieces = [content(cited.slice(0, 7)), childTool, content(cited.slice(7))];
        assert.equal(await hasDelivery(pieces, key), true);
        assert.equal(await hasDelivery([content(cited), childTool], key), true);
        assert.equal(await hasDelivery([...pieces, read, content('Done.')], key), false);
    }
});

test('child and orphan content cannot supply a citation, even when msg.content contains it', async () => {
    for (const origin of [{ subagentRootToolId: agent.toolId }, { subagentRootToolId: 'orphan' },
        { parentToolUseId: 'nested' }]) {
        const nested = { ...content(cited), ...origin };
        assert.equal(await hasDelivery([childTool, nested, content('Done.')]), false);
        assert.equal(await hasDelivery([nested]), false);
    }
});

test('only owned child blocks may bridge separate pieces of a Markdown citation', async () => {
    const left = content(cited.slice(0, 7)), right = content(cited.slice(7));
    const owned = { ...content('internal'), subagentRootToolId: agent.toolId };
    assert.equal(await hasDelivery([left, childTool, owned, right]), true);
    for (const middle of [[], [read], [{ ...owned, subagentRootToolId: 'orphan' }],
        [childTool, { type: 'thinking' }, childTool]]) {
        assert.equal(await hasDelivery([left, ...middle, right]), false);
    }
});

test('progress, previous replies and previous questions cannot supply a missing delivery link', async () => {
    const check = async rows => verifiedQuery(await inspect(rows, () => source, candidate, [invocation]));
    const progress = { type: 'content', content: reply([]).content };
    const answer = { type: 'content', content: 'The answer.' };
    assert.equal(await check([reply([read, hit, card, progress, read, answer])]), false);
    assert.equal(await check([reply([read, hit, card, progress, read])]), false);
    assert.equal(await check([reply([read, hit, card]), reply([], { id: 'last', content: 'Done.' })]), false);
    assert.equal(await check([reply([read, hit, card]), { id: 'next', senderType: 'user', content: 'Next?' }]), false);
    assert.equal(await check([reply([read, hit, card, answer, progress])]), true);
});

function exchange(id, { body, cardId, cite = true, rootId = 'alpha' } = {}) {
    const sirius = id === 'B09';
    const key = cardId ?? (sirius ? 'generated-sirius-id' : 'tx-profile1-peer-busy');
    const link = 'knowledge://' + rootId + '/card/' + key + '?revision=' + id;
    const question = { id: 'u', senderType: 'user', content: cases[id].queryPrompt };
    const result = reply([
        read, mcp('knowledge_search', 'searched', { matches: [{ card_id: key }] }),
        mcp('knowledge_read', 'read', { card_id: key, citation_uri: link, view_revision: id,
            body: body ?? (sirius ? 'SIRIUS-BETA 19 min' : id === 'B12' ? '84 ms' : '80 ms') })
    ], { content: cite ? '[source](' + link + ')' : 'Done.' });
    return [question, result];
}

const followCall = { ...invocation, id: 'second', triggerMessageId: 'follow' };
function twoTurns(options) {
    const first = exchange('B08', options);
    return [...first, { id: 'follow', senderType: 'user', content: cases.B08.followUpPrompt },
        reply([{ type: 'tool', status: 'success', toolName: 'ssh-mcp-server/ssh_read_files' }],
            { id: 'second-answer', invocationId: followCall.id, content: first[1].content })];
}

async function queryRow(id, options) {
    const messages = id === 'B08' ? twoTurns(options) : exchange(id, options);
    const evidence = await inspect(messages, () => source, candidate, [invocation, followCall]);
    return { group: 'query', id: 'conv_' + id, ...evidence };
}

test('B08 replays the target and checks every extra citation against reads made by that turn', async () => {
    const messages = twoTurns({ rootId: mainRoot });
    const check = async () => queryLinks(await inspect(messages, () => source, candidate, [invocation, followCall]),
        mainRoot, true);
    const original = await check();
    const extra = exchange('B08', { rootId: mainRoot, cardId: 'other' })[1];
    messages[3].content = extra.content + ' ' + messages[3].content;
    assert.equal(await check(), undefined);
    messages[3].blocks.push(extra.blocks[2]);
    assert.deepEqual(await check(), original);
    messages[1].content = extra.content + ' ' + messages[1].content;
    assert.equal(await check(), undefined); // No borrowing from the follow-up.
    messages[1].blocks.push(messages[3].blocks.pop());
    assert.deepEqual(await check(), original); // Both turns may reuse a first-turn read.
    extra.blocks[2].result.data.root_id = 'b'.repeat(32);
    assert.equal(await check(), undefined);
    delete extra.blocks[2].result.data.root_id;
    messages[3].content = extra.content;
    assert.equal(await check(), undefined); // A valid extra cannot replace the required citation.
});

test('B08 and B12 require the cited message and URI, the original snapshot and zero live reads', () => {
    const data = { root_id: mainRoot, card_id: 'tx-profile1-peer-busy', view_revision: 'b'.repeat(32), body: '80 ms' };
    const href = 'knowledge://' + mainRoot + '/card/' + data.card_id + '?revision=' + data.view_revision + '&paragraph=3';
    const url = new URL('http://localhost/api/conversations/conv_1/knowledge-snapshot');
    url.search = new URLSearchParams({ href, messageId: 'm1' });
    assert.equal(snapshotFor(url, 'conv_1', 'm1', href), true);
    assert.equal(snapshotFor(url, 'conv_2', 'm1', href), false);
    assert.equal(snapshotFor(url, 'conv_1', 'm2', href), false);
    assert.equal(snapshotFor(url, 'conv_1', 'm1', href.slice(0, -1) + '4'), false);
    assert.equal(checkSnapshot(href, data, 0).reads, 0);
    for (const field of Object.keys(data)) assert.throws(() => checkSnapshot(href, { ...data, [field]: '' }, 0));
    assert.throws(() => checkSnapshot(href, data, 1));
    const req = operation => ({ url: () => 'http://localhost/api/knowledge/operation', method: () => 'POST',
        postDataJSON: () => ({ operation }) });
    for (const op of ['read', 'published-read', 'published-read-path']) assert.equal(liveRead(req(op)), true);
    assert.equal(liveRead(req('overview')), false);
    assert.equal(liveRead({ url: () => 'http://localhost/api/knowledge/read-context' }), true);
    assert.equal(liveRead({ url: () => url.href }), false);
});

test('B08 requires an independent source follow-up and keeps the natural first answer isolated', async () => {
    const run = async (edit, call = followCall) => {
        const messages = twoTurns({ rootId: mainRoot });
        edit(messages);
        const row = await inspect(messages, () => source, candidate, [invocation, call]);
        return row.queryCase === 'B08' && verifiedQuery(row, mainRoot, true);
    };
    assert.equal(await run(() => {}), true);
    assert.equal(await run(m => { m[3].blocks[0].toolName = 'Command'; }), true);
    assert.equal(await run(() => {}, { ...followCall, triggerMessageId: 'u' }), false);
    assert.equal(await run(() => {}, { ...followCall, status: 'failed' }), false);
    assert.equal(await run(m => m.splice(2)), false);
    assert.equal(await run(m => { m[2].content = '换个话题'; }), false);
    assert.equal(await run(m => { m[3].blocks[0].status = 'error'; }), false);
    assert.equal(await run(m => { m[3].blocks = [hit, card]; }), false);
    assert.equal(await run(m => { m[3].content = 'Confirmed'; }), false);
    assert.equal(await run(m => { m[3].content = '<!-- ' + m[3].content + ' -->'; }), false);
    assert.equal(await run(m => { m[3].content = m[3].content.replace(mainRoot, 'b'.repeat(32)); }), false);
    assert.equal(await run(m => { m[3].content = m[3].content.replace('revision=B08', 'revision=old'); }), false);
    assert.equal(await run(m => { m[1].content = 'No citation'; }), false);
    assert.equal(await run(m => { m[3].blocks.push(...m[1].blocks.splice(0)); }), false);
});

test('B09 cannot use sample Markdown as a delivered citation', async () => {
    const messages = exchange('B09', { rootId: mainRoot });
    const link = messages[1].content;
    for (const content of ['~~~md\n' + link + '\n~~~', '<!-- ' + link + ' -->', '    ' + link, '!' + link]) {
        messages[1].content = content;
        const row = await inspect(messages, () => source, candidate, [invocation]);
        assert.equal(verifiedQuery(row, mainRoot), false, content);
    }
});

test('each weekly question needs its own relevant search, read and final citation', async () => {
    const rows = await Promise.all(['B08', 'B09', 'B12'].map(id => queryRow(id)));
    const errors = proof => validate(proof, [query]).missing.filter(s => /^B\d+/u.test(s));
    assert.deepEqual(errors(rows), []);
    for (const row of rows) {
        const rest = rows.filter(other => other !== row);
        for (const proof of [rest, [...rows, row], [...rest, await queryRow(row.queryCase, { cite: false })]]) {
            assert.equal(errors(proof).length, 1);
            assert.ok(errors(proof)[0].startsWith(row.queryCase));
        }
    }
    assert.equal(verifiedQuery(await queryRow('B08', { cardId: 'profile2' })), false);
    assert.equal(verifiedQuery(await queryRow('B09', { body: 'unrelated card' })), false);
    assert.equal(verifiedQuery(await queryRow('B12', { body: 'Old threshold: 80 ms' })), false);
});

test('a reviewer read in L cannot substitute for the independent reviewer in P', async () => {
    const proof = ['setup', 'capture', 'commit'].map(group => ({ group,
        reads: [{ skill: 'hs-knowledge-' + group, role: 'coder' }] }));
    proof.push(...await auditRows());
    for (const id of ['B08', 'B09', 'B12']) proof.push(await queryRow(id));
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
        else if (url.pathname.endsWith('/messages')) send({ messagesPage: { total: 4 },
            messages: [twoTurns({ rootId:mainRoot })[Number(url.searchParams.get('offset'))]] });
        else if (url.pathname === '/api/invocations') send({ pagination: { totalPages: 2 }, records:
            url.searchParams.get('page') === '2' ? [invocation] : [followCall] });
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
    assert.equal(report.sessions[0].createdAt, new Date(createdAt).toISOString());
    const firstCall = report.sessions[0].invocations.find(c => c.id === invocation.id);
    assert.equal(firstCall.startedAt, new Date(invocation.startedAt).toISOString());
    assert.equal(firstCall.finishedAt, new Date(invocation.finishedAt).toISOString());
    assert.equal(verifiedQuery(report.sessions[0]), true);
    assert.equal(report.sessions[0].queryCase, 'B08');
    assert.deepEqual(report.missing.filter(s => /^B\d+/u.test(s)).map(s => s.slice(0, 3)), ['B09', 'B12']);
    assert.equal(report.sessions[0].followUp.invocation, followCall.id);
    assert.equal(requested.filter(p => p.endsWith('/messages')).length, 4);
    assert.equal(report.sessions[0].reads[0].blob, blob);
    assert.equal(report.queryRootId, undefined);
    const project = verification => collect('http://127.0.0.1:' + server.address().port,
        { ...manifest, projectBinding: { candidate: true } }, { query: ['conv_query'] }, current, verification);
    const verify = { stage: 'verify', status: 'PASS', projectBinding: true, projectProof: { rootId: mainRoot } };
    await assert.rejects(project(), /project verification/u);
    await assert.rejects(project({ ...verify, status: 'FAIL' }), /project verification/u);
    await assert.rejects(project({ ...verify, projectProof: { rootId: 'alpha' } }), /invalid verified/u);
    const valid = await project(verify);
    assert.equal(valid.queryRootId, mainRoot);
    assert.equal(valid.missing.some(s => s.startsWith('B08 ')), false);
    const wrong = await project({ ...verify, projectProof: { rootId: 'b'.repeat(32) } });
    assert.equal(wrong.missing.some(s => s.startsWith('B08 ')), true);
});
