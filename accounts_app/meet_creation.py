"""One-purpose meeting approvals. Never issues Admin access or refresh tokens."""
import base64
import hashlib
import hmac
import html
import secrets
import time
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import ObjectDoesNotExist
from django.http import HttpResponse, HttpResponseRedirect
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework import authentication, permissions, serializers
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView
from .authentication import RevocableJWTAuthentication

from .meet_creation_models import MeetingCreationApproval

APPROVAL_SECONDS = 90
SESSION_SECONDS = 30 * 24 * 60 * 60
SESSION_COOKIE = 'ties_meet_portal_session'
REVOKED = {'SUSPENDED', 'EXPIRED', 'OFFBOARDED', 'ARCHIVED', 'CANCELLED'}


@lru_cache(maxsize=1)
def sign_in_site_key():
    # Public widget configuration only; no private key is sent to the browser.
    from dotenv import dotenv_values
    values = {}
    for name in ['.env', '.env.local', '.env.production', '.env.production.local']:
        file = Path(settings.BASE_DIR) / 'frontend' / name
        if file.is_file():
            values.update(dotenv_values(file))
    return values.get('VITE_TURNSTILE_SITE_KEY') or getattr(settings, 'TURNSTILE_SITE_KEY', '')


def account_can_create_meetings(user):
    """Fresh lifecycle reads; no staff requirement and no cached permission grant."""
    if not user or not user.is_active:
        return False
    from career_app.models import MemberAccount, OnboardingSubmission, OffboardingRequest
    links = list(MemberAccount.objects.filter(user_id=user.pk).values(
        'is_active', 'submission_id', 'submission__account_status', 'submission__status')[:2])
    if len(links) > 1:
        return False
    if links:
        linked = links[0]
        if not linked['is_active']:
            return False
        member_id = linked['submission_id']
        lifecycle = linked['submission__account_status']
        status = linked['submission__status']
    else:
        members = list(OnboardingSubmission.objects.filter(candidate_email__iexact=user.email)
                       .values('id', 'account_status', 'status')[:2]) if user.email else []
        if len(members) > 1:
            return False
        if not members:
            return True
        member_id = members[0]['id']
        lifecycle, status = members[0]['account_status'], members[0]['status']
    if str(lifecycle).upper() in REVOKED or str(status).lower() in {'rejected', 'offboarded', 'suspended', 'expired', 'archived', 'cancelled'}:
        return False
    # Refuse due offboarding even if its scheduled revocation job has not run.
    return not OffboardingRequest.objects.filter(member_id=member_id, status='approved',
        last_working_day__isnull=False, last_working_day__lte=timezone.localdate()).exists()


def credential_version(user):
    return salted_hmac('ties-meet-credential-v1', user.password, algorithm='sha256').hexdigest()


def account_display_name(user):
    try:
        profile = user.profile
    except ObjectDoesNotExist:
        profile = None
    full_name = ' '.join(str(user.get_full_name()).split()).strip()
    value = full_name if user.first_name and user.last_name else (getattr(profile, 'display_name', '') or full_name or user.get_username())
    value = ' '.join(str(value).split()).strip()
    return value[:60] if len(value) >= 2 else 'Ties member'


def account_avatar_url(user):
    try:
        value = str(getattr(user.profile, 'avatar_url', '') or '').strip()
    except ObjectDoesNotExist:
        return ''
    return value[:500] if value.startswith('https://') else ''


class MeetingSessionAuthentication(authentication.BaseAuthentication):
    def authenticate(self, request):
        token = request.COOKIES.get(SESSION_COOKIE)
        if not token:
            return None
        try:
            payload = signing.loads(token, salt='ties-meet-portal-session-v1', max_age=SESSION_SECONDS)
            user = get_user_model().objects.filter(pk=payload.get('user_id')).first()
            if not user or not hmac.compare_digest(payload.get('credential', ''), credential_version(user)) or not account_can_create_meetings(user):
                return None
            return user, {'meet_session': True}
        except (signing.BadSignature, signing.SignatureExpired, TypeError, ValueError):
            return None


def remember_account(response, user):
    token = signing.dumps({'user_id': str(user.pk), 'credential': credential_version(user)}, salt='ties-meet-portal-session-v1', compress=True)
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_SECONDS, secure=True, httponly=True, samesite='Lax', path='/api/meet-create/')
    return response


class ApprovalInput(serializers.Serializer):
    state = serializers.RegexField(r'^[A-Za-z0-9_-]{43}$', max_length=43)
    challenge = serializers.RegexField(r'^[A-Za-z0-9_-]{43}$', max_length=43)
    draft_hash = serializers.RegexField(r'^[a-f0-9]{64}$', max_length=64)


class RedeemInput(serializers.Serializer):
    code = serializers.RegexField(r'^[A-Za-z0-9_-]{43}$', max_length=43)
    state = serializers.RegexField(r'^[A-Za-z0-9_-]{43}$', max_length=43)
    verifier = serializers.RegexField(r'^[A-Za-z0-9_-]{43}$', max_length=43)
    draft_hash = serializers.RegexField(r'^[a-f0-9]{64}$', max_length=64)


class ApprovalThrottle(SimpleRateThrottle):
    scope = 'meet_creation_approval'
    rate = '12/min'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': str(request.user.pk)}


class RedeemThrottle(SimpleRateThrottle):
    scope = 'meet_creation_redeem'
    rate = '120/min'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


def private_response(data, status=200):
    return Response(data, status=status, headers={'Cache-Control': 'private, no-store', 'Pragma': 'no-cache'})


class MeetingCreationLoginView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        import re
        data = ApprovalInput(data={'state': request.query_params.get('meet_state'), 'challenge': request.query_params.get('meet_challenge'), 'draft_hash': request.query_params.get('meet_draft')})
        if not data.is_valid():
            return private_response({'error': 'Start again from Ties Meet.'}, 400)
        key = sign_in_site_key()
        if not isinstance(key, str) or not re.fullmatch(r'0x[A-Za-z0-9_-]{15,80}', key):
            return private_response({'error': 'Sign-in verification is temporarily unavailable.'}, 503)
        nonce = secrets.token_urlsafe(18)
        page = Path(__file__).with_name('meet_creation_login.html').read_text(encoding='utf-8')
        page = page.replace('{{SITE_KEY}}', html.escape(key, quote=True)).replace('{{NONCE}}', nonce)
        return HttpResponse(page, headers={'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
            'Content-Security-Policy': "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; "
            f"script-src 'nonce-{nonce}' https://challenges.cloudflare.com; style-src 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
            "connect-src 'self' https://challenges.cloudflare.com; frame-src https://challenges.cloudflare.com"})


class MeetingCreationIssueView(APIView):
    authentication_classes = [MeetingSessionAuthentication, RevocableJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ApprovalThrottle]

    def post(self, request):
        data = ApprovalInput(data=request.data)
        if not data.is_valid():
            return private_response({'error': 'Start again from Ties Meet.'}, 400)
        remembered = isinstance(request.auth, dict) and request.auth.get('meet_session') is True
        issued_at = request.auth.get('iat') if request.auth is not None else None
        if not remembered and (type(issued_at) is not int or not -5 <= time.time() - issued_at <= 120):
            return private_response({'error': 'Sign in again to create a meeting.'}, 403)
        user = get_user_model().objects.filter(pk=request.user.pk).first()
        if not account_can_create_meetings(user):
            return private_response({'error': 'Your account cannot create meetings. Contact your administrator.'}, 403)
        code = secrets.token_urlsafe(32)
        MeetingCreationApproval.objects.create(code_hash=hashlib.sha256(code.encode()).hexdigest(), user_id=user.pk,
            credential_version=credential_version(user), expires_at=timezone.now() + timedelta(seconds=APPROVAL_SECONDS), **data.validated_data)
        return remember_account(private_response({'code': code, 'state': data.validated_data['state'], 'expires_in': APPROVAL_SECONDS}), user)


class MeetingCreationRedeemView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [RedeemThrottle]

    def post(self, request):
        data = RedeemInput(data=request.data)
        if not data.is_valid():
            return private_response({'error': 'Invalid meeting approval.'}, 400)
        values = data.validated_data
        now = timezone.now()
        code_hash = hashlib.sha256(values['code'].encode()).hexdigest()
        ticket = MeetingCreationApproval.objects.filter(code_hash=code_hash, purpose='meet:create',
            used_at__isnull=True, expires_at__gt=now).first()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(values['verifier'].encode()).digest()).rstrip(b'=').decode()
        if not ticket or not (hmac.compare_digest(ticket.challenge, challenge)
            and hmac.compare_digest(ticket.state, values['state']) and hmac.compare_digest(ticket.draft_hash, values['draft_hash'])):
            return private_response({'error': 'Approval expired or is no longer valid. Sign in again.'}, 400)
        user = get_user_model().objects.filter(pk=ticket.user_id).first()
        if not account_can_create_meetings(user) or not hmac.compare_digest(ticket.credential_version, credential_version(user)):
            return private_response({'error': 'Your account no longer has access. Sign in again.'}, 403)
        # One conditional write, so only one request can redeem a code.
        consumed = MeetingCreationApproval.objects.filter(code_hash=code_hash, used_at__isnull=True,
            expires_at__gt=timezone.now()).update(used_at=timezone.now())
        if consumed != 1:
            return private_response({'error': 'This meeting approval has already been used.'}, 409)
        return private_response({'purpose': 'meet:create', 'account': {'id': str(user.pk), 'email': user.email, 'display_name': account_display_name(user), 'avatar_url': account_avatar_url(user)}})


class MeetingCreationLogoutView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        response = HttpResponseRedirect('https://meet.tiesverse.com/api/account/logout')
        response.delete_cookie(SESSION_COOKIE, path='/api/meet-create/', samesite='Lax')
        response['Cache-Control'] = 'private, no-store'
        return response
