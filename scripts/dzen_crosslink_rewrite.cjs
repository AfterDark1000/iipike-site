'use strict';

function createResolver(news, catalogEntries) {
  // Never infer a Dzen link from a headline or from an unobserved Dzen ID.
  if (!Array.isArray(news) || !Array.isArray(catalogEntries)) {
    throw new TypeError('Dzen crosslink resolver requires both published catalogs');
  }
  const verified = new Map();
  for (const entry of catalogEntries) {
    if (!entry || entry.status !== 'published_observed_in_feed' ||
        !/^[a-f0-9]{24}$/.test(entry.dzen_id || '') ||
        !/^https:\/\/dzen\.ru\/a\/[A-Za-z0-9_-]+$/.test(entry.dzen_url || '') ||
        !entry.title) continue;
    if (!verified.has(entry.dzen_id)) verified.set(entry.dzen_id, []);
    verified.get(entry.dzen_id).push(entry.dzen_url);
  }
  const published = new Map();
  for (const row of news) {
    if (!row || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(row.id || '')) continue;
    const pairs = [[row.dzen_id, row.dzen_url],
                   [row.site_first_dzen_id, row.site_first_dzen_url]]
      .filter(pair => pair[0] || pair[1]);
    if (pairs.length !== 1) continue;
    const [id, url] = pairs[0];
    const trusted = verified.get(id);
    if (trusted && trusted.length === 1 && trusted[0] === url) {
      published.set(row.id, url);
    }
  }
  return function rewriteDzenLinks(markdown) {
    if (typeof markdown !== 'string') throw new TypeError('Expected Dzen Markdown');
    const unresolved = new Set();
    let rewritten = 0;
    const text = markdown.replace(
      /\]\(https:\/\/iipike\.ru\/articles\/([a-z0-9]+(?:-[a-z0-9]+)*)\/(?:[?#][^)\s]*)?\)/g,
      (match, id) => {
        const target = published.get(id);
        if (!target) { unresolved.add(id); return match; }
        rewritten += 1;
        return '](' + target + ')';
      }
    );
    return {text, rewritten, unresolved: [...unresolved]};
  };
}


function dzenLinkText(text) {
  // Same projection as scripts/site_rich_text.py. Descriptive labels stay;
  // bare external addresses get a neutral non-linkable label.
  const internal = /^https:\/\/dzen\.ru\/a\/[A-Za-z0-9_-]{16}$/;
  return text.replace(/(?<!!)\[([^\]\n]{1,200})\]\(([^)\n]{1,2000})\)|(https?:\/\/[^\s<>\[\]()|*]+)/g,
    (match, label, href, bare) => {
      if (href !== undefined) return internal.test(href) ? match : dzenLinkText(label);
      const url = bare.replace(/[.,;:!?]+$/, '');
      return internal.test(url) ? bare : 'ссылка' + bare.slice(url.length);
    });
}

function externalLinkParagraph(text) {
  // Keep in sync with dzen_external_link_paragraph in site_rich_text.py.
  if (/[\r\n]/.test(text)) return false;
  const pattern = /(?<!!)\[([^\]\n]{1,200})\]\(([^)\n]{1,2000})\)|(https?:\/\/[^\s<>\[\]()|*]+)/g;
  const matches = [...text.matchAll(pattern)];
  if (!matches.length) return false;
  const internal = /^https:\/\/dzen\.ru\/a\/[A-Za-z0-9_-]{16}$/;
  if (matches.some(([, label, href, bare]) => {
    const url = href !== undefined ? href : bare.replace(/[.,;:!?]+$/, '');
    return !/^https?:\/\//.test(url) || internal.test(url);
  })) return false;
  return /^[\s·,;.!?*]*$/.test(text.replace(pattern, ''));
}

function applyDzenLinkPolicy(text, value = true) {
  if (typeof value !== 'boolean') throw new TypeError('dzen_external_links must be a boolean');
  if (value) return text;
  // Only whole standalone paragraphs; never strip a line inside a list/table.
  return dzenLinkText(text.split(/\r?\n[ \t]*\r?\n/)
    .filter(block => !externalLinkParagraph(block.trim()))
    .join('\n\n'));
}

function appendDzenCta(text, value) {
  if (value === undefined) return text;
  if (typeof value !== 'string' || !value.trim() || value !== value.trim()
      || [...value].length > 300 || /[\x00-\x1f\x7f*_<>\[\]`\\|]/.test(value)
      || /https?:\/\/|www\./i.test(value))
    throw new TypeError('dzen_cta must be a single plain-text paragraph (1–300 characters)');
  return text.trimEnd() + '\n\n*' + value + '*';
}

module.exports = {createResolver, applyDzenLinkPolicy, appendDzenCta};
