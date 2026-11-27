"""Reminders with the joining link, for every upcoming webinar and workshop.

Two reminders per event, to confirmed attendees only (paid, or a genuine free
seat), each sent once per person:

  day-before   eligible from 24 h before the start until 2 h before it.
               Says the approximate time remaining when it actually goes out.
  last-hour    eligible from 60 minutes before the start until 5 minutes before.

The windows are deliberately wide: a missed cron tick, a locked database or a
Meet link generated late in the day cannot lose a reminder — the next tick
inside the window sends it, and the send log stops it going twice.

No meeting link means no attendee mail. Instead the organiser is told, once per
event, as soon as an event is inside its day-before window without a link, so
it can be generated in time. Built-in windows are checked every 10 minutes;
administrator-scheduled reminders are checked every minute.

    manage.py send_webinar_reminders --dry-run
    manage.py send_webinar_reminders --event 19 --window 1h --test-to you@example.com
"""
import time as _time
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.db import OperationalError
from django.utils import timezone

from webinar_app import joining_email as J

# name: (opens before start, closes before start)
WINDOWS = {
    '24h': (timedelta(hours=24), timedelta(hours=2)),
    '1h': (timedelta(minutes=60), timedelta(minutes=5)),
}
ALERT_CONTEXT = 'reminder_nolink_alert'
CUSTOM_STALE_AFTER = timedelta(minutes=30)


def alert_recipients():
    configured = getattr(settings, 'WEBINAR_ALERT_EMAILS', None)
    if configured:
        return [e.strip() for e in (configured.split(',') if isinstance(configured, str) else configured) if e.strip()]
    return ['website.ties@gmail.com', 'hello@tiesverse.com']


def countdown_label(start, now):
    """Human lead time based on the moment the scheduler actually sends."""
    minutes = max(1, round((start - now).total_seconds() / 60))
    if minutes >= 90:
        hours = max(2, round(minutes / 60))
        return f'about {hours} hours'
    if minutes >= 45:
        return 'about 1 hour'
    return f'about {minutes} minute{"" if minutes == 1 else "s"}'


def headline_for(_window, start, now):
    remaining = countdown_label(start, now)
    return (
        f'Starting in {remaining}',
        f'The session begins in {remaining}. Use the joining link below and arrive a few minutes early.',
    )


class Command(BaseCommand):
    help = 'Send the day-before and last-hour joining-link reminders for upcoming webinars.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--custom-only', action='store_true', help='Process only custom scheduled reminders')
        parser.add_argument('--event', type=int, default=0, help='Only this event id')
        parser.add_argument('--window', choices=list(WINDOWS), default='',
                            help='With --test-to: which reminder to preview; alone: send this window now, ignoring the clock')
        parser.add_argument('--test-to', default='', help='Preview one address only; nothing logged')

    def handle(self, *args, **opts):
        # Cron jobs share one SQLite file; a busy minute can hand this run a
        # "database is locked" instead of a row. A reminder is worth a few
        # retries — the windows are hours wide, the lock lasts seconds.
        for attempt in range(1, 6):
            try:
                return self._run(**opts)
            except OperationalError as exc:
                if 'locked' not in str(exc).lower() or attempt == 5:
                    raise
                self.stdout.write(f'database locked; retry {attempt}/5 in 10s')
                _time.sleep(10)
        return None

    def _run(self, **opts):
        from tiesverse_app.models import EventRegistration
        now = timezone.now()
        if opts['custom_only']:
            self.custom_reminders(now, opts)
            return
        self.stdout.write(f'--- {now.astimezone(J.IST).strftime("%d %b %Y %H:%M IST")} ---')
        qs = EventRegistration.objects.using(J.DB).exclude(status='past')
        if opts['event']:
            qs = qs.filter(id=opts['event'])
        events = list(qs)
        if not events:
            self.stdout.write('no upcoming events')
        for ev in events:
            try:
                self.one_event(ev, now, opts)
            except OperationalError:
                raise                                 # let the retry wrapper handle a lock
            except Exception as exc:  # noqa: BLE001 — one broken listing must not stop the rest
                self.stdout.write(f'{ev.title[:50]}: ERROR {exc}')

    def one_event(self, ev, now, opts):
        title = ev.title[:50]
        if getattr(ev, 'reminders_paused', False) and not opts.get('test_to'):
            self.stdout.write(f'{title}: reminders paused for this webinar; skipped')
            return
        start = J.event_start(ev)
        if start is None:
            self.stdout.write(f'{title}: no readable date/time ({ev.date!r} {ev.time_tz!r}); skipped')
            return
        if start < now:
            return                                    # already begun; flip_past_events will mark it
        has_link = bool((ev.meeting_link or '').strip())
        test_to = opts['test_to'].strip().lower()

        for name, (lead, tail) in WINDOWS.items():
            if opts['window'] and name != opts['window']:
                continue
            opens, closes = start - lead, start - tail
            due = opens <= now < closes
            headline, intro = headline_for(name, start, now)

            if test_to:
                if not has_link:
                    self.stdout.write(f'{title} | {name}: cannot preview — the event has no meeting link')
                    continue
                ok, subject, err = J.send(ev, test_to, 'Ashutosh', headline, intro, context=f'reminder_{name}', log=False)
                self.stdout.write(f'{title} | {name}: TEST to {test_to} — {"sent" if ok else "FAILED " + str(err)} — {subject}')
                continue

            if not due and not opts['window']:
                self.stdout.write(f'{title} | {name}: not due (window '
                                  f'{opens.astimezone(J.IST):%d %b %H:%M}–{closes.astimezone(J.IST):%d %b %H:%M} IST)')
                continue

            if not has_link:
                self.no_link(ev, start, now, opts)
                self.stdout.write(f'{title} | {name}: due but the event has NO meeting link — attendees not mailed')
                continue

            J.send_to_confirmed(ev, headline, intro, context=f'reminder_{name}',
                                dry_run=opts['dry_run'], out=self.stdout.write)

    def custom_reminders(self, now, opts):
        """Claim and deliver administrator-scheduled reminders exactly once."""
        from tiesverse_app.models import EventRegistration
        from webinar_app.models import WebinarReminderSchedule as Schedule

        stale_before = now - CUSTOM_STALE_AFTER
        claimable = (
            Q(status__in=[Schedule.STATUS_SCHEDULED, Schedule.STATUS_PARTIAL])
            | Q(status=Schedule.STATUS_SENDING, claimed_at__lt=stale_before)
        )
        due = Schedule.objects.using(J.DB).filter(claimable, scheduled_for__lte=now)
        if opts['event']:
            due = due.filter(event_id=opts['event'])

        for candidate in list(due.order_by('scheduled_for', 'id')[:50]):
            if opts['dry_run']:
                self.stdout.write(
                    f'{candidate.event_title[:50]} | custom #{candidate.id}: due '
                    f'{candidate.scheduled_for.astimezone(J.IST):%d %b %H:%M IST} [DRY RUN]'
                )
                continue

            claimed = (Schedule.objects.using(J.DB).filter(pk=candidate.pk)
                       .filter(claimable)
                       .update(status=Schedule.STATUS_SENDING, claimed_at=now, note='Sending'))
            if not claimed:
                continue
            job = Schedule.objects.using(J.DB).get(pk=candidate.pk)
            context = f'reminder_custom_{job.pk}'
            try:
                ev = EventRegistration.objects.using(J.DB).filter(id=job.event_id).first()
                if ev is None:
                    self._finish_custom(job, Schedule.STATUS_MISSED, now, note='Webinar no longer exists.')
                    continue
                if ev.status == 'past':
                    self._finish_custom(job, Schedule.STATUS_MISSED, now, note='Webinar has ended.')
                    continue
                if getattr(ev, 'reminders_paused', False):
                    Schedule.objects.using(J.DB).filter(pk=job.pk).update(
                        status=Schedule.STATUS_SCHEDULED,
                        claimed_at=None,
                        note='Reminders are paused for this webinar.',
                    )
                    continue
                start = J.event_start(ev)
                if start is None:
                    self._finish_custom(job, Schedule.STATUS_MISSED, now, note='Webinar has no readable start time.')
                    continue
                if start <= now + timedelta(minutes=5):
                    self._finish_custom(
                        job, Schedule.STATUS_MISSED, now,
                        note='Webinar has started or is less than 5 minutes away.',
                    )
                    continue
                if not (ev.meeting_link or '').strip():
                    Schedule.objects.using(J.DB).filter(pk=job.pk).update(
                        status=Schedule.STATUS_SCHEDULED,
                        claimed_at=None,
                        note='Waiting for the meeting link.',
                    )
                    self.no_link(ev, start, now, opts)
                    continue

                headline, intro = headline_for('custom', start, now)
                _sent, failed = J.send_to_confirmed(
                    ev, headline, intro, context=context, out=self.stdout.write,
                )
                delivered = len(J.already_sent(ev, context))
                if failed:
                    Schedule.objects.using(J.DB).filter(pk=job.pk).update(
                        status=Schedule.STATUS_PARTIAL,
                        claimed_at=None,
                        sent_count=delivered,
                        failed_count=failed,
                        note=f'{failed} recipient{"" if failed == 1 else "s"} will be retried.',
                    )
                else:
                    self._finish_custom(
                        job, Schedule.STATUS_SENT, now,
                        sent_count=delivered,
                        note=f'Sent to {delivered} recipient{"" if delivered == 1 else "s"}.',
                    )
            except Exception as exc:  # noqa: BLE001 - the next scheduler tick retries safely
                Schedule.objects.using(J.DB).filter(pk=job.pk).update(
                    status=Schedule.STATUS_PARTIAL,
                    claimed_at=None,
                    note=f'Retry pending: {str(exc)[:240]}',
                )
                self.stdout.write(f'{job.event_title[:50]} | custom #{job.pk}: ERROR {exc}')

    @staticmethod
    def _finish_custom(job, status, now, *, sent_count=0, note=''):
        from webinar_app.models import WebinarReminderSchedule as Schedule
        Schedule.objects.using(J.DB).filter(pk=job.pk).update(
            status=status,
            claimed_at=None,
            sent_at=now if status == Schedule.STATUS_SENT else None,
            sent_count=sent_count,
            failed_count=0,
            note=note[:300],
        )

    def no_link(self, ev, start, now, opts):
        """Tell the organiser once that a reminder is being held for want of a link."""
        from accounts_app.models import EmailSendLog
        from config.email_utils import send_email
        from django.utils.text import slugify
        key = slugify(ev.title)[:200]
        if opts['dry_run'] or EmailSendLog.objects.filter(context=ALERT_CONTEXT, event_key=key, status='sent').exists():
            return
        when = start.astimezone(J.IST).strftime('%A %d %B, %I:%M %p IST').replace(' 0', ' ')
        subject = f'No meeting link yet: {ev.title}'
        body = (f'<p>The webinar <strong>{ev.title}</strong> starts on <strong>{when}</strong> and has no Google Meet link, '
                f'so attendee reminders are being held.</p>'
                f'<p>Open the event in the admin, go to the <strong>Meeting</strong> tab and generate the meeting. '
                f'The day-before and last-hour reminders will then go out '
                f'automatically on the next scheduler check, as long as there is still time before the start.</p>'
                f'<p style="color:#6b7280;font-size:12px">Sent once per event by send_webinar_reminders.</p>')
        for to in alert_recipients():
            res = send_email(to, subject, body, enabled=True, detailed=True)
            ok = bool(res.get('ok')) if isinstance(res, dict) else bool(res)
            EmailSendLog.objects.create(
                recipient_email=to, recipient_name='', template_key='reminder_nolink_alert',
                template_name='Reminder held: no meeting link', subject=subject[:300], context=ALERT_CONTEXT,
                event_key=key, event_type='webinar', status='sent' if ok else 'failed',
                error=str((res.get('error') if isinstance(res, dict) else '') or '')[:500], sent_by='webinar_auto')
        self.stdout.write(f'{ev.title[:50]}: organiser alerted — no meeting link')
