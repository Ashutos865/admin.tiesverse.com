"""The webinar Join Page — one public page per webinar, no Meet link in any mail.

    tiesverse.com/join/<slug>

The person types the email they registered with; it is checked against THIS
webinar's registrations only (a confirmed seat: paid, partially refunded, or
free — crew, 100%-off coupon, free webinar). From five minutes before the
start until an hour after the scheduled end, a "Join Now" button opens the
meeting; pressing it is what marks the person attended (attended = 1 and
attended_at on their registration rows). Four hours after the start the
automatic certificate job mails everyone marked attended their certificate.

Nothing here is new storage: the registrations table gains one lazily-added
column (attended_at) next to the attended flag the Registrations tab already
shows and toggles.
"""
import logging
import re
from datetime import datetime, timedelta

from django.utils import timezone
from rest_framework.throttling import SimpleRateThrottle

from webinar_app import turso_client
from webinar_app.certificates import format_event_date, slug_key

logger = logging.getLogger(__name__)

SITE = 'https://www.tiesverse.com'
OPEN_BEFORE = timedelta(minutes=5)      # the button appears this long before the start
OPEN_AFTER_END = timedelta(minutes=60)  # and stays through the session plus this grace
CONFIRMED_SQL = """(payment_status IN ('paid','partially_refunded','free')
                    OR (COALESCE(payment_required,0)=0 AND COALESCE(payment_status,'') IN ('','free')))"""


class JoinThrottle(SimpleRateThrottle):
    """Per-IP limit on the public join endpoints (scope 'join' in settings,
    falling back to a sane default) — an email box on a public page must not
    be a way to enumerate registrations."""
    scope = 'join'

    def get_rate(self):
        try:
            return super().get_rate()
        except Exception:  # noqa: BLE001 — scope not in settings
            return '30/min'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


def join_page_url(ev):
    return f'{SITE}/join/{slug_key(ev.title)}'


def find_by_slug(slug):
    """The webinar behind a page slug (the site's own slug of the title)."""
    from webinar_app.certificates import find_event
    slug = str(slug or '').strip().lower()
    if not slug:
        return None
    return find_event(slug, '')


def start_of(ev):
    from webinar_app.joining_email import event_start
    return event_start(ev)


def window_of(ev):
    """(start, end, open_from, open_until) as aware datetimes, or Nones."""
    start = start_of(ev)
    if start is None:
        return None, None, None, None
    last = getattr(ev, 'end_date', None)
    last_start = datetime.combine(last, start.timetz()) if last and last > start.date() else start
    end = last_start + timedelta(minutes=int(getattr(ev, 'meeting_duration_min', 60) or 60))
    return start, end, start - OPEN_BEFORE, end + OPEN_AFTER_END


def _plain(text, limit=360):
    s = re.sub(r'<[^>]+>', ' ', str(text or ''))
    s = re.sub(r'\s+', ' ', s).strip()
    return (s[:limit].rsplit(' ', 1)[0] + '…') if len(s) > limit else s


def event_info(ev):
    """What the page shows before and after the email check."""
    from webinar_app.certificates import event_context
    from webinar_app.joining_email import event_labels
    from webinar_app.management.commands.send_webinar_certificates import due_at
    start, end, open_from, open_until = window_of(ev)
    ctx = event_context('', ev.title)
    date_label, time_label, _ = event_labels(ev)
    iso = lambda d: d.isoformat() if d else ''  # noqa: E731
    return {
        'slug': slug_key(ev.title),
        'title': ev.title or '',
        'kind': 'Workshop' if getattr(ev, 'kind', '') == 'workshop' else 'Policy Dialogue',
        'description': _plain(ev.description),
        'date_label': date_label,
        'time_label': time_label,
        'start': iso(start), 'end': iso(end),
        'open_from': iso(open_from), 'open_until': iso(open_until),
        'has_meeting': bool((ev.meeting_link or '').strip()),
        'status': ev.status or 'upcoming',
        'cover_url': ev.cover_url or '',
        'register_url': ev.register_url or '',
        'speakers': ctx.get('event_speaker_names') or '',
        'certificates_at': iso(due_at(ev)) if getattr(ev, 'auto_certificates', False) else '',
        'server_now': timezone.now().isoformat(),
    }


def _ensure_attended_at():
    try:
        turso_client.execute('ALTER TABLE registrations ADD COLUMN attended_at TEXT')
    except turso_client.TursoError:
        pass


def _rows_for(ev, email):
    """This person's registration rows for THIS webinar (any slug spelling)."""
    from webinar_app.views import _slug_variants
    keys = list(_slug_variants(ev.title))
    if ev.title not in keys:
        keys.append(ev.title)
    placeholders = ', '.join(f':k{i}' for i in range(len(keys)))
    params = {f'k{i}': k for i, k in enumerate(keys)}
    params['e'] = email
    return turso_client.execute(
        f"""SELECT id, name, email, attended, attended_at, webinar_certificate_id,
                   payment_status, payment_required
            FROM registrations
            WHERE LOWER(email) = :e AND (event_id IN ({placeholders}) OR event_title IN ({placeholders}))""",
        params) or []


def seat_for(ev, email):
    """The person's confirmed seat on this webinar, or None.
    {name, attended, attended_at, certificate_id, verify_url}"""
    email = str(email or '').strip().lower()
    if not email or not turso_client.is_configured():
        return None
    _ensure_attended_at()
    rows = _rows_for(ev, email)
    confirmed = [r for r in rows if _is_confirmed(r)]
    if not confirmed:
        return None
    name = next((r.get('name') for r in confirmed if r.get('name')), '') or ''
    attended = any(int(r.get('attended') or 0) == 1 for r in rows)
    attended_at = next((r.get('attended_at') for r in rows if r.get('attended_at')), '') or ''
    cert = next((r.get('webinar_certificate_id') for r in rows if r.get('webinar_certificate_id')), '') or ''
    return {
        'name': name, 'email': email, 'attended': attended, 'attended_at': attended_at,
        'certificate_id': cert,
        'verify_url': f'{SITE}/verify?id={cert}' if cert else '',
    }


def _is_confirmed(row):
    status = str(row.get('payment_status') or '').lower()
    if status in ('paid', 'partially_refunded', 'free'):
        return True
    return not int(row.get('payment_required') or 0) and status in ('', 'free')


def mark_joined(ev, email):
    """Record that this person pressed Join Now: attended = 1, attended_at set
    once (the first press is the record; later presses change nothing)."""
    email = str(email or '').strip().lower()
    _ensure_attended_at()
    now = timezone.now().isoformat()
    from webinar_app.views import _slug_variants
    keys = list(_slug_variants(ev.title))
    if ev.title not in keys:
        keys.append(ev.title)
    placeholders = ', '.join(f':k{i}' for i in range(len(keys)))
    params = {f'k{i}': k for i, k in enumerate(keys)}
    params.update({'e': email, 'now': now})
    turso_client.execute(
        f"""UPDATE registrations
            SET attended = 1,
                attended_at = CASE WHEN attended_at IS NULL OR attended_at = '' THEN :now ELSE attended_at END
            WHERE LOWER(email) = :e AND (event_id IN ({placeholders}) OR event_title IN ({placeholders}))""",
        params)
    return now
