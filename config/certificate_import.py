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


def analyse(pdf_bytes, known_families=()):
    """Read the PDF's text layer and return
        {'elements': [...], 'variables': [...], 'report': {...}, 'cleaned_pdf': bytes}
    where the elements are ready for /save-layout, the variables carry
    samples, and cleaned_pdf is the artwork with every placeholder blanked.
    Raises ValueError for a PDF that cannot be opened."""
    try:
        doc = fitz.open(stream=pdf_bytes, filetype='pdf')
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f'not a readable PDF: {exc}') from None
    known = list(known_families or [])
    elements, fields, fonts_missing, fonts_used = [], [], {}, {}
    seen_vars = {}
    text_lines_total = 0
    z = 0

    for page_index, page in enumerate(doc):
        page_w, page_h = page.rect.width, page.rect.height
        page_number = page_index + 1
        removals = []
        blocks = page.get_text('dict').get('blocks', [])
        for block in blocks:
            lines = block.get('lines') or []
            i = 0
            while i < len(lines):
                line = lines[i]
                spans = [s for s in line.get('spans', []) if s.get('text', '').strip()]
                i += 1
                if not spans:
                    continue
                text_lines_total += 1
                text = ''.join(s['text'] for s in spans).strip()
                var, content = _classify(text)
                if not var:
                    continue
                lead = spans[0]
                bbox = fitz.Rect(line['bbox'])
                rects = [bbox]
                # A continuation line ("GOES HERE") in the same block is part of
                # the placeholder: remove it too, and let the field span both.
                while i < len(lines):
                    nxt = lines[i]
                    nxt_text = ''.join(s['text'] for s in nxt.get('spans', [])).strip()
                    if nxt_text and CONTINUATION.match(_norm(nxt_text)):
                        rects.append(fitz.Rect(nxt['bbox']))
                        i += 1
                    else:
                        break
                family, bold, italic = _font_parts(lead)
                size = float(lead.get('size') or 12)
                matched = _match_family(family, known)
                if matched:
                    fonts_used[family] = matched
                else:
                    fonts_missing[family] = fonts_missing.get(family, 0) + 1
                color = _hex(lead.get('color', 0))
                baseline = float(lead.get('origin', (bbox.x0, bbox.y1))[1])
                x0, x1 = min(r.x0 for r in rects), max(r.x1 for r in rects)
                measured = max(1.0, x1 - x0)
                centre = (x0 + x1) / 2
                if abs(centre - page_w / 2) <= 6:
                    align = 'center'
                elif len(lines) > 1 and all(abs(fitz.Rect(l['bbox']).x1 - x1) <= 2 for l in lines) and any(abs(fitz.Rect(l['bbox']).x0 - x0) > 4 for l in lines):
                    align = 'right'
                else:
                    align = 'left'
                # Room for the real value: at least 1.6× the placeholder, never
                # past the page's margins; the renderer shrinks anything longer.
                margin = 24.0
                if var == 'qr':
                    side = max(60.0, min(120.0, max(measured, bbox.height) * 1.2))
                    qx, qy = centre - side / 2, (bbox.y0 + bbox.y1) / 2 - side / 2
                    el = _element(page_number, z + 1, '{{qr}}', 'Helvetica', 8, False, False, '#111827', 'center',
                                  max(0.0, qx), max(0.0, qy), side, side)
                    el['vertical_align'] = 'middle'
                elif align == 'center':
                    width = min(page_w - 2 * margin, max(measured * 1.6, page_w * 0.5))
                    el = _element(page_number, z + 1, content, matched or 'Helvetica', size, bold, italic, color, 'center',
                                  centre - width / 2, baseline - 0.9 * size, width, size * 2)
                elif align == 'right':
                    width = min(x1 - margin, max(measured * 1.6, page_w * 0.35))
                    el = _element(page_number, z + 1, content, matched or 'Helvetica', size, bold, italic, color, 'right',
                                  x1 - width, baseline - 0.9 * size, width, size * 2)
                else:
                    width = min(page_w - x0 - margin, max(measured * 1.6, page_w * 0.35))
                    el = _element(page_number, z + 1, content, matched or 'Helvetica', size, bold, italic, color, 'left',
                                  x0, baseline - 0.9 * size, width, size * 2)
                z += 1
                elements.append(el)
                seen_vars.setdefault(var, 0)
                seen_vars[var] += 1
                fields.append({
                    'variable': var, 'page': page_number, 'found': text, 'content': content,
                    'font': family, 'font_matched': matched, 'size': round(size, 1),
                    'bold': bold, 'italic': italic, 'align': align, 'x': round(el['x'], 1), 'y': round(el['y'], 1),
                })
                for r in rects:
                    removals.append(r)
        # Blank the placeholders out of the artwork: text only, no fill, so
        # a gradient or a photo behind the words is untouched.
        for r in removals:
            page.add_redact_annot(r + (-1, -1, 1, 1), fill=False)
        if removals:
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
        'pages': len(fields) and max(f['page'] for f in fields) or 0,
        'text_lines': text_lines_total,
        'fields': fields,
        'fonts_matched': fonts_used,
        'fonts_missing': sorted(fonts_missing),
        'flattened': text_lines_total == 0,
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
