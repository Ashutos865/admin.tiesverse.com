"""Turn a designed PDF (a Canva export, typically) into a certificate template.

The PDF the team uploads is not flat: every piece of text in it is still
text, with a font, a size and a position. This reads that layer, finds the
placeholders the designer typed where the real value should go ("NAME HERE",
"WEBINAR TITLE", "{{date}}", "[SPEAKER]"), builds a text object for each one
at exactly that spot with that font, size, colour and alignment, and blanks
the placeholder out of the artwork so it never prints. The studio then opens
on a template that is already laid out.

Nothing here talks to the generator or the database: analyse() is a pure
function of the PDF bytes, so it can be probed offline.
"""
import io
import math
import re
import uuid
from datetime import date

import fitz  # PyMuPDF

from config import certificate_text as ct

# ── What counts as a placeholder ────────────────────────────────────────────
# Each entry: (variable, regex on the normalised line text). Normalised means
# lower-case, punctuation collapsed to spaces, single spaces, trimmed.
_HERE = r'(?:\s+(?:here|goes here|go here|placeholder|xxx+))?'
PLACEHOLDERS = [
    ('name', rf'^(?:participant|full|your|recipient|student|candidate|attendee|member|intern|employee)?\s*name{_HERE}$'),
    ('name', r'^(?:first name last name|firstname lastname|john doe|jane doe)$'),
    ('title', rf'^(?:webinar|event|workshop|session|course|programme|program|masterclass|seminar|talk)\s+(?:title|name|topic){_HERE}$'),
    ('title', rf'^(?:title|topic){_HERE}$'),
    ('date', rf'^date{_HERE}$'),
    ('date', r'^(?:dd|d)\s*[/\- ]\s*(?:mm|m)\s*[/\- ]\s*(?:yyyy|yy)$'),
    ('date', r'^(?:date of (?:issue|completion|event)|issued on|event date|completion date)$'),
    ('speakers', rf'^(?:speaker|speakers|guest|guests|guest speaker|guest speakers|host|hosts|presenter|presenters|instructor|trainer|mentor)(?:\s+(?:name|names))?(?:\s*\d)?{_HERE}$'),
    ('cert_id', r'^(?:certificate|cert|certification)\s*(?:id|no|number|num)?\s*(?:here|xxx+|x{3,}|0{3,}|[a-z]{2,5}[-\s]?\d{3,}|#+)$'),
    ('cert_id', r'^(?:id|serial|serial no|reference|ref no|verification id|verification code)(?:\s+(?:here|xxx+|#+))?$'),
    ('qr', rf'^(?:qr|qr code|scan me|scan to verify|verification qr){_HERE}$'),
    ('organization', rf'^(?:organi[sz]ation|organi[sz]ation name|company|company name|institute|institution|college|university)(?:\s+name)?{_HERE}$'),
    ('role', rf'^(?:role|position|designation|department)(?:\s+name)?{_HERE}$'),
    ('duration', rf'^(?:duration|hours|no of hours){_HERE}$'),
    ('score', rf'^(?:score|grade|marks|percentage){_HERE}$'),
]
# A label with the value after a colon: "Certificate ID: XXXXX" → static label + field.
LABELLED = [
    ('cert_id', r'^(certificate\s*(?:id|no|number)\s*[:.-]?)\s*(.*)$'),
    ('date', r'^(date\s*[:.-]?)\s*(.*)$'),
    ('organization', r'^(organi[sz]ation\s*[:.-]?)\s*(.*)$'),
]
CONTINUATION = re.compile(r'^(?:here|goes here|go here|placeholder|xxx+|lorem ipsum.*)$')
BRACKETED = re.compile(r'^[\[{<(]{1,2}\s*([a-z][a-z0-9 _-]{0,40})\s*[\]}>)]{1,2}$')
# Bare words that are as likely to be a printed label as a placeholder.
BARE_NEEDS_QUALIFIER = {
    'date', 'title', 'topic', 'duration', 'hours', 'score', 'grade', 'marks', 'role', 'position',
    'designation', 'department', 'organization', 'organisation', 'company', 'institute', 'id', 'serial',
    'reference', 'host', 'hosts', 'guest', 'guests', 'speaker', 'speakers', 'presenter', 'mentor', 'trainer',
    'instructor', 'issued on', 'event', 'webinar', 'workshop', 'session', 'course', 'signature', 'certificate',
}
VARIABLE_ALIASES = {
    'full name': 'name', 'participant name': 'name', 'recipient': 'name', 'your name': 'name',
    'speaker name': 'speakers', 'speaker names': 'speakers', 'guest name': 'speakers', 'guest names': 'speakers',
    'event': 'title', 'webinar': 'title', 'event name': 'title', 'webinar title': 'title', 'topic': 'title',
    'speaker': 'speakers', 'guest': 'speakers', 'guests': 'speakers',
    'id': 'cert_id', 'certificate id': 'cert_id', 'cert id': 'cert_id', 'certificate no': 'cert_id',
    'org': 'organization', 'company': 'organization',
}
# The choice "editable text": keep the words, just make them an object the
# studio can move, resize and restyle. Not a variable.
STATIC = 'text'
SAMPLES = {
    'name': 'Priya Sharma', 'title': 'A Sample Webinar Title', 'speakers': 'Dr. A. Speaker',
    'organization': 'Tiesverse', 'role': 'Participant', 'duration': '2 hours', 'score': '92%',
}
STANDARD_FAMILIES = {
    'helvetica': 'Helvetica', 'arial': 'Arial', 'arialmt': 'Arial', 'times': 'Times New Roman',
    'timesnewroman': 'Times New Roman', 'timesnewromanpsmt': 'Times New Roman', 'courier': 'Courier',
    'couriernew': 'Courier New',
}


def _norm(text):
    text = re.sub(r'[^a-z0-9{}\[\]<>()#/\-]+', ' ', str(text or '').lower())
    return re.sub(r'\s+', ' ', text).strip(' .:,;')


def _slug(text):
    out = re.sub(r'[^a-z0-9]+', '_', str(text or '').lower()).strip('_')
    return out[:40] or 'field'


def _classify(line_text):
    """Return (variable, content_template) or (None, None).
    content_template is the element's content, e.g. '{{name}}' or
    'Certificate ID: {{cert_id}}' when a label precedes the value."""
    raw = str(line_text or '').strip()
    norm = _norm(raw)
    if not norm:
        return None, None
    m = BRACKETED.match(re.sub(r'\s+', ' ', raw.lower()))
    if m:
        # Anything in brackets is a field. Its name goes through the same
        # rules ("[Speaker 1]" → speakers), then the aliases, else its own slug.
        inner = re.sub(r'\s*\d+$', '', m.group(1).strip())
        for var, pattern in PLACEHOLDERS:
            if re.match(pattern, _norm(inner)):
                return var, f'{{{{{var}}}}}'
        var = VARIABLE_ALIASES.get(_norm(inner), _slug(inner))
        return var, f'{{{{{var}}}}}'
    # "Duration:" / "Issued on:" / "Department:" are labels printed in the
    # artwork with the value written elsewhere — never placeholders. Only a
    # label followed by a placeholder-looking value (LABELLED below) counts.
    if raw.rstrip().endswith((':', '：')):
        return None, None
    # A bare generic word ("DATE", "TITLE", "ROLE") is ambiguous on a
    # certificate: it needs a qualifier ("DATE HERE", "[DATE]", "DD/MM/YYYY")
    # to be a placeholder. Name-like words are accepted bare.
    if norm in BARE_NEEDS_QUALIFIER:
        return None, None
    # A label with a placeholder value ("Certificate ID: XXXXXX") keeps its
    # label in the field, so it is checked before the bare patterns.
    for var, pattern in LABELLED:
        m = re.match(pattern, raw, re.I)
        if m:
            value = _norm(m.group(2))
            # The value part must itself look like a placeholder, not a real
            # value: "Certificate ID: XXXXXX" yes, "Date: 7 Sep 2026" no.
            if value and re.match(r'^(?:xxx+|x{2,}|0{3,}|#+|here|[a-z]{2,5}[-\s]?\d{3,}|dd[/\- ]mm[/\- ]yyyy)$', value):
                label = m.group(1).strip().rstrip(':.-').strip() + ':'
                return var, f'{label} {{{{{var}}}}}'
    for var, pattern in PLACEHOLDERS:
        if re.match(pattern, norm):
            return var, f'{{{{{var}}}}}'
    return None, None


def _font_parts(span):
    """('Montserrat', bold, italic) from a span's font name and flags."""
    name = str(span.get('font') or 'Helvetica')
    if '+' in name:                       # subset prefix ABCDEF+Family-Style
        name = name.split('+', 1)[1]
    family, _, style = name.partition('-')
    if not style and ',' in name:         # "Arial,Bold"
        family, _, style = name.partition(',')
    style_l = (style or '').lower()
    flags = int(span.get('flags') or 0)
    bold = 'bold' in style_l or 'black' in style_l or 'heavy' in style_l or bool(flags & 16)
    italic = 'italic' in style_l or 'oblique' in style_l or bool(flags & 2)
    family = re.sub(r'(?i)(bold|italic|oblique|regular|medium|light|black|heavy|semibold|extrabold|thin)+$', '', family).strip(' -_')
    family = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', family)   # OpenSans → Open Sans
    return family or 'Helvetica', bold, italic


def _match_family(family, known_families):
    """The generator family name that matches a PDF font family, or None.
    known_families: iterable of family names as the generator lists them."""
    key = re.sub(r'[^a-z0-9]', '', family.lower())
    if key in STANDARD_FAMILIES:
        std = STANDARD_FAMILIES[key]
        for k in known_families:
            if k.lower() == std.lower():
                return k
        return std if std in ('Helvetica', 'Courier') else None
    best = None
    for k in known_families:
        kk = re.sub(r'[^a-z0-9]', '', k.lower())
        if kk == key:
            return k
        if key and (kk.startswith(key) or key.startswith(kk)) and (best is None or len(kk) < len(re.sub(r'[^a-z0-9]', '', best.lower()))):
            best = k
    return best


def _hex(color_int):
    try:
        return '#%06x' % int(color_int)
    except Exception:  # noqa: BLE001
        return '#111827'


def _same_colour(a, b, tolerance=24):
    """#000000 and #111110 are the same ink to a reader (Canva rounds); a
    real colour change (orange vs black) is far apart on every channel."""
    try:
        ra, ga, ba = int(a[1:3], 16), int(a[3:5], 16), int(a[5:7], 16)
        rb, gb, bb = int(b[1:3], 16), int(b[3:5], 16), int(b[5:7], 16)
        return max(abs(ra - rb), abs(ga - gb), abs(ba - bb)) <= tolerance
    except Exception:  # noqa: BLE001
        return a == b


def _element(page_number, z, content, font_family, font_size, bold, italic, color, align, x, y, width, height):
    return {
        # The generator accepts only UUID element ids (a non-UUID id fails its
        # save-layout with a 500), the same ids the studio mints.
        'id': str(uuid.uuid4()), 'page_number': page_number, 'element_type': 'text', 'content': content,
        'image_src': None, 'image_alt': None, 'hyperlink_url': '',
        'x': round(x, 2), 'y': round(y, 2), 'width': round(width, 2), 'height': round(height, 2),
        'font_family': font_family, 'font_size': round(font_size * 2) / 2, 'font_weight': '700' if bold else '400',
        'font_style': 'italic' if italic else 'normal', 'is_bold': bold, 'is_italic': italic,
        'is_underline': False, 'is_strikethrough': False, 'text_color': color, 'background_color': None,
        'text_opacity': 1, 'background_opacity': 0, 'text_align': align, 'vertical_align': 'top',
        'line_height': 1.2, 'letter_spacing': 0, 'word_spacing': 0, 'text_transform': 'none',
        'padding_top': 0, 'padding_right': 0, 'padding_bottom': 0, 'padding_left': 0,
        'border_width': 0, 'border_color': '#000000', 'border_style': 'solid', 'border_radius': 0,
        'rotation': 0, 'z_index': z, 'locked': False, 'auto_shrink': False, 'clip_overflow': False,
    }


def _cluster_fragments(fragments):
    """Group the pieces a design tool drew separately into visual lines.

    A fragment is a run of characters PyMuPDF reported together. Two
    fragments belong to one line when their baselines agree within half the
    larger size and they touch, overlap or sit within a word-and-a-bit of
    each other horizontally — a superscript "rd" drawn over the gap between
    "3" and "July 2026", a word placed apart, a differently styled word in
    the middle of a sentence. The characters of a line are then ordered by x.
    """
    fragments = sorted(fragments, key=lambda f: (f['baseline'], f['x0']))
    lines = []
    for frag in fragments:
        home = None
        for line in lines:
            big = max(line['size'], frag['size'])
            # The smaller piece may sit ON the bigger one's baseline or be
            # raised above it (a superscript); a piece sitting clearly BELOW
            # is the next line, however close ("Of Participation" under a
            # 66 pt "Certificate").
            small_base, big_base = (frag['baseline'], line['baseline']) if frag['size'] <= line['size'] else (line['baseline'], frag['baseline'])
            delta = small_base - big_base          # positive = lower on the page
            if not (-0.6 * big <= delta <= 0.15 * big):
                continue
            gap = max(frag['x0'] - line['x1'], line['x0'] - frag['x1'])
            if gap <= 1.2 * big:
                home = line
                break
        if home is None:
            lines.append({'chars': list(frag['chars']), 'baseline': frag['baseline'], 'size': frag['size'],
                          'x0': frag['x0'], 'x1': frag['x1'], 'block': frag['block']})
        else:
            home['chars'].extend(frag['chars'])
            home['x0'] = min(home['x0'], frag['x0'])
            home['x1'] = max(home['x1'], frag['x1'])
            if frag['size'] > home['size']:
                home['size'], home['baseline'] = frag['size'], frag['baseline']
    return lines


def _line_from_chars(chars, page_index, page_w, page_h, block_index):
    """One line from its characters (x order): the words with real spaces,
    the tracking (letter spacing) the design used, and the dominant font."""
    chars = sorted(chars, key=lambda ch: ch['origin'][0])
    # A shadow or outline effect is drawn as two or three copies of the same
    # glyph a fraction of a point apart ("CCCOOOfff"): keep one of each.
    deduped = []
    for ch in chars:
        dup = any(p['c'] == ch['c'] and abs(p['origin'][0] - ch['origin'][0]) <= 0.75 and abs(p['origin'][1] - ch['origin'][1]) <= 0.75 for p in deduped[-3:])
        if not dup:
            deduped.append(ch)
    chars = deduped
    # The dominant span: the largest size carries the line (a superscript
    # "rd" must not decide the size of "3rd July 2026"); ties go to the
    # span with the most characters.
    lead = max((ch['span'] for ch in chars), key=lambda s: (round(float(s.get('size') or 0), 1), len(s.get('text', ''))))
    size = float(lead.get('size') or 12)
    main = [ch for ch in chars if abs(float(ch['span'].get('size') or 0) - size) < 0.6]
    # Gaps between consecutive main-size characters: the tracking is what
    # every letter pair shows; a much larger gap is a word break the design
    # drew without a space glyph (Canva positions words separately).
    gaps = []
    for a, b in zip(main, main[1:]):
        if a['c'] != ' ' and b['c'] != ' ':
            gaps.append(b['origin'][0] - a['bbox'][2])
    tracking = 0.0
    if gaps:
        ordered = sorted(gaps)
        tracking = ordered[len(ordered) // 2]
        if tracking < 0.3:
            tracking = 0.0
    # Bold per character: a line that mixes bold and regular ("**title**"
    # featuring) keeps the bold runs as **markers**; a line that is bold
    # throughout is simply a bold line.
    def is_bold(ch):
        return _font_parts(ch['span'])[1]
    inked_chars = [ch for ch in chars if ch['c'].strip()]
    all_bold = bool(inked_chars) and all(is_bold(ch) for ch in inked_chars)
    mixed = bool(inked_chars) and not all_bold and any(is_bold(ch) for ch in inked_chars)
    pieces, in_bold = [], False
    for i, ch in enumerate(chars):
        if i:
            prev = chars[i - 1]
            gap = ch['origin'][0] - prev['bbox'][2]
            small = float(ch['span'].get('size') or size) < 0.72 * size or float(prev['span'].get('size') or size) < 0.72 * size
            if prev['c'] != ' ' and ch['c'] != ' ' and not small and gap > tracking + 0.22 * size:
                pieces.append(' ')
            elif small and prev['c'] != ' ' and ch['c'] != ' ' and gap > tracking + 0.15 * size:
                # A superscript hugs its number ("3rd": gap ≈ 0); a gap after
                # it is the word break before the next word.
                pieces.append(' ')
        if mixed and ch['c'].strip():
            b = is_bold(ch)
            if b and not in_bold:
                pieces.append('**'); in_bold = True
            elif not b and in_bold:
                # close before the space that precedes this regular char
                trailing = ''
                while pieces and pieces[-1] == ' ':
                    trailing += pieces.pop()
                pieces.append('**'); pieces.append(trailing); in_bold = False
        pieces.append(ch['c'])
    if in_bold:
        while pieces and pieces[-1] == ' ':
            pieces.pop()
        pieces.append('**')
    text = re.sub(r'[ \t]+', ' ', ''.join(pieces)).strip()
    # The box is the ink: a trailing space glyph Canva leaves at the end of a
    # line must not widen it (it shifted centred text 2 pt to the right).
    inked = [ch for ch in chars if ch['c'].strip()] or chars
    x0 = min(ch['bbox'][0] for ch in inked)
    x1 = max(ch['bbox'][2] for ch in inked)
    y0 = min(ch['bbox'][1] for ch in inked)
    y1 = max(ch['bbox'][3] for ch in inked)
    lead_char = next(ch for ch in chars if ch['span'] is lead)
    family, _lead_bold, italic = _font_parts(lead)
    return {
        'page': page_index + 1, 'block': block_index, 'text': text,
        'font': family, 'bold': all_bold, 'italic': italic, 'size': size,
        'color': _hex(lead.get('color', 0)), 'baseline': float(lead_char['origin'][1]),
        'bbox': [x0, y0, x1, y1], 'letter_spacing': round(tracking, 2),
        'page_w': page_w, 'page_h': page_h, 'dir': lead.get('dir', (1, 0)),
    }


def _infer_alignment(page_lines, page_w):
    """How each line is anchored, read from its neighbours rather than from
    the page: lines that share a centre are centred (a design centres its
    text on a column, not always on the page), lines that share a right edge
    are right-aligned, otherwise left. A line with no neighbour is centred
    when it sits on the page's or the text column's centre line."""
    centres = [(l['bbox'][0] + l['bbox'][2]) / 2 for l in page_lines]
    column = sorted(centres)[len(centres) // 2] if centres else page_w / 2
    for i, line in enumerate(page_lines):
        c = centres[i]
        x0, x1 = line['bbox'][0], line['bbox'][2]
        tol = max(3.0, 0.25 * line['size'])
        near = [(j, l) for j, l in enumerate(page_lines) if j != i and abs(l['bbox'][1] - line['bbox'][1]) <= 3.5 * max(l['size'], line['size'])]
        if any(abs(centres[j] - c) <= tol and abs((l['bbox'][2] - l['bbox'][0]) - (x1 - x0)) > 2 * tol for j, l in near):
            line['align'] = 'center'
        elif any(abs(l['bbox'][2] - x1) <= tol and abs(l['bbox'][0] - x0) > 2 * tol for j, l in near):
            line['align'] = 'right'
        elif any(abs(l['bbox'][0] - x0) <= tol and abs(l['bbox'][2] - x1) > 2 * tol for j, l in near):
            line['align'] = 'left'
        elif abs(c - page_w / 2) <= 6 or abs(c - column) <= 6:
            line['align'] = 'center'
        else:
            line['align'] = 'left'
    return page_lines


def _read_lines(doc):
    """Every text line in the document, in reading order, with the geometry
    and font the importer needs. Each carries a stable key ("p1-l4") so the
    review screen can point back at it.

    Reads characters (rawdict) with PyMuPDF's space insertion off, so a
    design with letter spacing comes back as its words plus a tracking
    value, instead of "F o r p a r t i c i p a t i n g"; the pieces a tool
    drew separately on one baseline are put back together."""
    lines = []
    for page_index, page in enumerate(doc):
        page_w, page_h = page.rect.width, page.rect.height
        fragments = []
        raw = page.get_text('rawdict', flags=fitz.TEXT_INHIBIT_SPACES | fitz.TEXT_PRESERVE_WHITESPACE)
        for block_index, block in enumerate(raw.get('blocks', [])):
            for line in block.get('lines') or []:
                span_dir = tuple(line.get('dir') or (1, 0))
                for span in line.get('spans', []):
                    chars = []
                    meta = {**span, 'dir': span_dir, 'text': ''.join(x.get('c', '') for x in span.get('chars', []))}
                    for ch in span.get('chars', []):
                        c = ch.get('c', '')
                        if not c:
                            continue
                        chars.append({'c': c, 'bbox': ch['bbox'], 'origin': ch['origin'], 'span': meta})
                    if not any(ch['c'].strip() for ch in chars):
                        continue
                    fragments.append({
                        'chars': chars, 'size': float(span.get('size') or 12), 'block': block_index,
                        'baseline': float(chars[0]['origin'][1]),
                        'x0': min(ch['bbox'][0] for ch in chars), 'x1': max(ch['bbox'][2] for ch in chars),
                    })
        page_lines = [_line_from_chars(cl['chars'], page_index, page_w, page_h, cl['block']) for cl in _cluster_fragments(fragments)]
        # Top to bottom, then left to right — a PDF's own block order follows
        # how the design tool wrote it, not how the page reads.
        page_lines.sort(key=lambda l: (round(l['bbox'][1]), l['bbox'][0]))
        _infer_alignment(page_lines, page_w)
        for i, line in enumerate(page_lines):
            line['key'] = f'p{page_index + 1}-l{i}'
            var, content = _classify(line['text'])
            line['suggested'] = var
            line['suggested_content'] = content
            line['continuation'] = bool(CONTINUATION.match(_norm(line['text'])))
        lines.extend(page_lines)
    return lines


def _content_for(var, line, selection):
    """The field's content: the auto-detected form ("Date: {{date}}") when the
    line was recognised as that variable, else the plain token."""
    if line.get('suggested') == var and line.get('suggested_content'):
        return line['suggested_content']
    return f'{{{{{var}}}}}'


def analyse(pdf_bytes, known_families=(), selection=None, substitutions=None):
    """Read the PDF's text layer and return
        {'elements': [...], 'variables': [...], 'report': {...}, 'cleaned_pdf': bytes}
    where the elements are ready for /save-layout, the variables carry
    samples, and cleaned_pdf is the artwork with every chosen line blanked.

    Which lines become fields:
      - with `selection` ({line_key: variable}): exactly those — the review
        screen lets a person point at the sample name or title the designer
        typed ("Vibha", a real webinar title) and say what it stands for;
      - without: the lines that look like placeholders (NAME HERE, {{date}}…),
        plus a "GOES HERE" continuation line under one.
    Consecutive chosen lines in one block with the same variable become ONE
    field (a two-line title), anchored on the first line.
    The report always carries every text line (`lines`) with its suggestion,
    so the review can offer them. Raises ValueError for an unreadable PDF."""
    try:
        doc = fitz.open(stream=pdf_bytes, filetype='pdf')
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f'not a readable PDF: {exc}') from None
    known = list(known_families or [])
    lines = _read_lines(doc)

    # Decide the variable of every line.
    chosen = {}
    if selection:
        for key, var in selection.items():
            var = _slug(var) if var else ''
            if var:
                chosen[key] = var
    else:
        prev = None
        for line in lines:
            if line['suggested']:
                chosen[line['key']] = line['suggested']
                prev = line
            elif prev and line['continuation'] and line['block'] == prev['block'] and line['page'] == prev['page']:
                chosen[line['key']] = prev['suggested']     # "GOES HERE" under "WEBINAR TITLE"
            else:
                prev = None

    # Group consecutive chosen lines of one block + variable into one field.
    groups = []
    for line in lines:
        var = chosen.get(line['key'])
        if not var:
            continue
        last = groups[-1] if groups else None
        if last and last['var'] == var and last['lines'][-1]['page'] == line['page']:
            prev_line = last['lines'][-1]
            # Adjacent in the design: the same block, or the next line sits
            # right under the previous one (a title set over two lines often
            # lands in two blocks when the fonts differ).
            gap = line['bbox'][1] - prev_line['bbox'][3]
            # Adjacent: the same block, the next line right under, or one
            # blank line's worth of space (a paragraph break inside a body
            # of text — kept as an empty line so the block reflows as one).
            blank_ok = var == STATIC and gap <= max(prev_line['size'], line['size']) * 2.4
            adjacent = prev_line['block'] == line['block'] or -2 <= gap <= max(prev_line['size'], line['size']) * 0.9 or blank_ok
            # Editable text (kept words) only merges lines set in one style —
            # a heading and the line under it in another size stay separate.
            # Bold is not part of "style" here: a bold line inside a paragraph
            # (a title) joins it as a **bold run**.
            same_style = (all(prev_line[k] == line[k] for k in ('font', 'size', 'italic', 'align', 'letter_spacing'))
                          and _same_colour(prev_line['color'], line['color']))
            if adjacent and (var != STATIC or same_style):
                last['lines'].append(line)
                continue
        groups.append({'var': var, 'lines': [line]})

    elements, fields, fonts_missing, fonts_used, seen_vars = [], [], {}, {}, {}
    removals = {}    # page index -> [rects]
    for z, group in enumerate(groups, start=1):
        var, first = group['var'], group['lines'][0]
        page_w = first['page_w']
        page_number = first['page']
        rects = [fitz.Rect(l['bbox']) for l in group['lines']]
        x0, x1 = min(r.x0 for r in rects), max(r.x1 for r in rects)
        measured = max(1.0, x1 - x0)
        centre = (x0 + x1) / 2
        align = first['align']
        size = first['size']
        matched = _match_family(first['font'], known)
        substituted = None
        if not matched and substitutions and substitutions.get(first['font']):
            # A font the studio cannot get (a Canva-only face): the person
            # chose a stand-in on the review screen.
            substituted = _match_family(substitutions[first['font']], known)
            matched = substituted
        if matched:
            fonts_used[first['font']] = matched
        else:
            fonts_missing[first['font']] = fonts_missing.get(first['font'], 0) + 1
        if var == STATIC:
            # Keep the words. Several merged lines become one multi-line
            # object with the design's own line spacing (baseline to baseline).
            # In a paragraph that mixes bold and regular lines, a bold line
            # becomes a **bold run** (its markers, if any, are already inline).
            group_bold = all(l['bold'] for l in group['lines'])
            def line_text(l):
                if l['bold'] and not group_bold and '**' not in l['text']:
                    return f"**{l['text']}**"
                return l['text']
            # Blank lines between paragraphs are kept as empty lines: the gap
            # between baselines, in units of the block's own line height.
            ordered = group['lines']
            gaps = [b['baseline'] - a['baseline'] for a, b in zip(ordered, ordered[1:])]
            unit = min((g for g in gaps if g > 0), default=0) or (first['size'] * 1.2)
            parts = [line_text(ordered[0])]
            for prev, cur in zip(ordered, ordered[1:]):
                blanks = max(0, int(round((cur['baseline'] - prev['baseline']) / unit)) - 1)
                parts.extend([''] * blanks)
                parts.append(line_text(cur))
            content = '\n'.join(parts)
        else:
            group_bold = first['bold']
            content = _content_for(var, first, selection)
        margin = 24.0
        if var == 'qr':
            bbox = rects[0]
            side = max(60.0, min(120.0, max(measured, bbox.height) * 1.2))
            el = _element(page_number, z, '{{qr}}', 'Helvetica', 8, False, False, '#111827', 'center',
                          max(0.0, centre - side / 2), max(0.0, (bbox.y0 + bbox.y1) / 2 - side / 2), side, side)
            el['vertical_align'] = 'middle'
        elif align == 'center':
            # Room around the centre, never past the page's margins (a wide
            # block centred on the left panel must not start off the page).
            room = 2 * max(measured / 2 + 2, min(centre - margin, page_w - margin - centre))
            width = min(room, max(measured * 1.6, page_w * 0.5))
            el = _element(page_number, z, content, matched or 'Helvetica', size, first['bold'], first['italic'], first['color'], 'center',
                          centre - width / 2, first['baseline'] - 0.9 * size, width, size * 2)
        elif align == 'right':
            width = min(x1 - margin, max(measured * 1.6, page_w * 0.35))
            el = _element(page_number, z, content, matched or 'Helvetica', size, first['bold'], first['italic'], first['color'], 'right',
                          x1 - width, first['baseline'] - 0.9 * size, width, size * 2)
        else:
            width = min(page_w - x0 - margin, max(measured * 1.6, page_w * 0.35))
            el = _element(page_number, z, content, matched or 'Helvetica', size, first['bold'], first['italic'], first['color'], 'left',
                          x0, first['baseline'] - 0.9 * size, width, size * 2)
        if len(group['lines']) > 1:
            # The design's own spacing: the smallest baseline-to-baseline gap
            # over the size (a paragraph break is a blank line, not a bigger
            # line height).
            steps = [b['baseline'] - a['baseline'] for a, b in zip(group['lines'], group['lines'][1:])]
            unit = min((g for g in steps if g > 0), default=size * 1.2)
            lh = unit / max(size, 1.0)
            el['line_height'] = round(min(max(lh, 0.9), 3.0), 2)
            n_lines = content.count('\n') + 1
            el['height'] = round(max(size * 2, n_lines * size * el['line_height']), 2)
            # The renderer puts the first baseline (line_h − size) / 2 + 0.8 × size
            # below the top, so the top moves with the spacing.
            el['y'] = round(first['baseline'] - ((el['line_height'] - 1) / 2 + 0.8) * size, 2)
            # A block of lines is a paragraph: it wraps at the width the design
            # wrapped at (its longest line), and grows downward when a value
            # inside it takes more lines. Centred blocks keep their room.
            el['wrap'] = True
            el['max_lines'] = 0
            el['image_alt'] = ct.paragraph_marker(True, 0)
            el['is_bold'] = group_bold
            el['font_weight'] = '700' if group_bold else '400'
            if align != 'center':
                el['width'] = round(measured + 6, 2)
                el['x'] = round(x1 - el['width'] if align == 'right' else x0, 2)
        # The design's letter spacing (tracking), measured between the glyphs.
        if first.get('letter_spacing'):
            el['letter_spacing'] = first['letter_spacing']
        dx, dy = first.get('dir') or (1, 0)
        if abs(dy) > 0.01:
            # A rotated line: the angle is carried, the box is approximate.
            el['rotation'] = round(math.degrees(math.atan2(dy, dx)), 1)
        elements.append(el)
        if var != STATIC:
            seen_vars[var] = seen_vars.get(var, 0) + 1
        fields.append({
            'variable': var, 'page': page_number, 'keys': [l['key'] for l in group['lines']],
            'found': ' / '.join(l['text'] for l in group['lines']), 'content': content,
            'font': first['font'], 'font_matched': matched, 'font_substituted': substituted, 'size': round(size, 1),
            'bold': first['bold'], 'italic': first['italic'], 'align': align,
            'x': round(el['x'], 1), 'y': round(el['y'], 1),
        })
        removals.setdefault(page_number - 1, []).extend(rects)

    # Blank the chosen lines out of the artwork: text only, no fill, so a
    # gradient or a photo behind the words is untouched.
    for page_index, rects in removals.items():
        page = doc[page_index]
        for r in rects:
            page.add_redact_annot(r + (-1, -1, 1, 1), fill=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=0, text=0)
    cleaned = doc.tobytes(garbage=1, deflate=True) if elements else pdf_bytes
    doc.close()

    variables = []
    for var in seen_vars:
        v = {'name': var, 'label': var.replace('_', ' ').title(), 'type': 'date' if var == 'date' else 'text',
             'required': var in ('name', 'title'), 'default_value': '', 'sample_value': SAMPLES.get(var, ''),
             'description': '', 'generator_enabled': False, 'generator_pattern': ''}
        if var == 'cert_id':
            v.update(generator_enabled=True, generator_pattern='TIES-{######}', sample_value='TIES-000001')
        if var == 'date':
            v['sample_value'] = date.today().strftime('%d %B %Y')
        variables.append(v)

    report = {
        'pages': max((f['page'] for f in fields), default=0),
        'text_lines': len(lines),
        'fields': fields,
        'fonts_matched': fonts_used,
        'fonts_missing': sorted(fonts_missing),
        'flattened': len(lines) == 0,
        # Every line, for the review screen: what it says, how it is set, and
        # what the importer thinks it is (None = keep as artwork).
        'lines': [{k: l.get(k) for k in ('key', 'page', 'text', 'font', 'bold', 'italic', 'size', 'align', 'suggested', 'letter_spacing')} for l in lines],
    }
    return {'elements': elements, 'variables': variables, 'report': report, 'cleaned_pdf': cleaned}


def make_probe_pdf():
    """A Canva-like page with placeholders in several fonts and alignments,
    for the importer's own test. Returns PDF bytes."""
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(842, 595))
    c.setFillColorRGB(0.07, 0.11, 0.19)
    c.setFont('Helvetica-Bold', 30)
    c.drawCentredString(421, 120, 'CERTIFICATE OF PARTICIPATION')      # real text, must stay
    c.setFont('Times-BoldItalic', 36)
    c.setFillColorRGB(0.8, 0.2, 0.1)
    c.drawCentredString(421, 260, 'NAME HERE')                          # centred name
    c.setFont('Helvetica', 16)
    c.setFillColorRGB(0, 0, 0)
    c.drawCentredString(421, 320, 'WEBINAR TITLE')
    c.drawCentredString(421, 340, 'GOES HERE')                          # continuation line
    c.setFont('Helvetica-Oblique', 12)
    c.drawString(80, 500, 'Date: DD/MM/YYYY')                           # labelled, left
    c.drawString(80, 520, 'Certificate ID: XXXXXX')                     # labelled, left
    c.setFont('Helvetica', 12)
    c.drawRightString(760, 500, '[Speaker Name]')                       # bracketed, right side
    c.setFont('Helvetica', 9)
    c.drawString(700, 560, 'QR CODE')
    c.drawString(80, 560, 'Scan the QR to verify at tiesverse.com/verify')   # real text, must stay
    c.save()
    return buf.getvalue()
