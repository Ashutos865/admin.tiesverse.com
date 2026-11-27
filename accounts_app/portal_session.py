"""One active browser login per account, with server-enforced idle expiry."""
from datetime import timedelta

from django.core import signing
from django.utils import timezone
from rest_framework_simplejwt.exceptions import AuthenticationFailed

from .models import UserProfile


PORTAL_BROWSER_COOKIE = 'tiesverse_portal_browser'
PORTAL_BROWSER_SALT = 'tiesverse.portal.browser.v1'
PORTAL_BROWSER_MAX_AGE = 30 * 24 * 60 * 60


def same_browser_session(request, user, profile):
    """Recognize a previously authenticated browser after its tabs were closed.

    This marker alone never authenticates: callers must first verify the
    password, Turnstile, and account status. The current server session must
    still match the signed marker.
    """
    marker = request.COOKIES.get(PORTAL_BROWSER_COOKIE)
    if not marker or not profile.active_portal_session:
        return False
    try:
        data = signing.loads(marker, salt=PORTAL_BROWSER_SALT,
                             max_age=PORTAL_BROWSER_MAX_AGE)
    except signing.BadSignature:
        return False
    return data == {'user': user.pk, 'sid': profile.active_portal_session}


def set_browser_session_cookie(request, result, user, sid):
    result.set_cookie(
        PORTAL_BROWSER_COOKIE,
        signing.dumps({'user': user.pk, 'sid': sid}, salt=PORTAL_BROWSER_SALT),
        max_age=PORTAL_BROWSER_MAX_AGE,
        secure=request.is_secure(), httponly=True, samesite='Lax', path='/',
    )
    return result


def clear_browser_session_cookie(result):
    result.delete_cookie(PORTAL_BROWSER_COOKIE, path='/', samesite='Lax')
    return result


def timeout_minutes(profile):
    value = profile.session_timeout
    return value if isinstance(value, int) and 5 <= value <= 1440 else 10


def is_live(profile, now=None):
    now = now or timezone.now()
    return bool(profile.active_portal_session and profile.portal_last_activity_at
                and now < profile.portal_last_activity_at + timedelta(minutes=timeout_minutes(profile)))


def require_portal_session(user, token):
    """Accept only the current portal session stamped into the access token."""
    profile = UserProfile.objects.filter(user_id=user.pk).first()
    sid = token.get('portal_sid')
    if not profile or not profile.active_portal_session or not sid:
        raise AuthenticationFailed('This session has ended.', code='session_ended')
    if not sid or sid != profile.active_portal_session or (
        token.get('portal_client') != 'mobile' and not is_live(profile)
    ):
        raise AuthenticationFailed('This session has ended. Please sign in again.', code='session_ended')
    return profile
