'use strict';
// Read-only proof collection for the candidate host. Never sends user messages.
const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { execFileSync } = require('node:child_process');
const assert = require('node:assert/strict');
// The exported controller carries the same locked parser for browser-only machines.
const mcp = '../../himate/himate-tools/knowledge-mcp';
const markedModule = fs.existsSync(path.join(__dirname, mcp, 'package-lock.json'))
    ? mcp + '/node_modules/marked/lib/marked.esm.js' : './marked.mjs';
const { allMessages, allInvocations } = require('../acceptance/openflow.cjs');
const { configuration } = require('./browser.cjs');
const { hoverCitation, withReader, openLatest, checkPassage, verifyDelivery, excerptDigest } = require('./citation-hover.cjs');
const { scopeHeaders } = require('./projects.cjs');
const routes = require('./routes.json');
const queryCases = Object.entries(require('./cases.json')).filter(([, spec]) => spec.queryPrompt);
const multiPrompts = require('./cases.json').B08.multiPrompts;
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
// OpenFlow stores conversation creation in milliseconds and may return ISO times for individual calls.
const isoTime = value => new Date(stamp(value)).toISOString();

// Match OpenFlow's visible Markdown boundaries, then apply the weekly rule
// that progress before the last main tool is not part of the final answer.
function deliveryBlocks(msg, full = false, positions = []) {
    const parts = msg.contentBlocks || msg.blocks || [];
    if (!parts.some(b => b.type === 'content')) {
        positions.push(parts.length);
        return [msg.content || ''];
    }
    const main = b => !b.parentToolUseId && !b.subagentRootToolId;
    const agents = new Set(parts.filter(b => main(b) && b.type === 'tool' && b.toolName === 'Agent')
        .map(b => b.toolId || b.id).filter(Boolean));
    const lastTool = parts.findLastIndex(b => main(b) && (b.type === 'tool' || b.toolName));
    const texts = [];
    let previous = -1;
    for (let i = full ? 0 : lastTool + 1; i < parts.length; i++) {
        const b = parts[i];
        if (agents.has(b.subagentRootToolId)) continue;
        if (!main(b) || b.type !== 'content') {
            previous = -1;
            continue;
        }
        // Only the children grouped under an actual Agent can split one link.
        if (previous >= 0 && i > previous + 1) texts[texts.length - 1] += b.content || '';
        else {
            positions.push(i);
            texts.push(b.content || '');
        }
        previous = i;
    }
    return texts;
}

function deliveredText(msg) {
    return deliveryBlocks(msg).join('\n\n');
}

async function delivery(msg) {
    const { marked } = await import(markedModule);
    const positions = [];
    const blocks = deliveryBlocks(msg, true, positions);
    const finalStart = blocks.length - deliveryBlocks(msg).length;
    const links = [];
    const add = (block, uri, raw, compliant) => {
        if (/^(?:knowledge:|#knowledge-card=)/iu.test(uri)) {
            links.push({ block, position: positions[block], index: links.length, uri, raw, compliant });
        }
    };
    for (const [block, text] of blocks.entries()) {
        marked.walkTokens(marked.lexer(text), token => {
            // An image's alt text can itself contain link tokens, never clickable anchors.
            if (token.type === 'image') token.tokens = [];
            if (token.type === 'link') {
                add(block, token.href, token.raw, Boolean(token.text.trim() && token.href.startsWith('knowledge://')
                    && token.raw.endsWith('](' + token.href + ')')));
            }
            // Keep non-standard anchors for the occurrence audit. The browser independently
            // checks which destinations were actually rendered, including duplicate URLs.
            if (token.type === 'html' && !token.raw.startsWith('<!--')) {
                for (const m of token.raw.matchAll(/<a\b[^>]*?\shref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))[^>]*>/giu)) {
                    add(block, (m[1] ?? m[2] ?? m[3]).replaceAll('&amp;', '&'), m[0], false);
                }
            }
        });
    }
    return { blocks, finalStart, links };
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

// OpenFlow can retain the CLI payload, a complete MCP response, or its JSON
// text. null is a reported failure, undefined is missing or unusable evidence.
function toolResult(body, audit = false) {
    const decode = value => typeof value === 'string' ? JSON.parse(value) : value;
    try {
        const response = decode(body);
        if (!audit && (response?.isError || response?.is_error)) return null;
        const result = decode(response?.structuredContent ?? response?.structured_content
            ?? (Array.isArray(response?.content) ? response.content.find(item => item.type === 'text')?.text : response));
        // The CLI deliberately exits 1 for audit findings. The MCP marks that
        // response isError. Never widen the success rules for other operations.
        if (audit && result?.phase === 'failed') return result.status === 'failed' && result.cli_exit_code === 1 ? result : null;
        if (response?.isError || response?.is_error || result?.isError || result?.is_error || result?.cli_exit_code
            || ['failed', 'error'].includes(result?.status)) return null;
        if (result?.phase === 'read' && (response.truncated || result.truncated || result.data?.truncated)) return;
        if (result?.status === 'ok') return result;
    } catch {
        return;
    }
}

function toolParams(block) {
    const decode = value => typeof value === 'string' ? JSON.parse(value) : value;
    let params;
    try {
        params = decode(block.toolParams ?? block.arguments);
        // The gateway wraps the request. Its outer fields are transport metadata.
        if (params && Object.hasOwn(params, 'arguments')) params = decode(params.arguments);
    } catch { params = undefined; }
    return params;
}

function queryIdentity(block, data, match = data) {
    const params = toolParams(block);
    // Only a single-root result can supply a shared root or revision for its hits.
    const single = Object.hasOwn(data, 'searched') ? undefined : data;
    return { rootId: match.root_id ?? single?.root_id, libraryId: match.library_id ?? single?.library_id,
        execution: data.knowledge_root, executionId: data.context?.execution_id, receiptExecutionId: data.execution_id,
        contextRoot: data.context?.root_id, contextPath: data.context?.knowledge_root,
        contextRevision: single?.context?.view_revision,
        requestRoot: params?.knowledge_root, requestLibrary: params?.library_id,
        requestCard: params?.card_id, requestRevision: params?.view_revision,
        revision: match.view_revision || single?.view_revision };
}

function projectRead(block, data, digest = false) {
    const passages = (data.passages || []).map(p => ({ paragraph: p.paragraph, uri: p.citation_uri,
        ...(p.truncated && { truncated: true }),
        ...(digest ? { excerptSha256: excerptDigest({ excerpt: p.excerpt }) } : { excerpt: p.excerpt }) }));
    return { ...queryIdentity(block, data), card: data.card_id, passages,
        uris: [data.citation_uri, ...passages.map(p => p.uri)].filter(uri => typeof uri === 'string' && uri) };
}

// The optional host log is separate from worker blocks. Keep neither Markdown
// nor model input, and never accept proof embedded in a tool's JSON payload.
const hostProof = Symbol('weekly read');
const requestKey = args => args && hash(JSON.stringify(Object.keys(args).sort().map(k => [k, args[k]])));
function gatewayReceipt({ convId, messageId, invocationId, aiId }, name, args, response) {
    const result = toolResult(response);
    const data = result?.data;
    const request = requestKey(args);
    // search.data.truncated means more hits exist beyond top_k. toolResult
    // already rejects a truncated read body. Reject partial envelopes for both.
    if (!request || result?.schema_version !== '2.0' || response.truncated || result.truncated) return;
    const origin = { convId, messageId, invocationId, aiId, request, name };
    if (name === 'knowledge_search' && args.query && result.phase === 'searched' && Array.isArray(data?.matches)) {
        const { knowledge_root, execution_id, root_id, library_id, view_revision, searched, total, context } = data;
        return { ...origin, search: { knowledge_root, execution_id, root_id, library_id, view_revision,
            ...(Object.hasOwn(data, 'searched') && { searched, total }),
            context: context && { knowledge_root: context.knowledge_root, execution_id: context.execution_id,
                root_id: context.root_id, view_revision: context.view_revision },
            failures: data.failures?.map(({ library_id, reason }) => ({ library_id, reason })),
            matches: data.matches.map(({ card_id, library_id, root_id, view_revision }) =>
                ({ card_id, library_id, root_id, view_revision })) } };
    }
    if (name !== 'knowledge_read' || !args.card_id || result.phase !== 'read'
        || typeof data?.body !== 'string' || !data.body.trim() || typeof data.citation_uri !== 'string') return;
    return { ...origin,
        relevant: queryCases.filter(([id]) => relevantCard(id, data)).map(([id]) => id),
        read: projectRead({ toolParams: args }, data, true) };
}

function queryName(block) {
    if (block.mcpIdentityStatus === 'ambiguous') return;
    const id = block.mcpIdentity;
    if (id) return ['openflow-knowledge', 'knowledge-mcp'].includes(id.serverName) ? id.toolName : undefined;
    return /^(?:mcp_)?(?:openflow-knowledge|knowledge-mcp)[/_](knowledge_(?:read|search))$/u.exec(block.toolName)?.[1];
}

function withReceipts(messages, conversationId, events = []) {
    if (!events.length) return messages;
    return messages.map(msg => {
        const matching = events.filter(e => e.convId === conversationId && e.messageId === msg.id
            && e.invocationId === msg.invocationId && e.aiId === msg.senderId);
        if (!matching.length) return msg;
        const copy = structuredClone(msg);
        const tools = [...blocks(copy.contentBlocks || copy.blocks)].filter(b => b.status === 'success'
            && queryName(b) && toolResult(b.toolResult ?? b.result) !== null);
        // A missing or ambiguous tool position cannot establish read-before-link.
        for (const b of tools) {
            const key = requestKey(toolParams(b));
            const name = queryName(b);
            const matches = matching.filter(e => e.request === key && e.name === name);
            if (key && matches.length === 1 && tools.filter(t => queryName(t) === name && requestKey(toolParams(t)) === key).length === 1) {
                b[hostProof] = matches[0];
            }
        }
        return copy;
    });
}

function readReceipts(dir) {
    return fs.readdirSync(dir, { withFileTypes: true }).filter(e => e.isFile() && e.name.endsWith('.reads.jsonl')).flatMap(({ name }) =>
        fs.readFileSync(path.join(dir, name), 'utf8').split(/\r?\n/u).filter(Boolean).map(line => JSON.parse(line)));
}

// A legacy adapter can omit context. An explicit identity must still match,
// even when the rest of the context (including execution_id) is missing.
function matchingReceipt(q, target) {
    const validId = value => typeof value === 'string' && value.trim().length > 0;
    return q.rootId === target.rootId
        && (q.execution === undefined || q.execution === target.execution)
        && (q.contextPath === undefined || q.contextPath === target.execution)
        && (q.contextRoot === undefined || q.contextRoot === target.rootId)
        && (q.executionId === undefined || (validId(q.executionId)
            && q.contextRoot === target.rootId && q.contextPath === target.execution))
        && (q.receiptExecutionId === undefined || (validId(q.receiptExecutionId)
            && (q.executionId === undefined || q.receiptExecutionId === q.executionId)));
}

// The source comparison may reuse the first turn's card. It cannot supply the
// first turn's missing Skill, search, read or delivery. Verify the two files
// separately in the manual evidence, regardless of native or SSH tool names.
function sourceFollowUp(messages, calls) {
    const answer = messages.findLast(m => m.senderType === 'ai' && m.senderId === 'coder');
    const call = calls.get(answer?.invocationId);
    if (call?.status !== 'succeeded' || call.aiId !== 'coder' || call.triggerMessageId !== messages[0].id) return;
    const read = messages.some(m => m.senderType === 'ai' && m.senderId === 'coder' && m.invocationId === call.id
        && [...blocks(m.contentBlocks || m.blocks)].some(b => {
            const tool = b.mcpIdentity?.toolName || (b.toolName || b.name || '').split('/').at(-1);
            return b.status === 'success' && tool && !tool.startsWith('knowledge_') && !queryName(b);
        }));
    if (!read) return;
    return { invocation: call.id, message: answer.id };
}

async function inspect(messages, resultFor, candidate, invocations, maintain = false) {
    const calls = new Map(invocations.map(row => [row.id, row]));
    const users = messages.filter(m => m.senderType === 'user');
    if (users.length === 2 && queryCases.some(([, spec]) => spec.followUpPrompt
        && normalize(spec.queryPrompt) === normalize(users[0].content || '')
        && normalize(spec.followUpPrompt) === normalize(users[1].content || ''))) {
        const split = messages.indexOf(users[1]);
        const first = await inspectTurn(messages.slice(0, split), resultFor, candidate, calls, maintain);
        const tail = messages.slice(split);
        const followUp = sourceFollowUp(tail, calls);
        if (followUp) {
            const { queries, citations, answer } = await inspectTurn(tail, resultFor, candidate, calls, false);
            first.followUp = { ...followUp, answer, citations, uris: citations.map(c => c.uri),
                queries: queries.filter(q => q.name === 'knowledge_read' && q.invocation === followUp.invocation) };
        }
        return first;
    }
    return inspectTurn(messages, resultFor, candidate, calls, maintain);
}

async function inspectTurn(messages, resultFor, candidate, calls, maintain) {
    const reads = [], tools = new Set(), citations = [], queries = [], searches = [];
    let audit, evidence, searchAttempts = 0;
    const users = messages.filter(m => m.senderType === 'user');
    const question = users.at(-1);
    const queryCase = queryCases.find(([, spec]) => normalize(spec.queryPrompt) === normalize(question?.content || ''))?.[0];
    const answer = messages.findLast(m => m.senderType === 'ai' && m.senderId === 'coder');
    for (const msg of messages) {
        if (msg.senderType !== 'ai') continue;
        const call = calls.get(msg.invocationId);
        if (!call || call.aiId !== msg.senderId || (call.status !== 'succeeded' && !call.resumedBy)) continue;
        if (!call.resumedBy && msg === answer && (!question || call.triggerMessageId === question.id)) {
            evidence = await delivery(msg);
            for (const link of evidence.links) {
                if (link.block >= evidence.finalStart) citations.push({ invocation: call.id, message: msg.id, ...link });
            }
        }
        for (const block of blocks(msg.contentBlocks || msg.blocks)) {
            const tool = block.toolName || block.name || '';
            const host = block[hostProof];
            const name = host?.name || block.mcpIdentity?.toolName || tool.split('/').at(-1);
            const server = block.mcpIdentity?.serverName || tool.split('/')[0];
            const knowledge = Boolean(host) || (block.mcpIdentityStatus !== 'ambiguous'
                && ['openflow-knowledge', 'knowledge-mcp'].includes(server));
            // Only a completed Skill load (local or SSH) survives an Ask pause.
            // Never borrow query results or an audit for the resumed invocation.
            if (call.resumedBy && (knowledge || queryName(block))) continue;
            if ((knowledge && name === 'knowledge_search') || queryName(block) === 'knowledge_search') searchAttempts++;
            if ((knowledge && name === 'knowledge_read') || queryName(block) === 'knowledge_read') {
                const position = msg === answer ? (msg.contentBlocks || msg.blocks).indexOf(block) : -1;
                if (host) {
                    tools.add(host.name);
                    queries.push({ ...host.read, invocation: call.id, name: host.name, position, proof: 'gateway',
                        relevant: !queryCase || host.relevant.includes(queryCase) });
                    continue;
                }
                // Keep only the request identity on failure. Never infer a target
                // or accept a citation from a failed/truncated response.
                const result = block.status === 'success' && (block.resultRef || !block.truncated)
                    ? toolResult(block.resultRef && knowledge ? await resultFor(block.resultRef) : block.toolResult ?? block.result)
                    : undefined;
                const data = knowledge && result?.data;
                if (result?.phase !== 'read' || typeof data?.body !== 'string' || !data.body.trim()) {
                    queries.push({ invocation: call.id, name: 'knowledge_read', position,
                        ...(block.status === 'error' || result === null ? { failed: true } : { unverified: true }),
                        ...queryIdentity(block, {}), uris: [], passages: [] });
                    continue;
                }
                tools.add(name);
                queries.push({ invocation: call.id, name, position,
                    relevant: relevantCard(queryCase, data), ...projectRead(block, data) });
                continue;
            }
            const checking = maintain && knowledge && call.aiId === 'coder' && users.length === 1
                && call.triggerMessageId === question.id && name === 'knowledge_maintain_audit';
            if (block.status !== 'success' && !(checking && block.status === 'error')) continue;
            const input = JSON.stringify(block.toolParams || block.arguments || {});
            const requested = [...input.matchAll(/(hs-knowledge-[a-z0-9-]+)[/\\]+SKILL\.md/gu)];
            if (!call.resumedBy) tools.add(name);
            const query = knowledge && name === 'knowledge_search';
            const listing = knowledge && name === 'knowledge_source_list' && audit?.sourceId
                && audit.invocation === call.id && toolParams(block)?.source_id === audit.sourceId;
            if (!requested.length && !query && !checking && !listing) continue;
            const body = host?.search ? undefined : block.resultRef ? await resultFor(block.resultRef) : block.toolResult ?? block.result;
            if (checking || listing) {
                const result = toolResult(body, checking);
                const data = result?.data;
                if (checking) {
                    audit = undefined;
                    if (!Array.isArray(data?.findings)) continue;
                    const { phase } = result;
                    if (block.status === 'success' && phase === 'passed' && data.findings.length === 0) {
                        audit = { invocation: call.id, phase, rootId: data.context?.root_id };
                    } else if (phase === 'failed' && data.findings.length === 1) {
                        const gap = data.findings[0];
                        if (gap?.code === 'SOURCE_MISSING' && gap.source_id && /^docs-raw\/(?:[^/]+\/)*weekly\.md$/u.test(gap.path)) {
                            audit = { invocation: call.id, phase, sourceId: gap.source_id, path: gap.path };
                        }
                    }
                } else if (result?.phase === 'listed' && data?.source?.source_id === audit.sourceId
                    && data.source.path === audit.path && Array.isArray(data.cards)) {
                    // A failed audit has no success context. Its matching source lookup pins the root.
                    audit.rootId = data.context?.root_id;
                    audit.cards = data.cards.map(card => card.id).filter(Boolean);
                }
                continue;
            }
            if (query) {
                const result = host?.search ? { phase: 'searched', data: host.search } : toolResult(body);
                if (!result?.data) continue;
                const data = result.data;
                if (result.phase === 'searched' && Array.isArray(data.matches)) {
                    // Preserve call boundaries even for empty results. A pair of
                    // scoped calls is not proof of one project-wide search.
                    const params = toolParams(block);
                    const searchIndex = searches.length;
                    searches.push({ invocation: call.id, ...(host && { proof: 'gateway' }), defaultScope: typeof params?.query === 'string'
                        && Boolean(params.query.trim()) && !Object.hasOwn(params, 'knowledge_root')
                        && !Object.hasOwn(params, 'library_id'), searched: data.searched, total: data.total,
                        failures: Array.isArray(data.failures) ? data.failures.length : undefined,
                        ...(Array.isArray(data.failures) && data.failures.length && {
                            failed: data.failures.map(f => ({ libraryId: f.library_id, reason: f.reason }))
                        }) });
                    for (const match of data.matches) queries.push({ invocation: call.id, name, card: match.card_id,
                        searchIndex, ...queryIdentity(block, data, match) });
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
    return { reads, tools: [...tools], ...(evidence?.links.length && { answer: evidence }), citations, queries, searches, searchAttempts, queryCase, ...(audit && { audit }) };
}

// As in OpenFlow, an incomplete passage index cannot establish a unique location.
// The original whole-card URI remains usable.
function validPassageIndex(card, base) {
    return card.passages.length > 0 && card.passages.every((p, i) => !p.truncated && p.paragraph === i + 1
        && p.uri === base + '&paragraph=' + (i + 1));
}

// Match the exact citation returned by the MCP, including its optional passage.
// The root is from the A binding after restart, independent of the agent's read.
function matchesRoot(card, uri, rootId) {
    rootId ??= card.rootId ?? card.contextRoot;
    if (card.failed || card.unverified || !/^[a-f0-9]{32}$/u.test(rootId) || !card.revision || !card.card) return false;
    const agree = (...values) => new Set(values.filter(v => v !== undefined)).size <= 1;
    if (!agree(rootId, card.rootId, card.contextRoot) || !agree(card.execution, card.contextPath, card.requestRoot)
        || !agree(card.executionId, card.receiptExecutionId) || !agree(card.libraryId, card.requestLibrary)
        || !agree(card.card, card.requestCard) || !agree(card.revision, card.requestRevision, card.contextRevision)) return false;
    const base = 'knowledge://' + rootId + '/card/' + encodeURIComponent(card.card)
        + '?revision=' + encodeURIComponent(card.revision);
    return card.uris[0] === base && (uri === base || (validPassageIndex(card, base)
        && card.passages.some(p => p.uri === uri && excerptDigest(p))));
}

function sameReadTarget(attempt, prior, rootId) {
    const revision = attempt.requestRevision ?? attempt.revision;
    if ((attempt.requestCard ?? attempt.card) !== prior.card || (revision && revision !== prior.revision)) return false;
    if (attempt.requestLibrary) return attempt.requestLibrary === (prior.requestLibrary ?? prior.libraryId);
    if (attempt.requestRoot) return attempt.requestRoot === (prior.requestRoot ?? prior.execution ?? prior.contextPath);
    // A single-library request can omit its scope. A malformed multi-library
    // call without any target cannot invalidate every same-ID card.
    if (!prior.requestLibrary && !prior.requestRoot && !prior.libraryId) return true;
    const root = attempt.rootId ?? attempt.contextRoot;
    return Boolean(root && root === (prior.rootId ?? prior.contextRoot ?? rootId));
}

// A correct mandatory citation cannot vouch for another link. Allow additional
// reads and reuse across turns, but never borrow a later or unrelated receipt.
function allCitationsRead(turns, rootId, allowed = () => true) {
    const seen = new Map(), excerpts = new Map();
    for (const turn of turns) {
        const reads = [], failed = [];
        for (const q of turn.queries || []) {
            if (q.name !== 'knowledge_read' || q.invocation !== turn.invocation) continue;
            if (!q.failed && allowed(q) && matchesRoot(q, q.uris[0], rootId)) reads.push(q);
            else failed.push(q);
        }
        // A partial index invalidates only that root/card/revision's passage links,
        // even if another read in the same turn had a complete index.
        const wholeOnly = new Set(reads.filter(q => !validPassageIndex(q, q.uris[0])).map(q => q.uris[0]));
        // Remove matching history before considering this turn's successful
        // retries, independent of the order in which their results arrived.
        for (const [uri, prior] of seen) {
            if ((uri !== prior.uris[0] && wholeOnly.has(prior.uris[0]))
                || failed.some(q => sameReadTarget(q, prior, rootId))) seen.delete(uri);
        }
        const available = new Map([...seen.keys()].map(uri => [uri, -1]));
        for (const q of reads) {
            const mapping = !wholeOnly.has(q.uris[0]);
            for (const [index, uri] of q.uris.entries()) {
                const excerpt = index ? excerptDigest(q.passages[index - 1]) : undefined;
                if (index && (!mapping || !excerpt?.trim())) continue;
                if (!available.has(uri)) available.set(uri, q.position);
                if (excerpts.has(uri) && excerpts.get(uri) !== excerpt) {
                    seen.delete(uri);
                    excerpts.set(uri, false);
                } else {
                    excerpts.set(uri, excerpt);
                    seen.set(uri, q);
                }
            }
        }
        if (!turn.citations.every(c => c.invocation === turn.invocation && c.compliant && seen.has(c.uri))
            || !turn.answer?.links.every(c => seen.has(c.uri) && available.get(c.uri) < c.position)) return false;
    }
    return true;
}

function queryLinks(row, rootId, requireFollowUp) {
    const invocation = row.citations[0]?.invocation;
    const turns = [{ ...row, invocation }];
    if (requireFollowUp && row.followUp) {
        const follow = row.followUp;
        turns.push(follow);
    }
    if (!invocation || !allCitationsRead(turns, rootId)) return;
    for (const [index, card] of row.queries.entries()) {
        if (card.name !== 'knowledge_read' || !card.relevant || (rootId && card.rootId && card.rootId !== rootId)) continue;
        if (!row.reads.some(read => read.skill === 'hs-knowledge-query' && read.role === 'coder'
            && read.invocation === card.invocation)) continue;
        if (!row.queries.slice(0, index).some(hit => hit.name === 'knowledge_search' && hit.invocation === card.invocation
            && hit.card === card.card && (!rootId || !hit.rootId || hit.rootId === rootId)
            && (!hit.revision || hit.revision === card.revision))) continue;
        const exact = uri => card.uris.includes(uri) && matchesRoot(card, uri, rootId);
        const first = row.citations.find(ref => ref.invocation === card.invocation && exact(ref.uri));
        if (!first) continue;
        const required = { invocation: first.invocation, message: first.message, uri: first.uri };
        if (!requireFollowUp) return [required];
        const follow = row.followUp;
        if (!follow?.invocation || follow.invocation === card.invocation) continue;
        const uri = follow.uris.find(exact);
        if (uri) return [required, { message: follow.message, uri }];
    }
}

function verifiedQuery(row, rootId, requireFollowUp = false) {
    return Boolean(queryLinks(row, rootId, requireFollowUp));
}

// Replay B08 after patrol. A live read would now return 84 ms instead of 80.
async function replaySingle(page, row, rootId, shot, target) {
    const results = [];
    for (const { message, uri } of queryLinks(row, rootId, true)) {
        const item = await hoverCitation(page, row.id, message, uri, true, () => shot(results.length));
        assert.match(item.text, /(?<!\d)80\s*(?:ms|毫秒)/iu);
        assert.doesNotMatch(item.text, /(?<!\d)84\s*(?:ms|毫秒)/iu);
        checkPassage(item, row.queries);
        results.push(item);
    }
    const [before] = results;
    // R was unlinked and restored during B07. Use its current grant, never the old revision.
    const { projects } = await get(new URL(page.url()).origin, 'knowledge/projects');
    const project = projects.find(p => p.id === target.projectId);
    assert.equal(project.mainId, target.libraryId);
    const grant = scopeHeaders(project, target.libraryId)['X-OpenFlow-Main-Revision'];
    const latest = await openLatest(page, row.id, before.message, { label: 'A', uri: before.uri });
    assert.equal(latest.rootId, rootId);
    assert.equal(latest.card, before.snapshot.card);
    assert.match(latest.revision, /^[a-f0-9]{32}$/u);
    assert.notEqual(latest.revision, before.snapshot.revision);
    assert.equal(latest.projectId, target.projectId);
    assert.equal(latest.libraryId, target.libraryId);
    assert.equal(latest.libraryRevision, grant);
    assert.match(latest.text, /(?<!\d)84\s*(?:ms|毫秒)/iu);
    await shot(2);
    await page.locator('.app-nav-button[data-app-view="conversation"]').click();
    const after = await hoverCitation(page, row.id, before.message, before.uri, true, () => shot(3));
    assert.deepEqual(after, before);
    row.transition = { grant, latest, after };
    return results;
}

// The first answer establishes provenance. Follow-ups may reuse the same
// readings, but every delivered link must match the exact original receipt.
async function inspectMulti(messages, resultFor, candidate, invocations, smoke, native, partial = false) {
    const targets = ['P-linked-A', 'P-linked-B'].map(phase => smoke.visits.find(v => v.phase === phase));
    assert.equal(smoke.status, 'PASS');
    assert.ok(targets.every(v => v?.projectId === smoke.projects.P.projectId && v.execution && v.libraryRevision));
    const prompts = partial ? [require('./cases.json').B08.partialPrompt] : multiPrompts;
    return inspectLinked(messages, resultFor, candidate, invocations, targets, native, prompts, smoke.cardId, partial);
}

async function inspectLinked(messages, resultFor, candidate, invocations, targets, native, prompts, cardId, partial = false) {
    const users = messages.filter(m => m.senderType === 'user');
    assert.deepEqual(users.map(m => normalize(m.content)), prompts.map(normalize), 'Unexpected dual-library turns');
    assert.equal(targets.length, 2);
    for (const key of ['rootId', 'libraryId', 'execution']) assert.notEqual(targets[0][key], targets[1][key]);
    const turns = [];
    for (const [index, user] of users.entries()) {
        const slice = messages.slice(messages.indexOf(user), index + 1 === users.length ? undefined : messages.indexOf(users[index + 1]));
        const turn = await inspect(slice, resultFor, candidate, invocations);
        const id = turn.citations[0]?.invocation;
        assert.ok(id && !turns.some(t => t.invocation === id), 'Expected citations in a distinct successful answer');
        if (index === 1) {
            const followUp = sourceFollowUp(slice, new Map(invocations.map(v => [v.id, v])));
            assert.equal(followUp?.invocation, id, 'Missing separate source check on follow-up');
        }
        turns.push({ invocation: id, ...turn });
    }
    const first = turns[0];
    assert.ok(first.reads.some(r => r.role === 'coder' && r.skill === 'hs-knowledge-query' && r.invocation === first.invocation),
        'Missing candidate Query Skill in first dual-library turn');
    // Refining a keyword is allowed. Both same-ID hits must come from
    // one complete response, followed by reads of those exact versions.
    const batches = first.searches.map((s, i) => ({ ...s, index: i })).filter(s => s.invocation === first.invocation);
    // The isolated failure turn must expose B's timeout, never a stitched or retried answer.
    const expected = partial ? [targets[0]] : targets;
    if (partial) {
        assert.ok(!native && first.searchAttempts === 1 && batches.length === 1, 'Expected one partial search');
        assert.deepEqual(batches[0].failed, [{ libraryId: targets[1].libraryId, reason: 'timeout' }]);
        assert.ok(first.queries.every(q => q.failed
            ? !q.requestRoot && (!q.requestLibrary || q.requestLibrary === targets[0].libraryId)
            : q.libraryId === targets[0].libraryId && matchingReceipt(q, targets[0])),
            'Unexpected source while B is unavailable');
    }
    const batch = native ? undefined : batches.find(s => s.defaultScope && s.searched === expected.length
        && s.total === targets.length && s.failures === targets.length - expected.length && expected.every(t => first.queries.some(hit =>
            hit.searchIndex === s.index && hit.card === cardId && hit.libraryId === t.libraryId
            && hit.rootId === t.rootId && hit.revision && (!t.viewRevision || t.viewRevision === hit.revision))));
    if (!native) assert.ok(batches[0]?.defaultScope && batch, 'Missing unscoped search covering the expected libraries');
    const scoped = (q, target) => matchingReceipt(q, target) && q.revision && (native
        ? q.requestRoot === target.execution && q.execution === target.execution && q.executionId && !q.requestLibrary
        : q.requestRoot === undefined && q.libraryId === target.libraryId);
    const origins = expected.map(target => {
        const matches = q => q.invocation === first.invocation && q.card === cardId && scoped(q, target);
        const card = first.queries.find((q, i) => q.name === 'knowledge_read' && matches(q)
            && q.requestRevision === q.revision && q.requestCard === cardId
            && (!target.viewRevision || target.viewRevision === q.revision)
            && (native || q.requestLibrary === target.libraryId)
            && first.queries.slice(0, i).some(hit => hit.name === 'knowledge_search' && matches(hit)
                && hit.revision === q.revision && (native ? hit.executionId === q.executionId
                    : hit.searchIndex === batch.index && hit.requestLibrary === undefined))
            && turns.every(turn => turn.citations.some(c => c.invocation === turn.invocation && q.uris.includes(c.uri)
                && matchesRoot(q, c.uri, target.rootId))));
        assert.ok(card, 'Missing scoped search, read or citations for ' + target.phase);
        return { projectId: target.projectId, libraryId: target.libraryId, libraryRevision: target.libraryRevision,
            execution: target.execution, executionId: card.executionId, rootId: card.rootId,
            card: card.card, revision: card.revision, uris: card.uris, passages: card.passages };
    });
    const allowed = q => expected.some(t => scoped(q, t) && (native || q.requestLibrary === t.libraryId)
        && (!t.viewRevision || t.viewRevision === q.revision));
    assert.ok(allCitationsRead(turns, undefined, allowed), 'Unverified citation in a delivered answer');
    return { mode: native ? 'native' : 'aggregate', origins, turns };
}

function validate(proof, expected, rootId) {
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
        if (key === 'maintain' && rows.length) {
            const phases = ['passed', 'failed', 'passed'];
            if (rows.length !== phases.length || new Set(rows.map(r => r.audit?.invocation)).size !== phases.length
                || rows.some(({ audit, reads, createdAt }, i) => !audit?.rootId
                || (i && !(stamp(createdAt) > stamp(rows[i - 1].createdAt)))
                || audit.rootId !== (rootId || rows[0].audit.rootId) || audit.phase !== phases[i]
                || (i === 1 && !audit.cards?.length)
                || !reads.some(r => r.skill === 'hs-knowledge-maintain' && r.role === 'coder' && r.invocation === audit.invocation))) {
                missing.push('B13: need three single-library Maintain Skill and MCP audits in order: clear, weekly.md missing with linked cards, restored');
            }
        }
        if (key === 'query') {
            for (const row of rows) if (!row.queryCase) missing.push(row.id + ': query question does not match a weekly prompt');
            for (const [id, spec] of queryCases) {
                const matches = rows.filter(row => row.queryCase === id);
                if (matches.length !== 1) missing.push(id + ': expected one query conversation, found ' + matches.length);
                else if (!verifiedQuery(matches[0], rootId)) missing.push(id + ' ' + matches[0].id
                    + ': need candidate Query Skill, MCP search, matching read and only verified final answer links in one invocation'
                    + (rootId ? ' for the verified project main' : ''));
                else if (spec.followUpPrompt && !verifiedQuery(matches[0], rootId, true)) missing.push(id + ' ' + matches[0].id
                    + ': need a separate source comparison with tool use, the original card revision and only verified links');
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

function verifiedInvocations(id, records, requests, earliest) {
    const failure = 'Stale, unfinished or failed call in ' + id;
    assert.ok(records.length && records.every(v => stamp(v.startedAt) >= earliest
        && stamp(v.finishedAt) >= stamp(v.startedAt)), failure);
    const calls = records.map(({ id, aiId, triggerMessageId, status, startedAt, finishedAt, cancelReason }) =>
        ({ id, aiId, triggerMessageId, status, startedAt, finishedAt, cancelReason }));
    const parents = new Map();
    for (const call of calls) {
        if (call.status === 'succeeded') continue;
        assert.ok(call.status === 'cancelled' && call.aiId && (!call.cancelReason
            || call.cancelReason === 'openflow_ask_user_suspended'
            || call.cancelReason === 'OpenFlow Ask User suspended the current invocation'), failure);
        const matches = requests.filter(q => q.invocationId === call.id);
        const [ask] = matches;
        assert.ok(matches.length === 1 && ask.id && ask.convId === id && ask.aiId === call.aiId
            && ask.status === 'answered' && ask.deliveryStatus === 'delivered'
            && Number.isSafeInteger(ask.answerVersion) && ask.answerVersion > 0, failure);
        const trigger = 'openflow_ask_answer:' + ask.id + ':v' + ask.answerVersion;
        const next = calls.filter(v => v.triggerMessageId === trigger);
        const [resume] = next;
        assert.ok(ask.deliveryMessageId === trigger && next.length === 1 && resume.aiId === call.aiId
            && !parents.has(resume.id) && stamp(call.startedAt) <= stamp(ask.answeredAt)
            && stamp(ask.answeredAt) <= stamp(resume.startedAt)
            && stamp(call.finishedAt) <= stamp(resume.startedAt)
            && stamp(call.startedAt) < stamp(resume.startedAt), failure);
        parents.set(resume.id, call);
        call.resumedBy = resume.id;
        call.askId = ask.id;
    }
    // Each link advances in time, so every chain must end in a successful
    // invocation. Match its answer to the user question without pooling calls.
    for (const call of calls) {
        let origin = call;
        while (parents.has(origin.id)) origin = parents.get(origin.id);
        call.triggerMessageId = origin.triggerMessageId;
    }
    return calls;
}

async function collect(base, manifest, sessions, upgrade, verification, smoke, receipts = []) {
    const u = new URL(base);
    assert.ok(u.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(u.hostname)
        && base === u.origin, 'Use an isolated loopback host origin');
    const proof = [], seen = new Set(), earliest = candidateStart(manifest, upgrade);
    let queryRootId;
    if (manifest.projectBinding?.candidate) {
        assert.ok(verification?.stage === 'verify' && verification.status === 'PASS' && verification.projectBinding === true,
            'Missing successful project verification after restart');
        queryRootId = verification.projectProof?.rootId;
        assert.match(queryRootId, /^[a-f0-9]{32}$/u, 'Missing or invalid verified project root');
    }
    const candidate = candidateFiles(manifest.skills);
    const linked = manifest.linkedLibraries?.candidate === true;
    if (linked) {
        assert.equal(sessions.multiQuery?.length, 1, 'Expected one dual-library conversation');
        assert.equal(smoke?.projects?.P?.projectId, verification.projectProof.projectId);
        assert.equal(typeof manifest.nativeRequests, 'boolean');
    }
    const partial = linked && manifest.sharedQuery && !upgrade;
    if (partial) assert.equal(sessions.partialQuery?.length, 1, 'Expected one slow-library conversation');
    const selectedGroups = [...groups];
    if (linked) selectedGroups.push('multiQuery');
    if (partial) selectedGroups.push('partialQuery');
    for (const group of selectedGroups) {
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
            const [{ messages: original }, records, asks] = await Promise.all([
                allMessages(ctx, id), allInvocations(ctx, id), get(base, prefix + '/openflow-ask-user')
            ]);
            const messages = withReceipts(original, id, receipts);
            assert.ok(Array.isArray(asks.requests) && asks.requests.every(v => ['answered', 'cancelled', 'expired'].includes(v.status)),
                'Pending user action in ' + id);
            const invocations = verifiedInvocations(id, records, asks.requests, earliest);
            const resultFor = async ref => (await get(base, prefix + '/tool-results/' + encodeURIComponent(ref))).result;
            if (linked && group === 'query') assert.equal(conversation.workspacePath, smoke.projects.R.workspacePath);
            const projectQuery = group === 'multiQuery' || group === 'partialQuery';
            if (projectQuery) assert.equal(conversation.workspacePath, smoke.projects.P.workspacePath);
            if (linked && group === 'maintain') assert.equal(conversation.workspacePath, smoke.projects.R.workspacePath);
            const evidence = projectQuery
                ? await inspectMulti(messages, resultFor, candidate, invocations, smoke, manifest.nativeRequests,
                    group === 'partialQuery')
                : await inspect(messages, resultFor, candidate, invocations, group === 'maintain');
            const exits = [];
            if (routes['hs-knowledge-' + group]) {
                const rt = (await get(base, prefix + '/workflow-runtime')).workflowRuntime;
                assert.equal(rt.flowState, 'completed', id);
                for (const { node, exitId } of rt.pathHistory) exits.push({ node, exitId });
            }
            proof.push({ id, group, createdAt: isoTime(conversation.createdAt), calls: invocations.length,
                invocations: invocations.map(({ id, aiId, startedAt, finishedAt, status, askId, resumedBy }) =>
                    ({ id, aiId, startedAt: isoTime(startedAt), finishedAt: isoTime(finishedAt),
                        ...(resumedBy && { status, askId, resumedBy }) })),
                exits, ...evidence });
        }
    }
    return { ...validate(proof, Object.keys(manifest.skills), queryRootId), sessions: proof,
        ...(queryRootId && { queryRootId }),
        candidateTree: manifest.sources.factumcore.tree, notBefore: new Date(earliest).toISOString(), capturedAt: new Date().toISOString() };
}

async function main(base, run, cell, list) {
    assert.match(cell, /^(?:linux|windows-ssh)-(?:cold|upgrade)$/);
    const upgrade = cell.endsWith('-upgrade') ? read(path.join(run, cell, 'update', 'browser.json')) : null;
    const manifest = read(path.join(run, 'sources.json'));
    const verification = manifest.projectBinding?.candidate ? read(path.join(run, cell, 'verify', 'browser.json')) : null;
    const smoke = manifest.linkedLibraries?.candidate ? read(path.join(run, cell, 'project-smoke/project-smoke.json')) : null;
    const proof = await collect(base, manifest, read(list), upgrade, verification, smoke, readReceipts(path.join(run, cell)));
    proof.cell = cell;
    if (proof.status === 'PASS' && manifest.citationSnapshots) {
        const dir = path.join(run, cell);
        const config = configuration('verify', read(path.join(dir, 'candidate.json')));
        assert.equal(config.baseUrl, base);
        const row = proof.sessions.find(s => s.group === 'query' && s.queryCase === 'B08');
        await withReader(config, async page => {
            for (const session of proof.sessions) {
                const turns = session.group === 'query' ? [session, session.followUp].filter(Boolean) : session.turns || [];
                for (const turn of turns) await verifyDelivery(page, session.id, turn);
            }
            if (proof.queryRootId) row.hover = await replaySingle(page, row, proof.queryRootId,
                i => page.screenshot({ path: path.join(dir, 'query-hover-' + i + '.png') }),
                smoke?.visits.find(v => v.phase === 'R-still-A') || verification.projectProof);
        });
    }
    const file = path.join(run, cell, 'skills.json');
    const target = proof.status === 'PASS' ? file : file + '.' + Date.now() + '.partial';
    fs.writeFileSync(target, JSON.stringify(proof, null, 2) + '\n', { flag: 'wx' });
    console.log(target, proof.status, proof.skills.length, proof.missing);
    if (proof.status !== 'PASS') process.exitCode = 1;
}
module.exports = { candidateFiles, candidateStart, deliveredText, inspect, inspectMulti, inspectLinked, validate, collect,
    verifiedQuery, queryLinks, replaySingle, gatewayReceipt, withReceipts, readReceipts };
if (require.main === module) main(...process.argv.slice(2)).catch(e => { console.error(e); process.exitCode = 1; });
