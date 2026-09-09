"""Telling a phone that something needs its owner.

New file, deliberately. Everything the calendar already does is untouched: the
triggers elsewhere are one line each, and every one of them is wrapped so that
a failure here can never break the action that caused it. Assigning somebody
must still succeed when their phone is off, unreachable, or thrown in a river.

Free to run. Firebase Cloud Messaging charges nothing to deliver a message, at
any volume. Nothing is stored on Google's side beyond the delivery itself; the
data stays on this server.

Switched off unless PUSH_ENABLED is on, so it cannot send anything until
somebody decides it should.
"""
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

FCM_URL = 'https://fcm.googleapis.com/fcm/send'

# The five things worth interrupting somebody for. Each is a switch a person
# can turn off; the key is what the settings screen stores.
KINDS = [
    ('assigned', 'When an item is assigned to me'),
    ('comment', 'When somebody comments on my item'),
    ('due', 'When my item is due tomorrow'),
    ('published', 'When my item is published'),
    ('approved', 'When my signup is approved'),
]
KIND_KEYS = [k for k, _ in KINDS]


def enabled():
    return bool(getattr(settings, 'PUSH_ENABLED', False)
                and getattr(settings, 'FCM_SERVER_KEY', ''))


def _wants(device, kind):
    """A person's own choice. Anything not explicitly switched off is on, so a
    phone registered before a new kind existed still gets it."""
    prefs = device.prefs or {}
    return prefs.get(kind, True) is not False


def send_to_member(member, kind, title, body, item_id=None, exclude_user_id=None):
    """Tell one member, on every phone they have registered.

    `exclude_user_id` is how we never notify somebody about their own action —
    the commonest way an app becomes annoying enough to be muted.

    Returns the number of phones reached. Never raises: a caller must be able
    to ignore the result entirely.
    """
    try:
        if not enabled() or member is None or kind not in KIND_KEYS:
            return 0
        from .models import PushDevice

        devices = list(PushDevice.objects.filter(member=member, is_active=True))
        if not devices:
            return 0

        key = getattr(settings, 'FCM_SERVER_KEY', '')
        sent = 0
        for d in devices:
            if exclude_user_id and d.user_id and d.user_id == exclude_user_id:
                continue          # they did it; they know
            if not _wants(d, kind):
                continue          # they asked not to hear about this
            payload = {
                'to': d.token,
                'notification': {'title': title, 'body': body},
                # What the app uses to open the right item when tapped.
                'data': {'kind': kind, 'item_id': str(item_id or '')},
                'android': {'priority': 'high'},
            }
            try:
                req = urllib.request.Request(
                    FCM_URL, data=json.dumps(payload).encode(),
                    headers={'Authorization': f'key={key}', 'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    result = json.loads(resp.read().decode() or '{}')
                if result.get('failure') and _is_gone(result):
                    # Google says this phone no longer exists. Forget it, or the
                    # list slowly fills with phones nobody owns any more.
                    d.is_active = False
                    d.save(update_fields=['is_active'])
                    continue
                d.last_used_at = timezone.now()
                d.save(update_fields=['last_used_at'])
                sent += 1
            except urllib.error.HTTPError as exc:
                if exc.code in (400, 404):
                    d.is_active = False
                    d.save(update_fields=['is_active'])
                else:
                    logger.warning('push to device %s failed: %s', d.id, exc)
            except Exception as exc:  # noqa: BLE001
                logger.warning('push to device %s failed: %s', d.id, exc)
        return sent
    except Exception as exc:  # noqa: BLE001 — a notification must never break a save
        logger.warning('push send failed (%s): %s', kind, exc)
        return 0


def _is_gone(result):
    """Did Google tell us this phone is unregistered?"""
    for r in (result.get('results') or []):
        if r.get('error') in ('NotRegistered', 'InvalidRegistration', 'MismatchSenderId'):
            return True
    return False


def notify_members(members, kind, title, body, item_id=None, exclude_user_id=None):
    """The same message to several people, each on their own phones, once."""
    seen, total = set(), 0
    for m in members or []:
        if m is None or m.id in seen:
            continue
        seen.add(m.id)
        total += send_to_member(m, kind, title, body, item_id=item_id,
                                exclude_user_id=exclude_user_id)
    return total


def item_audience(item):
    """Everybody on a content item, across all three tracks, with no repeats."""
    people, seen = [], set()
    for track in ('content_assignees', 'editor_assignees', 'graphics_assignees'):
        for m in getattr(item, track).all():
            if m.id not in seen:
                seen.add(m.id)
                people.append(m)
    return people
