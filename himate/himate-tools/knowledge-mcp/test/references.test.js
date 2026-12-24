import assert from 'node:assert/strict';
import { test } from 'node:test';
import { marked } from 'marked';
import { citationUri, parseCitationUri, withCitations } from '@himate/knowledge-mcp/references';

const root_id = '0123456789abcdef0123456789abcdef';
test('public citation URI generator and parser use the frozen grammar', () => {
  const identity = { root_id, card_id: '协议:retry', view_revision: 'v 2/a', paragraph: 2 };
  const uri = `knowledge://${root_id}/card/%E5%8D%8F%E8%AE%AE%3Aretry?revision=v%202%2Fa&paragraph=2`;
  assert.equal(citationUri(identity), uri);
  assert.deepEqual(parseCitationUri(uri, root_id), identity);
  for (const value of [uri.replace(root_id, 'f'.repeat(32)), uri.replace('/card/', '/source/'), uri.replace('%E5', '%QQ'),
    uri.replace('paragraph=2', 'paragraph=0'), uri.replace('paragraph=2', 'paragraph=-1'), uri.replace('paragraph=2', 'paragraph=1.5'),
    uri.replace('paragraph=2', 'paragraph=9007199254740992'), uri + '&revision=other', uri + '&unknown=x', uri.replace('v%202%2Fa', '%FF'),
    `knowledge://${root_id}/card/?revision=x`, uri + '#fragment']) assert.throws(() => parseCitationUri(value, root_id), value);
});

test('heading anchors round-trip without changing existing card or passage identities', () => {
  const card = { root_id, card_id: 'protocol', view_revision: 'view-1' };
  const whole = citationUri(card);
  assert.deepEqual(parseCitationUri(whole), card);
  for (const anchor of ['协议/业务 & TX=1 + #2', 'a'.repeat(256)]) {
    const identity = { ...card, anchor };
    const uri = citationUri(identity);
    assert.equal(uri, whole + '&anchor=' + encodeURIComponent(anchor));
    assert.deepEqual(parseCitationUri(uri, root_id), identity);
  }
  for (const anchor of ['', ' ', '\n', 'x\u0000y', 'x\u007fy', 'a'.repeat(257)]) {
    assert.throws(() => citationUri({ ...card, anchor }));
    assert.throws(() => parseCitationUri(whole + '&anchor=' + encodeURIComponent(anchor)));
  }
  assert.throws(() => citationUri({ ...card, anchor: 'x', paragraph: 1 }));
  for (const suffix of ['&anchor=x&paragraph=1', '&paragraph=1&anchor=y', '&anchor=x&anchor=y',
    '&anchor=before\tafter', '&anchor=%FF']) assert.throws(() => parseCitationUri(whole + suffix));
});

test('the reference parser and generator enforce the same host limits', () => {
  const card = { root_id, card_id: 'a'.repeat(256), view_revision: 'v'.repeat(128) };
  assert.deepEqual(parseCitationUri(citationUri(card)), card);
  for (const value of [{ ...card, card_id: 'x'.repeat(257) }, { ...card, view_revision: 'x'.repeat(129) },
    { ...card, card_id: ' ' }, { ...card, view_revision: ' ' },
    { ...card, card_id: 'a\u0001b' }, { ...card, view_revision: '\n' },
    { ...card, card_id: '协'.repeat(256), anchor: '议'.repeat(256) }]) {
    assert.throws(() => citationUri(value));
    const uri = 'knowledge://' + root_id + '/card/' + encodeURIComponent(value.card_id)
      + '?revision=' + encodeURIComponent(value.view_revision) + (value.anchor ? '&anchor=' + encodeURIComponent(value.anchor) : '');
    assert.throws(() => parseCitationUri(uri));
  }
});

test('earlier or untrusted citation fields cannot replace the verified root on re-projection', () => {
  const card = { card_id: 'same', view_revision: 'r1', body: 'Evidence', title: '[test]' };
  const previous = withCitations(card, { root_id: 'b'.repeat(32) });
  const fresh = withCitations(previous, { root_id });
  assert.deepEqual(fresh, withCitations(card, { root_id }));
  assert.ok(fresh.citation_markdown.includes(fresh.citation_uri));
  assert.equal(fresh.passages[0].citation_uri, fresh.citation_uri + '&paragraph=1');
});

test('card and passage links keep the original title and URI in paragraphs and GFM comparison tables', () => {
  for (const title of ['TX AMSDU | 配置策略', 'A|B', '[TX]\\|[RX] || 模式', '普通标题',
    '[TX](spec.md)', 'TX <TID> | AC', '![TX](pic.png) *x* _y_ ~~z~~ `AC` &amp;', 'TX\r\n| RX']) {
    const read = withCitations({ card_id: 'retry', title, view_revision: 'v1', body: 'Evidence' }, { root_id });
    assert.equal(read.title, title);
    for (const { citation_uri, citation_markdown, paragraph } of [read, read.passages[0]]) {
      const label = title.replace('\r\n', ' ').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
      const expected = `<a href="${citation_uri.replaceAll('&', '&amp;')}">${label}${paragraph ? ' · 1' : ''}</a>`;
      assert.equal(marked.parseInline(citation_markdown), expected);
      const table = marked.parse(`| 卡片 | 重试 |\n| --- | --- |\n| ${citation_markdown} | 3 |`);
      assert.ok(table.includes(`<td>${expected}</td>\n<td>3</td>`), table);
    }
  }
});

test('Marked top-level paragraph golden example excludes headings lists quotes code and HTML', () => {
  const body = '# Heading\n\nFirst **fact** and [source](source.md).\n\n- List item\n\n> Nested paragraph\n\n```c\ncode();\n```\n\n<div>html block</div>\n\n## Second\n\nLast fact.\n';
  const read = withCitations({ card_id: 'card', title: 'Card', view_revision: 'r1', body }, { root_id });
  assert.deepEqual(read.passages.map(p => [p.paragraph, p.excerpt]), [[1, 'First fact and source.'], [2, 'Last fact.']]);
  assert.equal(read.passages[1].citation_uri, `knowledge://${root_id}/card/card?revision=r1&paragraph=2`);
  assert.equal(withCitations({ card_id: 'card', body }, { root_id }).citation_uri, undefined);
});
