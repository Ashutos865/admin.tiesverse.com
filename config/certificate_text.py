"""The certificate text engine: what a text object's content means.

Shared by the PDF renderer (accounts_app.campaign_jobs.overlay_values) and
mirrored in the studio (certificateUtils.js / certificateTextObjects.js) so
the preview and the PDF agree to the letter.

Content rules
  {{name}}                 a variable, replaced by its value (any case)
  [[ text with {{vars}} ]] an optional part: kept only if EVERY variable
                           inside has a value; dropped whole otherwise
  a value holding several names separated by ';' reads as a list:
  "A, B and C" (newlines inside a value are kept as line breaks)
  word(s)                  "word" for a single item, "words" when the nearest
                           list variable before it holds several
  **bold text**            a bold run inside otherwise regular text

Wrapping: a paragraph object (wrap=True) breaks its lines at its width
between words, at the same size; a single word wider than the width is
broken by characters. Explicit newlines are kept.
"""
import re

TOKEN_RE = re.compile(r'\{\{\s*([a-zA-Z0-9_]+)\s*\}\}')
OPTIONAL_RE = re.compile(r'\[\[(.*?)\]\]', re.S)
PLURAL_RE = re.compile(r'(\w+)\(s\)')
BOLD_RE = re.compile(r'\*\*(.+?)\*\*', re.S)
# Several names in one value are separated by ';' (or '|'). Newlines are
# NOT separators: a value may legitimately span lines.
LIST_SPLIT_RE = re.compile(r'\s*[;|]\s*')


def split_list(value):
    """['A', 'B'] from 'A; B'; a plain value is a one-item list."""
    parts = [p.strip() for p in LIST_SPLIT_RE.split(str(value or '')) if p and p.strip()]
    return parts


def join_list(items):
    items = [i for i in items if i]
    if not items:
        return ''
    if len(items) == 1:
        return items[0]
    return ', '.join(items[:-1]) + ' and ' + items[-1]


def expand(content, values):
    """Apply the content rules to `content` with `values` ({var: value}).
    Returns the text with tokens replaced, optional parts decided, lists
    joined and plurals settled. Bold markers are left in place."""
    vals = {str(k).lower(): ('' if v is None else str(v)) for k, v in (values or {}).items()}

    def count_of(var):
        return len(split_list(vals.get(var.lower(), '')))

    def render_segment(segment):
        # plurals: "Speaker(s)" follows the nearest list variable before it
        def plural(m):
            before = segment[:m.start()]
            names = TOKEN_RE.findall(before)
            n = count_of(names[-1]) if names else 1
            return m.group(1) + ('s' if n > 1 else '')
        out = PLURAL_RE.sub(plural, segment)
        return TOKEN_RE.sub(lambda m: join_list(split_list(vals.get(m.group(1).lower(), ''))), out)

    def optional(m):
        inner = m.group(1)
        needed = TOKEN_RE.findall(inner)
        if needed and all(vals.get(n.lower(), '').strip() for n in needed):
            return render_segment(inner)
        return ''

    text = OPTIONAL_RE.sub(optional, str(content or ''))
    return render_segment(text)


def strip_markup(content):
    """Content without the studio's markers, for measuring or plain display."""
    text = OPTIONAL_RE.sub(lambda m: m.group(1), str(content or ''))
    return BOLD_RE.sub(lambda m: m.group(1), text)


def runs(text):
    """[(text, bold)] for a line or paragraph with **bold** markers."""
    out, pos = [], 0
    for m in BOLD_RE.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(1), True))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False))
    return out or [('', False)]


def wrap_lines(text, width, measure, char_space=0.0):
    """Break `text` (with **bold** markers and explicit newlines) into lines
    that fit `width`. `measure(fragment, bold)` returns the fragment's width
    at the element's size; char_space is added per gap between characters.
    Returns a list of lines, each a list of (text, bold) runs."""

    def w(fragment, bold):
        if not fragment:
            return 0.0
        return measure(fragment, bold) + char_space * max(0, len(fragment) - 1)

    lines = []
    for para in str(text or '').split('\n'):
        # tokens: words and the spaces between them, each carrying its boldness
        tokens = []
        for frag, bold in runs(para):
            for piece in re.findall(r'\S+|\s+', frag):
                tokens.append((piece, bold))
        current, current_w = [], 0.0
        for piece, bold in tokens:
            pw = w(piece, bold)
            if piece.isspace():
                if current:
                    current.append((piece, bold))
                    current_w += pw
                continue
            if current and current_w + pw > width + 0.01:
                # drop trailing spaces of the finished line
                while current and current[-1][0].isspace():
                    current.pop()
                lines.append(current)
                current, current_w = [], 0.0
            if pw > width + 0.01 and not current:
                # a word wider than the line: break it by characters
                chunk = ''
                for ch in piece:
                    if w(chunk + ch, bold) > width and chunk:
                        lines.append([(chunk, bold)])
                        chunk = ''
                    chunk += ch
                current, current_w = [(chunk, bold)], w(chunk, bold)
                continue
            current.append((piece, bold))
            current_w += pw
        while current and current[-1][0].isspace():
            current.pop()
        lines.append(current)   # an empty paragraph keeps its blank line
    # merge adjacent runs of the same boldness for cleaner drawing
    merged = []
    for line in lines:
        out = []
        for piece, bold in line:
            if out and out[-1][1] == bold:
                out[-1] = (out[-1][0] + piece, bold)
            else:
                out.append((piece, bold))
        merged.append(out)
    return merged


def line_width(line, measure, char_space=0.0):
    total, n = 0.0, 0
    for piece, bold in line:
        total += measure(piece, bold) if piece else 0.0
        n += len(piece)
    return total + char_space * max(0, n - 1)
