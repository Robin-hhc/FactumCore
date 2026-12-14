'use strict';
// Drive each declared exit through the actual candidate OpenFlow runtime.
// Pin expected destinations independently of the YAML loaded at test time.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const routes = require('./routes.json');

function readFlows(site, bundle) {
    const yaml = require(path.resolve(site, 'node_modules/yaml'));
    const dir = path.resolve(bundle, 'workflows');
    const names = fs.readdirSync(dir).filter(n => n.startsWith('hs-knowledge-')).sort();
    assert.deepEqual(names, Object.keys(routes).sort(), 'Review all workflow additions/removals in routes.json');
    return names.map(name => {
        const flow = yaml.parse(fs.readFileSync(path.join(dir, name, 'workflow.yaml'), 'utf8'));
        assert.equal(flow.id, name);
        const expected = routes[name];
        assert.equal(flow.entry_node, Object.keys(expected)[0]);
        assert.deepEqual(flow.nodes.map(n => n.id).sort(), Object.keys(expected).sort());
        for (const n of flow.nodes) {
            const [skill, owner, exits] = expected[n.id];
            assert.deepEqual([n.skill, n.owner, n.type], [skill, owner, 'skill'], n.id);
            assert.ok(fs.statSync(path.resolve(bundle, 'skills', skill, 'SKILL.md')).isFile());
            assert.deepEqual(n.exits.map(e => e.id).sort(), Object.keys(exits).sort(), n.id);
            for (const exit of n.exits) assert.equal(exit.target, exits[exit.id], n.id + '.' + exit.id);
        }
        return flow;
    });
}

async function exercise(site, flow) {
    const lib = file => require(path.resolve(site, 'src/orchestration', file));
    const { createWorkflowRuntimeService } = lib('workflow-runtime-service');
    const { resolveWorkflowTransition } = lib('workflow-artifact-resolver');
    const paths = new Map([[flow.entry_node, []]]);
    const nodes = new Map(flow.nodes.map(n => [n.id, n]));
    for (const [id, prefix] of paths) {
        for (const e of nodes.get(id).exits) {
            if (e.target !== '__end__' && !paths.has(e.target)) paths.set(e.target, [...prefix, [id, e]]);
        }
    }
    assert.equal(paths.size, nodes.size, 'unreachable node');
    const tested = [];
    for (const [id, prefix] of paths) {
        assert.throws(() => resolveWorkflowTransition(flow, id, 'invalid_beta_exit'), /not found/);
        for (const exit of nodes.get(id).exits) {
            let saved = null;
            const service = createWorkflowRuntimeService({ store: {
                get: () => saved, upsert: (_, value) => (saved = { ...value })
            } });
            const conv = { id: 'beta_' + tested.length, aiMembers: ['coder', 'reviewer'],
                workflowBinding: { id: flow.id }, workflowTemplate: flow };
            let state = await service.getOrCreate(conv, 'system');
            for (const [from, edge] of [...prefix, [id, exit]]) {
                const desc = flow.id + '/' + from + '/' + edge.id;
                const target = routes[flow.id][from][2][edge.id];
                assert.equal(state.currentNode, from, desc);
                assert.equal(resolveWorkflowTransition(flow, from, edge.id).to, target, desc);
                state = await service.patchForConversation(conv, {
                    currentNode: target, _transitionExitId: edge.id
                }, nodes.get(from).owner);
                assert.equal(state.currentNode, target, desc);
                assert.equal(state.flowState === 'completed', target === '__end__', desc);
                if (from !== target) assert.equal(state.pathHistory.at(-1).exitId, edge.id, desc);
            }
            tested.push({ flow: flow.id, node: id, exit: exit.id, target: exit.target });
        }
    }
    return tested;
}

async function main(site, bundle, out) {
    const edges = [];
    for (const flow of readFlows(site, bundle)) edges.push(...await exercise(site, flow));
    fs.writeFileSync(out, JSON.stringify({ status: 'PASS', layer: 'runtime-routing',
        capturedAt: new Date().toISOString(), edges }, null, 2), { flag: 'wx' });
    console.log(edges.length + ' workflow exits checked in OpenFlow');
}
module.exports = { readFlows, exercise };
if (require.main === module) main(...process.argv.slice(2)).catch(e => { console.error(e); process.exitCode = 1; });
