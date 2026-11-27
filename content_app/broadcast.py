"""Sending a notification by hand, from the panel.

Superadmin only, and checked here rather than trusted from the page: hiding a
button is not security, the server refusing the request is.

A notification cannot be recalled once delivered, so this file is deliberately
strict about what it accepts — an empty title, an empty message, or nobody to
send to are all refused before anything leaves. Every send is written down.

Nothing else in the app changes. Automatic notifications, the calendar and the
phone app are untouched; this is a way in beside them.
"""
import logging

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)

# Android trims beyond roughly these, so refusing longer text is kinder than
# letting somebody write a paragraph that arrives cut in half.
MAX_TITLE = 65
MAX_BODY = 240
# One person sending by hand should not be able to mail a thousand phones by
# accident. Far above the size of the team, low enough to catch a mistake.
MAX_DEVICES = 500


def _denied(request):
    """None when this person may send; a 403 response when they may not."""
    if getattr(request.user, 'is_superuser', False):
        return None
    return Response(
        {'error': 'Only a superadmin can send notifications.'}, status=403)


class PushRecipientsView(APIView):
    """Who can be sent to: everybody with the app installed.

    Somebody without the app is listed too, marked as unreachable, so the page
    can show why they cannot be picked instead of quietly omitting them.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        denied = _denied(request)
        if denied:
            return denied
        from career_app.models import OnboardingSubmission
        from .models import PushDevice

        devices = (PushDevice.objects.filter(is_active=True)
                   .select_related('member').order_by('member__candidate_name'))
        by_member = {}
        for d in devices:
            by_member.setdefault(d.member_id, []).append(d)

        people = []
        for member_id, ds in by_member.items():
            m = ds[0].member
            people.append({
                'member_id': member_id,
                'name': (m.candidate_name or '').strip() or f'Member {member_id}',
                'email': (m.candidate_email or '').strip(),
                'devices': len(ds),
                'device_names': [d.device_name or d.platform for d in ds],
                'last_seen': max((d.last_used_at or d.created_at) for d in ds),
            })
        people.sort(key=lambda p: p['name'].lower())

        # How many members exist at all, so the page can say "9 of 70 have the
        # app" rather than leaving somebody to wonder where everyone is.
        total_members = OnboardingSubmission.objects.filter(status='verified').count()
        return Response({
            'people': people,
            'total_with_app': len(people),
            'total_members': total_members,
        })


class PushBroadcastView(APIView):
    """GET — what has been sent by hand.  POST — send one."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        denied = _denied(request)
        if denied:
            return denied
        from .models import PushBroadcast

        rows = PushBroadcast.objects.all()[:50]
        return Response({'sent': [{
            'id': r.id,
            'title': r.title,
            'body': r.body,
            'by': r.sent_by_name or '—',
            'targeted': r.devices_targeted,
            'reached': r.devices_reached,
            'recipients': r.recipients,
            'at': r.created_at,
        } for r in rows]})

    def post(self, request):
        denied = _denied(request)
        if denied:
            return denied
        from .models import PushBroadcast, PushDevice
        from . import push

        title = str(request.data.get('title') or '').strip()
        body = str(request.data.get('body') or '').strip()
        member_ids = request.data.get('member_ids') or []
        everyone = bool(request.data.get('everyone'))

        # Refuse before anything leaves: a notification cannot be recalled.
        if not title:
            return Response({'error': 'Give it a title.'}, status=400)
        if not body:
            return Response({'error': 'Write a message.'}, status=400)
        if len(title) > MAX_TITLE:
            return Response(
                {'error': f'The title is too long ({len(title)}). '
                          f'Android shows about {MAX_TITLE} characters.'}, status=400)
        if len(body) > MAX_BODY:
            return Response(
                {'error': f'The message is too long ({len(body)}). '
                          f'Android shows about {MAX_BODY} characters.'}, status=400)
        if not push.enabled():
            return Response(
                {'error': 'Notifications are switched off on the server.'}, status=400)

        devices = PushDevice.objects.filter(is_active=True).select_related('member')
        if not everyone:
            ids = [int(i) for i in member_ids if str(i).isdigit()]
            if not ids:
                return Response({'error': 'Choose who it goes to.'}, status=400)
            devices = devices.filter(member_id__in=ids)
        devices = list(devices)

        if not devices:
            return Response(
                {'error': 'None of those people have the app installed.'}, status=400)
        if len(devices) > MAX_DEVICES:
            return Response(
                {'error': f'That is {len(devices)} phones, more than the '
                          f'{MAX_DEVICES} allowed in one send.'}, status=400)

        reached, targeted = push.send_to_devices(devices, title, body)

        # Names, not ids: the record should still read sensibly after somebody
        # leaves and their member row is gone.
        names = sorted({(d.member.candidate_name or '').strip()
                        or f'Member {d.member_id}' for d in devices})
        PushBroadcast.objects.create(
            sent_by=request.user,
            sent_by_name=(getattr(request.user, 'get_full_name', lambda: '')()
                          or request.user.username or '')[:120],
            title=title, body=body,
            devices_targeted=targeted, devices_reached=reached,
            recipients=names,
        )
        logger.info('broadcast by %s to %s phones (%s reached): %s',
                    request.user.username, targeted, reached, title[:60])
        return Response({'sent': True, 'targeted': targeted,
                         'reached': reached, 'recipients': names})
