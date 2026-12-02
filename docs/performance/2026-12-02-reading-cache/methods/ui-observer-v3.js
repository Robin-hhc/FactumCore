/* perf-ssh-20261201: passive diagnostic observer, loaded only by the isolated host. */
(() => {
  'use strict';
  if (location.port !== '__PERF_HOST_PORT__') return;
  const tag = '__PERF_TRACE_TAG__';
  const now = () => performance.now();
  const report = { tag, observerVersion: 'reading-cache-passive-v3', frameId: window.frameElement?.dataset?.conversationView || 'host',
    conversation: new URLSearchParams(location.search).get('conversationView'),
    units: 'milliseconds', timeOrigin: performance.timeOrigin, startedAtMs: now(),
    supportedEntryTypes: PerformanceObserver.supportedEntryTypes || [], actions: [], mutations: [],
    resources: [], requests: [], longtasks: [], events: [], visibility: [], errors: [] };
  let output, exportButton, flushTimer, action, sequence = 0, frameToken = 0, observer, initialCitationBody;
  const append = (name, value, limit = 300) => {
    report[name].push(value);
    if (report[name].length > limit) report[name].splice(0, report[name].length - limit);
  };
  const short = (value, length = 60) => String(value || '').replace(/\s+/g, ' ').trim().slice(0, length);
  const visible = node => Boolean(node && !node.hidden && !node.closest('[hidden]') && (!node.closest('dialog') || node.closest('dialog').open));
  const text = (selector, length = 160) => {
    const node = document.querySelector(selector);
    return visible(node) ? short(node.textContent, length) : '';
  };
  function flush() {
    clearTimeout(flushTimer); flushTimer = null;
    if (!document.body) return;
    if (!output || !output.isConnected || output.ownerDocument !== document) {
      output = document.createElement('script');
      output.id = 'openflowPerfMetrics'; output.type = 'application/json'; output.hidden = true;
      document.body.append(output);
    }
    output.textContent = JSON.stringify(report);
    if (!exportButton || !exportButton.isConnected) {
      exportButton = document.createElement('button');
      exportButton.id = 'exportOpenflowPerf'; exportButton.type = 'button';
      exportButton.textContent = '导出验收指标';
      exportButton.setAttribute('aria-label', '导出当前页面验收指标 JSON');
      Object.assign(exportButton.style, { position: 'fixed', left: '4px', bottom: '4px', zIndex: '2147483647',
        font: '11px system-ui, sans-serif', padding: '3px 6px', border: '1px solid #777',
        borderRadius: '4px', background: '#fff', color: '#333', cursor: 'pointer', opacity: '.85' });
      exportButton.addEventListener('click', event => {
        if (!event.isTrusted) return;
        event.stopPropagation();
        const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob), link = document.createElement('a');
        link.href = url; link.download = `${tag}-${report.frameId}-${Date.now()}.json`;
        document.body.append(link); link.click(); link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
      });
      document.body.append(exportButton);
    }
  }
  function scheduleFlush() { if (!flushTimer) flushTimer = setTimeout(flush, 250); }
  const originalFetch = window.fetch;
  window.fetch = function (input, options) {
    let pathname = '';
    try { pathname = new URL(typeof input === 'string' ? input : input.url, location.href).pathname; } catch {}
    let observed;
    if (pathname.startsWith('/api/knowledge/')) {
      let body;
      try { if (typeof options?.body === 'string') body = JSON.parse(options.body); } catch {}
      const id = body?.args?.card_id;
      observed = { path: pathname, operation: body?.operation || null,
        cardId: typeof id === 'string' && /^[A-Za-z0-9._:-]{1,160}$/.test(id) ? id : null,
        viewRevision: typeof body?.args?.view_revision === 'string' ? body.args.view_revision : null,
        startedAtMs: now(), method: options?.method || 'GET' };
      append('requests', observed, 1000);
      scheduleFlush();
    }
    return originalFetch.apply(this, arguments).then(response => {
      if (observed) { observed.headersAtMs = now(); observed.toHeadersMs = now() - observed.startedAtMs;
        observed.status = response.status; scheduleFlush(); }
      return response;
    }, error => {
      if (observed) { observed.failedAtMs = now(); observed.errorName = error.name; scheduleFlush(); }
      throw error;
    });
  };
  function snapshot() {
    const list = document.getElementById('knowledgeCardList');
    const graph = document.getElementById('knowledgeGraph');
    const cards = document.getElementById('knowledgeCards');
    const root = document.getElementById('knowledgeWorkspace');
    const preview = document.querySelector('#knowledgeGraphSelection .knowledge-graph-preview');
    const citation = document.querySelector('[data-knowledge-citation-content]');
    const raw = document.getElementById('knowledgeRawTree');
    const filePreview = document.getElementById('knowledgePreview');
    const fileBody = document.getElementById('knowledgePreviewBody');
    const state = {
      knowledgeVisible: visible(root), documentVisible: document.visibilityState === 'visible',
      view: document.querySelector('[data-knowledge-view][aria-current="page"]')?.dataset.knowledgeView || '',
      metrics: [...document.querySelectorAll('#knowledgeOverview .knowledge-metrics strong')].filter(visible).map(node => short(node.textContent, 20)),
      listIds: visible(cards) ? [...list?.querySelectorAll('[data-card-id]') || []].slice(0, 40).map(node => node.dataset.cardId) : [],
      listState: visible(cards) ? short(list?.firstChild?.nodeType === 3 ? list.textContent : '', 80) : '',
      cardTitle: visible(cards) ? text('#knowledgeCardDetail .knowledge-card-reader-title') : '',
      cardReady: visible(cards) && Boolean(document.querySelector('#knowledgeCardDetail.knowledge-card-reader .knowledge-card-markdown')),
      cardStatus: visible(cards) ? text('#knowledgeCardDetail .knowledge-card-reader-status') : '',
      graphStats: visible(graph) ? text('#knowledgeGraphStats', 200) : '',
      selectionTitle: visible(graph) ? text('#knowledgeGraphSelection h3') : '',
      previewState: visible(graph) && visible(preview) ? short(preview.textContent, 80) : '',
      previewReady: visible(graph) && visible(preview) && Boolean(preview.querySelector('.knowledge-card-markdown, pre, .knowledge-document-content, canvas, img, .knowledge-pdf-body')),
      previewLoading: visible(preview) && (/^正在读取/.test(short(preview.textContent)) || /^正在读取/.test(short(preview.querySelector('.knowledge-preview-body')?.textContent))),
      rawOpen: visible(root) ? [...raw?.querySelectorAll('details[open][data-raw-path]') || []].slice(0, 40).map(node => node.dataset.rawPath) : [],
      rawItems: visible(root) ? raw?.querySelectorAll('button.knowledge-list-button').length || 0 : 0,
      rawLoaded: visible(root) ? [...raw?.querySelectorAll('details[open][data-raw-path]') || []].filter(node => {
        const content = node.children[1]?.lastElementChild;
        return content?.childNodes.length && !/^正在读取/.test(short(content.textContent));
      }).slice(0, 40).map(node => node.dataset.rawPath) : [],
      filePreviewOpen: Boolean(filePreview?.open), filePreviewTitle: text('#knowledgePreviewTitle'),
      filePreviewState: visible(fileBody) ? short(fileBody.textContent, 80) : '',
      filePreviewReady: visible(fileBody) && Boolean(fileBody?.querySelector('pre, img, canvas, .knowledge-pdf-body')),
      refreshBusy: Boolean(document.getElementById('knowledgeRefresh')?.disabled),
      refreshStatus: text('#knowledgeRefreshStatus'), error: text('#knowledgeViewStatus'),
      citationReady: visible(citation) && Boolean(citation?.querySelector('.knowledge-card-markdown')),
      citationTitle: text('#knowledgeCitationPreview h2, #knowledgeCitationPreview h3'),
      citationCardId: (() => { const found = citation?.textContent?.match(/\bcase(\d{5})\b/); return found ? 'perf-card-' + found[1] : null; })(),
      citationStatus: text('[data-knowledge-citation-status]')
    };
    return state;
  }
  let previous = '';
  function ready(state, current) {
    if (!state.documentVisible) return false;
    if (current.kind === 'citation') return state.citationReady && !state.citationStatus
      && (!current.cardId || state.citationCardId === current.cardId)
      && (current.citationNewBodyMounted || state.citationCardId === current.cardId);
    if (current.kind === 'refresh') return !state.refreshBusy && !state.refreshStatus;
    if (current.kind === 'card') return state.cardReady && (!current.expectedTitle || state.cardTitle === current.expectedTitle);
    if (current.kind === 'cards' || current.kind === 'search') return state.view === 'cards' && !/正在/.test(state.listState);
    if (current.kind === 'overview') return state.view === 'overview' && state.metrics.length > 0;
    if (current.kind.startsWith('graph')) return state.view === 'graph' && Boolean(state.graphStats) && !/正在/.test(state.graphStats)
      && (current.kind !== 'graph-selection' || Boolean(state.selectionTitle)
        && (!current.expectedTitle || state.selectionTitle === current.expectedTitle) && state.previewReady && !state.previewLoading);
    if (current.kind === 'source' || current.kind === 'raw-preview') return state.filePreviewOpen && state.filePreviewReady
      && !/^正在读取/.test(state.filePreviewState) && current.previewMutated;
    if (current.kind === 'raw') return current.expectedPath && (current.expectedOpen
      ? state.rawLoaded.includes(current.expectedPath) : !state.rawOpen.includes(current.expectedPath));
    return false;
  }
  function inspect(records = []) {
    if (action && Array.isArray(records)) {
      if (records.some(record => record.target.closest?.('#knowledgePreviewBody'))) action.previewMutated = true;
      const body = document.querySelector('[data-knowledge-citation-content] .knowledge-card-markdown');
      if (action.kind === 'citation' && body && body !== initialCitationBody) action.citationNewBodyMounted = true;
    }
    const state = snapshot();
    const value = JSON.stringify(state);
    if (value === previous) {
      if (action && action.domReadyAtMs == null && (action.alreadyReady || action.kind === 'citation' && ready(state, action))) {
        action.domReadyAtMs = now(); action.domReadyMs = action.domReadyAtMs - action.atMs;
        if (action.alreadyReady) action.noopOrCachedSameCard = true;
        scheduleFlush();
      }
      return;
    }
    previous = value;
    const atMs = now();
    append('mutations', { atMs, actionId: action?.id, sinceActionMs: action ? atMs - action.atMs : null, state });
    if (action && action.domReadyAtMs == null && ready(state, action)) {
      action.domReadyAtMs = atMs; action.domReadyMs = atMs - action.atMs;
      const current = action;
      requestAnimationFrame(() => requestAnimationFrame(() => {
        if (document.visibilityState !== 'visible') return;
        current.readyPaintOpportunityAtMs = now(); current.readyPaintOpportunityMs = now() - current.atMs;
        scheduleFlush();
      }));
    }
    scheduleFlush();
  }
  function sampleFrames(current) {
    const token = ++frameToken;
    let last;
    const frame = atMs => {
      if (token !== frameToken) return;
      if (document.visibilityState !== 'visible') { current.raf.backgroundInterrupted = true; scheduleFlush(); return; }
      if (current.raf.firstAtMs == null) current.raf.firstAtMs = atMs;
      if (last != null) {
        const gap = atMs - last;
        current.raf.samples++;
        current.raf.maxGapMs = Math.max(current.raf.maxGapMs, gap);
        if (gap > 24 && current.raf.gaps.length < 60) current.raf.gaps.push({ atMs, gapMs: gap });
      }
      last = atMs;
      if (atMs - current.atMs < 3000) requestAnimationFrame(frame);
      else { current.raf.finishedAtMs = atMs; scheduleFlush(); }
    };
    requestAnimationFrame(frame);
  }
  function capture(event) {
    if (!event.isTrusted) return;
    const target = event.target instanceof Element ? event.target : event.target?.parentElement;
    const control = target?.closest('button, a, input, select, summary, form');
    if (control?.id === 'exportOpenflowPerf') return;
    if (!control || !control.closest('#knowledgeWorkspace') && !control.closest('[data-knowledge-citation-content]')
      && !control.matches('[data-app-view="knowledge"], a[data-knowledge-citation]')) return;
    const observedAtMs = now();
    const atMs = Math.abs(observedAtMs - event.timeStamp) < 60000 ? event.timeStamp : observedAtMs;
    // A search-button click and its native form submit are one interaction.
    if (event.type === 'submit' && action && atMs - action.atMs < 100 && action.formId === control.id) {
      action.submittedAtMs = atMs; scheduleFlush(); return;
    }
    const card = control.closest('[data-card-id]');
    const tab = control.closest('[data-knowledge-view]');
    const reference = control.closest('.knowledge-reference-entry');
    const id = control.id || '';
    let kind = 'other';
    if (control.matches('a[data-knowledge-citation]')) kind = 'citation';
    else if (control.matches('[data-app-view="knowledge"]')) kind = 'overview';
    else if (card) kind = 'card';
    else if (tab) kind = tab.dataset.knowledgeView;
    else if (id === 'knowledgeRefresh') kind = 'refresh';
    else if (control.closest('#knowledgeSearchForm')) kind = 'search';
    else if (control.closest('#knowledgeGraphResults') || control.closest('#knowledgeGraphSelection')) kind = 'graph-selection';
    else if (/^knowledgeGraph/.test(id)) kind = 'graph';
    else if (reference) kind = 'source';
    else if (control.closest('#knowledgeRawTree')) kind = control.tagName === 'SUMMARY' ? 'raw' : 'raw-preview';
    const expectedTitle = card ? short(card.querySelector('.knowledge-card-entry-title')?.textContent, 160)
      : control.closest('#knowledgeGraphResults') ? short(control.firstChild?.textContent, 160)
        : control.closest('#knowledgeGraphSelection') ? short(control.querySelector('span')?.textContent, 160) || undefined : undefined;
    const before = snapshot();
    let expectedCardId = card?.dataset.cardId;
    if (kind === 'citation') {
      try { expectedCardId = new URLSearchParams(new URL(control.href, location.href).hash.slice(1)).get('knowledge-card'); } catch {}
    }
    initialCitationBody = document.querySelector('[data-knowledge-citation-content] .knowledge-card-markdown');
    action = { id: ++sequence, event: event.type, kind, atMs, eventTimeStamp: event.timeStamp,
      startedAtEpochMs: performance.timeOrigin + atMs, targetId: id, tagName: control.tagName,
      text: short(control.matches('input') ? control.getAttribute('aria-label') || control.placeholder : control.textContent),
      formId: control.closest('form')?.id || '', cardId: expectedCardId,
      expectedTitle, expectedPath: control.closest('[data-raw-path]')?.dataset.rawPath, oldState: before,
      citationAlreadyMounted: kind === 'citation' && before.citationReady,
      expectedOpen: kind === 'raw' ? !control.closest('details')?.open : undefined,
      alreadyReady: kind === 'card' && before.cardReady && before.cardTitle === expectedTitle
        || kind === 'citation' && before.citationReady && before.citationCardId === expectedCardId,
      visible: document.visibilityState === 'visible', raf: { samples: 0, maxGapMs: 0, gaps: [] } };
    append('actions', action, 100);
    sampleFrames(action);
    // Observe mutations from the actual handler before checking the resulting DOM.
    requestAnimationFrame(inspect);
    if (action.alreadyReady) { action.noopOrCachedSameCard = true; }
    scheduleFlush();
  }
  for (const event of ['click', 'input', 'change', 'submit']) document.addEventListener(event, capture, { capture: true, passive: true });
  function observePerformance(type, collect, extra = {}) {
    if (!report.supportedEntryTypes.includes(type)) return;
    try { const po = new PerformanceObserver(list => { for (const entry of list.getEntries()) collect(entry); scheduleFlush(); });
      po.observe({ type, buffered: true, ...extra }); }
    catch (error) { append('errors', { type, name: error.name }, 20); }
  }
  observePerformance('resource', entry => {
    let pathname = ''; try { pathname = new URL(entry.name).pathname.slice(0, 300); } catch {}
    append('resources', { path: pathname, initiatorType: entry.initiatorType, startTime: entry.startTime,
      duration: entry.duration, requestStart: entry.requestStart, responseStart: entry.responseStart,
      responseEnd: entry.responseEnd, transferSize: entry.transferSize, encodedBodySize: entry.encodedBodySize });
  });
  observePerformance('longtask', entry => append('longtasks', { startTime: entry.startTime, duration: entry.duration,
    name: entry.name, documentVisible: document.visibilityState === 'visible' }, 200));
  observePerformance('event', entry => {
    if (entry.target?.closest?.('#exportOpenflowPerf')) return;
    append('events', { name: entry.name, startTime: entry.startTime, duration: entry.duration,
      processingStart: entry.processingStart, processingEnd: entry.processingEnd, interactionId: entry.interactionId,
      targetId: entry.target?.id || '' }, 200);
  }, { durationThreshold: 16 });
  document.addEventListener('visibilitychange', () => {
    append('visibility', { atMs: now(), state: document.visibilityState }, 100); scheduleFlush();
  });
  let observedBody;
  function start() {
    // Conversation documents may be written into an already-complete frame.
    // Wait for its actual body, rather than trusting readyState alone.
    if (!document.body || document.body.nodeType !== 1) { requestAnimationFrame(start); return; }
    if (observedBody === document.body) { flush(); return; }
    observedBody = document.body;
    const root = document.getElementById('knowledgeWorkspace');
    observer = new MutationObserver(inspect);
    const options = { subtree: true, childList: true, characterData: true, attributes: true,
      attributeFilter: ['hidden', 'class', 'aria-current', 'disabled', 'open'] };
    const observe = node => {
      if (!node || node.nodeType !== 1) return;
      try { observer.observe(node, options); }
      catch (error) { append('errors', { type: 'observer', name: error.name, targetId: node.id || node.nodeName }, 20); }
    };
    observe(root);
    for (const id of ['knowledgePreview', 'knowledgeCitationPreview']) {
      const dialog = document.getElementById(id);
      observe(dialog);
    }
    // Citation dialogs are created lazily as direct body children. Ignore our own output node.
    new MutationObserver(records => {
      for (const record of records) for (const node of record.addedNodes) {
        if (node.id === 'knowledgeCitationPreview') { observe(node); inspect(); }
      }
    }).observe(document.body, { childList: true });
    inspect(); flush();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
})();

