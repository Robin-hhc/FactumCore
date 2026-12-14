'use strict';
// Read-only proof collection for the candidate host. Never sends user messages.
const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { execFileSync } = require('node:child_process');
const assert = require('node:assert/strict');
const { allMessages, allInvocations } = require('../acceptance/openflow.cjs');
const routes = require('./routes.json');
const queryCases = Object.entries(require('./cases.json')).filter(([, spec]) => spec.queryPrompt);
const hash = str => createHash('sha256').update(str).digest('hex');
const read = file => JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/u, ''));
const groups = ['setup', 'query', 'capture', 'maintain', 'commit', 'ingest', 'lint'];

async function get(base, route) {
    const r = await fetch(base + '/api/' + route, { redirect: 'error', signal: AbortSignal.timeout(60000) });
    if (!r.ok) throw Error('Cannot read ' + route + ' HTTP ' + r.status);
    return r.json();
}

// Read only immutable Git objects from the frozen inventory, never the checkout's
// SKILL.md. A single Command result can contain several files or shell framing.
function candidateFiles(skills) {
    const cache = new Map();
    return name => {
        if (!Object.hasOwn(skills, name)) return null;
        if (!cache.has(name)) {
            const blob = skills[name];
            assert.match(blob, /^[a-f0-9]{40}$/u);
            const frozen = path.join(__dirname, 'expected-skills', blob);
            const bytes = fs.existsSync(frozen) ? fs.readFileSync(frozen) : execFileSync('git', ['cat-file', 'blob', blob], {
                cwd: path.resolve(__dirname, '../..'), windowsHide: true
            });
            assert.equal(createHash('sha1').update('blob ' + bytes.length + '\0').update(bytes).digest('hex'), blob);
            const body = bytes.toString('utf8').replace(/\r\n/gu, '\n').trimEnd();
            assert.ok(body.split('\n').some(line => line.trim() === 'name: ' + name), 'Wrong frozen Skill file: ' + name);
            cache.set(name, { blob, body });
        }
        return cache.get(name);
    };
}

function* blocks(rows) {
    for (const row of rows || []) {
        if (row.type === 'tool' || row.toolName) yield row;
        yield* blocks(row.children);
        yield* blocks(row.blocks);
    }
}

const stamp = value => typeof value === 'number' ? value : Date.parse(value);

// OpenFlow joins progress and delivery in msg.content. Only the text after
// the last tool is the answer when ordered content blocks are available.
function finalLinks(msg) {
    const parts = msg.contentBlocks || msg.blocks || [];
    const lastTool = parts.findLastIndex(b => b.type === 'tool' || b.toolName);
    const text = parts.some(b => b.type === 'content')
        ? parts.slice(lastTool + 1).filter(b => b.type === 'content').map(b => b.content).join('')
        : msg.content || '';
    const visible = text.replace(/```[\s\S]*?```|`[^`\n]*`/gu, '');
    return [...visible.matchAll(/\[[^\n]+?\]\((knowledge:\/\/[^\s)]+)\)/gu)].map(m => m[1]);
}

const normalize = text => text.normalize('NFKC').replace(/[\s\p{P}]/gu, '').toLowerCase();

// Sirius gets a generated ID at ingest. The busy card keeps its ID across patrol.
function relevantCard(queryCase, data) {
    if (queryCase === 'B09') return data.body.includes('SIRIUS-BETA');
    if (queryCase === 'B08' || queryCase === 'B12') {
        return data.card_id === 'tx-profile1-peer-busy' && (queryCase === 'B08' || /(?<!\d)84(?!\d)/u.test(data.body));
    }
    return true;
}

async function inspect(messages, resultFor, candidate, invocations) {
    const reads = [], tools = new Set(), citations = [], queries = [];
    const calls = new Map(invocations.map(row => [row.id, row]));
    const question = messages.findLast(m => m.senderType === 'user');
    const queryCase = queryCases.find(([, spec]) => normalize(spec.queryPrompt) === normalize(question?.content || ''))?.[0];
    const answer = messages.findLast(m => m.senderType === 'ai' && m.senderId === 'coder');
    for (const msg of messages) {
        if (msg.senderType !== 'ai') continue;
        const call = calls.get(msg.invocationId);
        if (!call || call.aiId !== msg.senderId || call.status !== 'succeeded') continue;
        if (msg === answer && (!question || call.triggerMessageId === question.id)) {
            for (const uri of finalLinks(msg)) citations.push({ invocation: call.id, message: msg.id, uri });
        }
        for (const block of blocks(msg.contentBlocks || msg.blocks)) {
            if (block.status !== 'success') continue;
            const tool = block.toolName || block.name || '';
            const name = block.mcpIdentity?.toolName || tool.split('/').at(-1);
            const server = block.mcpIdentity?.serverName || tool.split('/')[0];
            tools.add(name);
            const input = JSON.stringify(block.toolParams || block.arguments || {});
            const requested = [...input.matchAll(/(hs-knowledge-[a-z0-9-]+)[/\\]+SKILL\.md/gu)];
            const query = ['openflow-knowledge', 'knowledge-mcp'].includes(server)
                && ['knowledge_search', 'knowledge_read'].includes(name);
            if (!requested.length && !query) continue;
            const body = block.resultRef ? await resultFor(block.resultRef) : block.toolResult ?? block.result;
            if (query) {
                const result = typeof body === 'string' ? JSON.parse(body) : body;
                if (result?.status !== 'ok') continue;
                const data = result.data;
                if (name === 'knowledge_search' && result.phase === 'searched') {
                    for (const match of data.matches) queries.push({ invocation: call.id, name, card: match.card_id });
                } else if (name === 'knowledge_read' && result.phase === 'read' && data.body) {
                    queries.push({ invocation: call.id, name, card: data.card_id, relevant: relevantCard(queryCase, data),
                        uris: [data.citation_uri, ...(data.passages || []).map(p => p.citation_uri)].filter(Boolean) });
                }
                continue;
            }
            const text = typeof body === 'string' ? body : body?.stdout;
            if (typeof text !== 'string') continue;
            for (const [, skill] of requested) {
                const file = candidate(skill);
                if (file && text.replace(/\r\n/gu, '\n').includes(file.body)) {
                    reads.push({ skill, role: msg.senderId, message: msg.id, invocation: call.id,
                        blob: file.blob, sha256: hash(text) });
                }
            }
        }
    }
    return { reads, tools: [...tools], citations, queries, queryCase };
}

function verifiedQuery(row) {
    return row.reads.some(read => read.skill === 'hs-knowledge-query' && read.role === 'coder'
        && row.queries.some((card, index) => card.name === 'knowledge_read' && card.invocation === read.invocation && card.relevant
            && row.queries.slice(0, index).some(hit => hit.name === 'knowledge_search' && hit.invocation === read.invocation && hit.card === card.card)
            && row.citations.some(ref => ref.invocation === read.invocation && card.uris.includes(ref.uri))));
}

function validate(proof, expected) {
    const missing = [];
    const covered = new Set();
    for (const key of groups) {
        const rows = proof.filter(s => s.group === key);
        if (!rows.length) missing.push(key + ': no conversation');
        const map = routes['hs-knowledge-' + key];
        for (const row of rows) {
            if (!map) {
                const skill = 'hs-knowledge-' + key;
                if (row.reads.some(x => x.skill === skill && x.role === 'coder')) covered.add(skill);
                continue;
            }
            for (const edge of row.exits) {
                const spec = map[edge.node];
                if (!spec || !Object.hasOwn(spec[2], edge.exitId)) {
                    missing.push(row.id + ': unexpected exit ' + edge.node + '.' + edge.exitId);
                    continue;
                }
                if (row.reads.some(r => r.skill === spec[0] && r.role === spec[1])) covered.add(spec[0]);
            }
        }
        if (key === 'query') {
            for (const row of rows) if (!row.queryCase) missing.push(row.id + ': query question does not match a weekly prompt');
            for (const [id] of queryCases) {
                const matches = rows.filter(row => row.queryCase === id);
                if (matches.length !== 1) missing.push(id + ': expected one query conversation, found ' + matches.length);
                else if (!verifiedQuery(matches[0])) missing.push(id + ' ' + matches[0].id
                    + ': need candidate Query Skill, MCP search, matching read and final answer link in one invocation');
            }
        }
        if (map) {
            // The same P skills also appear in L. A good L receipt must not
            // conceal the lack of an independent reviewer in the direct P run.
            for (const [node, [skill, role]] of Object.entries(map)) {
                if (!rows.some(row => row.exits.some(edge => edge.node === node)
                    && row.reads.some(r => r.skill === skill && r.role === role))) {
                    missing.push(key + ': ' + node + ' requires ' + skill + ' by ' + role);
                }
            }
            const actual = new Set(rows.flatMap(r => r.exits.map(e => e.node + '.' + e.exitId)));
            const required = ['prepare_sources.prepared', 'plan_change.content_planned', 'materialize_view.ready',
                'lint_view.passed', 'apply_view.completed'];
            if (key === 'lint') required.push('plan_patrol.needs_ingest', 'plan_patrol.needs_maintenance',
                'prepare_maintenance.mechanical_prepared', 'prepare_maintenance.prepared', 'repair_cards.ready',
                'review_maintenance.passed', 'apply_maintenance.completed', 'refresh_index.reindexed',
                'plan_patrol.unchanged', 'complete_patrol.completed');
            for (const item of required) if (!actual.has(item)) missing.push(key + ': ' + item);
        }
    }
    for (const id of expected) if (!covered.has(id)) missing.push(id);
    for (const id of covered) if (!expected.includes(id)) missing.push('unexpected ' + id);
    return { status: missing.length ? 'INCOMPLETE' : 'PASS', skills: [...covered].sort(), missing };
}

function candidateStart(manifest, upgrade) {
    const prepared = stamp(manifest.prepared);
    assert.ok(Number.isFinite(prepared), 'Invalid preparation time');
    if (!upgrade) return prepared;
    assert.ok(upgrade.stage === 'update' && upgrade.status === 'PASS' && stamp(upgrade.startedAt) >= prepared
        && stamp(upgrade.finishedAt) >= stamp(upgrade.startedAt), 'Missing candidate update receipt');
    return stamp(upgrade.finishedAt);
}

async function collect(base, manifest, sessions, upgrade) {
    const u = new URL(base);
    assert.ok(u.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(u.hostname)
        && base === u.origin, 'Use an isolated loopback host origin');
    const proof = [], seen = new Set(), earliest = candidateStart(manifest, upgrade);
    const candidate = candidateFiles(manifest.skills);
    for (const group of groups) {
        const ids = sessions[group] || [];
        assert.ok(Array.isArray(ids), group);
        for (const id of ids) {
            assert.ok(/^conv_[a-zA-Z0-9_-]+$/.test(id) && !seen.has(id), 'Invalid or duplicate conversation');
            seen.add(id);
            const ctx = { config: { baseUrl: base } };
            const prefix = 'conversations/' + id;
            const { conversation } = await get(base, prefix + '?messageLimit=1');
            assert.ok(conversation.id === id && stamp(conversation.createdAt) >= earliest,
                'Use a fresh candidate conversation, not an older compatibility session: ' + id);
            const [{ messages }, invocations, asks] = await Promise.all([
                allMessages(ctx, id), allInvocations(ctx, id), get(base, prefix + '/openflow-ask-user')
            ]);
            assert.ok(invocations.length && invocations.every(v => v.status === 'succeeded'
                && stamp(v.startedAt) >= earliest && stamp(v.finishedAt) >= stamp(v.startedAt)),
                'Stale, unfinished or failed call in ' + id);
            assert.ok(Array.isArray(asks.requests) && asks.requests.every(v => ['answered', 'cancelled', 'expired'].includes(v.status)),
                'Pending user action in ' + id);
            const evidence = await inspect(messages, async ref =>
                (await get(base, prefix + '/tool-results/' + encodeURIComponent(ref))).result, candidate, invocations);
            const exits = [];
            if (routes['hs-knowledge-' + group]) {
                const rt = (await get(base, prefix + '/workflow-runtime')).workflowRuntime;
                assert.equal(rt.flowState, 'completed', id);
                for (const { node, exitId } of rt.pathHistory) exits.push({ node, exitId });
            }
            proof.push({ id, group, createdAt: conversation.createdAt, calls: invocations.length,
                invocations: invocations.map(({ id, aiId, startedAt, finishedAt }) => ({ id, aiId, startedAt, finishedAt })),
                exits, ...evidence });
        }
    }
    return { ...validate(proof, Object.keys(manifest.skills)), sessions: proof,
        candidateTree: manifest.sources.factumcore.tree, notBefore: new Date(earliest).toISOString(), capturedAt: new Date().toISOString() };
}

async function main(base, run, cell, list) {
    assert.match(cell, /^(?:linux|windows-ssh)-(?:cold|upgrade)$/);
    const upgrade = cell.endsWith('-upgrade') ? read(path.join(run, cell, 'update', 'browser.json')) : null;
    const proof = await collect(base, read(path.join(run, 'sources.json')), read(list), upgrade);
    proof.cell = cell;
    const file = path.join(run, cell, 'skills.json');
    const target = proof.status === 'PASS' ? file : file + '.' + Date.now() + '.partial';
    fs.writeFileSync(target, JSON.stringify(proof, null, 2) + '\n', { flag: 'wx' });
    console.log(target, proof.status, proof.skills.length, proof.missing);
    if (proof.status !== 'PASS') process.exitCode = 1;
}
module.exports = { candidateFiles, candidateStart, inspect, validate, collect, verifiedQuery };
if (require.main === module) main(...process.argv.slice(2)).catch(e => { console.error(e); process.exitCode = 1; });
