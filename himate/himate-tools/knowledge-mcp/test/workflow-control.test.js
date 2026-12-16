import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { fixture, connect } from '../test-support/stdio.js';

const tools = ['workflow-status', 'workflow-claim', 'workflow-release', 'workflow-recover', 'workflow-discard'];
const options = id => ({ profile: 'host', workflow_run_id: id,
  allowed_operations: [...tools, 'ingest-scan', 'ingest-status', 'published-read'] });
async function call(session, name, args = {}) {
  return (await session.client.callTool({ name: 'knowledge_' + name, arguments: args })).structuredContent;
}

test('a trusted workflow reserves across stdio reconnects and never exposes control to the model', async () => {
  const root = await fixture('guard-' + randomUUID());
  const id = randomUUID();
  const a = await connect(root, options(id));
  const b = await connect(root, options(randomUUID()));
  const model = await connect(root, { allowed_operations: [...tools, 'published-read'] });
  try {
    assert.equal((await model.client.listTools()).tools.some(t => t.name.startsWith('knowledge_workflow_')), false);
    assert.equal((await call(a, 'workflow_claim')).data.owned, true);
    assert.equal((await call(b, 'workflow_claim')).diagnostics[0].code, 'KNOWLEDGE_INGEST_BUSY');
    assert.equal((await call(a, 'ingest_scan', { source:'doc-aster', reprocess:true })).status, 'ok');
    await a.close();
    const resumed = await connect(root, options(id));
    try {
      assert.equal((await call(resumed, 'workflow_status')).data.state, 'pending');
      assert.equal((await call(model, 'read', {card_id:'shared'})).status, 'ok');
      assert.equal((await call(b, 'workflow_discard')).diagnostics[0].code, 'KNOWLEDGE_INGEST_BUSY');
      assert.equal((await call(resumed, 'workflow_release')).diagnostics[0].code, 'KNOWLEDGE_WORKFLOW_RECOVERY_REQUIRED');
      assert.equal((await call(resumed, 'workflow_discard')).data.state, 'idle');
      assert.equal((await call(resumed, 'workflow_claim')).diagnostics[0].code, 'KNOWLEDGE_WORKFLOW_STALE');
      const next = await call(b, 'workflow_claim');
      assert.equal(next.data.owned, true, JSON.stringify(next));
      assert.equal((await call(b, 'workflow_release')).data.state, 'idle');
    } finally { await resumed.close(); }
  } finally { await Promise.all([a.close(), b.close(), model.close()]); }
});
