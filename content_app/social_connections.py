"""OAuth credentials and account identity for the social-publishing worker."""

import hashlib
import os
import secrets
from datetime import timedelta
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken
from django.utils import timezone

from .models import SocialAccount, SocialOAuthApp, SocialOAuthAttempt
from .social_errors import SocialConfigError

GOOGLE_SCOPES = ('https://www.googleapis.com/auth/youtube.upload',
                 'https://www.googleapis.com/auth/youtube.readonly')
COMMENT_SCOPE = 'https://www.googleapis.com/auth/youtube.force-ssl'
INSTAGRAM_SCOPE = 'instagram_business_basic'


def _cipher():
    key = os.environ.get('SOCIAL_TOKEN_ENCRYPTION_KEY', '').strip()
    if not key:
        raise SocialConfigError('Set SOCIAL_TOKEN_ENCRYPTION_KEY on the server first.')
    try:
        return Fernet(key.encode('ascii'))
    except (ValueError, UnicodeEncodeError) as exc:
        raise SocialConfigError('SOCIAL_TOKEN_ENCRYPTION_KEY is invalid.') from exc


def seal(value):
    return _cipher().encrypt(value.encode('utf-8')).decode('ascii')


def unseal(value):
    if not value:
        raise SocialConfigError('This account needs to be reconnected.')
    try:
        return _cipher().decrypt(value.encode('ascii')).decode('utf-8')
    except (InvalidToken, ValueError, UnicodeEncodeError) as exc:
        raise SocialConfigError('Credential could not be decrypted; reconnect this account.') from exc


def app_credentials(provider):
    app = SocialOAuthApp.objects.filter(provider=provider).first()
    if not app:
        raise SocialConfigError(f'Configure the {provider} OAuth app first.')
    return app.client_id, unseal(app.client_secret_encrypted)


def start_authorization(provider, admin_user_id, redirect_uri, *, comments=False):
    client_id, _ = app_credentials(provider)
    state = secrets.token_urlsafe(32)
    SocialOAuthAttempt.objects.filter(
        expires_at__lt=timezone.now() - timedelta(days=1)).delete()
    SocialOAuthAttempt.objects.create(
        state_digest=hashlib.sha256(state.encode()).hexdigest(), provider=provider,
        admin_user_id=admin_user_id, redirect_uri=redirect_uri,
        expires_at=timezone.now() + timedelta(minutes=10))
    params = {'client_id': client_id, 'redirect_uri': redirect_uri,
              'response_type': 'code', 'state': state}
    if provider == 'instagram':
        params['scope'] = INSTAGRAM_SCOPE
        return 'https://www.instagram.com/oauth/authorize?' + urlencode(params)
    if provider == 'youtube':
        scopes = (*GOOGLE_SCOPES, COMMENT_SCOPE) if comments else GOOGLE_SCOPES
        params.update({'scope': ' '.join(scopes), 'access_type': 'offline',
                       'prompt': 'consent'})
        return 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(params)
    raise SocialConfigError('Unknown social provider.')


def consume_attempt(provider, state):
    if not state or len(state) > 200:
        raise SocialConfigError('The connection request expired. Start again.')
    digest = hashlib.sha256(state.encode()).hexdigest()
    now = timezone.now()
    attempt = SocialOAuthAttempt.objects.filter(
        provider=provider, state_digest=digest, used_at__isnull=True,
        expires_at__gt=now).first()
    if not attempt or not SocialOAuthAttempt.objects.filter(
            pk=attempt.pk, used_at__isnull=True).update(used_at=now):
        raise SocialConfigError('The connection request expired or was already used.')
    return attempt


def _json(response):
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict):
        raise SocialConfigError('The provider returned an invalid response.')
    return result


def complete_instagram(code, redirect_uri):
    client_id, client_secret = app_credentials('instagram')
    short = _json(requests.post('https://api.instagram.com/oauth/access_token',
                                data={'client_id': client_id, 'client_secret': client_secret,
                                      'grant_type': 'authorization_code',
                                      'redirect_uri': redirect_uri, 'code': code}, timeout=(5, 20)))
    short_token = short.get('access_token')
    if not short_token:
        raise SocialConfigError('Instagram did not return an access token.')
    long = _json(requests.get('https://graph.instagram.com/access_token',
                              params={'grant_type': 'ig_exchange_token',
                                      'client_secret': client_secret,
                                      'access_token': short_token}, timeout=(5, 20)))
    token = long.get('access_token')
    if not token or not long.get('expires_in'):
        raise SocialConfigError('Instagram did not return a renewable token.')
    profile = _json(requests.get('https://graph.instagram.com/me',
                                 params={'fields': 'id,username'},
                                 headers={'Authorization': f'Bearer {token}'}, timeout=(5, 20)))
    account_id = str(profile.get('id') or '')
    if not account_id.isdigit() or account_id != str(short.get('user_id')):
        raise SocialConfigError('Instagram account identity did not match the authorization.')
    account, _ = SocialAccount.objects.update_or_create(
        provider='instagram', provider_id=account_id,
        defaults={'display_name': profile.get('username') or account_id,
                  'username': profile.get('username') or '', 'source_mode': 'oauth',
                  'access_token_encrypted': seal(token), 'refresh_token_encrypted': '',
                  'expires_at': timezone.now() + timedelta(seconds=int(long['expires_in'])),
                  'connected': True})
    return account


def complete_youtube(code, redirect_uri):
    client_id, client_secret = app_credentials('youtube')
    token_data = _json(requests.post('https://oauth2.googleapis.com/token',
                                     data={'code': code, 'client_id': client_id,
                                           'client_secret': client_secret,
                                           'redirect_uri': redirect_uri,
                                           'grant_type': 'authorization_code'}, timeout=(5, 20)))
    token = token_data.get('access_token')
    refresh = token_data.get('refresh_token')
    if not token or not refresh:
        raise SocialConfigError('Google did not grant offline access. Reconnect and approve access.')
    channels = _json(requests.get('https://www.googleapis.com/youtube/v3/channels',
                                  params={'part': 'id,snippet', 'mine': 'true'},
                                  headers={'Authorization': f'Bearer {token}'}, timeout=(5, 20)))
    items = channels.get('items') or []
    if len(items) != 1 or not str(items[0].get('id') or '').startswith('UC'):
        raise SocialConfigError('Select one YouTube channel during Google consent, then reconnect.')
    channel = items[0]
    channel_id = channel['id']
    account, _ = SocialAccount.objects.update_or_create(
        provider='youtube', provider_id=channel_id,
        defaults={'display_name': (channel.get('snippet') or {}).get('title') or channel_id,
                  'access_token_encrypted': '', 'refresh_token_encrypted': seal(refresh),
                  'oauth_scopes': str(token_data.get('scope') or ' '.join(GOOGLE_SCOPES)).split(),
                  'expires_at': None, 'connected': True})
    return account


def instagram_token(account):
    if account.provider != 'instagram' or not account.connected:
        raise SocialConfigError('Instagram account is disconnected.')
    now = timezone.now()
    if not account.expires_at or account.expires_at <= now:
        raise SocialConfigError('Instagram authorization expired. Reconnect the account.')
    token = unseal(account.access_token_encrypted)
    if account.expires_at > now + timedelta(days=7):
        return token
    updated = _json(requests.get('https://graph.instagram.com/refresh_access_token',
                                 params={'grant_type': 'ig_refresh_token',
                                         'access_token': token}, timeout=(5, 20)))
    if not updated.get('access_token') or not updated.get('expires_in'):
        raise SocialConfigError('Instagram token renewal failed. Reconnect the account.')
    account.access_token_encrypted = seal(updated['access_token'])
    account.expires_at = now + timedelta(seconds=int(updated['expires_in']))
    account.save(update_fields=['access_token_encrypted', 'expires_at', 'updated_at'])
    return updated['access_token']
