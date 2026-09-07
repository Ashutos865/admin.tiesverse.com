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
from datetime import date

import fitz  # PyMuPDF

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


def _element(page_number, z, content, font_family, font_size, bold, italic, color, align, x, y, width, height):
    return {
        'id': f'imported-{page_number}-{z}', 'page_number': page_number, 'element_type': 'text', 'content': content,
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


def _read_lines(doc):
    """Every text line in the document, in reading order, with the geometry
    and font the importer needs. Each carries a stable key ("p1-l4") so the
    review screen can point back at it."""
    lines = []
    for page_index, page in enumerate(doc):
        page_w, page_h = page.rect.width, page.rect.height
        page_lines = []
        for block_index, block in enumerate(page.get_text('dict').get('blocks', [])):
            block_lines = block.get('lines') or []
            xs0 = [fitz.Rect(l['bbox']).x0 for l in block_lines]
            xs1 = [fitz.Rect(l['bbox']).x1 for l in block_lines]
            for line in block_lines:
                spans = [s for s in line.get('spans', []) if s.get('text', '').strip()]
                if not spans:
                    continue
                text = ''.join(s['text'] for s in spans).strip()
                lead = spans[0]
                bbox = fitz.Rect(line['bbox'])
                family, bold, italic = _font_parts(lead)
                centre = (bbox.x0 + bbox.x1) / 2
                if abs(centre - page_w / 2) <= 6:
                    align = 'center'
                elif len(block_lines) > 1 and all(abs(x - bbox.x1) <= 2 for x in xs1) and any(abs(x - bbox.x0) > 4 for x in xs0):
                    align = 'right'
                else:
                    align = 'left'
                var, content = _classify(text)
                page_lines.append({
                    'page': page_index + 1, 'block': block_index,
                    'text': text, 'font': family, 'bold': bold, 'italic': italic,
                    'size': float(lead.get('size') or 12), 'color': _hex(lead.get('color', 0)),
                    'baseline': float(lead.get('origin', (bbox.x0, bbox.y1))[1]),
                    'bbox': [bbox.x0, bbox.y0, bbox.x1, bbox.y1], 'align': align,
                    'page_w': page_w, 'page_h': page_h, 'dir': tuple(line.get('dir') or (1, 0)),
                    'suggested': var, 'suggested_content': content,
                    'continuation': bool(CONTINUATION.match(_norm(text))),
                })
        # Top to bottom, then left to right — a PDF's own block order follows
        # how the design tool wrote it, not how the page reads.
        page_lines.sort(key=lambda l: (round(l['bbox'][1]), l['bbox'][0]))
        for i, line in enumerate(page_lines):
            line['key'] = f'p{page_index + 1}-l{i}'
        lines.extend(page_lines)
    return lines


def _content_for(var, line, selection):
    """The field's content: the auto-detected form ("Date: {{date}}") when the
    line was recognised as that variable, else the plain token."""
    if line.get('suggested') == var and line.get('suggested_content'):
        return line['suggested_content']
    return f'{{{{{var}}}}}'


def analyse(pdf_bytes, known_families=(), selection=None):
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
            adjacent = prev_line['block'] == line['block'] or -2 <= gap <= max(prev_line['size'], line['size']) * 0.9
            # Editable text (kept words) only merges lines set in one style —
            # a heading and the line under it in another size stay separate.
            same_style = all(prev_line[k] == line[k] for k in ('font', 'size', 'bold', 'italic', 'align', 'color'))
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
        if matched:
            fonts_used[first['font']] = matched
        else:
            fonts_missing[first['font']] = fonts_missing.get(first['font'], 0) + 1
        if var == STATIC:
            # Keep the words. Several merged lines become one multi-line
            # object with the design's own line spacing (baseline to baseline).
            content = '\n'.join(l['text'] for l in group['lines'])
        else:
            content = _content_for(var, first, selection)
        margin = 24.0
        if var == 'qr':
            bbox = rects[0]
            side = max(60.0, min(120.0, max(measured, bbox.height) * 1.2))
            el = _element(page_number, z, '{{qr}}', 'Helvetica', 8, False, False, '#111827', 'center',
                          max(0.0, centre - side / 2), max(0.0, (bbox.y0 + bbox.y1) / 2 - side / 2), side, side)
            el['vertical_align'] = 'middle'
        elif align == 'center':
            width = min(page_w - 2 * margin, max(measured * 1.6, page_w * 0.5))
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
            # The design's own spacing: baseline to baseline over the size.
            lh = (group['lines'][1]['baseline'] - first['baseline']) / max(size, 1.0)
            el['line_height'] = round(min(max(lh, 0.9), 3.0), 2)
            el['height'] = round(max(size * 2, len(group['lines']) * size * el['line_height']), 2)
            # The renderer puts the first baseline (line_h − size) / 2 + 0.8 × size
            # below the top, so the top moves with the spacing.
            el['y'] = round(first['baseline'] - ((el['line_height'] - 1) / 2 + 0.8) * size, 2)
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
            'font': first['font'], 'font_matched': matched, 'size': round(size, 1),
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
        'lines': [{k: l[k] for k in ('key', 'page', 'text', 'font', 'bold', 'italic', 'size', 'align', 'suggested')} for l in lines],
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
