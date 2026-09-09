"""Handing the phone app to the crew.

Two endpoints, both behind a login, so the APK is not simply sitting on the
open internet for anyone to download:

  GET /api/content/app/info/      what version is available, and how big
  GET /api/content/app/download/  the file itself

The APK is a plain file on the server (APP_APK_PATH). Nothing here touches the
calendar, and nothing on the website changes because of it.
"""
import hashlib
import logging
import os

from django.conf import settings
from django.http import FileResponse, Http404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

logger = logging.getLogger(__name__)


def _apk_path():
    return (getattr(settings, 'APP_APK_PATH', '') or '').strip()


def _details():
    """What we can say about the file on disk, or None when there is none."""
    path = _apk_path()
    if not path or not os.path.isfile(path):
        return None
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        return {
            'available': True,
            'size_bytes': size,
            'size_mb': round(size / 1048576, 1),
            'version': getattr(settings, 'APP_APK_VERSION', '') or '1.0',
            # So somebody can check the file they downloaded is the file we
            # published, byte for byte.
            'sha256': digest,
            'updated_at': int(os.path.getmtime(path)),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning('could not read the APK at %s: %s', path, exc)
        return None


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def app_info(request):
    """Is there an app to download, and what is it?"""
    info = _details()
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
    path = _apk_path()
    if not path or not os.path.isfile(path):
        raise Http404('The app has not been published yet.')
    version = getattr(settings, 'APP_APK_VERSION', '') or '1.0'
    resp = FileResponse(
        open(path, 'rb'),
        as_attachment=True,
        filename=f'tiesverse-content-{version}.apk',
        content_type='application/vnd.android.package-archive',
    )
    # A phone should not cache a stale build silently.
    resp['Cache-Control'] = 'no-store'
    logger.info('APK downloaded by %s', getattr(request.user, 'username', '?'))
    return resp
