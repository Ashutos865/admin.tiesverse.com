"""Fetch a design's missing fonts from Google Fonts into the studio.

A Canva PDF names its fonts but embeds only the glyphs it used, so the face
cannot be taken from the file. Most Canva fonts are Google Fonts, though, and
Google serves the full TTF files by family name. On import, every family the
studio does not have is looked up there; each style found is uploaded to the
generator's font store under the names the renderer expects ("Cinzel",
"Cinzel Bold", "Cinzel Italic", "Cinzel Bold Italic"), so the imported text
renders in the right face in the studio and on the PDF.

Never raises: a family Google does not have is reported, not fatal.
"""
import json
import logging
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

# Google's CSS API answers TTF file URLs to an old browser identity.
_TTF_UA = 'Mozilla/4.0'
_FACE_RE = re.compile(
    r'@font-face\s*{[^}]*?font-style:\s*(\w+);[^}]*?font-weight:\s*(\d+);[^}]*?url\((https://[^)]+\.(?:ttf|otf))\)',
    re.S,
)
STYLE_SUFFIX = {('normal', '400'): '', ('normal', '700'): ' Bold', ('italic', '400'): ' Italic', ('italic', '700'): ' Bold Italic'}


def google_font_faces(family):
    """[(suffix, url)] for the regular/bold/italic/bold-italic TTFs of a
    Google Fonts family, or [] when Google has no such family."""
    query = urlencode({'family': f'{family}:ital,wght@0,400;0,700;1,400;1,700'})
    req = Request(f'https://fonts.googleapis.com/css2?{query}', headers={'User-Agent': _TTF_UA})
    try:
        with urlopen(req, timeout=30) as r:
            css = r.read().decode('utf-8', 'replace')
    except Exception as exc:  # noqa: BLE001 — 400 for an unknown family, or no network
        logger.info('Google Fonts has no "%s": %s', family, exc)
        return []
    faces = []
    for style, weight, url in _FACE_RE.findall(css):
        suffix = STYLE_SUFFIX.get((style, weight))
        if suffix is not None:
            faces.append((suffix, url))
    return faces


def upload_font_to_generator(family_name, ttf_bytes, filename):
    from accounts_app.campaign_jobs import _gen_base
    boundary = '----tiesverse-font'
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="family"\r\n\r\n{family_name}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f'Content-Type: font/ttf\r\n\r\n'
    ).encode() + ttf_bytes + f'\r\n--{boundary}--\r\n'.encode()
    req = Request(f'{_gen_base()}/api/editor/fonts', data=body,
                  headers={'Content-Type': f'multipart/form-data; boundary={boundary}'}, method='POST')
    with urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def fetch_missing_fonts(families, known_families=()):
    """Try Google Fonts for each family the studio lacks; upload what is
    found. Returns {'fetched': {family: [uploaded family names]},
    'not_found': [family, ...]}. Refreshes the renderer's font map."""
    known_lower = {str(k).lower() for k in (known_families or [])}
    fetched, not_found = {}, []
    for family in families or []:
        family = str(family or '').strip()
        if not family or family.lower() in known_lower:
            continue
        faces = google_font_faces(family)
        if not faces:
            not_found.append(family)
            continue
        uploaded = []
        for suffix, url in faces:
            name = f'{family}{suffix}'
            try:
                with urlopen(Request(url, headers={'User-Agent': _TTF_UA}), timeout=60) as r:
                    ttf = r.read()
                upload_font_to_generator(name, ttf, f'{re.sub(r"[^A-Za-z0-9]+", "-", name)}.ttf')
                uploaded.append(name)
            except Exception as exc:  # noqa: BLE001 — one style failing must not lose the rest
                logger.warning('font "%s" could not be fetched/uploaded: %s', name, exc)
        if uploaded:
            fetched[family] = uploaded
        else:
            not_found.append(family)
    if fetched:
        try:
            from accounts_app import campaign_jobs
            with campaign_jobs._font_lock:
                campaign_jobs._font_map = None       # the renderer reloads the list on next use
        except Exception:  # noqa: BLE001
            pass
    return {'fetched': fetched, 'not_found': not_found}
