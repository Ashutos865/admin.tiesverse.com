"""Reminders with the joining link, for every upcoming webinar: 24 hours before
and 1 hour before, to confirmed attendees only.

Meant for cron every 10 minutes. Each (event, window) is sent once per person
— the send log is the memory — so a missed or repeated tick never doubles up.
A window is two hours wide for the day-before reminder and twenty minutes for
the last-hour one, so a cron gap does not lose the send.

    */10 * * * *  manage.py send_webinar_reminders
    manage.py send_webinar_reminders --dry-run
    manage.py send_webinar_reminders --event 19 --window 1h --test-to you@example.com
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from webinar_app import joining_email as J

WINDOWS = {
    # name: (lead time, width, headline, intro)
    '24h': (timedelta(hours=24), timedelta(hours=2), 'Tomorrow at {time}', J.INTRO_24H),
    '1h': (timedelta(hours=1), timedelta(minutes=20), 'Starting in 1 hour', J.INTRO_1H),
}


class Command(BaseCommand):
    help = 'Send 24-hour and 1-hour joining-link reminders for upcoming webinars.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--event', type=int, default=0, help='Only this event id')
        parser.add_argument('--window', choices=list(WINDOWS), default='',
                            help='With --test-to: which reminder to preview; alone: send this window now, ignoring the clock')
        parser.add_argument('--test-to', default='', help='Preview one address only; nothing logged')

    def handle(self, *args, **opts):
        # Cron jobs share one SQLite file; a busy minute can hand this run a
        # "database is locked" instead of a row. A reminder is worth a few
        # retries — the window is twenty minutes wide, the lock lasts seconds.
        from django.db import OperationalError
        import time as _time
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
        self.stdout.write(f'--- {now.astimezone(J.IST).strftime("%d %b %Y %H:%M IST")} ---')
        qs = EventRegistration.objects.using(J.DB).exclude(status='past')
        if opts['event']:
            qs = qs.filter(id=opts['event'])
        events = [e for e in qs if (e.meeting_link or '').strip()]
        if not events:
            self.stdout.write('no upcoming events with a meeting link')
            return

        test_to = opts['test_to'].strip().lower()
        for ev in events:
            start = J.event_start(ev)
            if start is None:
                self.stdout.write(f'{ev.title[:50]}: no readable date/time ({ev.date!r} {ev.time_tz!r}); skipped')
                continue
            _date_long, time_label, _short = J.event_labels(ev)
            for name, (lead, width, headline, intro) in WINDOWS.items():
                if opts['window'] and name != opts['window']:
                    continue
                opens, closes = start - lead, start - lead + width
                due = opens <= now < closes
                headline = headline.format(time=time_label)
                if test_to:
                    ok, subject, err = J.send(ev, test_to, 'Ashutosh', headline, intro,
                                              context=f'reminder_{name}', log=False)
                    self.stdout.write(f'{ev.title[:50]} | {name}: TEST to {test_to} — '
                                      f'{"sent" if ok else "FAILED " + str(err)} — {subject}')
                    continue
                if not due and not opts['window']:
                    self.stdout.write(f'{ev.title[:50]} | {name}: not due (window '
                                      f'{opens.astimezone(J.IST):%d %b %H:%M}–{closes.astimezone(J.IST):%H:%M} IST)')
                    continue
                J.send_to_confirmed(ev, headline, intro, context=f'reminder_{name}',
                                    dry_run=opts['dry_run'], out=self.stdout.write)
