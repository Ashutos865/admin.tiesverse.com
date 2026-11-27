"""Blogs: written by TIES members in the admin, published on tiesverse.com.

Who may write and publish is deliberately narrow: Advisory members, plus any
member a superuser has granted access to (a BlogAccess row). Nobody else sees
the section. Advisory and admins see every post; a granted member sees their
own. There is no draft-review step because the people allowed in are the
reviewers — a post is live the moment its author presses Publish.

Posts reuse the research-report block format and editor, so the reader on the
website renders both the same way. Posts tagged "iwt" belong to the IWT
Dialogue site ONLY: that site reads the public feed with ?tag=iwt, and
tiesverse.com reads it with ?exclude=iwt, so a post is published to one site
or the other, never both.
"""
from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone
from django.utils.text import slugify
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from career_app.access import get_blog_access
from .models import BlogAccess, BlogPost
from .research_views import _clean_blocks

DB = 'turso_db'
LIST_TTL = 120
MAX_TAGS = 8


# ── helpers ──────────────────────────────────────────────────────────────────
def _member_name(m):
    for attr in ('candidate_name', 'full_name', 'name'):
        v = getattr(m, attr, '') or ''
        if v.strip():
            return v.strip()
    return getattr(m, 'candidate_email', '') or ''


def _member_role(m):
    for attr in ('role_offered', 'designation', 'position', 'job_title'):
        v = getattr(m, attr, '') or ''
        if v.strip():
            return v.strip()
    role = (getattr(m, 'portal_role', '') or '').replace('_', ' ').strip()
    return role.title() if role else ''


def _account_avatar(m):
    """The panel avatar of the member's account, if the account has one."""
    try:
        prof = getattr(getattr(getattr(m, 'account', None), 'user', None), 'profile', None)
        return (prof.avatar_url or '') if prof else ''
    except Exception:  # noqa: BLE001
        return ''


def _member_photo(m):
    """A public URL for a member's headshot: the account's avatar when it has
    one, otherwise the onboarding photo copied to Cloudinary (the same copy the
    panel makes when it provisions an account, so nothing is stored twice)."""
    if m is None:
        return ''
    url = _account_avatar(m)
    if url or not getattr(m, 'photo_key', ''):
        return url
    try:
        import cloudinary.uploader
        from django.conf import settings as dj_settings
        from career_app.providers import R2Storage
        res = cloudinary.uploader.upload(
            R2Storage().get_object(m.photo_key),
            folder=getattr(dj_settings, 'CLOUDINARY_UPLOAD_FOLDER', ''),
            public_id=f'avatar-{m.id}', overwrite=True, resource_type='image', format='webp')
        return res.get('secure_url') or ''
    except Exception:  # noqa: BLE001
        return ''


def _clean_tags(raw):
    out = []
    for t in (raw if isinstance(raw, list) else []):
        s = slugify(str(t))[:40]
        if s and s not in out:
            out.append(s)
    return out[:MAX_TAGS]


def _read_minutes(blocks):
    words = 0
    for b in blocks or []:
        if isinstance(b, dict):
            words += len(str(b.get('text') or '').split())
    return max(1, round(words / 200)) if words else 0


def _date_label(dt):
    return dt.astimezone(timezone.get_fixed_timezone(330)).strftime('%d %B %Y').lstrip('0') if dt else ''


def _summary(p):
    return {
        'slug': p.slug, 'title': p.title, 'dek': p.dek, 'cover_url': p.cover_url,
        'tags': p.tags or [], 'author_name': p.author_name, 'author_role': p.author_role,
        'author_photo_url': p.author_photo_url,
        'published_at': p.published_at.isoformat() if p.published_at else None,
        'date': _date_label(p.published_at or p.created_at),
        'updated_at': p.updated_at.isoformat() if p.updated_at else None,
        'read_minutes': _read_minutes(p.blocks),
        # Old addresses, so crawler pages can send them on to the current one.
        'former_slugs': p.former_slugs or [],
    }


def _admin_row(p):
    return dict(_summary(p), id=p.id, status=p.status, updated_at=p.updated_at.isoformat(),
                seo_title=p.seo_title, seo_description=p.seo_description,
                author_member_id=p.author_member_id, blocks_count=len(p.blocks or []))


def _list_version():
    return int(cache.get('public_blog_list:v') or 0)


def _bust(post=None):
    # The list is cached per (tag, exclude) pair, so rather than guessing every
    # key a caller might have used, bump a version that is part of every key.
    cache.set('public_blog_list:v', _list_version() + 1, None)
    if post:
        cache.delete(f'public_blog_post:{post.slug}')


def _unique_slug(base, exclude_pk=None):
    base = slugify(base)[:200] or 'post'
    slug, n = base, 2
    qs = BlogPost.objects.using(DB)
    while qs.filter(slug=slug).exclude(pk=exclude_pk).exists():
        slug, n = f'{base}-{n}', n + 1
    return slug


def _can_edit(tier, member, post):
    if tier in ('admin', 'advisory'):
        return True
    return tier == 'granted' and member is not None and post.author_member_id == member.id


# ── public ───────────────────────────────────────────────────────────────────
@api_view(['GET'])
# Public: read no credential at all. DRF authenticates before it checks
# permissions, so with the default JWTAuthentication an expired token in
# somebody's browser made this answer 401 even though AllowAny was set.
@authentication_classes([])
@permission_classes([AllowAny])
def public_blog_list(request):
    """Published posts, newest first. ?tag=iwt narrows to one tag; ?exclude=iwt
    drops every post carrying that tag (tiesverse.com uses it so IWT posts show
    only on the IWT site). Cached ~2 min."""
    tag = slugify(str(request.GET.get('tag') or ''))[:40]
    exclude = slugify(str(request.GET.get('exclude') or ''))[:40]
    key = f'public_blog_list:{_list_version()}:{tag}:{exclude}'
    cached = cache.get(key)
    if cached is None:
        try:
            posts = BlogPost.objects.using(DB).filter(status='published').order_by('-published_at')
            # JSONField `contains` is not available on SQLite/libSQL, so the
            # tag filter runs in Python; the table is small.
            cached = [_summary(p) for p in posts
                      if (not tag or tag in (p.tags or []))
                      and (not exclude or exclude not in (p.tags or []))]
        except Exception:  # noqa: BLE001
            cached = []
        cache.set(key, cached, LIST_TTL)
    return JsonResponse({'posts': cached})


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def public_blog_detail(request, slug):
    key = f'public_blog_post:{slug}'
    cached = cache.get(key)
    if cached is None:
        p = BlogPost.objects.using(DB).filter(slug=slug, status='published').first()
        if p is None:
            # A renamed post keeps answering to its old address; the payload
            # carries the current slug so the reader can move to it.
            p = next((x for x in BlogPost.objects.using(DB).filter(status='published')
                      if slug in (x.former_slugs or [])), None)
        cached = dict(_summary(p), blocks=p.blocks or [], seo_title=p.seo_title,
                      seo_description=p.seo_description) if p else {}
        cache.set(key, cached, LIST_TTL)
    if not cached:
        return JsonResponse({'error': 'Not found.'}, status=404)
    return JsonResponse({'post': cached})


# ── admin ────────────────────────────────────────────────────────────────────
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def blog_access(request):
    tier, member = get_blog_access(request.user)
    return Response({'access': tier, 'member_id': member.id if member else None,
                     'author_name': _member_name(member) if member else (request.user.get_full_name() or request.user.username)})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def blog_posts(request):
    tier, member = get_blog_access(request.user)
    if tier == 'none':
        return Response({'error': 'Blogs are written by Advisory members and people an admin has added.'}, status=403)

    qs = BlogPost.objects.using(DB).all()
    if tier == 'granted':
        qs = qs.filter(author_member=member)

    if request.method == 'GET':
        return Response({'posts': [_admin_row(p) for p in qs.order_by('-updated_at')],
                         'access': tier})

    title = str(request.data.get('title') or '').strip()
    url = str(request.data.get('url') or '').strip()
    blocks, eyebrow = [], ''
    if url:
        from .gdoc_import import import_doc
        try:
            eyebrow, doc_title, blocks = import_doc(url)
            title = title or doc_title
        except ValueError as e:
            return Response({'error': str(e)}, status=400)
        except Exception:  # noqa: BLE001
            return Response({'error': 'Import failed while reading the document.'}, status=502)
    if not title:
        return Response({'error': 'Give the post a title.'}, status=400)

    p = BlogPost.objects.using(DB).create(
        slug=_unique_slug(title), title=title[:300],
        dek=str(request.data.get('dek') or '').strip()[:600],
        cover_url=str(request.data.get('cover_url') or '').strip()[:500],
        blocks=_clean_blocks(blocks) if blocks else [],
        tags=_clean_tags(request.data.get('tags')),
        author_member=member,
        author_name=_member_name(member) if member else (request.user.get_full_name() or request.user.username),
        author_role=_member_role(member) if member else 'Tiesverse',
        author_photo_url=_member_photo(member) if member else '',
        created_by_user=request.user,
    )
    return Response(_admin_row(p), status=201)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def blog_post_detail(request, pk):
    tier, member = get_blog_access(request.user)
    if tier == 'none':
        return Response({'error': 'No blog access.'}, status=403)
    p = BlogPost.objects.using(DB).filter(pk=pk).first()
    if p is None:
        return Response({'error': 'Not found.'}, status=404)
    if not _can_edit(tier, member, p):
        return Response({'error': 'You can only edit your own posts.'}, status=403)

    if request.method == 'GET':
        return Response(dict(_admin_row(p), blocks=p.blocks or []))

    if request.method == 'DELETE':
        _bust(p)
        p.delete(using=DB)
        return Response({'success': True})

    was_public = p.status == 'published'
    for field, limit in (('title', 300), ('dek', 600), ('cover_url', 500),
                         ('author_name', 200), ('author_role', 200), ('author_photo_url', 500),
                         ('seo_title', 200), ('seo_description', 320)):
        if field in request.data:
            setattr(p, field, str(request.data.get(field) or '').strip()[:limit])
    if 'author_member_id' in request.data:
        # Attribute the post to a team member (name, role and photo come from
        # the member record unless given), or to nobody on the team (null).
        raw = request.data.get('author_member_id')
        if raw in (None, '', 0, '0'):
            p.author_member = None
        else:
            from career_app.models import OnboardingSubmission
            m = OnboardingSubmission.objects.using(DB).filter(pk=raw).first()
            if m is None:
                return Response({'error': 'That team member was not found.'}, status=400)
            p.author_member = m
            if not str(request.data.get('author_name') or '').strip():
                p.author_name = _member_name(m)
            if not str(request.data.get('author_role') or '').strip():
                p.author_role = _member_role(m)
            if not str(request.data.get('author_photo_url') or '').strip():
                p.author_photo_url = _member_photo(m)
    if 'tags' in request.data:
        p.tags = _clean_tags(request.data.get('tags'))
    if 'blocks' in request.data:
        p.blocks = _clean_blocks(request.data.get('blocks'))
    if 'slug' in request.data and str(request.data.get('slug') or '').strip():
        new_slug = _unique_slug(str(request.data.get('slug')), exclude_pk=p.pk)
        if new_slug != p.slug:
            # A live post may be renamed: the old address is kept and still
            # resolves (see public_blog_detail), so shared links do not break.
            old = p.slug
            p.former_slugs = [s for s in (p.former_slugs or []) if s != new_slug] + [old]
            p.slug = new_slug
            cache.delete(f'public_blog_post:{old}')
    if 'status' in request.data:
        status = str(request.data.get('status') or '').strip()
        if status in ('draft', 'published'):
            p.status = status
            if status == 'published' and p.published_at is None:
                p.published_at = timezone.now()
    p.save(using=DB)
    if was_public or p.status == 'published':
        _bust(p)
    return Response(_admin_row(p))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def blog_authors(request):
    """Team members a post can be attributed to. ?q= searches name, email or crew ID."""
    tier, _member = get_blog_access(request.user)
    if tier == 'none':
        return Response({'error': 'No blog access.'}, status=403)
    from career_app.models import OnboardingSubmission
    from django.db.models import Q
    q = str(request.GET.get('q') or '').strip()
    qs = (OnboardingSubmission.objects.using(DB)
          .filter(Q(account_status__iexact='active') | Q(account_status='')))
    if q:
        qs = qs.filter(Q(candidate_name__icontains=q) | Q(candidate_email__icontains=q) | Q(crew_id__icontains=q))
    rows = list(qs.order_by('candidate_name')[:12])
    return Response({'authors': [{
        'member_id': m.id, 'name': _member_name(m), 'email': m.candidate_email,
        'role': _member_role(m), 'crew_id': m.crew_id,
        'photo_url': _account_avatar(m), 'has_photo': bool(m.has_photo),
    } for m in rows]})


@api_view(['GET', 'POST', 'DELETE'])
@permission_classes([IsAuthenticated])
def blog_grants(request):
    """Superuser only: who, beyond Advisory, may write blogs. ?q= searches members."""
    if not getattr(request.user, 'is_superuser', False):
        return Response({'error': 'Only an admin can grant blog access.'}, status=403)
    from career_app.models import OnboardingSubmission
    from django.db.models import Q

    if request.method == 'GET':
        q = str(request.GET.get('q') or '').strip()
        matches = []
        if q:
            found = (OnboardingSubmission.objects.using(DB)
                     .filter(Q(candidate_email__icontains=q) | Q(candidate_name__icontains=q))
                     .order_by('candidate_name')[:10])
            matches = [{'member_id': m.id, 'name': _member_name(m), 'email': m.candidate_email,
                        'role': _member_role(m), 'is_advisory': (m.portal_role or '') == 'advisory'}
                       for m in found]
        grants = [{'member_id': g.member_id, 'name': _member_name(g.member),
                   'email': g.member.candidate_email, 'granted_at': g.created_at.isoformat()}
                  for g in BlogAccess.objects.using(DB).select_related('member').order_by('-created_at')]
        return Response({'grants': grants, 'matches': matches})

    try:
        member_id = int(request.data.get('member_id'))
    except (TypeError, ValueError):
        return Response({'error': 'member_id is required.'}, status=400)
    member = OnboardingSubmission.objects.using(DB).filter(pk=member_id).first()
    if member is None:
        return Response({'error': 'No such member.'}, status=404)

    if request.method == 'POST':
        BlogAccess.objects.using(DB).get_or_create(member=member, defaults={'granted_by_user': request.user})
        return Response({'success': True, 'member_id': member.id, 'name': _member_name(member)}, status=201)

    BlogAccess.objects.using(DB).filter(member=member).delete()
    return Response({'success': True})
