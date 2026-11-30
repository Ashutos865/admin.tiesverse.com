"""Server-side proxy to the site's WordPress REST API.

The admin panel's WordPress portal calls `/api/wordpress/<path>` and this view
forwards it to `<WORDPRESS_URL>/wp-json/<path>`, injecting the Application
Password credential **server-side** so it is never exposed to the browser.

Checks portal permissions and author identity. Handles JSON bodies and
multipart file uploads (media). Passes WordPress's pagination headers
(X-WP-Total / X-WP-TotalPages) back through so the UI can paginate.
"""

import json
import logging
import re

import requests
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

logger = logging.getLogger(__name__)
from accounts_app.authentication import RevocableJWTAuthentication
from accounts_app.models import NewsletterNotice
from accounts_app.article_permissions import article_capabilities

from career_app.access import get_article_access, _leads_content
from config.wordpress_authors import AuthorError, WordPressClient, resolve_author, selected_author

# Response headers worth forwarding to the browser (Content-Type handled separately).
_RESP_HEADERS = ('Content-Disposition', 'X-WP-Total', 'X-WP-TotalPages', 'Allow')

# Content-team (draft-only) writers may create/update posts, but never publish,
# delete, or touch users/settings. Everything they POST is forced to draft and
# attributed to their WordPress identity. Match exact routes, not prefixes.
_POST_ROUTE = re.compile(r'^wp/v2/(posts|pages)(?:/([1-9][0-9]*))?$')
_DRAFT_WRITE_ROUTE = re.compile(r'^wp/v2/(posts|media)(?:/[1-9][0-9]*)?$')
_TEAM_READ_ROUTE = re.compile(r'^wp/v2/(posts|media|categories|tags|types|statuses)(?:/[A-Za-z0-9_-]+)?$')
_TEAM_FULL_WRITE_ROUTE = re.compile(r'^wp/v2/(posts|media|categories|tags)(?:/[1-9][0-9]*)?$')


def _wp_path(remote_path):
    clean = str(remote_path or '').lstrip('/')
    if clean.startswith('wp-json/'):
        clean = clean[len('wp-json/'):]
    return clean.rstrip('/')


def _forbid(msg):
    return JsonResponse({'detail': msg}, status=403)


def _enforce_draft_only(request, wp_rel):
    """Return (ok, error_response, forced_body).

    For a draft-only content writer: allow GET everywhere; allow POST to
    posts/media, forcing status='draft' and never allowing a publish or a
    change to someone else's published post. Name-only tag creation is also
    allowed; DELETE and all other routes remain blocked."""
    method = request.method.upper()
    if method in ('GET', 'HEAD', 'OPTIONS'):
        return True, None, None
    if method == 'DELETE':
        return False, _forbid('Content writers cannot delete posts.'), None
    if method not in ('POST', 'PUT', 'PATCH'):
        return False, _forbid('Not allowed.'), None
    if wp_rel == 'wp/v2/tags' and method == 'POST':
        try:
            body = json.loads(request.body or b'{}')
        except (ValueError, UnicodeDecodeError):
            return False, JsonResponse({'detail': 'Tag name must be valid JSON.'}, status=400), None
        name = body.get('name') if isinstance(body, dict) and set(body) == {'name'} else None
        if (not isinstance(name, str) or not (1 <= len(name.strip()) <= 40)
                or any(char in name for char in '<>\r\n,')):
            return False, JsonResponse({'detail': 'Enter one tag name of at most 40 characters.'}, status=400), None
        return True, None, {'name': name.strip()}
    # Other than name-only tag creation, only posts and media writes are permitted.
    if not _DRAFT_WRITE_ROUTE.fullmatch(wp_rel):
        return False, _forbid('Content writers can only create drafts and upload media.'), None
    # Media upload (multipart) is allowed as-is (needed to add images to a draft).
    if wp_rel.startswith('wp/v2/media'):
        return True, None, None
    if request.FILES:
        return False, JsonResponse({'detail': 'Post content must be a JSON object.'}, status=400), None
    # A post write: force draft status, block publishing.
    try:
        body = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return False, JsonResponse({'detail': 'Post content must be valid JSON.'}, status=400), None
    if not isinstance(body, dict):
        return False, JsonResponse({'detail': 'Post content must be a JSON object.'}, status=400), None
    requested = str(body.get('status', '') or '').lower()
    if requested and requested not in ('draft', 'pending', 'auto-draft'):
        return False, _forbid('Content writers cannot publish. Save as a draft; a lead will review it.'), None
    body['status'] = 'draft'
    return True, None, body


def _post_author(request, user, tier, wp_rel, body):
    route = _POST_ROUTE.fullmatch(wp_rel)
    if not route or request.method not in ('POST', 'PUT', 'PATCH'):
        return body
    if request.FILES:
        raise AuthorError('Post content must be a JSON object. Upload images through Media.', 400)
    if body is None:
        try:
            body = json.loads(request.body or b'{}')
        except (ValueError, UnicodeDecodeError):
            raise AuthorError('Post content must be valid JSON.', 400) from None
    if not isinstance(body, dict):
        raise AuthorError('Post content must be a JSON object.', 400)
    if any(key == 'author' or key.startswith('author[') for key in request.GET):
        raise AuthorError('Author changes must be sent in the JSON body, not the URL.', 400)
    if 'author' in body:
        if 'credit_any' not in article_capabilities(user) or route[1] != 'posts':
            raise AuthorError('You do not have permission to choose the credited author.', 400)
        body['author'] = selected_author(body['author'], WordPressClient())['id']
        return body
    client = WordPressClient()
    existing = None
    from accounts_app.models import UserProfile
    explicit = isinstance(UserProfile.objects.filter(user=user).values_list('article_capabilities', flat=True).first(), list)
    restricted_own = tier == 'draft' and not explicit
    if restricted_own and route[2]:
        existing, _ = client.request('GET', f'{route[1]}/{route[2]}', params={'context': 'edit'})
        if not isinstance(existing, dict):
            raise AuthorError('WordPress returned an invalid post.', 502)
        if existing.get('status') not in ('draft', 'pending', 'auto-draft'):
            raise AuthorError('Only a lead may change published, private or scheduled posts.', 403)
    if restricted_own:
        author = resolve_author(user, client)
        if existing and existing.get('author') != author['id']:
            raise AuthorError('You can only edit your own drafts.', 403)
        body['author'] = author['id']
    elif not route[2]:
        body['author'] = resolve_author(user, client)['id']
    # An update without author deliberately retains the original WordPress byline.
    return body


def _explicit_scope(request, user, wp_rel, caps):
    """Enforce fine-grained grants before the privileged WordPress request."""
    method = request.method.upper()
    read = method in ('GET', 'HEAD', 'OPTIONS')
    route = re.fullmatch(r'wp/v2/([a-z-]+)(?:/([1-9][0-9]*))?', wp_rel)
    if not route:
        return _forbid('This WordPress area is not available with your access.'), None
    area, item_id = route.groups()
    module = {'pages': 'pages', 'media': 'media', 'categories': 'taxonomies',
              'tags': 'taxonomies', 'comments': 'comments'}.get(area)
    if module:
        return (None, None) if module in caps else (_forbid(f'{module.title()} access is required.'), None)
    if area in ('types', 'statuses') and read:
        return None, None
    if area != 'posts':
        return _forbid('This WordPress area is not available with your access.'), None
    if read:
        if 'view_all' in caps:
            return None, None
        if 'view_own' not in caps:
            return _forbid('Article viewing access is required.'), None
        try:
            author_id = resolve_author(user, WordPressClient())['id']
            if item_id:
                post, _ = WordPressClient().request('GET', f'posts/{item_id}', params={'context': 'edit'})
                if post.get('author') != author_id:
                    return _forbid('You can only view your own articles.'), None
            return None, author_id
        except AuthorError as exc:
            return JsonResponse({'detail': str(exc)}, status=exc.status), None
    if method not in ('POST', 'PUT', 'PATCH', 'DELETE'):
        return _forbid('Not allowed.'), None
    if method == 'DELETE':
        required = 'delete_all' if 'delete_all' in caps else 'delete_own'
    elif not item_id:
        required = 'create_draft'
    else:
        required = 'edit_all' if 'edit_all' in caps else 'edit_own'
    if required not in caps:
        return _forbid('Your article grant does not include this action.'), None
    if item_id:
        try:
            post, _ = WordPressClient().request('GET', f'posts/{item_id}', params={'context': 'edit'})
            if required.endswith('_own') and post.get('author') != resolve_author(user, WordPressClient())['id']:
                return _forbid('You can only change your own articles.'), None
        except AuthorError as exc:
            return JsonResponse({'detail': str(exc)}, status=exc.status), None
    if method == 'DELETE':
        return None, None
    try:
        body = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'detail': 'Post content must be valid JSON.'}, status=400), None
    if not isinstance(body, dict):
        return JsonResponse({'detail': 'Post content must be a JSON object.'}, status=400), None
    status = body.get('status', post.get('status') if item_id else 'draft')
    if status in ('publish', 'future', 'private'):
        if not item_id and status == 'publish':
            return _forbid('Save the draft before publishing it.'), None
        publish = 'publish_all' if 'publish_all' in caps else 'publish_own'
        if publish not in caps:
            return _forbid('Publishing permission is required.'), None
        if item_id and publish == 'publish_own' and post.get('author') != resolve_author(user, WordPressClient())['id']:
            return _forbid('You can only publish your own articles.'), None
    elif status not in ('draft', 'pending', 'auto-draft'):
        return _forbid('Unsupported article status.'), None
    if 'notify_subscribers' in body and body['notify_subscribers'] is True and 'send_subscribers' not in caps:
        return _forbid('Subscriber email permission is required.'), None
    return None, None



def _safe_filename(name):
    """'Pakistan's Impending Political Doom (1).png' -> 'Pakistans-Impending-Political-Doom-1.png'."""
    name = str(name or 'upload')
    stem, dot, ext = name.rpartition('.')
    if not dot:
        stem, ext = name, ''
    stem = re.sub(r"['\"`]+", '', stem)
    stem = re.sub(r'[^A-Za-z0-9]+', '-', stem).strip('-') or 'upload'
    ext = re.sub(r'[^A-Za-z0-9]+', '', ext)
    return f'{stem[:120]}.{ext}' if ext else stem[:120]


@csrf_exempt
def wordpress_proxy(request, remote_path=''):
    # ── Auth ────────────────────────────────────────────────────────────────
    try:
        auth = RevocableJWTAuthentication().authenticate(request)
    except Exception:  # noqa: BLE001 — bad/expired token
        auth = None
    if not auth:
        return JsonResponse({'detail': 'Authentication required.'}, status=401)
    user, _ = auth

    # ── Access tier: full (superuser/lead/granted), draft (content member), none
    tier, member = get_article_access(user)
    caps = article_capabilities(user)
    if not caps:
        return JsonResponse({'detail': 'You do not have access to Articles & Reports.'}, status=403)

    wp_rel = _wp_path(remote_path)
    if (not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*', wp_rel)
            or {'rest_route', '_method'} & set(request.GET)):
        return JsonResponse({'detail': 'Invalid WordPress REST path.'}, status=400)
    if wp_rel == 'tiesverse/v1/ads':
        if 'ads' not in caps or request.method not in ('GET', 'POST'):
            return _forbid('Only a portal superadmin can manage ads.')
    if wp_rel == 'tiesverse/v1/home-highlights':
        if ('highlights' not in caps or request.method not in ('GET', 'POST')):
            return _forbid('Only the Content lead or admin can manage homepage highlights.')
    if wp_rel in ('tiesverse/v1/menus', 'tiesverse/v1/menu'):
        if 'blog_menu' not in caps or request.method not in ('GET', 'POST'):
            return _forbid('Blog menu access is required.')
    for prefix, cap in (('wp/v2/pages', 'pages'), ('wp/v2/comments', 'comments')):
        if (wp_rel == prefix or wp_rel.startswith(prefix + '/')) and cap not in caps:
            return _forbid(f'{cap.title()} access is required.')
    if not user.is_superuser:
        allowed = (_TEAM_READ_ROUTE if request.method in ('GET', 'HEAD', 'OPTIONS')
                   else _TEAM_FULL_WRITE_ROUTE)
        if wp_rel not in ('tiesverse/v1/home-highlights', 'tiesverse/v1/ads', 'tiesverse/v1/menus', 'tiesverse/v1/menu') and not (allowed.fullmatch(wp_rel) or
                re.fullmatch(r'wp/v2/(pages|comments)(?:/[1-9][0-9]*)?', wp_rel)):
            return _forbid('Use the Authors area for author profiles. WordPress administration is admin-only.')
    forced_body = None
    from accounts_app.models import UserProfile
    explicit = isinstance(UserProfile.objects.filter(user=user).values_list('article_capabilities', flat=True).first(), list)
    own_author_id = None
    if explicit and not user.is_superuser:
        if wp_rel not in ('tiesverse/v1/home-highlights', 'tiesverse/v1/ads', 'tiesverse/v1/menus', 'tiesverse/v1/menu'):
            err, own_author_id = _explicit_scope(request, user, wp_rel, caps)
            if err is not None:
                return err
    elif tier == 'draft':
        ok, err, forced_body = _enforce_draft_only(request, wp_rel)
        if not ok:
            return err
    elif tier == 'view' and request.method not in ('GET', 'HEAD', 'OPTIONS'):
        return _forbid('This account has view-only article access.')

    base = (getattr(settings, 'WORDPRESS_URL', '') or '').rstrip('/')
    wp_user = getattr(settings, 'WORDPRESS_USER', '')
    wp_pw = getattr(settings, 'WORDPRESS_APP_PASSWORD', '')
    if not (base and wp_user and wp_pw):
        return JsonResponse({'detail': 'WordPress connection is not configured on the server.'}, status=503)
    if 'notify_subscribers' in request.GET:
        return JsonResponse({'detail': 'Subscriber choice must be sent in the article JSON body.'}, status=400)
    route = _POST_ROUTE.fullmatch(wp_rel)
    if route and request.method in ('POST', 'PUT', 'PATCH') and not request.FILES and forced_body is None:
        try:
            forced_body = json.loads(request.body or b'{}')
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({'detail': 'Post content must be valid JSON.'}, status=400)
        if not isinstance(forced_body, dict):
            return JsonResponse({'detail': 'Post content must be a JSON object.'}, status=400)
    if (explicit and route and route[1] == 'posts' and route[2] and isinstance(forced_body, dict)
            and forced_body.get('status') == 'publish' and 'send_subscribers' not in caps
            and 'notify_subscribers' not in forced_body):
        forced_body['notify_subscribers'] = False
    skipped_notice = None
    skipped_notice_created = False
    if isinstance(forced_body, dict) and 'notify_subscribers' in forced_body:
        notify = forced_body.pop('notify_subscribers')
        if (type(notify) is not bool or (notify and 'send_subscribers' not in caps) or not route or route[1] != 'posts'
                or not route[2] or request.method not in ('POST', 'PUT', 'PATCH')
                or forced_body.get('status') != 'publish'):
            return JsonResponse({'detail': 'Subscriber choice requires publishing an existing article draft.'}, status=400)
    else:
        notify = None
    try:
        forced_body = _post_author(request, user, tier, wp_rel, forced_body)
    except AuthorError as exc:
        return JsonResponse({'detail': str(exc)}, status=exc.status)
    if notify is False:
        skipped_notice, skipped_notice_created = NewsletterNotice.objects.get_or_create(
            kind='article', ref=route[2],
            defaults={'title': f'Newsletter email skipped for article {route[2]}',
                      'url': base, 'sent_count': 0},
        )

    # Only the wp-json REST surface may be proxied.
    clean = 'wp-json/' + wp_rel
    url = f'{base}/{clean}'

    kwargs = {
        'method': request.method,
        'url': url,
        'params': request.GET.dict(),
        'auth': (wp_user, wp_pw),
        'timeout': 90,
        'allow_redirects': False,
    }
    if own_author_id and not re.fullmatch(r'wp/v2/posts/[1-9][0-9]*', wp_rel):
        kwargs['params']['author'] = own_author_id
    if _POST_ROUTE.fullmatch(wp_rel) and request.method in ('POST', 'PUT', 'PATCH'):
        kwargs['params'].pop('author', None)
        kwargs['params'].pop('status', None)
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        if request.FILES:
            # Media upload — re-send as multipart to WordPress.
            f = next(iter(request.FILES.values()))
            # The host's firewall in front of WordPress refuses uploads whose
            # filename carries quotes or brackets ("Pakistan's Impending
            # Political Doom (1).png" -> 403 "Access to this resource on the
            # server is denied!"). Send a plain ASCII name; WordPress keeps
            # the title readable from it.
            kwargs['files'] = {'file': (_safe_filename(f.name), f.read(), f.content_type or 'application/octet-stream')}
            extra = {k: v for k, v in request.POST.items()}
            if extra:
                kwargs['data'] = extra
        elif forced_body is not None:
            # Use the real WordPress author, leaving excerpts and content intact.
            kwargs['data'] = json.dumps(forced_body)
            kwargs['headers'] = {'Content-Type': 'application/json'}
        else:
            kwargs['data'] = request.body
            ct = request.META.get('CONTENT_TYPE')
            if ct:
                kwargs['headers'] = {'Content-Type': ct}

    try:
        resp = requests.request(**kwargs)
    except requests.RequestException as exc:  # noqa: BLE001
        return JsonResponse({'detail': f'WordPress is unreachable: {exc}'}, status=502)

    if resp.status_code >= 400:
        if skipped_notice_created and resp.status_code < 500:
            NewsletterNotice.objects.filter(pk=skipped_notice.pk).delete()
        # Say what WordPress (or its host) actually refused, and log it: the
        # screen showed a bare "Request failed (403)" for an upload the host's
        # firewall had blocked, with nothing anywhere to diagnose it from.
        upstream_ct = resp.headers.get('Content-Type', '')
        snippet = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', resp.text or ''))[:400]
        what = ''
        if request.FILES:
            f0 = next(iter(request.FILES.values()))
            what = f' file={f0.name!r} {getattr(f0, "size", 0)} bytes {f0.content_type}'
        logger.warning('wordpress upstream %s on %s %s%s ct=%s body=%s',
                       resp.status_code, request.method, clean, what, upstream_ct[:40], snippet)
        if 'json' not in upstream_ct.lower():
            # Not WordPress's own JSON error: the host in front of it (LiteSpeed /
            # firewall) refused the request. Turn that into a message the screen
            # can show instead of a status code.
            hint = ('the site host blocked this upload — try a smaller image, or save it as JPEG/PNG and try again'
                    if request.FILES else 'the site host refused this request')
            return JsonResponse({'code': 'upstream_refused', 'message': f'WordPress host returned {resp.status_code}: {hint}.',
                                 'data': {'status': resp.status_code, 'upstream': snippet[:200]}}, status=resp.status_code)
    out = HttpResponse(
        resp.content, status=resp.status_code,
        content_type=resp.headers.get('Content-Type', 'application/json'),
    )
    for h in _RESP_HEADERS:
        if h in resp.headers:
            out[h] = resp.headers[h]
    return out
