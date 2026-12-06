#!/usr/bin/env node
import { readFile } from 'node:fs/promises';
import { serveStdio } from '@modelcontextprotocol/server/stdio';
import { CliRunner, loadConfiguration } from '../src/cli.js';
import { createKnowledgeServer } from '../src/server.js';

const { version } = JSON.parse(await readFile(new URL('../package.json', import.meta.url), 'utf8'));
const argv = process.argv.slice(2);
if (argv.length === 1 && argv[0] === '--version') console.log(`knowledge-mcp ${version}`);
else if (argv.length === 1 && ['--help', '-h'].includes(argv[0])) console.log('knowledge-mcp --knowledge-root NATIVE_ABSOLUTE_PATH [--config TRUSTED_JSON]\n\nWithout --config, KNOWLEDGE_MCP_CONFIG_JSON may supply the same trusted JSON.\nIndependent knowledge/1 MCP server over stdio. Install @himate/knowledge-cli separately.');
else {
  try {
    const config = await loadConfiguration(argv);
    const runner = new CliRunner(config);
    let instance;
    const handle = serveStdio(() => instance = createKnowledgeServer(config, runner, version), { legacy: 'serve', onerror: error => console.error(error.message) });
    let closing;
    const shutdown = () => closing ??= (async () => {
      instance?.stopUsage();
      const stopped = await runner.close();
      await handle.close();
      if (stopped) { console.error(JSON.stringify(stopped)); process.exit(1); }
    })();
    process.stdin.on('end', shutdown);
    for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => { shutdown().catch(error => { console.error(error.message); process.exitCode = 1; }); });
  } catch (error) { console.error(`knowledge-mcp: ${error.message}`); process.exitCode = 1; }
}
