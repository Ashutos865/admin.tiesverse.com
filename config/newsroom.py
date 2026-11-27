"""Public newsroom feed for the marketing website (tiesverse.com).

Pulls PUBLISHED posts from the WordPress site (ties.tiesverse.com) and exposes
them — plus the admin-curated nav categories — via cached, unauthenticated
endpoints the website fetches. "Read more" links point back to the WP permalink
on ties.tiesverse.com. No credentials involved (published content is public).
"""

import re

import requests
from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny


def _wp_base():
    return (getattr(settings, 'WORDPRESS_URL', '') or '').rstrip('/')


@api_view(['GET'])
# Public: read no credential at all. DRF authenticates before it checks
# permissions, so with the default JWTAuthentication an expired token in
# somebody's browser made this answer 401 even though AllowAny was set.
@authentication_classes([])
@permission_classes([AllowAny])
def public_newsroom_nav(request):
    """The admin-curated nav categories (label, slug, order) for the site nav."""
    from accounts_app.models import SiteNavCategory
    cached = cache.get('public_nav')
    if cached is None:
        cached = [
            {'slug': c.wp_slug, 'label': c.label, 'category_id': c.wp_category_id, 'order': c.order}
            for c in SiteNavCategory.objects.filter(is_active=True)
        ]
        cache.set('public_nav', cached, 120)
    return JsonResponse({'categories': cached})


def _img_from_media(media):
    if not isinstance(media, dict):
        return ''
    sizes = ((media.get('media_details') or {}).get('sizes') or {})
    for size in ('medium_large', 'large', 'medium', 'full'):
        if sizes.get(size, {}).get('source_url'):
            return sizes[size]['source_url']
    return media.get('source_url') or ''


def _simplify(post):
    emb = post.get('_embedded', {}) or {}
    img = _img_from_media((emb.get('wp:featuredmedia') or [{}])[0])
    cats = []
    for group in (emb.get('wp:term') or []):
        for t in (group or []):
            if t.get('taxonomy') == 'category':
                cats.append({'name': t.get('name'), 'slug': t.get('slug')})
    return {
        'id': post.get('id'),
        'title': (post.get('title') or {}).get('rendered', ''),
        'excerpt': (post.get('excerpt') or {}).get('rendered', ''),
        'link': post.get('link'),                 # WP permalink → ties.tiesverse.com/...
        'date': post.get('date'),
        'image': img,
        'categories': cats,
    }


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def public_newsroom_articles(request):
    """Published WP posts, optionally filtered by category slug. Cached ~5 min."""
    base = _wp_base()
    if not base:
        return JsonResponse({'articles': []})
    category = (request.GET.get('category') or '').strip()   # slug
    try:
        per_page = min(max(int(request.GET.get('per_page', 12)), 1), 30)
    except ValueError:
        per_page = 12

    ckey = f'public_articles:{category}:{per_page}'
    cached = cache.get(ckey)
    if cached is not None:
        return JsonResponse({'articles': cached})

    params = {'status': 'publish', 'per_page': per_page, '_embed': 1, 'orderby': 'date', 'order': 'desc'}
    if category:
        try:
            r = requests.get(f'{base}/wp-json/wp/v2/categories', params={'slug': category}, timeout=20)
            cat = (r.json() or [{}])[0]
            if cat.get('id'):
                params['categories'] = cat['id']
        except Exception:  # noqa: BLE001
            pass
    try:
        resp = requests.get(f'{base}/wp-json/wp/v2/posts', params=params, timeout=25)
        posts = resp.json() if resp.ok else []
    except Exception:  # noqa: BLE001
        posts = []
    articles = [_simplify(p) for p in (posts if isinstance(posts, list) else [])]
    cache.set(ckey, articles, 300)
    return JsonResponse({'articles': articles})


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def public_events_feed(request):
    """Admin-managed events (tiesverse_app.Event) for the website Events hub. Cached ~2 min."""
    cached = cache.get('public_events_feed')
    if cached is None:
        try:
            from tiesverse_app.models import Event
            cached = [
                {
                    'id': e.id, 'title': e.title, 'category': e.category or 'Other',
                    'city': e.city, 'venue': e.venue, 'date': e.date, 'time': e.time,
                    'host': e.host, 'price': int(e.price or 0), 'orig': e.orig_price,
                    'capacity': e.capacity, 'attended': e.attended, 'note': e.note,
                    'public_faqs': e.public_faqs or [],
                    'interesting_facts': e.interesting_facts or [],
                    'flagship': bool(e.flagship), 'past': bool(e.past),
                    'cover_url': e.cover_url or '', 'register_url': e.register_url or '',
                }
                for e in Event.objects.using('turso_db').all().order_by('-created_at')
            ]
        except Exception:  # noqa: BLE001
            cached = []
        cache.set('public_events_feed', cached, 120)
    return JsonResponse({'events': cached})


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def public_guests_feed(request):
    """Admin-managed past guests / speakers (tiesverse_app.EventSpeaker). Cached ~2 min."""
    cached = cache.get('public_guests_feed')
    if cached is None:
        try:
            from tiesverse_app.models import EventSpeaker
            cached = [
                {
                    'id': g.id, 'name': g.name, 'role': g.role, 'org': g.org or '',
                    'photo_url': g.photo_url or '', 'quote': g.quote or '',
                    'featured': bool(g.featured),
                }
                # published=False → guest of a webinar that hasn't ended yet;
                # they join this feed automatically when it does.
                for g in EventSpeaker.objects.using('turso_db').filter(published=True).order_by('-featured', '-created_at')
            ]
        except Exception:  # noqa: BLE001
            cached = []
        cache.set('public_guests_feed', cached, 120)
    return JsonResponse({'guests': cached})


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def public_media_feed(request):
    """Image posts for the website's /media showcase. Cached ~2 min."""
    cached = cache.get('public_media_feed')
    if cached is None:
        try:
            from tiesverse_app.models import MediaPost
            cached = [
                {
                    'id': p.id, 'title': p.title,
                    'tags': [str(t) for t in (p.tags or [])],
                    'images': [str(u) for u in (p.images or [])],
                    'link': p.link or '',
                }
                for p in MediaPost.objects.using('turso_db').filter(is_active=True).order_by('order', '-created_at')
            ]
        except Exception:  # noqa: BLE001
            cached = []
        cache.set('public_media_feed', cached, 120)
    return JsonResponse({'posts': cached})


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def public_tech_products(request):
    """Admin-managed Technology-section products for the website. Cached ~2 min."""
    cached = cache.get('public_tech_products')
    if cached is None:
        try:
            from tiesverse_app.models import TechProduct
            cached = [
                {
                    'id': p.id, 'name': p.name, 'tag': p.tag or '',
                    'description': p.description or '', 'image_url': p.image_url or '',
                    'cta_label': p.cta_label or 'Learn more', 'cta_url': p.cta_url or '/contact',
                }
                for p in TechProduct.objects.using('turso_db').filter(is_active=True).order_by('order', 'id')
            ]
        except Exception:  # noqa: BLE001
            cached = []
        cache.set('public_tech_products', cached, 120)
    return JsonResponse({'products': cached})


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def public_brands(request):
    """Admin-managed 'mastheads' brands for the website. Cached ~2 min."""
    cached = cache.get('public_brands')
    if cached is None:
        try:
            from tiesverse_app.models import Brand
            cached = [
                {
                    'id': b.id, 'name': b.name, 'description': b.description or '',
                    'image_url': b.image_url or '', 'url': b.url or '/',
                    'domain': b.domain or '', 'color': b.color or '#FE7A00',
                }
                for b in Brand.objects.using('turso_db').filter(is_active=True).order_by('order', 'id')
            ]
        except Exception:  # noqa: BLE001
            cached = []
        cache.set('public_brands', cached, 120)
    return JsonResponse({'brands': cached})


def _image_entry(si):
    """One slot for the public feed: the URL, plus a srcset when we can build one.

    `srcset` is additive. A consumer that ignores it keeps using `url` exactly
    as before, so nothing breaks by adding this; a consumer that uses it lets
    the BROWSER pick the narrowest file that still looks right, which is worth
    58% of the image bytes on a phone (measured across all 34 images).

    Only our own hosted images get a srcset - an `auto` slot or an external URL
    is left alone, because we cannot resize what we do not store.
    """
    url = si.image_url or ''
    entry = {'url': url, 'mode': si.mode}
    if si.mode != 'auto' and '/api/public/site-image/' in url:
        sep = '&' if '?' in url else '?'
        entry['srcset'] = ', '.join(
            f'{url}{sep}w={w} {w}w' for w in _SITE_IMAGE_WIDTHS
        ) + f', {url} 2400w'
    return entry


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def public_site_images(request):
    """Per-slot website image overrides {key: {url, mode}}. Cached ~2 min."""
    cached = cache.get('public_site_images')
    if cached is None:
        try:
            from tiesverse_app.models import SiteImage
            cached = {
                si.key: _image_entry(si)
                for si in SiteImage.objects.using('turso_db').all()
                if si.image_url or si.mode == 'auto'
            }
        except Exception:  # noqa: BLE001
            cached = {}
        cache.set('public_site_images', cached, 120)
    return JsonResponse({'images': cached})


# The only widths that may be requested. A phone at 2x needs ~780px, a tablet
# ~1200px; above that the original is already the right answer. Keeping this a
# short fixed list means the edge cache holds a handful of copies per image
# rather than one per pixel value somebody happens to ask for.
_SITE_IMAGE_WIDTHS = (480, 780, 1200)


def _clamp_width(raw):
    """The requested width, or None for the original. Never raises."""
    try:
        w = int(str(raw or '').strip())
    except (TypeError, ValueError):
        return None
    return w if w in _SITE_IMAGE_WIDTHS else None


def _sized_variant(r2, key, width):
    """A narrowed copy of one site image, generated once and kept in R2.

    Measured across the 34 stored images: serving the full-size file to a
    390px phone wastes 58% of the bytes (3,432 KB against the 1,433 KB those
    screens actually need).

    The variant is written back to R2 under its own key, so the resize happens
    once per image per width for the life of the file - not per request. If
    anything about the resize fails, the ORIGINAL is returned: a slightly
    heavy image is always better than a broken one.
    """
    variant_key = f'site-images/_w{width}/{key}.webp'
    try:
        return r2.get_object(variant_key)
    except Exception:  # noqa: BLE001 - not generated yet, fall through
        pass

    original = r2.get_object(f'site-images/{key}.webp')
    try:
        from io import BytesIO
        from PIL import Image
        img = Image.open(BytesIO(original))
        if img.width <= width:
            # Never upscale. A small image is already smaller than the variant
            # would be, so hand back the original and store nothing.
            return original
        resample = getattr(getattr(Image, 'Resampling', Image), 'LANCZOS', Image.LANCZOS)
        img.thumbnail((width, width * 10), resample)
        buf = BytesIO()
        img.save(buf, format='WEBP', quality=82, method=4)
        data = buf.getvalue()
        if len(data) >= len(original):
            # The resize did not pay for itself (already tightly compressed).
            return original
        try:
            r2.put_object(variant_key, data, 'image/webp')
        except Exception:  # noqa: BLE001 - caching the variant is a bonus
            pass
        return data
    except Exception:  # noqa: BLE001 - Pillow missing, corrupt file, anything
        return original


def public_site_image(request, key):
    """Serve a website image stored in Cloudflare R2 (public, cached ~1 day).

    The route accepts the key with or without a `.webp` suffix, and the feed
    now hands out the suffixed form. That is not cosmetic: Cloudflare decides
    what to cache by FILE EXTENSION by default, so the extensionless URL was
    answered with `cf-cache-status: DYNAMIC` - every visitor's request
    travelled to this server. Measured from a browser on a cold load, the six
    images on the homepage averaged 566 ms time-to-first-byte.

    A `.webp` URL is eligible for the edge cache, so most requests are answered
    near the visitor and never reach us. The bytes and the headers are
    identical either way.

    Why not serve straight from R2 instead: the bucket also holds 63 resumes,
    17 onboarding documents and mail attachments. Making it public to save a
    hop on 34 site images would expose all of them, so the images stay behind
    this view and the caching is fixed instead.
    """
    from django.http import HttpResponse, HttpResponseNotFound
    # Accept both /site-image/hero/ and /site-image/hero.webp, and nothing else.
    # A key is a slot name: letters, digits, dash, underscore. Anything with a
    # slash, a second extension or a traversal sequence is refused rather than
    # normalised - one image should have exactly two URLs, not an unbounded
    # family of them, or the edge cache stores a copy per spelling.
    #
    # Django has already stripped the extension by the time the view runs:
    #   /site-image/hero.webp       -> key='hero'
    #   /site-image/hero.webp.webp  -> key='hero.webp'   <- reject this
    #   /site-image/hero/           -> key='hero'
    # So the key that arrives here is always the bare slot name, and anything
    # carrying a dot, a slash or a traversal sequence is a spelling nobody
    # publishes. Refusing it keeps one image to exactly two URLs instead of an
    # unbounded family the edge cache would store a copy of each.
    key = (key or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', key):
        return HttpResponseNotFound()

    # Optional ?w= narrows the image for small screens. Only a fixed set of
    # widths is honoured: an open integer would let anyone mint unlimited
    # distinct URLs, each of which the edge cache would store and each of
    # which costs one resize on this box. Anything else falls through to the
    # full-size original rather than erroring.
    width = _clamp_width(request.GET.get('w'))

    try:
        from career_app.providers import R2Storage
        r2 = R2Storage()
        if width:
            data = _sized_variant(r2, key, width)
        else:
            data = r2.get_object(f'site-images/{key}.webp')
    except Exception:  # noqa: BLE001 — missing object / R2 error
        return HttpResponseNotFound()
    resp = HttpResponse(data, content_type='image/webp')
    resp['Cache-Control'] = 'public, max-age=86400'
    return resp
