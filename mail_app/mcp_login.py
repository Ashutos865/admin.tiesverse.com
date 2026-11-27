"""Portal-account sign-in for the mail-only OAuth authorization flow."""

import json
import urllib.parse
import urllib.request

from django.conf import settings
from django.contrib.auth import authenticate, login
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods
from oauth2_provider.views import AuthorizationView

from accounts_app.account_status import account_access_allowed
from .models import MailMcpGrant
from .services import mailboxes_for_user


def verify_mcp_turnstile(request, token):
    """MCP authorization must not inherit the portal's outage bypass."""
    secret = settings.TURNSTILE_SECRET_KEY
    if (not settings.TURNSTILE_SITE_KEY or not secret or not isinstance(token, str)
            or not token or len(token) > 2048):
        return False
    payload = urllib.parse.urlencode({'secret': secret, 'response': token}).encode()
    try:
        challenge = urllib.request.Request(
            'https://challenges.cloudflare.com/turnstile/v0/siteverify', data=payload)
        with urllib.request.urlopen(challenge, timeout=10) as response:  # noqa: S310
            result = json.loads(response.read(65537))
        return (isinstance(result, dict) and result.get('success') is True
                and result.get('hostname') == 'admin.tiesverse.com')
    except (OSError, ValueError, TypeError, KeyError):
        return False


def has_mcp_access(user):
    return mailboxes_for_user(user).filter(
        pk__in=MailMcpGrant.objects.filter(user_id=user.pk).values('mailbox_id')).exists()


class MailAuthorizationView(AuthorizationView):
    login_url = '/mail-mcp/sign-in/'

    def dispatch(self, request, *args, **kwargs):
        if (request.user.is_authenticated
                and (not account_access_allowed(request.user)
                     or not has_mcp_access(request.user))):
            return HttpResponseForbidden('This account cannot connect to TIES Mail.')
        return super().dispatch(request, *args, **kwargs)


@sensitive_post_parameters('password', 'cf-turnstile-response')
@never_cache
@require_http_methods(['GET', 'POST'])
def mail_mcp_sign_in(request):
    next_url = request.POST.get('next') if request.method == 'POST' else request.GET.get('next')
    if not (isinstance(next_url, str)
            and next_url.startswith('/o/authorize/')
            and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()},
                                                 require_https=request.is_secure())):
        return HttpResponseBadRequest('Invalid authorization request.')

    if (request.user.is_authenticated and account_access_allowed(request.user)
            and has_mcp_access(request.user)):
        return redirect(next_url)

    error = ''
    if request.method == 'POST':
        if not verify_mcp_turnstile(request, request.POST.get('cf-turnstile-response', '')):
            error = 'Verification failed. Please try again.'
        else:
            user = authenticate(
                request, username=request.POST.get('username', '').strip(),
                password=request.POST.get('password', ''),
            )
            if (user and account_access_allowed(user)
                    and has_mcp_access(user)):
                login(request, user)
                request.session.set_expiry(900)
                return redirect(next_url)
            error = 'Could not sign in to TIES Mail with that account.'

    return render(request, 'mail_app/mcp_sign_in.html', {
        'next': next_url, 'error': error,
        'site_key': settings.TURNSTILE_SITE_KEY,
    })
