"""Publish the Android app for authenticated OTA and direct installation.

The manifest and OTA download remain behind the portal login. A separate,
stable ``latest.apk`` route is public so a new device can install the current
signed build before it has a portal session.
"""
import hashlib
import json
import logging
import os
from functools import lru_cache

from django.conf import settings
from django.http import FileResponse, Http404
from django.urls import reverse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

logger = logging.getLogger(__name__)


def _apk_path():
    return (getattr(settings, 'APP_APK_PATH', '') or '').strip()


def _manifest_path():
    configured = (getattr(settings, 'APP_APK_MANIFEST_PATH', '') or '').strip()
    path = _apk_path()
    return configured or (f'{path}.json' if path else '')


def _release_config():
    """Read the atomically published sidecar, with env settings as fallback."""
    config = {
        'version_name': getattr(settings, 'APP_APK_VERSION', '') or '1.0.0',
        'version_code': getattr(settings, 'APP_APK_VERSION_CODE', 0) or 0,
        'minimum_supported_version_code': (
            getattr(settings, 'APP_APK_MIN_SUPPORTED_VERSION_CODE', 0) or 0
        ),
        'mandatory': bool(getattr(settings, 'APP_APK_MANDATORY', False)),
        'release_notes': getattr(settings, 'APP_APK_RELEASE_NOTES', '') or '',
    }
    path = _manifest_path()
    if not path or not os.path.isfile(path):
        return config
    try:
        with open(path, encoding='utf-8') as handle:
            published = json.load(handle)
        if not isinstance(published, dict):
            raise ValueError('the release manifest must be a JSON object')
        for key in config:
            if key in published:
                config[key] = published[key]
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        logger.warning('could not read the APK manifest at %s: %s', path, exc)
    return config


@lru_cache(maxsize=4)
def _digest(path, size, modified_ns):
    """Hash one immutable file revision without rereading it for every check."""
    digest = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _details(request=None):
    """What we can say about the file on disk, or None when there is none."""
    path = _apk_path()
    if not path or not os.path.isfile(path):
        return None
    try:
        size = os.path.getsize(path)
        stat = os.stat(path)
        digest = _digest(path, stat.st_size, stat.st_mtime_ns)
        release = _release_config()
        version_code = max(0, int(release['version_code']))
        minimum_code = max(0, int(release['minimum_supported_version_code']))
        version_name = str(release['version_name']).strip() or '1.0.0'
        download_path = reverse('content-app-update-download')
        public_download_path = reverse('content-app-latest-download')
        return {
            'available': True,
            'size_bytes': size,
            'size_mb': round(size / 1048576, 1),
            'version': version_name,
            'version_name': version_name,
            'version_code': version_code,
            'minimum_supported_version_code': minimum_code,
            'mandatory': bool(release['mandatory']),
            'release_notes': str(release['release_notes'] or ''),
            'download_url': (
                request.build_absolute_uri(download_path) if request is not None
                else download_path
            ),
            'public_download_url': (
                request.build_absolute_uri(public_download_path)
                if request is not None else public_download_path
            ),
            # So somebody can check the file they downloaded is the file we
            # published, byte for byte.
            'sha256': digest,
            'updated_at': int(stat.st_mtime),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning('could not read the APK at %s: %s', path, exc)
        return None


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def app_info(request):
    """Is there an app to download, and what is it?"""
    info = _details(request)
    if info is None:
        return Response({
            'available': False,
            'message': 'The app has not been published yet.',
        })
    return Response(info)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def app_download(request):
    """The APK itself. Signed in only — this is an internal tool."""
    details = _details(request)
    if details is None:
        raise Http404('The app has not been published yet.')
    response = _apk_response(
        details,
        filename=f'tiesverse-hq-{details["version_name"]}.apk',
    )
    logger.info('APK downloaded by %s', getattr(request.user, 'username', '?'))
    return response


def _apk_response(details, *, filename):
    """Stream the published build with integrity and cache-safety headers."""
    path = _apk_path()
    if not path or not os.path.isfile(path):
        raise Http404('The app has not been published yet.')
    resp = FileResponse(
        open(path, 'rb'),
        as_attachment=True,
        filename=filename,
        content_type='application/vnd.android.package-archive',
    )
    # A phone should not cache a stale build silently.
    resp['Cache-Control'] = 'no-store'
    resp['X-Checksum-SHA256'] = details['sha256']
    resp['ETag'] = f'"sha256:{details["sha256"]}"'
    return resp


@api_view(['GET'])
@permission_classes([AllowAny])
def app_latest_download(request):
    """Public, stable URL for the newest production-signed Android build."""
    details = _details(request)
    if details is None:
        raise Http404('The app has not been published yet.')
    logger.info('Latest APK downloaded from %s', request.META.get('REMOTE_ADDR', '?'))
    return _apk_response(details, filename='tiesverse-hq-latest.apk')
