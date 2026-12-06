import { lexer } from 'marked';

const ROOT = /^[a-f0-9]{32}$/;

export function citationUri({ root_id, card_id, view_revision, paragraph }) {
  if (!ROOT.test(root_id) || typeof card_id !== 'string' || !card_id || typeof view_revision !== 'string' || !view_revision
      || (paragraph !== undefined && (!Number.isSafeInteger(paragraph) || paragraph < 1))) {
    throw new Error('Invalid knowledge citation identity');
  }
  return `knowledge://${root_id}/card/${encodeURIComponent(card_id)}?revision=${encodeURIComponent(view_revision)}`
    + (paragraph === undefined ? '' : `&paragraph=${paragraph}`);
}

export function parseCitationUri(value, expectedRootId) {
  if (typeof value !== 'string' || /%(?![a-f0-9]{2})/i.test(value)) throw new Error('Invalid knowledge URI encoding');
  const url = new URL(value);
  const match = /^\/card\/([^/]+)$/.exec(url.pathname);
  if (url.protocol !== 'knowledge:' || !ROOT.test(url.host) || url.username || url.password || url.port || url.hash
      || (expectedRootId !== undefined && url.host !== expectedRootId) || !match) throw new Error('Invalid knowledge URI target');
  const card_id = decodeURIComponent(match[1]);
  const revision = url.searchParams.getAll('revision');
  const paragraphs = url.searchParams.getAll('paragraph');
  if (!card_id || !revision[0] || revision.length !== 1 || paragraphs.length > 1
      || [...url.searchParams.keys()].some(key => !['revision', 'paragraph'].includes(key))
      || (paragraphs.length && !/^[1-9][0-9]*$/.test(paragraphs[0]))) throw new Error('Invalid knowledge URI parameters');
  const paragraph = paragraphs.length ? Number(paragraphs[0]) : undefined;
  if (paragraph !== undefined && !Number.isSafeInteger(paragraph)) throw new Error('Invalid knowledge paragraph');
  // decodeURIComponent rejects invalid UTF-8, including in query parameters.
  decodeURIComponent(url.search.slice(1).replace(/\+/g, ' '));
  return { root_id: url.host, card_id, view_revision: revision[0], ...(paragraph === undefined ? {} : { paragraph }) };
}

function inlineText(tokens) {
  return (tokens || []).map(token => token.type === 'br' ? ' '
    : token.tokens ? inlineText(token.tokens) : token.type === 'html' ? '' : token.text || token.raw || '').join('');
}

export function withCitations(card, context) {
  if (!card.view_revision) return card;
  const identity = { root_id: context.root_id, card_id: card.card_id, view_revision: card.view_revision };
  const citation_uri = citationUri(identity);
  const title = String(card.title || card.card_id).replace(/[\[\]\\]/g, '\\$&');
  let paragraph = 0;
  const passages = lexer(card.body || '').filter(token => token.type === 'paragraph').map(token => {
    paragraph += 1;
    const uri = citationUri({ ...identity, paragraph });
    return { paragraph, excerpt: inlineText(token.tokens).trim(), citation_uri: uri,
      citation_markdown: `[${title} · ${paragraph}](${uri})` };
  });
  return { ...card, citation_uri, citation_markdown: `[${title}](${citation_uri})`, passages };
}
