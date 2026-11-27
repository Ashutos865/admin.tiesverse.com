"""Where the phone app tells us what happened when it tried to set up
notifications.

Nobody can attach a debugger to a crew member's phone. Until now, a phone that
failed to register left no trace anywhere: the app showed a message, the person
did not quote it, and the server saw nothing. This endpoint closes that gap.
The app posts one line per step — plugin loaded, permission state, what
Firebase said, whether the server was reached — and each line lands in the
service log, where it can be read with journalctl.

Nothing is stored in the database and nothing else reads these lines. It is a
diagnostic channel, deliberately boring.
"""
import json
import logging

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

log = logging.getLogger('content_app.push.diag')

# A single greppable marker, so one command finds every line:
#   journalctl -u tiesverse-admin | grep PUSHDIAG
MARK = 'PUSHDIAG'


class PushDiagView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        d = request.data if isinstance(request.data, dict) else {}
        line = {
            'user': getattr(request.user, 'username', '?'),
            'app': str(d.get('app', ''))[:20],
            'attempt': str(d.get('attempt', ''))[:40],
            'step': str(d.get('step', ''))[:40],
            'detail': str(d.get('detail', ''))[:1500],
            'ua': (request.META.get('HTTP_USER_AGENT', '') or '')[:160],
        }
        # One JSON object per line, so it can be parsed as well as read.
        log.warning('%s %s', MARK, json.dumps(line, ensure_ascii=False))
        return Response({'ok': True})
