'use strict';
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>', {
  url: 'http://127.0.0.1:3000/', runScripts: 'outside-only', pretendToBeVisual: true });
const window = dom.window;
const requests = [];
window.PerformanceObserver = class { static supportedEntryTypes = []; };
window.fetch = () => new Promise((resolve,reject) => requests.push({ resolve,reject }));
window.eval(fs.readFileSync(__dirname + '/ui-observer-v4.js', 'utf8')
  .replaceAll('__PERF_HOST_PORT__', '3000').replaceAll('__PERF_TRACE_TAG__','observer-isolation-check'));
const read = id => window.fetch('/api/knowledge/operation', { method:'POST',body:JSON.stringify({ operation:'read', args:{card_id:id} }) });
const pending = () => window.document.body.getAttribute('data-perf-pending-card');
(async()=>{
  const first = read('card-a'), second = read('card-a');
  assert.equal(pending(),'card-a');
  requests[0].resolve({status:200}); await first;
  assert.equal(pending(),'card-a');
  const third = read('card-b');
  assert.equal(pending(),'card-a card-b');
  requests[1].resolve({status:200}); await second;
  assert.equal(pending(),'card-b');
  requests[2].reject(new Error('synthetic rejection')); await third.catch(()=>{});
  assert.equal(pending(),null);
  const plain=window.fetch('/api/knowledge/operation',{method:'POST',body:JSON.stringify({operation:'overview',args:{}})});
  assert.equal(pending(),null); requests[3].resolve({status:200}); await plain;
  assert.equal(window.document.getElementById('exportOpenflowPerf'),null);
  console.log(JSON.stringify({ok:true,scope:'isolated observer marker check; no network or UI clicks',sameCardInFlightCounts:true,multiCardTokens:true,errorCleanup:true,overviewIgnored:true,noDownloadButton:true}));
})().finally(()=>window.close()).catch(error=>{console.error(error);process.exitCode=1});
