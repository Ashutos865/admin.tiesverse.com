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

The file is converted before it gets here. The server has no audio tools, and
installing them on a live machine to handle an occasional upload would be a
poor trade — the panel sends something Android can already play.
"""
import logging

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)

# A notification sound is short by nature. Anything larger is a mistake.
MAX_BYTES = 512 * 1024
ALLOWED = {'audio/mpeg', 'audio/mp3', 'audio/ogg', 'audio/wav', 'audio/x-wav'}


def _current():
    """The newest tone, or None when none has been uploaded."""
    from .models import NotificationTone
    return NotificationTone.objects.order_by('-version').first()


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

        rows = NotificationTone.objects.all()[:10]
        return Response({'tones': [{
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

        latest = _current()
        version = (latest.version + 1) if latest else 1
        NotificationTone.objects.create(
            version=version,
            audio=data,
            filename=(f.name or 'tone')[:200],
            duration_ms=int(request.data.get('duration_ms') or 0),
            size_bytes=len(data),
            uploaded_by_name=(getattr(request.user, 'get_full_name', lambda: '')()
                              or request.user.username or '')[:120],
        )
        logger.info('notification tone v%s uploaded by %s (%s bytes)',
                    version, request.user.username, len(data))
        return Response({'ok': True, 'version': version, 'size_bytes': len(data)})


class ToneCurrentView(APIView):
    """What sound the phone should be using. Signed in only.

    The app calls this at startup. When the version differs from what it holds,
    it fetches the file below and rebuilds its notification channel.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        t = _current()
        if t is None:
            # No upload yet: the app keeps the tone built into it.
            return Response({'version': 0, 'built_in': True})
        return Response({
            'version': t.version,
            'built_in': False,
            'size_bytes': t.size_bytes,
            'filename': t.filename,
        })


class ToneDownloadView(APIView):
    """The sound file itself. Signed in only — the app, or the panel to play it."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        t = _current()
        if t is None:
            return Response({'error': 'No sound has been uploaded.'}, status=404)
        audio = bytes(t.audio)
        resp = HttpResponse(audio, content_type='audio/mpeg')
        resp['Content-Length'] = str(len(audio))
        resp['Cache-Control'] = 'no-store'
        return resp
