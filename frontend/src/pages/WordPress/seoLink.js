function uniqueTextMatch(html, phrase) {
  const anchorText = phrase?.trim();
  if (!anchorText) return null;
  const template = document.createElement('template');
  template.innerHTML = html || '';
  const walker = document.createTreeWalker(template.content, NodeFilter.SHOW_TEXT);
  const matches = [];
  let node;
  while ((node = walker.nextNode())) {
    if (node.parentElement?.closest('a,script,style,code,pre')) continue;
    const offset = node.textContent.toLocaleLowerCase().indexOf(anchorText.toLocaleLowerCase());
    if (offset >= 0) {
      if (node.textContent.toLocaleLowerCase().indexOf(anchorText.toLocaleLowerCase(), offset + 1) >= 0) return null;
      matches.push({ node, offset });
    }
    if (matches.length > 1) return null;
  }
  return matches.length === 1 ? { template, ...matches[0], length: anchorText.length } : null;
}

export function replaceArticlePhrase(html, quote, replacement) {
  if (typeof replacement !== 'string' || !replacement.trim()) return null;
  const match = uniqueTextMatch(html, quote);
  if (!match) return null;
  const { node, offset, length, template } = match;
  node.textContent = node.textContent.slice(0, offset) + replacement + node.textContent.slice(offset + length);
  return template.innerHTML;
}

function linkPhrase(html, phrase, destination, internal) {
  let url;
  try {
    url = new URL(destination);
    if (url.protocol !== 'https:' || !url.hostname || url.username || url.password
      || (url.hostname === 'ties.tiesverse.com') !== internal) return null;
  } catch { return null; }
  const match = uniqueTextMatch(html, phrase);
  if (!match) return null;
  const range = document.createRange();
  range.setStart(match.node, match.offset);
  range.setEnd(match.node, match.offset + match.length);
  const link = document.createElement('a');
  link.href = url.href;
  range.surroundContents(link);
  return match.template.innerHTML;
}

export function linkArticlePhrase(html, phrase, destination) {
  return linkPhrase(html, phrase, destination, true);
}

export function linkSourcePhrase(html, phrase, destination) {
  return linkPhrase(html, phrase, destination, false);
}
