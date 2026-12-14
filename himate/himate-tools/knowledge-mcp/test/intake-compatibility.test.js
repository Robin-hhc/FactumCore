import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdir, mkdtemp, writeFile, readFile } from 'node:fs/promises';
import path from 'node:path';
import { connect, testRoot } from '../test-support/stdio.js';

test('manual sampling requires its CLI capability instead of silently parsing again', async () => {
  await mkdir(testRoot, { recursive: true });
  for (const version of ['0.26.29', '0.26.30']) {
    const directory = await mkdtemp(path.join(testRoot, 'intake-capability-'));
    const root = path.join(directory, 'knowledge'), entry = path.join(directory, 'fixture-cli.cjs');
    const log = path.join(directory, 'calls.jsonl');
    await mkdir(root);
    await writeFile(entry, `const fs=require('node:fs');const words=process.argv.slice(2);const raw=fs.readFileSync(0,'utf8');
const request=raw?JSON.parse(raw):{};fs.appendFileSync(${JSON.stringify(log)},JSON.stringify({words,request})+'\\n');
const data=words[0]==='doctor'?{knowledge_root:${JSON.stringify(root)},tool_root:${JSON.stringify(directory)},runtime_version:${JSON.stringify(version)},rules_digest:'a'.repeat(64)}:{categories:[],items:[]};
console.log(JSON.stringify({schema_version:'2.0',record_kind:'result',status:'ok',phase:'checked',data,diagnostics:[]}));`);
    const session = await connect(root, { cli: { command: process.execPath, args: [entry] }, profile:'host', allowed_operations:['intake-preflight'] });
    try {
      const response = await session.client.callTool({ name:'knowledge_intake_preflight', arguments:{files:[{
        path:'manual.pdf', staged_path:path.join(directory,'file.pdf'), size:1, sha256:'a'.repeat(64), sample:false
      }]} });
      const result = response.structuredContent;
      if (version === '0.26.29') {
        assert.equal(result.status,'blocked',JSON.stringify(response));
        assert.equal(result.diagnostics[0].code,'KNOWLEDGE_CLI_UPDATE_REQUIRED');
      } else assert.equal(result.status,'ok',JSON.stringify(response));
      const calls = (await readFile(log,'utf8')).trim().split('\n').map(JSON.parse).filter(row=>row.words[0]==='raw');
      assert.equal(calls.length,version==='0.26.29'?0:1);
      if(calls.length) assert.equal(calls[0].request.files[0].sample,false);
    } finally { await session.close(); }
  }
});
