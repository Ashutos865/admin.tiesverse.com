"""form.tiesverse.com — the Forms portal API (Tier: user-commissioned module).

People whose EMAIL holds a key can build and manage forms here without an
admin-panel account. Two kinds of key (both granted models below), two login
doors (Google sign-in, or admin credentials), one identity: the email.

Security shape, deliberately:
  * Both doors end in the SAME scoped token (Django Signer, 12 h) that this
    module alone accepts — it opens nothing anywhere else in the panel, so a
    leaked portal token has zero blast radius.
  * Authorization is per-request against the grant tables, with a 60-second
    Redis memo that the grant signals flush — so a revoked key dies on the
    holder's next request (the mail-gate pattern, proven earlier).
  * A form someone cannot access is a 404, never a 403 — no existence leak.
  * Receivers are module-level: Django holds signal receivers weakly and an
    inner function silently dies (bug class already met twice this week).
"""
import time

from django.contrib.auth import authenticate
from django.core.cache import cache
from django.core.signing import BadSignature, Signer
from django.db.models.signals import post_delete, post_save
from rest_framework import status
from rest_framework.decorators import (api_view, authentication_classes,
                                       permission_classes, throttle_classes)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

SALT = 'career_app.form_portal'
TOKEN_HOURS = 12
MAX_OWNED_FORMS = 20
GRANT_CACHE_TTL = 60


# ── the scoped token ─────────────────────────────────────────────────────────

def make_token(email):
    return Signer(salt=SALT).sign_object(
        {'e': email.lower().strip(), 'x': int(time.time()) + TOKEN_HOURS * 3600})


def email_from_request(request):
    """The verified email behind this request, or None."""
    auth = request.headers.get('Authorization', '')
    tok = auth[7:] if auth.startswith('Bearer ') else request.headers.get('X-Portal-Token', '')
    if not tok:
        return None
    try:
        data = Signer(salt=SALT).unsign_object(tok)
    except BadSignature:
        return None
    if int(data.get('x', 0)) < time.time():
        return None
    return (data.get('e') or '').lower().strip() or None


# ── grants ───────────────────────────────────────────────────────────────────

def profile_for(email):
    """{'invited': bool, 'can_create': bool} — cached, signal-flushed."""
    email = (email or '').lower().strip()
    ck = f'fp:acc:{email}'
    hit = cache.get(ck)
    if hit is not None:
        return hit
    from .models import FormPortalAccess, FormShare
    row = FormPortalAccess.objects.filter(email=email, is_active=True).first()
    prof = {
        'invited': bool(row) or FormShare.objects.filter(email=email).exists(),
        'can_create': bool(row and row.can_create),
    }
    cache.set(ck, prof, GRANT_CACHE_TTL)
    return prof


def _flush_grant(sender, instance, **kw):
    cache.delete(f'fp:acc:{(instance.email or "").lower().strip()}')


def connect_signals():
    from .models import FormPortalAccess, FormShare
    for model in (FormPortalAccess, FormShare):
        post_save.connect(_flush_grant, sender=model,
                          dispatch_uid=f'fp_grant_{model.__name__}_save')
        post_delete.connect(_flush_grant, sender=model,
                            dispatch_uid=f'fp_grant_{model.__name__}_del')


# ── request guards ───────────────────────────────────────────────────────────

def _need_auth(request):
    """(email, profile) or an error Response."""
    email = email_from_request(request)
    if not email:
        return None, Response({'error': 'Sign in to continue.'}, status=401)
    prof = profile_for(email)
    if not prof['invited']:
        # The key was revoked after the token was issued: the token dies here.
        return None, Response({'error': 'Your access has been removed.'}, status=403)
    return (email, prof), None


def _form_for(email, pk, need_edit=False):
    """The form, only if this email may touch it. None reads as 404 upstream."""
    from .models import Form, FormShare
    form = Form.objects.filter(pk=pk).first()
    if form is None:
        return None
    if (form.owner_email or '').lower() == email:
        return form
    share = FormShare.objects.filter(form=form, email=email).first()
    if share and (share.can_edit or not need_edit):
        return form
    return None


def _reject_file_fields(schema):
    for f in (schema or []):
        if f.get('type') == 'file':
            return Response(
                {'error': 'File-upload questions are not available on the portal.'},
                status=400)
    return None


# ── login doors ──────────────────────────────────────────────────────────────

class _LoginThrottle(ScopedRateThrottle):
    scope = 'login'


@api_view(['POST'])
@authentication_classes([])  # the scoped portal token is judged in-view, not by JWT auth
@permission_classes([AllowAny])
@throttle_classes([_LoginThrottle])
def login_google(request):
    """{credential} — a Google ID token from the sign-in button."""
    from django.conf import settings
    # The portal has its own OAuth client (created 29 Aug); the calendar's
    # older client remains untouched for Meet links.
    client_id = (getattr(settings, 'FORM_PORTAL_GOOGLE_CLIENT_ID', '')
                 or getattr(settings, 'GOOGLE_OAUTH_CLIENT_ID', '') or '')
    if not client_id:
        return Response({'error': 'Google sign-in is not configured.'}, status=503)
    cred = (request.data.get('credential') or '').strip()
    if not cred:
        return Response({'error': 'Missing credential.'}, status=400)
    try:
        from google.auth.transport import requests as g_requests
        from google.oauth2 import id_token as g_id_token
        info = g_id_token.verify_oauth2_token(cred, g_requests.Request(), client_id)
    except Exception:  # noqa: BLE001 — forged/expired/wrong-audience all land here
        return Response({'error': 'Google sign-in could not be verified.'}, status=401)
    if not info.get('email_verified'):
        return Response({'error': 'This Google account has no verified email.'}, status=401)
    email = (info.get('email') or '').lower().strip()
    prof = profile_for(email)
    if not prof['invited']:
        return Response({'error': 'This email has not been given access. '
                                  'Ask a TIES admin for an invitation.'}, status=403)
    return Response({'token': make_token(email), 'email': email,
                     'can_create': prof['can_create'],
                     'name': info.get('name') or ''})


@api_view(['POST'])
@authentication_classes([])  # the scoped portal token is judged in-view, not by JWT auth
@permission_classes([AllowAny])
@throttle_classes([_LoginThrottle])
def login_admin(request):
    """{username, password} — TIES credentials; still issues the PORTAL token.

    Holding valid panel credentials is NOT itself a key: the email must still
    be invited. And the token issued here opens only this portal.
    """
    user = authenticate(request,
                        username=(request.data.get('username') or '').strip(),
                        password=request.data.get('password') or '')
    if user is None:
        return Response({'error': 'Wrong username or password.'}, status=401)
    email = (user.email or '').lower().strip()
    if not email:
        return Response({'error': 'This account has no email address; '
                                  'ask an admin to set one.'}, status=400)
    prof = profile_for(email)
    if not prof['invited']:
        return Response({'error': 'This email has not been given portal access.'},
                        status=403)
    return Response({'token': make_token(email), 'email': email,
                     'can_create': prof['can_create'],
                     'name': user.get_full_name() or user.username})


# ── the portal API ───────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes([])  # the scoped portal token is judged in-view, not by JWT auth
@permission_classes([AllowAny])
def me(request):
    got, err = _need_auth(request)
    if err:
        return err
    email, prof = got
    from .models import FormShare
    return Response({'email': email, 'can_create': prof['can_create'],
                     'shared_with_me': FormShare.objects.filter(email=email).count()})


@api_view(['GET', 'POST'])
@authentication_classes([])  # the scoped portal token is judged in-view, not by JWT auth
@permission_classes([AllowAny])
def my_forms(request):
    got, err = _need_auth(request)
    if err:
        return err
    email, prof = got
    from .models import Form, FormShare
    from .serializers import FormSerializer

    if request.method == 'GET':
        owned = Form.objects.filter(owner_email__iexact=email).order_by('-updated_at')
        shared_ids = list(FormShare.objects.filter(email=email)
                          .values_list('form_id', flat=True))
        shared = Form.objects.filter(pk__in=shared_ids).order_by('-updated_at')
        return Response({
            'owned': FormSerializer(owned, many=True).data,
            'shared': FormSerializer(shared, many=True).data,
        })

    # POST — create
    if not prof['can_create']:
        return Response({'error': 'Your key allows editing shared forms, '
                                  'not creating new ones.'}, status=403)
    if Form.objects.filter(owner_email__iexact=email).count() >= MAX_OWNED_FORMS:
        return Response({'error': f'Limit reached ({MAX_OWNED_FORMS} forms). '
                                  'Delete one, or ask an admin.'}, status=403)
    schema = request.data.get('schema') or []
    bad = _reject_file_fields(schema)
    if bad:
        return bad
    form = Form.objects.create(
        title=(request.data.get('title') or 'Untitled form').strip()[:255],
        description=request.data.get('description') or '',
        schema=schema,
        settings=request.data.get('settings') or {},
        theme=request.data.get('theme') or {},
        owner_email=email, created_via='portal')
    return Response(FormSerializer(form).data, status=201)


@api_view(['GET', 'PATCH', 'DELETE'])
@authentication_classes([])  # the scoped portal token is judged in-view, not by JWT auth
@permission_classes([AllowAny])
def my_form(request, pk):
    got, err = _need_auth(request)
    if err:
        return err
    email, _prof = got
    from .serializers import FormSerializer
    need_edit = request.method in ('PATCH', 'DELETE')
    form = _form_for(email, pk, need_edit=need_edit)
    if form is None:
        return Response({'error': 'Not found.'}, status=404)

    if request.method == 'GET':
        return Response(FormSerializer(form).data)

    if request.method == 'DELETE':
        if (form.owner_email or '').lower() != email:
            # shared editors edit; only the owner may destroy
            return Response({'error': 'Only the owner can delete this form.'}, status=403)
        form.delete()
        return Response({'ok': True})

    # PATCH
    if 'schema' in request.data:
        bad = _reject_file_fields(request.data.get('schema'))
        if bad:
            return bad
    # is_published/visibility included so the builder's Publish flow works;
    # the public token generates itself in Form.save().
    for field in ('title', 'description', 'schema', 'settings', 'theme',
                  'is_published', 'visibility'):
        if field in request.data:
            setattr(form, field, request.data[field])
    form.save()
    return Response(FormSerializer(form).data)


@api_view(['GET', 'POST', 'DELETE'])
@authentication_classes([])  # the scoped portal token is judged in-view, not by JWT auth
@permission_classes([AllowAny])
def my_form_shares(request, pk):
    """Single-form keys. Owner only — a shared editor cannot re-share."""
    got, err = _need_auth(request)
    if err:
        return err
    email, _prof = got
    from .models import FormShare
    form = _form_for(email, pk)
    if form is None or (form.owner_email or '').lower() != email:
        return Response({'error': 'Not found.'}, status=404)

    if request.method == 'GET':
        return Response({'shares': [
            {'email': s.email, 'can_edit': s.can_edit, 'added': s.created_at}
            for s in form.portal_shares.all().order_by('email')]})

    if request.method == 'POST':
        target = (request.data.get('email') or '').lower().strip()
        if '@' not in target:
            return Response({'error': 'Give a valid email address.'}, status=400)
        if target == email:
            return Response({'error': 'That is you — owners already have access.'},
                            status=400)
        FormShare.objects.update_or_create(
            form=form, email=target,
            defaults={'can_edit': bool(request.data.get('can_edit', True)),
                      'created_by_email': email})
        return Response({'ok': True}, status=201)

    # DELETE
    target = (request.data.get('email') or '').lower().strip()
    form.portal_shares.filter(email=target).delete()
    return Response({'ok': True})


@api_view(['GET'])
@authentication_classes([])  # the scoped portal token is judged in-view, not by JWT auth
@permission_classes([AllowAny])
def my_form_responses(request, pk):
    got, err = _need_auth(request)
    if err:
        return err
    email, _prof = got
    from .serializers import FormResponseSerializer
    form = _form_for(email, pk)
    if form is None:
        return Response({'error': 'Not found.'}, status=404)
    qs = form.responses.all().order_by('-submitted_at')
    try:
        page = max(1, int(request.query_params.get('page', 1)))
    except (TypeError, ValueError):
        page = 1
    size = 50
    count = qs.count()
    pages = max(1, -(-count // size))
    page = min(page, pages)
    return Response({'responses': FormResponseSerializer(
                        qs[(page - 1) * size: page * size], many=True).data,
                     'count': count, 'page': page, 'pages': pages})


@api_view(['GET'])
@authentication_classes([])  # the scoped portal token is judged in-view, not by JWT auth
@permission_classes([AllowAny])
def my_form_summary(request, pk):
    got, err = _need_auth(request)
    if err:
        return err
    email, _prof = got
    form = _form_for(email, pk)
    if form is None:
        return Response({'error': 'Not found.'}, status=404)
    from .form_summary import build_form_summary
    return Response(build_form_summary(form))
