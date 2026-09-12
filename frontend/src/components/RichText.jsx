/* Text somebody typed, shown the way they typed it.
 *
 * A brief arrives with real structure — paragraphs, numbered references, a
 * list of remarks — and dropping it into a <div> threw all of it away, because
 * HTML collapses whitespace. One item's brief came out as a single 1,057
 * character wall with its three reference URLs buried mid-sentence.
 *
 * This keeps what the writer wrote and asks nothing of them: no markdown, no
 * formatting toolbar. Blank lines separate paragraphs, a line starting with a
 * number or a dash becomes a list item, and a URL becomes a link you can open.
 *
 * Nothing is ever rendered as HTML. The text is split and placed as React
 * children, so a brief containing <script> or any other markup is shown as the
 * characters somebody typed rather than executed.
 */

// A URL, ending before the punctuation that usually follows one in a sentence.
const URL_RE = /(https?:\/\/[^\s<>()[\]]+[^\s<>()[\].,;:!?])/g;

/** A line's text with any URLs in it turned into links. */
function withLinks(text, keyPrefix) {
  // split() on a capturing regex keeps the matches, so the pieces alternate
  // text, url, text, url… Tested with a fresh non-global regex: a global one
  // carries lastIndex between calls and would skip every other match.
  const parts = String(text).split(URL_RE);
  return parts.map((part, i) => {
    if (!/^https?:\/\//.test(part)) {
      return part;
    }
    let label = part.replace(/^https?:\/\//, '');
    // A 200-character reference URL is unreadable and pushes the card wide.
    // The host and a hint of the path is enough to know what it is; the link
    // still opens the whole thing.
    if (label.length > 58) label = `${label.slice(0, 55)}…`;
    return (
      <a key={`${keyPrefix}-l${i}`} href={part} target="_blank" rel="noreferrer"
         title={part}
         style={{ color: 'var(--primary)', wordBreak: 'break-word' }}>
        {label}
      </a>
    );
  });
}

const LIST_RE = /^\s*(?:(\d{1,2})[.)]\s+|[-–—•*]\s+)(.*)$/;

export default function RichText({ text, style }) {
  const raw = String(text || '').replace(/\r\n?/g, '\n').trim();
  if (!raw) return null;

  // A blank line starts a new paragraph; a single newline is a line within one.
  const blocks = raw.split(/\n\s*\n/);

  return (
    <div style={{ ...style }}>
      {blocks.map((block, bi) => {
        const lines = block.split('\n').map((l) => l.trimEnd()).filter((l) => l.trim() !== '');
        if (!lines.length) return null;

        /* A block often opens with a heading and then lists under it —
           "Reference:" followed by three numbered links, "Remarks:" followed by
           bullets. Requiring every line to be a list item left those whole
           blocks as prose, which is exactly the wall this is meant to undo.
           So the leading non-list lines are kept as the heading and the run of
           list lines beneath them becomes the list. */
        let head = 0;
        while (head < lines.length && !LIST_RE.test(lines[head])) head += 1;
        const heading = lines.slice(0, head);
        const items = lines.slice(head).filter((l) => LIST_RE.test(l));
        const trailing = lines.slice(head).filter((l) => !LIST_RE.test(l));

        const numbered = items.length > 0 && /^\s*\d{1,2}[.)]/.test(items[0]);
        const Tag = numbered ? 'ol' : 'ul';

        return (
          <div key={`b${bi}`} style={{ marginTop: bi ? 8 : 0 }}>
            {heading.length > 0 && (
              <p style={{ margin: 0 }}>
                {heading.map((line, li) => (
                  <span key={`b${bi}h${li}`}>
                    {li > 0 && <br />}
                    {withLinks(line, `b${bi}h${li}`)}
                  </span>
                ))}
              </p>
            )}
            {/* No flex on the list. A flex container makes its children flex
                items, and a flex item draws no list marker — so the numbers
                and bullets vanished and the references read as three
                unlabelled lines. Plain list layout keeps them, and the row
                spacing moves onto the items instead. */}
            {items.length > 0 && (
              <Tag style={{
                margin: heading.length ? '4px 0 0' : 0,
                paddingLeft: 22, listStylePosition: 'outside',
                // Stated outright because Tailwind's preflight sets
                // list-style:none on every ul and ol, which silently removed
                // the numbers and bullets this component exists to show.
                listStyleType: numbered ? 'decimal' : 'disc',
              }}>
                {items.map((line, li) => {
                  const m = line.match(LIST_RE);
                  return (
                    <li key={`b${bi}i${li}`} style={{ marginTop: li ? 3 : 0 }}>
                      {withLinks(m ? m[2] : line, `b${bi}i${li}`)}
                    </li>
                  );
                })}
              </Tag>
            )}
            {trailing.length > 0 && (
              <p style={{ margin: '4px 0 0' }}>
                {trailing.map((line, li) => (
                  <span key={`b${bi}t${li}`}>
                    {li > 0 && <br />}
                    {withLinks(line, `b${bi}t${li}`)}
                  </span>
                ))}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}
