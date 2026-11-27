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
import os
import urllib.error
import urllib.request

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

# Firebase's current send endpoint. The legacy 'server key' API it replaced was
# switched off in 2024, so a key alone is no longer enough: each request is
# signed with a short-lived token minted from the service-account file.
FCM_SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'

_creds = None


def _access_token():
    """A short-lived Google token, refreshed as needed. None when unconfigured."""
    global _creds
    path = (getattr(settings, 'FCM_KEY_FILE', '') or '').strip()
    if not path or not os.path.isfile(path):
        return None, ''
    try:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
        if _creds is None:
            _creds = service_account.Credentials.from_service_account_file(
                path, scopes=[FCM_SCOPE])
        if not _creds.valid:
            _creds.refresh(Request())
        return _creds.token, _creds.project_id
    except Exception as exc:  # noqa: BLE001
        logger.warning('could not authenticate to Firebase: %s', exc)
        return None, ''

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
DATA_NOTIFICATION_CAPABILITY = 'data_notifications_v1'
CAPABILITIES_PREF_KEY = '_capabilities'


def enabled():
    path = (getattr(settings, 'FCM_KEY_FILE', '') or '').strip()
    return bool(getattr(settings, 'PUSH_ENABLED', False) and path and os.path.isfile(path))


def _wants(device, kind):
    """A person's own choice. Anything not explicitly switched off is on, so a
    phone registered before a new kind existed still gets it."""
    prefs = device.prefs or {}
    return prefs.get(kind, True) is not False


def supports_data_notifications(device):
    """Whether this registration belongs to an app with the native receiver."""
    capabilities = (device.prefs or {}).get(CAPABILITIES_PREF_KEY, [])
    return DATA_NOTIFICATION_CAPABILITY in capabilities


def registration_prefs(existing, raw_capabilities):
    """Return prefs with only server-recognised native capabilities recorded."""
    if not isinstance(raw_capabilities, (list, tuple)):
        raise ValueError('Capabilities must be a list.')
    allowed = {
        str(value) for value in raw_capabilities
        if str(value) == DATA_NOTIFICATION_CAPABILITY
    }
    prefs = dict(existing or {})
    prefs[CAPABILITIES_PREF_KEY] = sorted(allowed)
    return prefs


def _message_payload(
    device_token, title, body, kind, item_id=None, *, data_notifications=False,
):
    """Build a capability-gated FCM message.

    An FCM notification payload bypasses ``onMessageReceived`` while the app is
    in the background. That would leave Firebase choosing a hard-coded channel
    and make an admin-selected sound impossible. A high-priority data message
    reaches the service in foreground and background, where the app can sync
    the current tone and post the notification itself. Older installations do
    not have that receiver, so they retain the legacy notification payload and
    continue to show notifications with the bundled sound.
    """
    from .tone import current_version

    message = {
        'token': device_token,
        'data': {
            'title': str(title),
            'body': str(body),
            'kind': str(kind),
            'item_id': str(item_id or ''),
            'tone_version': str(current_version()),
        },
        'android': {'priority': 'HIGH'},
    }
    if not data_notifications:
        message['notification'] = {'title': str(title), 'body': str(body)}
        message['android']['notification'] = {'channel_id': 'ties_content_v5'}
    return {'message': message}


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

        token_, project = _access_token()
        if not token_:
            return 0
        url = f'https://fcm.googleapis.com/v1/projects/{project}/messages:send'
        sent = 0
        for d in devices:
            if exclude_user_id and d.user_id and d.user_id == exclude_user_id:
                continue          # they did it; they know
            if not _wants(d, kind):
                continue          # they asked not to hear about this
            payload = _message_payload(
                d.token, title, body, kind, item_id,
                data_notifications=supports_data_notifications(d),
            )
            try:
                req = urllib.request.Request(
                    url, data=json.dumps(payload).encode(),
                    headers={'Authorization': f'Bearer {token_}',
                             'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    resp.read()
                d.last_used_at = timezone.now()
                d.save(update_fields=['last_used_at'])
                sent += 1
            except urllib.error.HTTPError as exc:
                if exc.code in (400, 404):
                    # Google says this phone no longer exists. Forget it, or the
                    # list slowly fills with phones nobody owns any more.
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


def send_to_devices(devices, title, body, kind='announcement'):
    """Send one message to specific phones, ignoring the per-kind switches.

    Used only by a superadmin sending by hand. It deliberately does NOT check
    `_wants`: those switches say "do not tell me about comments", not "never
    contact me", and a message written by a person for a reason should not be
    silenced by a preference meant for something else. Somebody who has turned
    the app's notifications off in Android still hears nothing, which is their
    decision and Android's to enforce.

    Returns (reached, targeted). Never raises.
    """
    devices = [d for d in (devices or []) if d.is_active]
    if not devices or not enabled():
        return 0, len(devices)

    token_, project = _access_token()
    if not token_:
        return 0, len(devices)

    url = f'https://fcm.googleapis.com/v1/projects/{project}/messages:send'
    reached = 0
    for d in devices:
        payload = _message_payload(
            d.token, title, body, kind,
            data_notifications=supports_data_notifications(d),
        )
        try:
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode(),
                headers={'Authorization': f'Bearer {token_}',
                         'Content-Type': 'application/json'})
            with urllib.request.urlopen(req, timeout=10) as resp:
                resp.read()
            d.last_used_at = timezone.now()
            d.save(update_fields=['last_used_at'])
            reached += 1
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                d.is_active = False
                d.save(update_fields=['is_active'])
            else:
                logger.warning('broadcast to device %s failed: %s', d.id, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning('broadcast to device %s failed: %s', d.id, exc)
    return reached, len(devices)
