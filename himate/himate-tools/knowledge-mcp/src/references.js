import { lexer } from 'marked';

const ROOT = /^[a-f0-9]{32}$/;
const CONTROL = /[\u0000-\u001f\u007f]/u;
const MAX_URI_LENGTH = 4096;
const validText = (value, limit) => typeof value === 'string' && value.length <= limit && Boolean(value.trim()) && !CONTROL.test(value);

function validateReference({ root_id, card_id, view_revision, paragraph, anchor }) {
  if (typeof root_id !== 'string' || !ROOT.test(root_id) || !validText(card_id, 256) || !validText(view_revision, 128)
      || (anchor !== undefined && (!validText(anchor, 256) || paragraph !== undefined))
      || (paragraph !== undefined && (!Number.isSafeInteger(paragraph) || paragraph < 1))) {
    throw new Error('Invalid knowledge citation identity');
  }
}

export function citationUri({ root_id, card_id, view_revision, paragraph, anchor }) {
  validateReference({ root_id, card_id, view_revision, paragraph, anchor });
  const uri = `knowledge://${root_id}/card/${encodeURIComponent(card_id)}?revision=${encodeURIComponent(view_revision)}`
    + (paragraph === undefined ? '' : `&paragraph=${paragraph}`)
    + (anchor === undefined ? '' : `&anchor=${encodeURIComponent(anchor)}`);
  if (uri.length > MAX_URI_LENGTH) throw new Error('Knowledge URI too long');
  return uri;
}

export function parseCitationUri(value, expectedRootId) {
  if (!validText(value, MAX_URI_LENGTH) || /%(?![a-f0-9]{2})/i.test(value)) throw new Error('Invalid knowledge URI encoding');
  const url = new URL(value);
  const match = /^\/card\/([^/]+)$/.exec(url.pathname);
  if (url.protocol !== 'knowledge:' || !ROOT.test(url.host) || url.username || url.password || url.port || url.hash
      || (expectedRootId !== undefined && url.host !== expectedRootId) || !match) throw new Error('Invalid knowledge URI target');
  const card_id = decodeURIComponent(match[1]);
  const revision = url.searchParams.getAll('revision');
  const paragraphs = url.searchParams.getAll('paragraph');
  const anchors = url.searchParams.getAll('anchor');
  if (revision.length !== 1 || paragraphs.length > 1 || anchors.length > 1
      || [...url.searchParams.keys()].some(key => !['revision', 'paragraph', 'anchor'].includes(key))
      || (paragraphs.length && !/^[1-9][0-9]*$/.test(paragraphs[0]))) throw new Error('Invalid knowledge URI parameters');
  // decodeURIComponent rejects invalid UTF-8, including in query parameters.
  decodeURIComponent(url.search.slice(1).replace(/\+/g, ' '));
  const reference = { root_id: url.host, card_id, view_revision: revision[0],
    ...(paragraphs.length && { paragraph: Number(paragraphs[0]) }), ...(anchors.length && { anchor: anchors[0] }) };
  validateReference(reference);
  return reference;
}

function inlineText(tokens) {
  return (tokens || []).map(token => token.type === 'br' ? ' '
    : token.tokens ? inlineText(token.tokens) : token.type === 'html' ? '' : token.text || token.raw || '').join('');
}

export function withCitations(card, context) {
  if (!card.view_revision) return card;
  const identity = { root_id: context.root_id, card_id: card.card_id, view_revision: card.view_revision };
  const citation_uri = citationUri(identity);
  // Keep the label literal on one line, including inside a GFM table cell.
  // Escape parentheses too: Marked can otherwise parse a link inside the label.
  const title = String(card.title || card.card_id).replace(/[\r\n]+/g, ' ').replace(/[\[\]\\|()&<>*_`~]/g, '\\$&');
  let paragraph = 0;
  const passages = lexer(card.body || '').filter(token => token.type === 'paragraph').map(token => {
    paragraph += 1;
    const uri = citationUri({ ...identity, paragraph });
    return { paragraph, excerpt: inlineText(token.tokens).trim(), citation_uri: uri,
      citation_markdown: `[${title} · ${paragraph}](${uri})` };
  });
  // A harness may expose only a prefix. Lead with a trusted whole-card link,
  // even when the input is a previously decorated card from a different root.
  const { citation_uri: _uri, citation_markdown: _markdown, ...detail } = card;
  return { citation_uri, citation_markdown: `[${title}](${citation_uri})`, ...detail, passages };
}
