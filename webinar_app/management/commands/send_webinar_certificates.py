"""Send a webinar's certificates by themselves once it is over.

Runs every 15 minutes from run_scheduler. For every webinar with automatic
certificates switched on, a certificate template assigned and a start time
    known, the job waits until <last listed day at start time + delay hours> (4 by default), then hands the send to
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
from datetime import datetime, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

logger = logging.getLogger(__name__)

from webinar_app.event_email import CERTIFICATE_EMAIL_KEY

CERT_MAIL_TEMPLATE = CERTIFICATE_EMAIL_KEY


def start_of(ev):
    """When the webinar starts, as an aware IST datetime — the listing's typed
    date + time first, then meeting_start read as an IST clock (the generator
    stored the admin's IST digits under UTC). Same rule the joining emails and
    reminders use, so "4 hours after the start" means the same everywhere."""
    from webinar_app.joining_email import event_start
    return event_start(ev)


def due_at(ev):
    """Wait until the last listed day, then the configured delay.

    The event has no end-of-session clock. The saved start clock is the only
    time anchor; using the first day would mail certificates while a multi-day
    workshop is still running.
    """
    start = start_of(ev)
    if start is None:
        return None
    last = getattr(ev, 'end_date', None)
    if last and last > start.date():
        start = datetime.combine(last, start.timetz())
    return start + timedelta(hours=int(ev.auto_certificates_delay_hours or 0))


def _system_user():
    from django.contrib.auth import get_user_model
    U = get_user_model()
    return (U.objects.filter(is_superuser=True, is_active=True, username='admin').first()
            or U.objects.filter(is_superuser=True, is_active=True).order_by('id').first())


def run_broadcast(ev, audience, dry_run=False, test_email='', test_name='', template_id=''):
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
        'certificate_template_id': template_id or ev.certificate_template_id,
        'include_certificate': True, 'include_id': True,
        'certificate_fields': {},    # the server fills every field from the event + registrant
        'attachments': list(getattr(ev, 'auto_certificates_attachments', None) or []),   # optional extra PDF(s)
        'queue': True,
    }
    if test_email:
        # One mail to one address, inline, TEST number, nothing recorded.
        payload.update({'test_email': test_email, 'test_name': test_name or 'Test Name', 'queue': False})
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
            from webinar_app.certificates import effective_template
            design = effective_template(ev)
            template_id = design['template_id']
            if design['template_source'] == 'default':
                self.stdout.write(f'{label}: using the default certificate design')
            if not template_id:
                self._note(ev, 'No certificate template assigned, and no default is '
                               'set in Certificate Automation — nothing sent.', dry)
                self.stdout.write(f'{label}: no template')
                continue
            from webinar_app.certificate_review import load_review
            try:
                _template, approved, _stamp, _ctx, _wording = load_review(ev, template_id)
            except (ValueError, OSError) as exc:
                approved = False
                self._note(ev, f'Certificate review required: {exc}', dry)
            if not approved:
                self._note(ev, 'Certificate review required before automatic sending.', dry)
                self.stdout.write(f'{label}: awaiting certificate approval')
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
            result = run_broadcast(ev, audience, dry_run=dry, template_id=template_id)
            if dry:
                self.stdout.write(f'{label}: DRY RUN would send to {len(people)} ({audience})')
                continue
            if result.get('error'):
                self._note(ev, f'Send failed: {result["error"]}'[:300], dry)
                self.stdout.write(f'{label}: FAILED {result["error"]}')
                continue
            total = result.get('total', len(people))
            from webinar_app.views import IST
            note = (f'Sent automatically on {now.astimezone(IST):%d %b %Y %H:%M} to {total} '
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
        if dry or already_told:
            return
        try:
            from config.email_utils import send_email
            from webinar_app.event_email import sender_for_kind
            from webinar_app.organizer_alerts import organizer_alert_recipients
            recipients = organizer_alert_recipients(ev)
            if not recipients:
                logger.warning('attendance notice for %s has no organiser recipient', ev.id)
                return
            sent = True
            for recipient in recipients:
                sent = bool(send_email(
                    recipient,
                    f'Certificates waiting — mark attendance for “{ev.title[:80]}”',
                    f'<p>The {ev.kind} <b>{ev.title}</b> ended and automatic certificates are switched on, '
                    f'but nobody is marked attended yet, so nothing was sent.</p>'
                    f'<p>Open the {ev.kind} → Registrations tab → mark who attended. The certificates go out '
                    f'automatically within 15 minutes of that, each with its own number and verification QR.</p>'
                    f'<p>If everyone confirmed should get one instead, switch “Send to” to “Everyone confirmed” '
                    f'in the Emails tab.</p>', from_email=sender_for_kind(ev.kind))) and sent
            if sent:
                self._note(ev, text, dry)
        except Exception as exc:  # noqa: BLE001
            logger.warning('attendance notice for %s failed: %s', ev.id, exc)
