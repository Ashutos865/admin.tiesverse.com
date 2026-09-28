"""Read owned Instagram media through Meta's official Instagram Login API."""

import os
from datetime import datetime, timedelta, timezone as dt_timezone
from urllib.parse import urlparse

import requests
from django.utils.dateparse import parse_datetime
from django.utils import timezone

from .models import SocialAccount, SocialAutomationConfig, SocialPublication, SocialRoute
from .social_schedule import reserve_slot
from .social_connections import instagram_token
from .social_errors import SocialConfigError

GRAPH_HOST = 'https://graph.instagram.com'
MEDIA_FIELDS = 'id,caption,media_type,media_product_type,permalink,timestamp'
DETAIL_FIELDS = 'id,media_type,media_url,children{id,media_type,media_url}'


def social_settings():
    config = SocialAutomationConfig.objects.filter(pk=1).first()
    return {
        'enabled': config.enabled if config else os.environ.get('SOCIAL_PUBLISHING_ENABLED') == '1',
        'public_allowed': os.environ.get('SOCIAL_YT_PUBLIC_ALLOWED') == '1',
        'auto_public': os.environ.get('SOCIAL_AUTO_PUBLIC') == '1',
        'auto_approve': os.environ.get('SOCIAL_AUTO_APPROVE') == '1',
        'rights_attested': os.environ.get('SOCIAL_RIGHTS_ATTESTED') == '1',
        'monthly_limit': config.monthly_upload_limit if config else max(0, int(os.environ.get('SOCIAL_MONTHLY_UPLOAD_LIMIT', '20'))),
    }


def connection_status():
    cfg = social_settings()
    now = timezone.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return {
        'enabled': cfg['enabled'],
        'instagram_ready': SocialAccount.objects.filter(provider='instagram', connected=True).exists(),
        'youtube_ready': SocialAccount.objects.filter(
            provider='youtube', connected=True).exists(),
        'active_routes': SocialRoute.objects.filter(
            enabled=True, source__connected=True,
            destination__connected=True).count(),
        'public_uploads': cfg['public_allowed'] and cfg['auto_public'],
        'public_allowed': cfg['public_allowed'],
        'auto_approve': cfg['auto_approve'] and cfg['rights_attested'],
        'monthly_uploads': SocialPublication.objects.filter(
            upload_started=True, upload_started_at__gte=month_start).count(),
        'monthly_limit': cfg['monthly_limit'],
    }


def _graph_get(path, account, *, fields=None, params=None):
    token = instagram_token(account)
    version = os.environ.get('SOCIAL_IG_GRAPH_VERSION', 'v24.0').strip()
    if not version.startswith('v') or not version[1:].replace('.', '').isdigit():
        raise SocialConfigError('Invalid Instagram Graph API version.')
    query = {'fields': fields, **(params or {})}
    response = requests.get(
        f'{GRAPH_HOST}/{version}/{path.lstrip("/")}',
        params={k: v for k, v in query.items() if v is not None},
        headers={'Authorization': f'Bearer {token}'}, timeout=(5, 20),
    )
    response.raise_for_status()
    return response.json()


def fetch_media_detail(media_id, account):
    if not str(media_id).isdigit():
        raise ValueError('Invalid Instagram media ID.')
    return _graph_get(str(media_id), account, fields=DETAIL_FIELDS)


def media_parts(detail):
    """Return ordered source parts without persisting short-lived CDN URLs."""
    if detail.get('media_type') == 'CAROUSEL_ALBUM':
        parts = detail.get('children', {}).get('data', [])
    else:
        parts = [detail]
    if not parts or len(parts) > 20:
        raise ValueError('No media, or more than 20 carousel parts.')
    result = []
    for part in parts:
        kind = part.get('media_type')
        if kind not in ('IMAGE', 'VIDEO') or not part.get('media_url'):
            raise ValueError('Instagram did not provide a usable media URL for every part.')
        result.append({'id': str(part.get('id') or ''), 'type': kind,
                       'url': part['media_url']})
    return result


def _youtube_description(caption, permalink):
    raw = caption.replace('<', '').replace('>', '')
    suffix = ('\n\nSource: ' + permalink) if permalink else ''
    room = max(0, 5000 - len(suffix.encode('utf-8')))
    return raw.encode('utf-8')[:room].decode('utf-8', 'ignore') + suffix


def sync_owned_media(max_pages=1, *, include_public=False, due_before=None):
    cfg = social_settings()
    if not cfg['enabled']:
        raise SocialConfigError('Social publishing is disabled.')
    routes = list(SocialRoute.objects.select_related('source', 'destination').filter(
        enabled=True, source__connected=True, destination__connected=True))
    if not routes:
        raise SocialConfigError('Enable at least one route between connected accounts.')
    by_source = {}
    for route in routes:
        if route.ends_at and route.ends_at <= timezone.now():
            continue
        if route.source.source_mode == 'public' and not include_public:
            continue
        if due_before and route.source.last_synced_at and route.source.last_synced_at > due_before:
            continue
        if (due_before and route.source.connection_error and route.source.last_synced_at
                and route.source.last_synced_at > timezone.now() - timedelta(minutes=15)):
            continue
        by_source.setdefault(route.source_id, []).append(route)
    try:
        account_limit = min(4, max(1, int(os.environ.get('SOCIAL_SYNC_ACCOUNTS_PER_RUN', '2'))))
    except ValueError as exc:
        raise SocialConfigError('SOCIAL_SYNC_ACCOUNTS_PER_RUN must be a number.') from exc
    source_routes_list = sorted(
        by_source.values(),
        key=lambda group: (group[0].source.last_synced_at is not None,
                           group[0].source.last_synced_at or datetime.min.replace(tzinfo=dt_timezone.utc),
                           group[0].source.pk),
    )[:account_limit]
    discovered = 0
    errors = []
    for source_routes in source_routes_list:
        source = source_routes[0].source
        try:
            public_data = None
            if source.source_mode == 'public':
                from .social_public_source import list_public_posts
                public_data = list_public_posts(source.username)
                profile_id = str(public_data.get('profile_id') or '')
                if not profile_id.isdigit() or (source.provider_id.isdigit() and source.provider_id != profile_id):
                    raise SocialConfigError('Instagram account identity changed. Add the correct source again.')
                if SocialAccount.objects.filter(provider='instagram', provider_id=profile_id).exclude(pk=source.pk).exists():
                    raise SocialConfigError('This Instagram account is already connected. Use its existing routes.')
                source.provider_id = profile_id
                source.save(update_fields=['provider_id', 'updated_at'])
            else:
                profile = _graph_get('me', source, fields='id,username')
                if str(profile.get('id')) != source.provider_id:
                    raise SocialConfigError('Instagram account identity changed. Reconnect it.')
            after = None
            for _ in range(min(max_pages, 3)):
                data = public_data or _graph_get('me/media', source, fields=MEDIA_FIELDS,
                                                 params={'limit': 25, 'after': after})
                posts = sorted(data.get('data', []), key=lambda post: post.get('timestamp') or '')
                for post in posts:
                    media_id = str(post.get('id') or '')
                    published_at = parse_datetime(post['timestamp']) if post.get('timestamp') else None
                    if not media_id.isdigit() or not published_at or timezone.is_naive(published_at):
                        continue
                    caption = (post.get('caption') or '').strip()
                    first_line = next((line.strip() for line in caption.splitlines() if line.strip()), '')
                    title = (first_line.replace('<', '').replace('>', '') or 'Tiesverse on Instagram')[:100]
                    product = post.get('media_product_type') or ''
                    kind = post.get('media_type') or ''
                    supported = kind in ('IMAGE', 'VIDEO', 'CAROUSEL_ALBUM') and product != 'STORY'
                    for route in source_routes:
                        if not route.enabled_at or published_at < route.enabled_at:
                            continue
                        approve = (route.auto_approve or cfg['auto_approve']) and (route.rights_confirmed or cfg['rights_attested'])
                        publication, created = SocialPublication.objects.get_or_create(
                            instagram_account_id=source.provider_id,
                            instagram_media_id=media_id,
                            youtube_channel_id=route.destination.provider_id,
                            defaults={
                                'route': route,
                                'instagram_url': post.get('permalink') or '',
                                'media_type': kind,
                                'instagram_caption': caption,
                                'source_timestamp': published_at,
                                'youtube_title': title,
                                'youtube_description': _youtube_description(
                                    caption, post.get('permalink') or ''),
                                'youtube_privacy': route.youtube_privacy,
                                'made_for_kids': route.made_for_kids,
                                'keep_original_audio': route.keep_original_audio,
                                'metadata_required': route.rewrite_metadata,
                                'status': ('approved' if approve else 'review') if supported else 'skipped',
                                'rights_confirmed': supported and approve,
                                'approved_at': timezone.now() if supported and approve else None,
                                'error': '' if supported else 'Stories and unsupported formats need manual handling.',
                            },
                        )
                        if created and supported:
                            reserve_slot(publication)
                        discovered += int(created)
                if public_data:
                    break
                paging = data.get('paging') or {}
                next_url = paging.get('next') or ''
                parsed = urlparse(next_url)
                after = (paging.get('cursors') or {}).get('after') if (
                    parsed.scheme == 'https' and parsed.netloc == 'graph.instagram.com') else None
                if not posts or not after or len(posts) < 25:
                    break
            source.connection_error = ''
        except SocialConfigError as exc:
            source.connection_error = str(exc)[:350]
            errors.append(f'{source.display_name}: {source.connection_error}')
        except (requests.RequestException, ValueError):
            source.connection_error = 'Sync failed. Check Instagram access or reconnect this account.'
            errors.append(f'{source.display_name}: {source.connection_error}')
        finally:
            source.last_synced_at = timezone.now()
            source.save(update_fields=['last_synced_at', 'connection_error', 'updated_at'])
    return {'discovered': discovered, 'errors': errors,
            'checked_accounts': len(source_routes_list), 'active_sources': len(by_source)}
