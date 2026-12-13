'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { createInstallationPolicy } = require('../himate/himate-tools/knowledge-mcp/src/installation-policy.cjs');
const { findManagedCli } = require('../himate/himate-tools/knowledge-mcp/src/managed-cli.cjs');
const filename = path.join(__dirname, '../himate/himate-skills/skills/hs-knowledge-setup/scripts/setup.cjs');
const original = fs.readFileSync(filename, 'utf8').replace(/\r\n/g, '\n');
const sections = [
  ['KNOWLEDGE INSTALLATION POLICY', 'installation-policy', createInstallationPolicy,
    'const installationPolicy = createInstallationPolicy();\n', /const MCP_OWNER = [^\n]+\n/u],
  ['KNOWLEDGE CLI LOCATOR', 'src/managed-cli.cjs', findManagedCli, '', /\/\/ END GENERATED KNOWLEDGE INSTALLATION POLICY\n/u]
];
let updated = original;
for (const [title, modulePath, source, initialize, insertion] of sections) {
  const begin = '// BEGIN GENERATED ' + title;
  const end = '// END GENERATED ' + title;
  const definition = source.toString().replace(/\r\n/g, '\n');
  const block = `${begin}\n// Source: @himate/knowledge-mcp/${modulePath}; regenerate with dev/sync_knowledge_installation_policy.cjs.\n${definition}\n${initialize}${end}`;
  const range = new RegExp(`${begin}[\\s\\S]*?${end}`, 'u');
  updated = range.test(updated) ? updated.replace(range, () => block)
    : updated.replace(insertion, match => match + '\n' + block + '\n');
  if (!updated.includes(block)) throw new Error(`Setup insertion point is missing for ${title}`);
}
if (process.argv.includes('--check')) {
  if (updated !== original) { console.error('setup.cjs installation policy or CLI locator is stale'); process.exitCode = 1; }
} else fs.writeFileSync(filename, updated);
