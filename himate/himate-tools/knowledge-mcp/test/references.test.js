import assert from 'node:assert/strict';
import { test } from 'node:test';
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

test('Marked top-level paragraph golden example excludes headings lists quotes code and HTML', () => {
  const body = '# Heading\n\nFirst **fact** and [source](source.md).\n\n- List item\n\n> Nested paragraph\n\n```c\ncode();\n```\n\n<div>html block</div>\n\n## Second\n\nLast fact.\n';
  const read = withCitations({ card_id: 'card', title: 'Card', view_revision: 'r1', body }, { root_id });
  assert.deepEqual(read.passages.map(p => [p.paragraph, p.excerpt]), [[1, 'First fact and source.'], [2, 'Last fact.']]);
  assert.equal(read.passages[1].citation_uri, `knowledge://${root_id}/card/card?revision=r1&paragraph=2`);
  assert.equal(withCitations({ card_id: 'card', body }, { root_id }).citation_uri, undefined);
});
