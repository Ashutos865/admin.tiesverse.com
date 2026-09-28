"""Bounded, single-job renderer and private YouTube uploader."""

import ipaddress
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
import httplib2
from google_auth_httplib2 import AuthorizedHttp
from django.db.models import F, Q
from django.utils import timezone
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from PIL import Image

from .models import SocialAutomationConfig, SocialPublication, SocialRoute
from .social_connections import COMMENT_SCOPE, app_credentials, unseal
from .social_sync import SocialConfigError, _youtube_description, fetch_media_detail, media_parts, social_settings, sync_owned_media
from .social_schedule import due_at
from .social_metadata import MetadataRetry, generate_metadata

MAX_PARTS = 20
MAX_INPUT_BYTES = 300 * 1024 * 1024
MAX_OUTPUT_BYTES = 200 * 1024 * 1024
ALLOWED_MEDIA_DOMAINS = ('fbcdn.net', 'cdninstagram.com', 'instagram.com')


def _safe_media_url(url):
    parsed = urlparse(url)
    host = (parsed.hostname or '').lower().rstrip('.')
    if parsed.scheme != 'https' or parsed.port not in (None, 443) or parsed.username:
        raise ValueError('Media URL must use HTTPS.')
    if not any(host == domain or host.endswith('.' + domain)
               for domain in ALLOWED_MEDIA_DOMAINS):
        raise ValueError('Media URL is not on an approved Instagram CDN.')
    for address in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(address[4][0]).is_global:
            raise ValueError('Media URL resolved to a non-public address.')
    return url


def _download_media(url, path, remaining):
    deadline = time.monotonic() + 90
    with requests.Session() as session:
        for _ in range(4):
            _safe_media_url(url)
            response = session.get(url, stream=True, timeout=(5, 30), allow_redirects=False)
            if response.status_code in (301, 302, 303, 307, 308):
                url = urljoin(url, response.headers.get('Location') or '')
                response.close()
                continue
            response.raise_for_status()
            if int(response.headers.get('Content-Length') or 0) > remaining:
                response.close()
                raise ValueError('Instagram media exceeds the per-job size limit.')
            size = 0
            with response, open(path, 'wb') as out:
                for chunk in response.iter_content(256 * 1024):
                    if time.monotonic() > deadline:
                        raise ValueError('Media download exceeded the 90-second limit.')
                    size += len(chunk)
                    if size > remaining:
                        raise ValueError('Instagram media exceeds the per-job size limit.')
                    out.write(chunk)
            if not size:
                raise ValueError('Instagram supplied an empty media file.')
            return size
    raise ValueError('Too many Instagram media redirects.')


def _ffmpeg(args, timeout=600):
    binary = shutil.which('ffmpeg')
    if not binary:
        raise SocialConfigError('FFmpeg is not installed on this worker.')
    result = subprocess.run([binary, '-hide_banner', '-loglevel', 'error', '-nostdin',
                             '-filter_threads', '1', '-threads', '1', '-y', *args], capture_output=True,
                            text=True, timeout=timeout, check=False)
    if result.returncode:
        raise ValueError('FFmpeg could not render this post: ' + result.stderr[-300:])


def _check_source(path, kind):
    if kind == 'IMAGE':
        with Image.open(path) as image:
            if image.width * image.height > 25_000_000 or max(image.size) > 8000:
                raise ValueError('Image dimensions exceed the render limit.')
            image.verify()
        return 4.0
    probe = shutil.which('ffprobe')
    if not probe:
        raise SocialConfigError('FFprobe is required for safe video processing.')
    result = subprocess.run([probe, '-v', 'error', '-select_streams', 'v:0',
                             '-show_entries', 'stream=width,height:format=duration',
                             '-of', 'json', str(path)],
                            capture_output=True, text=True, timeout=30, check=False)
    if result.returncode:
        raise ValueError('Instagram video could not be inspected.')
    streams = json.loads(result.stdout).get('streams') or []
    if not streams or int(streams[0].get('width') or 0) > 3840 or int(streams[0].get('height') or 0) > 3840:
        raise ValueError('Video dimensions exceed the render limit.')
    duration = float(json.loads(result.stdout).get('format', {}).get('duration') or 0)
    if duration <= 0 or duration > 180:
        raise ValueError('Video duration must be at most three minutes.')
    return duration


def render_media(parts, workdir, keep_audio=False):
    if not parts or len(parts) > MAX_PARTS:
        raise ValueError('Post has no usable media, or too many parts.')
    if shutil.disk_usage(workdir).free < 2 * 1024 ** 3:
        raise SocialConfigError('Less than 2 GiB free disk; rendering paused.')
    outputs = []
    used = 0
    total_duration = 0
    deadline = time.monotonic() + 1200
    video_filter = ('scale=720:1280:force_original_aspect_ratio=decrease,'
                    'pad=720:1280:(ow-iw)/2:(oh-ih)/2:color=0x101819,'
                    'setsar=1,fps=25,format=yuv420p')
    for index, part in enumerate(parts):
        if time.monotonic() >= deadline:
            raise ValueError('Render exceeded the per-job time limit.')
        kind = part['type']
        source = Path(workdir) / f'source-{index}'
        used += _download_media(part['url'], source, MAX_INPUT_BYTES - used)
        total_duration += _check_source(source, kind)
        if total_duration > 180:
            raise ValueError('Combined post duration exceeds three minutes.')
        segment = Path(workdir) / f'segment-{index}.mp4'
        input_args = (['-loop', '1', '-t', '4', '-i', str(source)] if kind == 'IMAGE'
                      else ['-i', str(source), '-t', '180'])
        audio_args = [] if (keep_audio and len(parts) == 1 and kind == 'VIDEO') else ['-an']
        _ffmpeg([*input_args, '-vf', video_filter, '-c:v', 'libx264', '-threads:v', '1', '-preset', 'veryfast',
                 '-crf', '28', '-pix_fmt', 'yuv420p', '-r', '25', *audio_args,
                 '-movflags', '+faststart', str(segment)], timeout=max(1, min(600, deadline - time.monotonic())))
        source.unlink(missing_ok=True)
        outputs.append(segment)
    if len(outputs) == 1:
        result = outputs[0]
    else:
        listing = Path(workdir) / 'segments.txt'
        listing.write_text(''.join("file '" + str(p).replace('\\', '/').replace("'", "'\\''") + "'\n"
                                   for p in outputs), encoding='utf-8')
        result = Path(workdir) / 'ready.mp4'
        _ffmpeg(['-f', 'concat', '-safe', '0', '-i', str(listing), '-c', 'copy',
                 '-movflags', '+faststart', str(result)], timeout=max(1, min(600, deadline - time.monotonic())))
    if result.stat().st_size > MAX_OUTPUT_BYTES:
        raise ValueError('Rendered video exceeds the 200 MiB no-extra-cost cap.')
    return result


def _active_route(publication):
    route = SocialRoute.objects.select_related('source', 'destination').filter(
        pk=publication.route_id).first()
    if (route is None or not route.enabled or not route.source.connected
            or not route.destination.connected
            or route.source.provider != 'instagram' or route.destination.provider != 'youtube'
            or route.source.provider_id != publication.instagram_account_id
            or route.destination.provider_id != publication.youtube_channel_id):
        raise SocialConfigError('This publishing route is disabled or disconnected.')
    return route


def _youtube_client(publication):
    route = _active_route(publication)
    client_id, client_secret = app_credentials('youtube')
    credentials = Credentials(
        token=None, refresh_token=unseal(route.destination.refresh_token_encrypted),
        token_uri='https://oauth2.googleapis.com/token',
        client_id=client_id, client_secret=client_secret,
        scopes=['https://www.googleapis.com/auth/youtube.upload',
                'https://www.googleapis.com/auth/youtube.readonly',
                *([COMMENT_SCOPE] if COMMENT_SCOPE in route.destination.oauth_scopes else [])],
    )
    client = build('youtube', 'v3', http=AuthorizedHttp(credentials, http=httplib2.Http(timeout=60)), cache_discovery=False)
    channels = client.channels().list(part='id', mine=True).execute().get('items', [])
    if len(channels) != 1 or channels[0].get('id') != route.destination.provider_id:
        raise SocialConfigError('YouTube channel identity is ambiguous or changed. Reconnect it.')
    return client


def _monthly_uploads():
    now = timezone.now()
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return SocialPublication.objects.filter(upload_started=True, upload_started_at__gte=first).count()


def upload_to_youtube(publication, video_path):
    cfg = social_settings()
    limit = cfg.get('monthly_limit', max(0, int(os.environ.get('SOCIAL_MONTHLY_UPLOAD_LIMIT', '20'))))
    if _monthly_uploads() >= limit:
        raise SocialConfigError('Monthly upload cap reached; no YouTube request was made.')
    visibility = publication.youtube_privacy
    if visibility not in ('private', 'unlisted', 'public'):
        raise SocialConfigError('Invalid YouTube visibility setting.')
    if visibility == 'public' and not cfg['public_allowed']:
        raise SocialConfigError('Public upload blocked until the YouTube API audit is confirmed.')
    client = _youtube_client(publication)
    request = client.videos().insert(
        part='snippet,status',
        body={
            'snippet': {'title': publication.youtube_title,
                        'description': publication.youtube_description,
                        'tags': getattr(publication, 'youtube_tags', []),
                        'categoryId': '22'},
            'status': {'privacyStatus': visibility,
                       'selfDeclaredMadeForKids': publication.made_for_kids},
        },
        media_body=MediaFileUpload(str(video_path), mimetype='video/mp4',
                                   chunksize=8 * 1024 * 1024, resumable=True),
    )
    # From this point, an interrupted response may mean an upload succeeded.
    # Never blindly retry a second insert for this source post.
    SocialPublication.objects.filter(pk=publication.pk).update(
        upload_started=True, upload_started_at=timezone.now())
    response = None
    deadline = time.monotonic() + 900
    while response is None:
        if time.monotonic() >= deadline:
            raise ValueError('Upload exceeded the 15-minute limit. Check Studio before resolving.')
        _, response = request.next_chunk(num_retries=3)
    video_id = response.get('id')
    if not video_id:
        raise ValueError('YouTube returned no video ID. Check Studio before retrying.')
    return video_id, visibility


def prepare_one_metadata():
    if not social_settings()['enabled']:
        return None
    item = SocialPublication.objects.select_related('route').filter(
        status__in=('review', 'approved'), upload_started=False, metadata_required=True,
        metadata_status__in=('pending', 'failed'), route__enabled=True,
        route__source__connected=True, route__destination__connected=True,
    ).filter(Q(metadata_retry_at__isnull=True, metadata_status='pending') |
             Q(metadata_retry_at__lte=timezone.now())).order_by('created_at').first()
    if not item:
        return None
    claimed = SocialPublication.objects.filter(pk=item.pk, metadata_status=item.metadata_status).update(
        metadata_status='processing', metadata_claimed_at=timezone.now())
    if not claimed:
        return None
    claimed_item = SocialPublication.objects.filter(
        pk=item.pk, metadata_status='processing', status__in=('review', 'approved'))
    try:
        metadata = generate_metadata(item)
        if metadata['needs_review']:
            claimed_item.update(
                status='review', metadata_status='needs_review', metadata_error=metadata['review_reason'],
                metadata_claimed_at=None, metadata_retry_at=None)
        else:
            description = metadata['description'] + '\n\n' + ' '.join(metadata['hashtags'])
            claimed_item.update(
                youtube_title=metadata['title'], youtube_description=_youtube_description(description, item.instagram_url),
                alternate_titles=metadata['alternate_titles'], youtube_tags=metadata['tags'],
                youtube_hashtags=metadata['hashtags'], first_comment=metadata['first_comment'],
                metadata_status='ready', metadata_error='', metadata_claimed_at=None, metadata_retry_at=None)
    except MetadataRetry as exc:
        claimed_item.update(
            metadata_status='failed', metadata_error=str(exc)[:350], metadata_claimed_at=None,
            metadata_retry_at=exc.retry_at)
    except SocialConfigError as exc:
        claimed_item.update(
            status='review', metadata_status='failed', metadata_claimed_at=None, metadata_retry_at=None,
            metadata_error=str(exc)[:350])
    except Exception:
        claimed_item.update(
            status='review', metadata_status='failed', metadata_claimed_at=None, metadata_retry_at=None,
            metadata_error='Metadata generation failed. Check the AI settings, add visual context, and generate again.')
    return item.pk


def post_first_comment(publication):
    try:
        route = _active_route(publication)
    except SocialConfigError:
        SocialPublication.objects.filter(pk=publication.pk).update(comment_error='Route paused after upload; comment draft retained.')
        return
    if not route.post_first_comment or not publication.first_comment or publication.comment_started:
        return
    if publication.made_for_kids or publication.status == 'uploaded_private':
        SocialPublication.objects.filter(pk=publication.pk).update(
            comment_error='Comment draft retained. Comments are not posted for private or made-for-kids uploads.')
        return
    if COMMENT_SCOPE not in route.destination.oauth_scopes:
        SocialPublication.objects.filter(pk=publication.pk).update(comment_error='Reconnect YouTube with comment access.')
        return
    try:
        client = _youtube_client(publication)
        claimed = SocialPublication.objects.filter(pk=publication.pk, comment_started=False).update(comment_started=True)
        if not claimed:
            return
        result = client.commentThreads().insert(part='snippet', body={'snippet': {
            'channelId': publication.youtube_channel_id, 'videoId': publication.youtube_video_id,
            'topLevelComment': {'snippet': {'textOriginal': publication.first_comment}},
        }}).execute()
        if not result.get('id'):
            raise ValueError('No comment ID returned.')
        SocialPublication.objects.filter(pk=publication.pk).update(youtube_comment_id=result['id'], comment_error='')
    except Exception:
        SocialPublication.objects.filter(pk=publication.pk).update(
            comment_error='Video uploaded. Comment may not have completed; check Studio before adding it manually.')


def discover_if_due():
    if not social_settings()['enabled']:
        return None
    config, _ = SocialAutomationConfig.objects.get_or_create(pk=1)
    now = timezone.now()
    requested = config.sync_requested_at and (not config.last_discovery_at or config.sync_requested_at > config.last_discovery_at)
    if requested:
        from .models import SocialAccount
        SocialAccount.objects.filter(provider='instagram', connected=True).update(last_synced_at=None)
    cutoff = now - timedelta(minutes=config.sync_interval_minutes)
    due_sources = SocialRoute.objects.filter(enabled=True, source__connected=True, destination__connected=True).filter(
        Q(source__last_synced_at__isnull=True) | Q(source__last_synced_at__lte=cutoff)).filter(
        Q(source__connection_error='') | Q(source__last_synced_at__isnull=True) |
        Q(source__last_synced_at__lte=now - timedelta(minutes=15))).filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=now))
    if not due_sources.exists():
        if requested:
            SocialAutomationConfig.objects.filter(pk=1).update(last_discovery_at=now)
        return None
    # Record the start time so a sync requested during this pass is not lost.
    SocialAutomationConfig.objects.filter(pk=1).update(last_discovery_at=now)
    try:
        return sync_owned_media(include_public=True, due_before=cutoff)
    except SocialConfigError as exc:
        return {'discovered': 0, 'errors': [str(exc)]}


def process_one():
    if not social_settings()['enabled']:
        return None
    now = timezone.now()
    candidates = SocialPublication.objects.select_related('route').filter(
        status='approved', upload_started=False, route__enabled=True,
        route__source__connected=True, route__destination__connected=True,
    ).filter(Q(scheduled_for__isnull=True) | Q(scheduled_for__lte=now)).filter(
        Q(metadata_required=False) | Q(metadata_status='ready')).order_by('scheduled_for', 'approved_at')[:100]
    candidate = next((item for item in candidates if (due := due_at(item, now)) and due <= now), None)
    if candidate is None:
        return None
    claimed = SocialPublication.objects.filter(pk=candidate.pk, status='approved',
                                                upload_started=False).update(
        status='processing', claimed_at=timezone.now(), attempts=F('attempts') + 1)
    if not claimed:
        return None
    publication = SocialPublication.objects.select_related(
        'route__source', 'route__destination').get(pk=candidate.pk)
    try:
        if not publication.rights_confirmed:
            raise ValueError('Publishing rights have not been confirmed.')
        route = _active_route(publication)
        if route.source.source_mode == 'public':
            from .social_public_source import public_media_detail
            shortcode = urlparse(publication.instagram_url).path.strip('/').split('/')[-1]
            detail = public_media_detail(shortcode, route.source)
        else:
            detail = fetch_media_detail(publication.instagram_media_id, route.source)
        parts = media_parts(detail)
        with tempfile.TemporaryDirectory(prefix='ties-social-') as workdir:
            video_path = render_media(parts, workdir, publication.keep_original_audio)
            # Check again after rendering: the operator may have paused the route.
            if not social_settings()['enabled']:
                raise SocialConfigError('Automation paused before upload.')
            _active_route(publication)
            route.refresh_from_db()
            publication.route = route
            due = due_at(publication)
            if not due or due > timezone.now():
                raise SocialConfigError('Route schedule changed before upload. Review and retry this post.')
            video_id, visibility = upload_to_youtube(publication, video_path)
        uploaded_at = timezone.now()
        SocialPublication.objects.filter(pk=publication.pk).update(
            status={'public': 'published', 'unlisted': 'uploaded_unlisted',
                    'private': 'uploaded_private'}[visibility],
            youtube_video_id=video_id,
            uploaded_at=uploaded_at,
            error='', claimed_at=None)
        SocialRoute.objects.filter(pk=route.pk).update(last_uploaded_at=uploaded_at)
        publication.refresh_from_db()
        post_first_comment(publication)
    except Exception as exc:  # Worker must retain the job for operator review.
        # Keep URLs, access tokens and upload session details out of admin errors.
        safe = ('YouTube upload may have completed. Check YouTube Studio before resolving.'
                if SocialPublication.objects.get(pk=publication.pk).upload_started
                else str(exc).split('https://', 1)[0].strip()[:350])
        SocialPublication.objects.filter(pk=publication.pk).update(
            status='failed', error=safe or 'Processing failed.', claimed_at=None)
    return publication.pk


def recover_stale_jobs():
    """Stop interrupted jobs; never automatically replay an attempted upload."""
    cutoff = timezone.now() - timedelta(hours=1)
    stale = SocialPublication.objects.filter(status='processing', claimed_at__lt=cutoff)
    pending = stale.filter(upload_started=False).update(
        status='failed', claimed_at=None, error='Worker stopped before YouTube upload. Safe to retry.')
    uncertain = stale.filter(upload_started=True).update(
        status='failed', claimed_at=None,
        error='Worker stopped during upload. Check YouTube Studio before resolving.')
    metadata = SocialPublication.objects.filter(metadata_status='processing',
                                                  metadata_claimed_at__lt=timezone.now() - timedelta(minutes=5)).update(
        metadata_status='pending', metadata_claimed_at=None)
    return pending + uncertain + metadata
