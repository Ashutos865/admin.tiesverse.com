"""The notification sound, uploaded from the panel.

Two audiences, two rules:

  • the panel uploads a new sound — superadmin only, checked here;
  • the phone app asks what the current version is, and fetches it — signed in
    only, like everything else the app calls.

Why a version number rather than simply replacing a file: Android fixes a
notification channel's sound when the channel is first created and ignores
every change afterwards. The app therefore cannot swap the sound in place. It
notices the version has moved, creates a channel named after the new version,
and deletes the old one. The person sees one entry in their settings either way.

The server stores the original MP3, OGG, or WAV bytes. Both the download
response and the Android content provider identify the type from the file
signature, so the browser-provided filename and MIME type are never trusted.
"""
import logging
import time
from pathlib import Path

from django.db import IntegrityError, OperationalError, router, transaction
from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)

# A notification sound is short by nature. Anything larger is a mistake.
MAX_BYTES = 512 * 1024
ALLOWED = {'audio/mpeg', 'audio/mp3', 'audio/ogg', 'audio/wav', 'audio/x-wav'}
DEFAULT_TONE_PATH = Path(__file__).resolve().parent / 'assets' / 'faaah.mp3'
DEFAULT_TONE_NAME = 'faaah.mp3'
CREATE_ATTEMPTS = 5


def _current():
    """The newest tone, or None when none has been uploaded."""
    from .models import NotificationTone
    return NotificationTone.objects.order_by('-version').first()


def current_version():
    """The channel version that every newly sent push should advertise."""
    tone = _current()
    return tone.version if tone else 0


def _audio_content_type(audio):
    if audio[:4] == b'OggS':
        return 'audio/ogg'
    if audio[:4] == b'RIFF':
        return 'audio/wav'
    return 'audio/mpeg'


def _metadata(tone=None):
    if tone is None:
        size = DEFAULT_TONE_PATH.stat().st_size if DEFAULT_TONE_PATH.is_file() else 0
        return {
            'version': 0,
            'built_in': True,
            'filename': DEFAULT_TONE_NAME,
            'duration_ms': 1927,
            'size_bytes': size,
        }
    return {
        'version': tone.version,
        'built_in': False,
        'filename': tone.filename,
        'duration_ms': tone.duration_ms,
        'size_bytes': tone.size_bytes,
    }


def _create_tone(*, data, filename, duration_ms, uploaded_by_name):
    """Create the next version on the database selected by the app router.

    The unique version constraint is the final arbiter when two superadmins
    upload at the same moment. A losing request rereads the newest version and
    retries instead of returning a server error.
    """
    from .models import NotificationTone

    database = router.db_for_write(NotificationTone)
    for attempt in range(CREATE_ATTEMPTS):
        try:
            with transaction.atomic(using=database):
                tones = NotificationTone.objects.using(database)
                latest = tones.select_for_update().order_by('-version').first()
                version = (latest.version + 1) if latest else 1
                return tones.create(
                    version=version,
                    audio=data,
                    filename=filename,
                    duration_ms=duration_ms,
                    size_bytes=len(data),
                    uploaded_by_name=uploaded_by_name,
                )
        except IntegrityError:
            if attempt + 1 == CREATE_ATTEMPTS:
                raise
        except OperationalError as exc:
            if 'locked' not in str(exc).lower() or attempt + 1 == CREATE_ATTEMPTS:
                raise
        time.sleep(0.02 * (attempt + 1))
    raise RuntimeError('Could not allocate a notification tone version.')


class ToneAdminView(APIView):
    """GET — what the current sound is.  POST — replace it.  Superadmin only."""
    permission_classes = [IsAuthenticated]

    def _denied(self, request):
        if getattr(request.user, 'is_superuser', False):
            return None
        return Response(
            {'error': 'Only a superadmin can change the notification sound.'},
            status=403)

    def get(self, request):
        denied = self._denied(request)
        if denied:
            return denied
        from .models import NotificationTone

        rows = list(NotificationTone.objects.all()[:10])
        return Response({'current': _metadata(rows[0] if rows else None), 'tones': [{
            'version': t.version,
            'filename': t.filename,
            'duration_ms': t.duration_ms,
            'size_bytes': t.size_bytes,
            'by': t.uploaded_by_name or '—',
            'at': t.created_at,
            'current': i == 0,
        } for i, t in enumerate(rows)]})

    def post(self, request):
        denied = self._denied(request)
        if denied:
            return denied
        from .models import NotificationTone

        f = request.FILES.get('audio')
        if f is None:
            return Response({'error': 'Choose a sound file.'}, status=400)
        if f.size > MAX_BYTES:
            return Response(
                {'error': f'That file is {f.size // 1024} KB. A notification '
                          f'sound must be under {MAX_BYTES // 1024} KB.'}, status=400)
        data = f.read()
        if not data:
            return Response({'error': 'That file is empty.'}, status=400)

        # Check it is audio by its own contents, not by what the upload claims:
        # a content type is whatever the browser felt like sending.
        if not (data[:3] == b'ID3' or data[:2] in (b'\xff\xfb', b'\xff\xf3', b'\xff\xf2')
                or data[:4] == b'OggS' or data[:4] == b'RIFF'):
            return Response(
                {'error': 'That does not look like an audio file. '
                          'Use an MP3, OGG or WAV.'}, status=400)

        tone = _create_tone(
            data=data,
            filename=(f.name or 'tone')[:200],
            duration_ms=int(request.data.get('duration_ms') or 0),
            uploaded_by_name=(getattr(request.user, 'get_full_name', lambda: '')()
                              or request.user.username or '')[:120],
        )
        version = tone.version
        logger.info('notification tone v%s uploaded by %s (%s bytes)',
                    version, request.user.username, len(data))
        return Response({
            'ok': True,
            'current': _metadata(tone),
        })


class ToneCurrentView(APIView):
    """What sound the phone should be using. Signed in only.

    The app calls this at startup. When the version differs from what it holds,
    it fetches the file below and rebuilds its notification channel.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(_metadata(_current()))


class ToneDownloadView(APIView):
    """The sound file itself. Signed in only — the app, or the panel to play it."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        t = _current()
        if t is None:
            if not DEFAULT_TONE_PATH.is_file():
                return Response({'error': 'The built-in sound is unavailable.'}, status=404)
            audio = DEFAULT_TONE_PATH.read_bytes()
        else:
            audio = bytes(t.audio)
        resp = HttpResponse(audio, content_type=_audio_content_type(audio))
        resp['Content-Length'] = str(len(audio))
        resp['Cache-Control'] = 'no-store'
        return resp
