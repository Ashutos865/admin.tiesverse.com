"""Send a webinar's certificates by themselves once it is over.

Runs every 15 minutes from run_scheduler. For every webinar with automatic
certificates switched on, a certificate template assigned and a meeting time
set, the job waits until <meeting end + delay hours>, then hands the send to
the same broadcast the Emails tab uses (queued, durable, one certificate per
person with its number, QR and verify record) — nobody has to open the tab.

Who gets one is the webinar's own setting:
  attended   — people marked attended in the Registrations tab. Nobody marked
               yet means nothing is sent: the admin inbox gets ONE note asking
               for attendance to be marked, and the job keeps checking.
  confirmed  — everyone confirmed (paid on a paid webinar, all registrants on
               a free one).

    manage.py send_webinar_certificates [--dry-run] [--event <id>]
"""
import logging
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

logger = logging.getLogger(__name__)

CERT_MAIL_TEMPLATE = 'custom_webinar_certificate'
ADMIN_NOTICE_TO = 'hello@tiesverse.com'


def start_of(ev):
    """When the webinar starts: the Meet's time, or — for one held in person or
    elsewhere with no Meet generated — the date and time typed on the webinar
    ('27 AUG 2026' + '3:00 PM IST'), read as India time. None if neither parses."""
    if ev.meeting_start:
        return ev.meeting_start
    import re
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from webinar_app.certificates import format_event_date
    date_s = format_event_date(getattr(ev, 'date', ''))
    m = re.match(r'^(\d{1,2}) ([A-Za-z]+) (\d{4})$', date_s or '')
    if not m:
        return None
    t = re.search(r'(\d{1,2})(?::(\d{2}))?\s*([AaPp][Mm])?', str(getattr(ev, 'time_tz', '') or ''))
    hour, minute = 9, 0
    if t:
        hour, minute = int(t.group(1)), int(t.group(2) or 0)
        if t.group(3):
            pm = t.group(3).lower() == 'pm'
            hour = hour % 12 + (12 if pm else 0)
    try:
        return datetime.strptime(f'{m.group(1)} {m.group(2)} {m.group(3)} {hour}:{minute}', '%d %B %Y %H:%M').replace(
            tzinfo=ZoneInfo('Asia/Kolkata'))
    except ValueError:
        return None


def due_at(ev):
    """When this webinar's certificates go out, or None without a start time."""
    start = start_of(ev)
    if start is None:
        return None
    return start + timedelta(minutes=int(ev.meeting_duration_min or 60),
                             hours=int(ev.auto_certificates_delay_hours or 0))


def _system_user():
    from django.contrib.auth import get_user_model
    U = get_user_model()
    return (U.objects.filter(is_superuser=True, is_active=True, username='admin').first()
            or U.objects.filter(is_superuser=True, is_active=True).order_by('id').first())


def run_broadcast(ev, audience, dry_run=False):
    """Call the Emails tab's own broadcast view for this webinar. Returns the
    response data. Queued on purpose: the worker checkpoints per recipient and
    skips anyone who already received this certificate mail for this event."""
    from rest_framework.test import APIRequestFactory, force_authenticate
    from webinar_app.views import webinar_broadcast
    payload = {
        'event_key': ev.title, 'event_pk': ev.id,
        'event_type': 'webinar' if ev.kind == 'webinar' else 'workshop',
        'event_title': ev.title,
        'template_key': CERT_MAIL_TEMPLATE,
        'audience': audience,
        'certificate_template_id': ev.certificate_template_id,
        'include_certificate': True, 'include_id': True,
        'certificate_fields': {},    # the server fills every field from the event + registrant
        'queue': True,
    }
    if dry_run:
        return {'dry_run': True, 'payload': payload}
    user = _system_user()
    if user is None:
        return {'error': 'no active superuser to send as'}
    req = APIRequestFactory().post('/api/webinar/broadcast/', payload, format='json')
    force_authenticate(req, user=user)
    resp = webinar_broadcast(req)
    return getattr(resp, 'data', None) or {'status': resp.status_code}


class Command(BaseCommand):
    help = 'Send certificates for webinars whose automatic send is due.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--event', type=int, default=0)

    def handle(self, *args, **opts):
        from tiesverse_app.models import EventRegistration
        from webinar_app.views import _load_event_registrants
        dry = bool(opts.get('dry_run'))
        now = timezone.now()
        qs = EventRegistration.objects.filter(auto_certificates=True, auto_certificates_sent_at__isnull=True)
        if opts.get('event'):
            qs = qs.filter(id=int(opts['event']))
        for ev in qs:
            label = f'[{ev.id}] {ev.title[:50]}'
            if not ev.certificate_template_id:
                self._note(ev, 'No certificate template assigned — nothing sent.', dry)
                self.stdout.write(f'{label}: no template')
                continue
            due = due_at(ev)
            if due is None:
                self._note(ev, 'No meeting time on the webinar — cannot tell when it ends.', dry)
                self.stdout.write(f'{label}: no meeting time')
                continue
            if now < due:
                self.stdout.write(f'{label}: due {due:%d %b %H:%M} UTC')
                continue
            audience = 'attended'
            if ev.auto_certificates_audience == 'confirmed':
                audience = 'paid' if int(ev.price or 0) > 0 else 'all'
            try:
                people = _load_event_registrants(ev.title, audience)
            except Exception as exc:  # noqa: BLE001
                self.stdout.write(f'{label}: registrants unreachable: {exc}')
                continue
            if not people:
                if audience == 'attended':
                    self._waiting_for_attendance(ev, due, dry)
                else:
                    self._note(ev, 'Nobody confirmed for this webinar — nothing sent.', dry)
                self.stdout.write(f'{label}: nobody to send to ({audience})')
                continue
            result = run_broadcast(ev, audience, dry_run=dry)
            if dry:
                self.stdout.write(f'{label}: DRY RUN would send to {len(people)} ({audience})')
                continue
            if result.get('error'):
                self._note(ev, f'Send failed: {result["error"]}'[:300], dry)
                self.stdout.write(f'{label}: FAILED {result["error"]}')
                continue
            total = result.get('total', len(people))
            note = (f'Sent automatically on {timezone.localtime(now):%d %b %Y %H:%M} to {total} '
                    f'{"attendee" if audience == "attended" else "registrant"}{"" if total == 1 else "s"}')
            if result.get('already_sent'):
                note += f' ({result["already_sent"]} already had it)'
            if result.get('campaign_id'):
                note += f' · campaign {result["campaign_id"]}'
            ev.auto_certificates_sent_at = now
            ev.auto_certificates_note = note[:300]
            ev.save(update_fields=['auto_certificates_sent_at', 'auto_certificates_note'])
            self.stdout.write(f'{label}: {note}')

    def _note(self, ev, text, dry):
        if dry or ev.auto_certificates_note == text:
            return
        ev.auto_certificates_note = text[:300]
        ev.save(update_fields=['auto_certificates_note'])

    def _waiting_for_attendance(self, ev, due, dry):
        """Nobody is marked attended: say so on the webinar and mail the admin
        inbox once. The job keeps checking every run, so marking attendance
        later is enough — no button to press."""
        text = ('Waiting: nobody is marked attended yet. Mark attendance in the Registrations tab '
                'and the certificates go out on the next run (within 15 minutes).')
        already_told = ev.auto_certificates_note == text
        self._note(ev, text, dry)
        if dry or already_told:
            return
        try:
            from config.email_utils import send_email
            send_email(
                ADMIN_NOTICE_TO,
                f'Certificates waiting — mark attendance for “{ev.title[:80]}”',
                f'<p>The webinar <b>{ev.title}</b> ended and automatic certificates are switched on, '
                f'but nobody is marked attended yet, so nothing was sent.</p>'
                f'<p>Open the webinar → Registrations tab → mark who attended. The certificates go out '
                f'automatically within 15 minutes of that, each with its own number and verification QR.</p>'
                f'<p>If everyone confirmed should get one instead, switch “Send to” to “Everyone confirmed” '
                f'in the Emails tab.</p>')
        except Exception as exc:  # noqa: BLE001
            logger.warning('attendance notice for %s failed: %s', ev.id, exc)
