'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { createInstallationPolicy } = require('../himate/himate-tools/knowledge-mcp/src/installation-policy.cjs');
const begin = '// BEGIN GENERATED KNOWLEDGE INSTALLATION POLICY';
const end = '// END GENERATED KNOWLEDGE INSTALLATION POLICY';
const source = createInstallationPolicy.toString().replace(/\r\n/g, '\n');
const block = `${begin}\n// Source: @himate/knowledge-mcp/installation-policy; regenerate with dev/sync_knowledge_installation_policy.cjs.\n${source}\nconst installationPolicy = createInstallationPolicy();\n${end}`;
const filename = path.join(__dirname, '../himate/himate-skills/skills/hs-knowledge-setup/scripts/setup.cjs');
const original = fs.readFileSync(filename, 'utf8').replace(/\r\n/g, '\n');
const range = /\/\/ BEGIN GENERATED KNOWLEDGE INSTALLATION POLICY[\s\S]*?\/\/ END GENERATED KNOWLEDGE INSTALLATION POLICY/u;
const updated = range.test(original) ? original.replace(range, () => block)
  : original.replace(/(const MCP_OWNER = [^\n]+\n)/u, match => match + '\n' + block + '\n');
if (!updated.includes(block)) throw new Error('Setup policy insertion point is missing');
if (process.argv.includes('--check')) {
  if (updated !== original) { console.error('setup.cjs installation policy is stale'); process.exitCode = 1; }
} else fs.writeFileSync(filename, updated);
