"""Probe the certificate renderer before any change to it ships.

    python manage.py certificate_probe            # offline: our renderer only
    python manage.py certificate_probe --generator  # also round-trips the generator

Builds a blank page with reportlab, lays out the cases that used to go wrong
(a box no taller than its line, a long name in a narrow box, centred text,
static text, letter spacing, several lines, a {{qr}} square, a page whose
visible box does not start at the origin) and renders them through
accounts_app.campaign_jobs.overlay_values / add_verify_qr — the one renderer
every send uses. Text is read back with PyMuPDF and each case is asserted.
Exit status 1 when anything fails, so it can gate a deploy.

With --generator, a throwaway template is uploaded to the generator, its
original.pdf is fetched back and rendered the same way, and the template is
deleted again: proves the storage round trip, touches nothing live.
"""
import io
import sys

from django.core.management.base import BaseCommand


def _element(**kw):
    base = {
        'id': 'e', 'page_number': 1, 'element_type': 'text', 'content': '', 'image_src': None, 'image_alt': None,
        'hyperlink_url': '', 'x': 0, 'y': 0, 'width': 200, 'height': 40, 'font_family': 'Helvetica', 'font_size': 20,
        'font_weight': '400', 'font_style': 'normal', 'is_bold': False, 'is_italic': False, 'is_underline': False,
        'is_strikethrough': False, 'text_color': '#111827', 'background_color': None, 'text_opacity': 1,
        'background_opacity': 0, 'text_align': 'left', 'vertical_align': 'top', 'line_height': 1.2,
        'letter_spacing': 0, 'word_spacing': 0, 'text_transform': 'none', 'padding_top': 0, 'padding_right': 0,
        'padding_bottom': 0, 'padding_left': 0, 'border_width': 0, 'border_color': '#000000', 'border_style': 'solid',
        'border_radius': 0, 'rotation': 0, 'z_index': 1, 'locked': False, 'auto_shrink': False, 'clip_overflow': False,
    }
    base.update(kw)
    return base


W, H = 842.0, 595.0

CASES = [
    # name, element, values, expectation(spans, page) -> (ok, detail)
    ('short box (height = line box) still renders',
     _element(id='short', content='{{a}}', x=40, y=40, width=300, height=24, font_size=20),
     {'a': 'Short Box Name'},
     lambda sp, pg: _one(sp, 'Short Box Name', size=20, baseline=40 + (24 - 20) / 2 + 16)),
    ('long name shrinks on ONE line, never wraps',
     _element(id='long', content='{{b}}', x=40, y=100, width=220, height=40, font_size=28),
     {'b': 'Venkatasubramanian Iyer Ramaswamy'},
     lambda sp, pg: _one(sp, 'Venkatasubramanian Iyer Ramaswamy', max_size=27.5, min_size=7, right_edge=260)),
    ('centred text is centred in its box',
     _element(id='centre', content='{{c}}', x=421 - 150, y=180, width=300, height=40, font_size=24, text_align='center'),
     {'c': 'Centred Name'},
     lambda sp, pg: _one(sp, 'Centred Name', centre=421)),
    ('static text (no token) is drawn',
     _element(id='static', content='Certificate of Participation', x=40, y=240, width=400, height=30, font_size=14),
     {},
     lambda sp, pg: _one(sp, 'Certificate of Participation', size=14)),
    ('letter spacing widens the line',
     _element(id='spaced', content='{{d}}', x=40, y=290, width=400, height=30, font_size=14, letter_spacing=3),
     {'d': 'SPACED OUT'},
     lambda sp, pg: _spaced(sp, 'SPACED OUT', 14, 3)),
    ('two lines stack by line height',
     _element(id='multi', content='{{e}}', x=40, y=340, width=300, height=60, font_size=16, line_height=1.5),
     {'e': 'First line\nSecond line'},
     lambda sp, pg: _stack(sp, 'First line', 'Second line', 16 * 1.5)),
    ('QR lands inside its {{qr}} square',
     _element(id='qr', content='{{qr}}', x=700, y=440, width=90, height=90),
     {},
     lambda sp, pg: _qr(pg, 700, 440, 90)),
    ('paragraph wraps at its width, bold run + optional part + plural, pushes its own lines down',
     _element(id='para', content='For participating in the **{{kind}}** on **"{{ptitle}}"**[[ featuring **{{people}}** as Guest Speaker(s)]].\n\nOrganised on {{when}}.',
              x=420, y=40, width=220, height=40, font_size=11, line_height=1.4, wrap=True, max_lines=0),
     {'kind': 'Policy Dialogue', 'ptitle': 'A Japanese Perspective for India: Maritime Aggression and Hard Power Politics', 'people': 'Dr. A; Prof. B', 'when': '6 Sep 2026'},
     lambda sp, pg: _para(sp, 420, 220, 11 * 1.4)),
]


def _para(sp, x, width, line_h):
    rows = {}
    for s in sp:
        if s['x0'] >= x - 1 and s['x1'] <= x + width + 60 and s['baseline'] < 300:
            rows.setdefault(round(s['baseline']), []).append(s)
    lines = [''.join(t['text'] for t in sorted(v, key=lambda t: t['x0'])) for _, v in sorted(rows.items())]
    if not lines or not lines[0].startswith('For participating'):
        return False, f'paragraph not found: {lines[:2]}'
    if any(max(t['x1'] for t in v) > x + width + 1 for v in rows.values()):
        return False, 'a line runs past the paragraph width'
    body = [ln for ln in lines if ln.strip()]
    joined = ' '.join(body)
    if 'Dr. A and Prof. B as Guest Speakers.' not in joined:
        return False, f'speakers/plural wrong: {joined[-80:]}'
    if not any(ln.startswith('Organised on') for ln in lines) or len(lines) < 5:
        return False, f'expected ≥5 lines with the "Organised" line after a blank: {lines}'
    baselines = sorted(rows)
    gaps = [b - a for a, b in zip(baselines, baselines[1:])]
    if any(abs(g - line_h) > 1 and abs(g - 2 * line_h) > 1 for g in gaps):
        return False, f'line gaps not multiples of the line height: {gaps}'
    return True, f'{len(lines)} lines, gaps {[round(g, 1) for g in gaps]}'


def _find(sp, text):
    return [s for s in sp if s['text'].strip() == text or text in s['text']]


def _one(sp, text, size=None, baseline=None, max_size=None, min_size=None, right_edge=None, centre=None):
    hits = _find(sp, text)
    if len(hits) != 1:
        return False, f'{len(hits)} spans for {text!r}: {[h["text"] for h in sp][:8]}'
    s = hits[0]
    if size is not None and abs(s['size'] - size) > 0.2:
        return False, f'size {s["size"]} expected {size}'
    if baseline is not None and abs(s['baseline'] - baseline) > 1:
        return False, f'baseline {s["baseline"]} expected {baseline:.1f}'
    if max_size is not None and s['size'] > max_size:
        return False, f'size {s["size"]} not shrunk'
    if min_size is not None and s['size'] < min_size:
        return False, f'size {s["size"]} below floor'
    if right_edge is not None and s['x1'] > right_edge + 1:
        return False, f'right edge {s["x1"]} past the box ({right_edge})'
    if centre is not None and abs((s['x0'] + s['x1']) / 2 - centre) > 2:
        return False, f'centre {(s["x0"] + s["x1"]) / 2:.1f} expected {centre}'
    return True, f'size {s["size"]} baseline {s["baseline"]} x {s["x0"]}–{s["x1"]}'


def _spaced(sp, text, size, spacing):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    # Character spacing makes the extractor read the glyphs as separate
    # words, so compare with every space removed.
    squash = text.replace(' ', '')
    hits = [s for s in sp if s['text'].replace(' ', '') == squash]
    if len(hits) != 1:
        return False, f'{len(hits)} spans: {[s["text"] for s in sp if "SPAC" in s["text"]]}'
    plain = stringWidth(text, 'Helvetica', size)
    width = hits[0]['x1'] - hits[0]['x0']
    want = plain + spacing * (len(text) - 1)
    return abs(width - want) < 3, f'width {width:.1f} expected ≈ {want:.1f} (plain {plain:.1f})'


def _stack(sp, first, second, line_h):
    a, b = _find(sp, first), _find(sp, second)
    if len(a) != 1 or len(b) != 1:
        return False, 'lines missing'
    gap = b[0]['baseline'] - a[0]['baseline']
    return abs(gap - line_h) < 1, f'gap {gap:.1f} expected {line_h}'


def _qr(page, x, y, size):
    import fitz
    box = fitz.Rect(x - 1, y - 1, x + size + 1, y + size + 1)
    inside = [i for i in page.get_image_info() if box.contains(fitz.Rect(i['bbox']))]
    return len(inside) == 1, f'{len(inside)} image(s) in the square; all: {[[round(v) for v in i["bbox"]] for i in page.get_image_info()]}'


def _blank(offset_origin=False):
    """A blank landscape page. With offset_origin the visible box starts at
    y = 8.58 like one live artwork does — every stamp used to land 9 pt low."""
    from reportlab.pdfgen import canvas
    from pypdf import PdfReader, PdfWriter
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setFont('Helvetica', 6)
    c.drawString(10, 10, '.')
    c.save()
    if not offset_origin:
        return buf.getvalue()
    reader = PdfReader(io.BytesIO(buf.getvalue()))
    writer = PdfWriter()
    page = reader.pages[0]
    from pypdf.generic import RectangleObject
    page.mediabox = RectangleObject((0, 8.58, W, H + 8.58))
    page.cropbox = RectangleObject((0, 8.58, W, H + 8.58))
    writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _spans(pdf_bytes):
    import fitz
    page = fitz.open(stream=pdf_bytes, filetype='pdf')[0]
    out = []
    for b in page.get_text('dict')['blocks']:
        for line in b.get('lines', []):
            for s in line['spans']:
                if s['text'].strip():
                    out.append({'text': s['text'], 'size': round(s['size'], 1), 'x0': round(s['bbox'][0], 1),
                                'x1': round(s['bbox'][2], 1), 'baseline': round(s['origin'][1], 1)})
    return page, out


class Command(BaseCommand):
    help = 'Render the known trouble cases through the certificate renderer and assert each one.'

    def add_arguments(self, parser):
        parser.add_argument('--generator', action='store_true',
                            help='Also upload a throwaway template to the generator, render from its original.pdf, delete it.')

    def handle(self, *args, **opts):
        try:
            import fitz  # noqa: F401
        except ImportError:
            self.stderr.write('PyMuPDF (fitz) is required for the probe: pip install pymupdf')
            sys.exit(2)
        from accounts_app.campaign_jobs import overlay_values, add_verify_qr

        elements = [c[1] for c in CASES]
        values = {}
        for c in CASES:
            values.update(c[2])
        failures = 0

        for label, blank in (('origin at 0', _blank()), ('visible box offset by 8.58 pt', _blank(offset_origin=True))):
            self.stdout.write(f'\n== our renderer, page {label}')
            pdf = overlay_values(blank, elements, values, W, H)
            pdf = add_verify_qr(pdf, 'PROBE-000001', W, H, elements)
            page, sp = _spans(pdf)
            for name, _el, _vals, expect in CASES:
                ok, detail = expect(sp, page)
                failures += 0 if ok else 1
                self.stdout.write(f'  {"PASS" if ok else "FAIL"}  {name}  — {detail}')

        if opts['generator']:
            self.stdout.write('\n== generator round trip (throwaway template)')
            import json
            from urllib.request import Request, urlopen
            from accounts_app.campaign_jobs import _gen_base, generator_original
            blank = _blank()
            boundary = 'probe-boundary'
            body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="probe.pdf"\r\n'
                    f'Content-Type: application/pdf\r\n\r\n').encode() + blank + f'\r\n--{boundary}--\r\n'.encode()
            req = Request(f'{_gen_base()}/api/templates/upload', data=body,
                          headers={'Content-Type': f'multipart/form-data; boundary={boundary}'}, method='POST')
            with urlopen(req, timeout=120) as r:
                tid = json.loads(r.read())['id']
            try:
                original = generator_original(tid)
                same = original == blank
                self.stdout.write(f'  {"PASS" if same else "WARN"}  original.pdf round trip {"byte-identical" if same else "re-encoded by the generator"} ({len(original)} bytes)')
                pdf = add_verify_qr(overlay_values(original, elements, values, W, H), 'PROBE-000002', W, H, elements)
                page, sp = _spans(pdf)
                for name, _el, _vals, expect in CASES:
                    ok, detail = expect(sp, page)
                    failures += 0 if ok else 1
                    self.stdout.write(f'  {"PASS" if ok else "FAIL"}  {name}  — {detail}')
            finally:
                req = Request(f'{_gen_base()}/api/templates/{tid}', method='DELETE')
                with urlopen(req, timeout=60) as r:
                    self.stdout.write(f'  throwaway template deleted ({r.status})')

        self.stdout.write(f'\n{"ALL PROBES PASSED" if not failures else f"{failures} PROBE(S) FAILED"}')
        if failures:
            sys.exit(1)
