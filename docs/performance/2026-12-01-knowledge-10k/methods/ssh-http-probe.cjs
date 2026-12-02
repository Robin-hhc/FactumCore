'use strict';

// Diagnostic HTTP benchmark. Run only after binding the isolated fixture in UI.
// Does not bind, create conversations, invoke models, or modify source files.
// Refresh uses OpenFlow's ordinary unchanged-reindex endpoint.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { performance } = require('node:perf_hooks');

const DEFAULT_ROOT = 'E:/FactumCore-Test/runs/openflow-perf-10k-20261201/work/corpus/himate/himate-knowledge-wifi-mp';
function options(argv) {
  const args = { baseUrl: 'http://127.0.0.1:58931', knowledgeRoot: DEFAULT_ROOT, groups: 3 };
  const names = { '--output': 'output', '--out': 'output', '--base-url': 'baseUrl', '--knowledge-root': 'knowledgeRoot', '--groups': 'groups' };
  for (let i = 0; i < argv.length; i += 2) {
    assert(names[argv[i]] && argv[i + 1], 'Use --output <new-jsonl> [--base-url <url>] [--knowledge-root <root>] [--groups 3]');
    args[names[argv[i]]] = argv[i + 1];
  }
  assert(args.output && path.isAbsolute(args.output), '--output must be an absolute new JSONL path');
  args.groups = Number(args.groups);
  assert(Number.isInteger(args.groups) && args.groups >= 1 && args.groups <= 10, '--groups must be 1..10');
  const url = new URL(args.baseUrl);
  assert(url.protocol === 'http:' && url.hostname === '127.0.0.1' && !url.username && !url.password && url.pathname === '/' && !url.search && !url.hash, 'Only a plain local loopback origin is supported');
  args.baseUrl = url.origin;
  args.knowledgeRoot = fs.realpathSync.native(path.resolve(args.knowledgeRoot));
  return args;
}

function sha256(bytes) { return createHash('sha256').update(bytes).digest('hex'); }
function normalizedRoot(value) { return path.resolve(value).toLowerCase(); }

async function main() {
  const args = options(process.argv.slice(2));
  fs.mkdirSync(path.dirname(args.output), { recursive: true });
  const graphOutput = args.output.replace(/(?:\.jsonl)?$/u, '.graph-metadata.jsonl');
  fs.writeFileSync(args.output, '', { flag: 'wx' });
  fs.writeFileSync(graphOutput, '', { flag: 'wx' });
  const record = row => {
    fs.appendFileSync(args.output, JSON.stringify(row) + '\n');
    // Metadata only: no payload, binding token, message text, or file content.
    process.stdout.write(JSON.stringify(row) + '\n');
  };
  const fixture = JSON.parse(fs.readFileSync(path.resolve(args.knowledgeRoot, '../../perf/10k/fixture.json'), 'utf8'));
  assert.equal(fixture.fixture, 'perf-10k-connected-v2');
  assert.equal(fixture.knowledge_cards, 10000);
  let bindingTag;
  let revision;
  let group = 0;
  let failed = 0;
  record({ kind: 'environment', at: new Date().toISOString(), baseUrl: args.baseUrl, node: process.version,
    groups: args.groups, fixture: fixture.fixture, fixtureSha256: fixture.content_sha256,
    declaredCounts: { cards: fixture.knowledge_cards, documents: fixture.raw_documents, code: fixture.code_sources },
    boundary: 'Windows HTTP through OpenFlow production SSH MCP, Samba mapped knowledge root, isolated CLI 0.26.14; not browser click-to-paint or filesystem cold cache',
    cacheCondition: 'Existing host/browser state is preserved; first means first request in each group, not guaranteed cache miss' });

  async function request(name, pathname, { method = 'GET', body, binary = false, validate } = {}) {
    const start = performance.now();
    let row = { kind: 'measurement', group, name, method };
    try {
      const response = await fetch(args.baseUrl + pathname, {
        method,
        headers: { ...(bindingTag ? { 'If-Match': bindingTag } : {}), ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        signal: AbortSignal.timeout(180000)
      });
      row = { ...row, httpStatus: response.status, ttfbMs: +(performance.now() - start).toFixed(3) };
      const bytes = Buffer.from(await response.arrayBuffer());
      row.bytes = bytes.length;
      const parseStart = performance.now();
      let payload;
      if (!binary) {
        try { payload = JSON.parse(bytes.toString('utf8')); }
        catch { throw Object.assign(new Error('Invalid JSON response'), { code: 'INVALID_JSON' }); }
        row.parseMs = +(performance.now() - parseStart).toFixed(3);
        if (payload.status !== undefined) row.businessStatus = payload.status;
        if (payload.phase !== undefined) row.phase = payload.phase;
        if (!response.ok || ['error', 'failed', 'blocked'].includes(payload.status)) {
          row.errorCode = typeof payload.code === 'string' ? payload.code : 'HTTP_OR_BUSINESS_FAILURE';
          throw Object.assign(new Error('HTTP or business failure'), { code: row.errorCode });
        }
      }
      assert(response.ok, 'HTTP request failed');
      const summary = await validate?.(binary ? bytes : payload, response, row);
      if (summary) Object.assign(row, summary);
      row.ok = true;
      return { payload, bytes, response, row };
    } catch (error) {
      row.ok = false;
      row.errorCode ||= error.code === 'ERR_ASSERTION' ? 'ASSERTION_FAILED' : String(error.code || error.name || 'UNKNOWN');
      failed += 1;
      // Deliberately omit arbitrary exception messages, stacks and response bodies.
      throw error;
    } finally {
      row.durationMs = +(performance.now() - start).toFixed(3);
      record(row);
    }
  }

  async function operation(name, operationName, operationArgs, check) {
    return request(name, '/api/knowledge/operation', {
      method: 'POST', body: { operation: operationName, args: operationArgs },
      validate(payload) {
        assert.equal(payload.status, 'ok');
        assert.equal(typeof payload.phase, 'string');
        assert(payload.data && typeof payload.data === 'object');
        const data = payload.data;
        if (Object.hasOwn(data, 'view_revision')) assert.equal(data.view_revision, revision);
        return { ...(data.view_revision ? { revision: data.view_revision } : {}), ...check?.(data) };
      }
    });
  }
  const pinned = extra => ({ ...extra, view_revision: revision });
  const checkOverview = data => {
    assert.equal(data.card_count, 10000); assert.equal(data.document_count, 1000); assert.equal(data.code_count, 10000);
    return { cards: data.card_count, documents: data.document_count, code: data.code_count };
  };
  const readCheck = data => {
    assert.equal(data.card_id, 'perf-card-10000');
    assert.equal(typeof data.body, 'string'); assert(data.body.length > 0);
    assert.equal(data.doc_ref.length, 1); assert.equal(data.code_ref.length, 1);
    return { cardId: data.card_id, bodyBytes: Buffer.byteLength(data.body), docRefs: data.doc_ref.length, codeRefs: data.code_ref.length };
  };

  try {
    await request('binding-configuration', '/api/knowledge/binding/configuration', { validate(payload, response) {
      assert(['configured', 'ready'].includes(payload.status));
      assert.equal(normalizedRoot(payload.binding?.knowledgeRoot), normalizedRoot(args.knowledgeRoot), 'Refusing to probe another bound knowledge root');
      bindingTag = response.headers.get('etag');
      assert(bindingTag, 'Binding must return ETag');
      return { bindingMatched: true };
    } });
    // Establish a published revision without refreshing or re-binding.
    await request('initial-overview', '/api/knowledge/operation', {
      method: 'POST', body: { operation: 'overview', args: {} }, validate(payload) {
        assert.equal(payload.status, 'ok'); assert.equal(payload.phase, 'listed');
        assert.equal(typeof payload.data?.view_revision, 'string');
        revision = payload.data.view_revision;
        return { revision, ...checkOverview(payload.data) };
      }
    });

    for (group = 1; group <= args.groups; group++) {
      await operation('overview', 'overview', {}, checkOverview);
      await operation('raw-list', 'raw-list', { path: '', limit: 100 }, data => {
        assert(data.items.length >= 1); assert(data.items.some(item => item.name === 'specs'));
        return { count: data.items.length, hasNext: Boolean(data.next_cursor) };
      });
      const page1 = await operation('cards-page1', 'cards', pinned({ limit: 50 }), data => {
        assert.equal(data.items.length, 50); assert(data.next_cursor);
        return { count: data.items.length, hasNext: true };
      });
      const firstPageIds = new Set(page1.payload.data.items.map(item => item.id));
      await operation('cards-common-query', 'cards', pinned({ query: 'radio', limit: 50 }), data => {
        assert.equal(data.items.length, 50); assert(data.next_cursor);
        return { count: data.items.length, hasNext: true };
      });
      await operation('cards-exact-query', 'cards', pinned({ query: 'case10000', limit: 50 }), data => {
        assert.deepEqual(data.items.map(item => item.id), ['perf-card-10000']);
        return { count: data.items.length, hasNext: Boolean(data.next_cursor) };
      });
      await operation('cards-empty-query', 'cards', pinned({ query: 'nonexistentperfsentinel20261201', limit: 50 }), data => {
        assert.equal(data.items.length, 0); assert.equal(data.next_cursor, null);
        return { count: 0, hasNext: false };
      });
      await operation('cards-page2', 'cards', pinned({ cursor: page1.payload.data.next_cursor, limit: 50 }), data => {
        assert.equal(data.items.length, 50); assert(data.items.every(item => !firstPageIds.has(item.id)));
        return { count: 50, disjointFromPage1: true, hasNext: Boolean(data.next_cursor) };
      });
      const globalGraph = await operation('graph-global', 'graph', pinned({ scope: 'global' }), data => {
        assert.equal(data.node_count, 21000); assert.equal(data.edge_count, 30000);
        assert(data.nodes.length > 0 && data.nodes.length <= 4000); assert(data.edges.length <= 15000);
        assert.equal(data.truncated, true);
        return { nodes: data.nodes.length, edges: data.edges.length, fullNodes: data.node_count, fullEdges: data.edge_count, truncated: data.truncated };
      });
      const graph = globalGraph.payload.data;
      fs.appendFileSync(graphOutput, JSON.stringify({ group, revision, bytes: globalGraph.row.bytes,
        nodes: graph.nodes.length, edges: graph.edges.length, fullNodes: graph.node_count, fullEdges: graph.edge_count,
        truncated: graph.truncated, nodeKinds: graph.nodes.reduce((counts, node) => {
          counts[node.kind] = (counts[node.kind] || 0) + 1; return counts;
        }, {}) }) + '\n');
      for (const [kind, id, expectedEdges] of [['card', 'perf-card-10000', 4], ['document', 'perf-doc-1000', 10], ['code', 'perf-code-10000', 1]]) {
        await operation('graph-neighbors-' + kind, 'graph', pinned({ scope: 'neighbors', node_id: kind + '/' + id, limit: 50 }), data => {
          assert(data.nodes.some(node => node.id === kind + '/' + id));
          assert.equal(data.edges.length, expectedEdges); assert.equal(data.next_cursor, null);
          return { nodes: data.nodes.length, edges: data.edges.length };
        });
      }
      await operation('read-first-in-group', 'read', pinned({ card_id: 'perf-card-10000' }), readCheck);
      await operation('read-repeat-in-group', 'read', pinned({ card_id: 'perf-card-10000' }), readCheck);
      await operation('source-resolve-document', 'source-resolve', { source_id: 'perf-doc-1000' }, data => {
        assert.equal(data.source_id, 'perf-doc-1000'); assert.match(data.hash, /^[a-f0-9]{64}$/u);
        return { sourceMatched: true, hasHash: true };
      });
      const docPath = path.join(args.knowledgeRoot, 'docs-raw/specs/perf-10k/recovery/perf-doc-1000.md');
      const codePath = path.resolve(args.knowledgeRoot, '../../main/perf-10k/recovery/perf_clamp_10000.c');
      for (const [name, pathname, file] of [
        ['source-preview-document', '/api/knowledge/source?sourceId=perf-doc-1000', docPath],
        ['source-preview-code', '/api/knowledge/source?sourceId=perf-code-10000', codePath],
        ['raw-preview', '/api/knowledge/raw?path=specs%2Fperf-10k%2Frecovery%2Fperf-doc-1000.md', docPath]
      ]) {
        const expected = sha256(fs.readFileSync(file));
        await request(name, pathname, { binary: true, validate(bytes) {
          assert(bytes.length > 0); assert.equal(sha256(bytes), expected);
          return { contentHashMatched: true };
        } });
      }
      await operation('published-search-exact', 'published-search', pinned({ query: 'case10000', top_k: 20 }), data => {
        assert.deepEqual(data.matches.map(item => item.card_id), ['perf-card-10000']);
        return { count: data.matches.length, truncated: data.truncated };
      });
      await operation('published-search-common', 'published-search', pinned({ query: 'radio', top_k: 20 }), data => {
        assert.equal(data.matches.length, 20); assert.equal(data.truncated, true);
        return { count: data.matches.length, truncated: data.truncated };
      });
      await request('refresh-unchanged', '/api/knowledge/refresh', { method: 'POST', body: {}, validate(payload) {
        assert.equal(payload.ok, true); assert.equal(payload.data?.view_revision, revision);
        return { revision, unchangedRevision: true, ...checkOverview(payload.data) };
      } });
      await operation('read-after-refresh', 'read', pinned({ card_id: 'perf-card-10000' }), readCheck);
    }
    record({ kind: 'complete', ok: true, groups: args.groups, failures: failed, revision });
  } catch (error) {
    record({ kind: 'complete', ok: false, group, failures: failed, errorCode: error.code === 'ERR_ASSERTION' ? 'ASSERTION_FAILED' : String(error.code || error.name || 'UNKNOWN') });
    process.exitCode = 1;
  }
}
if (require.main === module) main().catch(error => {
  process.stderr.write(JSON.stringify({ ok: false, errorCode: error.code || error.name || 'STARTUP_FAILED' }) + '\n');
  process.exitCode = 1;
});
