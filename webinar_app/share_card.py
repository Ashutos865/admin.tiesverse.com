"""Landscape link-preview cards for public Tiesverse sessions."""

import colorsys
import re
from io import BytesIO
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, UnidentifiedImageError
from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.utils.text import slugify
from django.views.decorators.http import require_http_methods

from tiesverse_app.models import Event, EventRegistration


WIDTH, HEIGHT = 1200, 630
ASSETS = Path(__file__).resolve().parent / 'assets'
FONT = Path(__file__).resolve().parents[1] / 'cert_fonts' / 'CF-JostBold.ttf'
FONT_REGULAR = Path(__file__).resolve().parents[1] / 'cert_fonts' / 'CF-Jost.ttf'
MAX_POSTER_BYTES = 8 * 1024 * 1024
CARD_CACHE_SECONDS = 60


def _site_slug(title):
    """Legacy browser-style slug; public webinar listings use Django slugify."""
    return re.sub(r'[^a-z0-9]+', '-', str(title).lower()).strip('-')


def _matches_public_slug(title, slug):
    return slug in (slugify(title or ''), _site_slug(title or ''))


def _poster_theme(poster):
    """Use a recurring poster accent, falling back to its edge colour."""
    if poster is None:
        return (244, 241, 235), False
    sample = poster.convert('RGB').resize((96, 120), Image.Resampling.LANCZOS)
    palette_image = sample.quantize(colors=24, method=Image.Quantize.MEDIANCUT)
    palette = palette_image.getpalette()
    accents = []
    for count, index in palette_image.getcolors() or []:
        color = tuple(palette[index * 3:index * 3 + 3])
        _, saturation, value = colorsys.rgb_to_hsv(*(channel / 255 for channel in color))
        if count >= 100 and saturation >= .35 and .22 <= value <= .94:
            accents.append((count * saturation, color))
    if accents:
        accent = max(accents)[1]
        hue, saturation, value = colorsys.rgb_to_hsv(*(channel / 255 for channel in accent))
        # Keep the poster's hue, but give the card a real colour of its own.
        # Blending into near-black made green, teal and red posters all muddy.
        base = tuple(round(channel * 255) for channel in colorsys.hsv_to_rgb(
            hue, max(.70, saturation), min(.52, max(.46, value))))
        return base, True
    points = [sample.getpixel((x, y))
              for y in (*range(0, 9, 3), *range(111, 120, 3))
              for x in range(0, 96, 3)]
    points += [sample.getpixel((x, y))
               for x in (0, 3, 6, 89, 92, 95)
               for y in range(0, 120, 3)]
    red, green, blue = (int(median(channel)) for channel in zip(*points))
    dark = .2126 * red + .7152 * green + .0722 * blue < 155
    neutral = (22, 24, 27) if dark else (247, 245, 241)
    poster_weight = .70 if dark else .55
    base = tuple(round((1 - poster_weight) * n + poster_weight * c)
                 for n, c in zip(neutral, (red, green, blue)))
    return base, dark


def _font(size, bold=False):
    path = FONT if bold else FONT_REGULAR
    return ImageFont.truetype(str(path), size)


def _poster_url(raw):
    """Accept only our public image origins; never fetch an arbitrary DB URL."""
    try:
        url = urlsplit(raw or '')
        invalid = url.scheme != 'https' or url.username or url.password or url.port
    except ValueError:
        return None
    if invalid or url.query or url.fragment:
        return None
    if url.hostname == 'res.cloudinary.com' and url.path.startswith('/dgmxkx5x8/image/upload/'):
        return raw
    if url.hostname in ('tiesverse.com', 'www.tiesverse.com') and url.path.startswith('/work/'):
        return 'https://www.tiesverse.com' + url.path
    return None


def _load_poster(url):
    safe_url = _poster_url(url)
    if not safe_url:
        return None
    try:
        response = requests.get(safe_url, timeout=(2, 5), allow_redirects=False, stream=True)
        try:
            if response.status_code != 200 or not response.headers.get('Content-Type', '').lower().startswith('image/'):
                return None
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > MAX_POSTER_BYTES:
                    return None
        finally:
            response.close()
        with Image.open(BytesIO(data)) as source:
            source.load()
            return source.convert('RGB')
    except (requests.RequestException, UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None


def _wrap(draw, text, font, max_width):
    lines = []
    current = ''
    for word in str(text).split():
        candidate = (current + ' ' + word).strip()
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ''
        while draw.textlength(word, font=font) > max_width and len(word) > 1:
            cut = len(word) - 1
            while cut > 1 and draw.textlength(word[:cut], font=font) > max_width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current:
        lines.append(current)
    return lines


def render_event_card(event, poster=None):
    """Render from a public event record or a simple mapping (for tests)."""
    get = event.get if isinstance(event, dict) else lambda key, default='': getattr(event, key, default)
    base, dark = _poster_theme(poster)
    canvas = Image.new('RGB', (WIDTH, HEIGHT), base)
    if poster is not None:
        # A soft wash adds the poster's own colours without competing with text.
        wash = ImageOps.fit(poster.convert('RGB'), (WIDTH, HEIGHT),
                            method=Image.Resampling.LANCZOS)
        wash = wash.filter(ImageFilter.GaussianBlur(72))
        canvas = Image.blend(wash, canvas, 0.94)

    # Keep the full poster visible. Its narrow side margins use the card colour,
    # so they do not form a dark frame around a light or coloured poster.
    panel = Image.new('RGB', (446, 540), base)
    if poster is not None:
        artwork = ImageOps.contain(poster.convert('RGB'), panel.size,
                                    method=Image.Resampling.LANCZOS)
        panel.paste(artwork, ((panel.width - artwork.width) // 2,
                              (panel.height - artwork.height) // 2))
    else:
        ImageDraw.Draw(panel).text((42, 442), 'TIESVERSE EVENT',
                                   font=_font(28, True), fill='#58524b')
    mask = Image.new('L', panel.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, panel.width - 1, panel.height - 1),
                                           radius=14, fill=255)
    canvas.paste(panel, (49, 45), mask)

    draw = ImageDraw.Draw(canvas)
    x = 548
    text = '#f6f3ed' if dark else '#242321'
    muted = '#d2c9bd' if dark else '#665f58'
    kind = str(get('kind', 'webinar')).strip().lower()
    label = 'WORKSHOP' if kind == 'workshop' else ('POLICY DIALOGUE' if kind == 'webinar'
             else (kind.upper()[:28] or 'TIESVERSE EVENT'))
    draw.text((x, 64), label, font=_font(22, True), fill=muted)

    title = str(get('title', '')).strip() or 'Tiesverse session'
    for size in range(58, 33, -2):
        title_font = _font(size, True)
        lines = _wrap(draw, title, title_font, 598)
        line_height = round(size * 1.12)
        if len(lines) * line_height <= 288:
            break
    if len(lines) * line_height > 288:
        lines = lines[:7]
        while draw.textlength(lines[-1] + '…', font=title_font) > 598 and lines[-1]:
            lines[-1] = lines[-1][:-1]
        lines[-1] += '…'
    title_y = 126 + max(0, (288 - len(lines) * line_height) // 2)
    for index, line in enumerate(lines):
        draw.text((x, title_y + index * line_height), line,
                  font=title_font, fill=text)

    date = str(get('date', '')).strip()
    time = str(get('time_tz', '')).strip()
    draw.text((x, 476), date or 'Tiesverse event',
              font=_font(26, True), fill=text)
    if time:
        draw.text((x, 516), time, font=_font(23), fill=muted)

    with Image.open(ASSETS / 'tiesverse-logo.png') as source:
        logo = source.convert('RGBA')
        if dark:
            # Keep the transparent logo and its orange lettering; lighten only
            # the dark ".ties" letters so they read on a coloured card.
            pixels = logo.load()
            for logo_x in range(24, min(168, logo.width)):
                for logo_y in range(logo.height):
                    _, _, _, alpha = pixels[logo_x, logo_y]
                    if alpha:
                        pixels[logo_x, logo_y] = (246, 243, 237, alpha)
        logo.thumbnail((223, 49), Image.Resampling.LANCZOS)
        canvas.paste(logo, (1149 - logo.width, 558), logo)
    output = BytesIO()
    canvas.save(output, 'JPEG', quality=88, optimize=True, progressive=True)
    return output.getvalue()


@require_http_methods(['GET', 'HEAD'])
def public_event_share_card(request, slug):
    key = f'public-event-share-card:v7:{slug}'
    body = cache.get(key)
    if body is None:
        event = next((row for row in EventRegistration.objects.using('turso_db').all()
                      if _matches_public_slug(row.title, slug)), None)
        if event is None:
            raise Http404('Event not found')
        body = render_event_card(event, _load_poster(event.cover_url or event.host_image_url))
        cache.set(key, body, CARD_CACHE_SECONDS)
    return _image_response(request, body)


def _image_response(request, body):
    response = HttpResponse(b'' if request.method == 'HEAD' else body, content_type='image/jpeg')
    response['Cache-Control'] = 'public, max-age=600'
    response['Content-Length'] = str(len(body))
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@require_http_methods(['GET', 'HEAD'])
def public_city_event_share_card(request, slug):
    key = f'public-city-event-share-card:v7:{slug}'
    body = cache.get(key)
    if body is None:
        event = next((row for row in Event.objects.using('turso_db').all()
                      if _matches_public_slug(row.title, slug)), None)
        if event is None:
            raise Http404('Event not found')
        body = render_event_card({
            'kind': event.category or 'event',
            'title': event.title,
            'date': event.date,
            'time_tz': ' · '.join(bit for bit in (event.time, event.city) if bit),
        }, _load_poster(event.cover_url))
        cache.set(key, body, CARD_CACHE_SECONDS)
    return _image_response(request, body)
