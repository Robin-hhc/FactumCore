#!/usr/bin/env node
import { readFile } from 'node:fs/promises';
import { serveStdio } from '@modelcontextprotocol/server/stdio';
import { CliRunner, loadConfiguration, TIMEOUTS } from '../src/cli.js';
import { createKnowledgeServer } from '../src/server.js';

const { version } = JSON.parse(await readFile(new URL('../package.json', import.meta.url), 'utf8'));
const argv = process.argv.slice(2);
if (argv.length === 1 && argv[0] === '--version') console.log(`knowledge-mcp ${version}`);
else if (argv.length === 1 && ['--help', '-h'].includes(argv[0])) console.log('knowledge-mcp [--knowledge-root NATIVE_ABSOLUTE_PATH] [--config TRUSTED_JSON]\n\nWithout --knowledge-root, use the verified CLI default configured with knowledge bind.\nWithout --config, KNOWLEDGE_MCP_CONFIG_JSON may supply the same trusted JSON.\nIndependent knowledge/1 MCP server over stdio. Install @himate/knowledge-cli separately.');
else {
  try {
    const config = await loadConfiguration(argv);
    const runner = new CliRunner(config);
    let instance;
    const handle = serveStdio(() => instance = createKnowledgeServer(config, runner, version), { legacy: 'serve', onerror: error => console.error(error.message) });
    let closing;
    const shutdown = () => closing ??= (async () => {
      const deadline = Date.now() + TIMEOUTS.shutdown_ms;
      instance?.beginShutdown();
      // Interrupt business CLI work before draining; the runner remains usable
      // for final usage sync, and completed-but-lost ACKs keep their event IDs.
      const stopped = await runner.stopActive();
      const prepared = stopped ? null : await instance?.prepareShutdown(Math.max(0, deadline - Date.now()));
      instance?.stopUsage();
      const finalStop = await runner.close();
      await handle.close();
      // Trusted in-process supervisors need separate proof of process cleanup
      // and usage persistence. A missing usage ACK must not hide a stopped CLI,
      // and a dead MCP process alone never proves its CLI descendants stopped.
      process.emit('knowledge-mcp-shutdown', { processesStopped: !stopped && !finalStop,
        usageSaved: prepared?.status === 'ok' });
      const failure = stopped || finalStop || (prepared?.status !== 'ok' && prepared);
      if (failure) { console.error(JSON.stringify(failure)); process.exit(1); }
    })();
    process.stdin.on('end', shutdown);
    for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => { shutdown().catch(error => { console.error(error.message); process.exitCode = 1; }); });
  } catch (error) { console.error(`knowledge-mcp: ${error.code ? `${error.code}: ` : ''}${error.message}`); process.exitCode = 1; }
}
