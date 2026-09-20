"""Mail everybody on the queue to say their details are held but no seat is.

Bookings taken before the queue mail existed got no acknowledgement at all,
which is the worst of both: the person filled in a form, heard nothing, and
has every reason to assume they are coming. This catches them up.

It never mails a confirmed booking and never carries a QR: the only thing it
says is "you are on the queue, and a confirmation with your pass will follow
if a place opens".

DRY RUN BY DEFAULT.

    ./.venv/bin/python manage.py send_waitlist_notes
    ./.venv/bin/python manage.py send_waitlist_notes --send --only someone@example.com
    ./.venv/bin/python manage.py send_waitlist_notes --send
"""
import re
import time

from django.core.management.base import BaseCommand

from tiesverse_app.models import DataStore, DataRecord
from tiesverse_app.rsvp_pass import send_waitlist_note

EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]{2,}$')


class Command(BaseCommand):
    help = 'Mail everybody currently on the waiting list.'

    def add_arguments(self, p):
        p.add_argument('--store', default='brics-dialogue-rsvp')
        p.add_argument('--send', action='store_true')
        p.add_argument('--only', default='')
        p.add_argument('--sleep', type=float, default=0.35)

    def handle(self, *a, **o):
        store = DataStore.objects.filter(slug=o['store']).first()
        if store is None:
            self.stderr.write('No such store: %s' % o['store'])
            return
        only = {e.strip().lower() for e in o['only'].split(',') if e.strip()}

        queued = []
        for r in DataRecord.objects.filter(store=store).order_by('id'):
            d = r.data or {}
            if not d.get('waitlisted'):
                continue
            # Somebody already declined is not waiting for news of a seat.
            if d.get('waitlist_rejected'):
                continue
            to = str(d.get('email') or '').strip()
            if not EMAIL_RE.match(to):
                self.stdout.write('  SKIP #%-5s unusable address %r' % (r.id, to))
                continue
            if only and to.lower() not in only:
                continue
            queued.append((r, to, str(d.get('full_name') or '')))

        self.stdout.write('store        : %s' % store.slug)
        self.stdout.write('on the queue : %d' % len(queued))
        if not o['send']:
            self.stdout.write('')
            self.stdout.write('DRY RUN - nothing sent. Add --send to actually mail.')
            for r, to, name in queued:
                self.stdout.write('   would mail #%-5s %-32s %s' % (r.id, to[:31], name[:28]))
            return

        ok = fail = 0
        for r, to, name in queued:
            good = False
            try:
                good = bool(send_waitlist_note(store, r))
            except Exception as exc:  # noqa: BLE001 - one bad address must not stop the rest
                self.stdout.write('   #%-5s %-32s ERROR %s' % (r.id, to[:31], exc))
            else:
                self.stdout.write('   #%-5s %-32s %s' % (r.id, to[:31],
                                                         'sent' if good else 'FAILED'))
            ok, fail = ok + (1 if good else 0), fail + (0 if good else 1)
            time.sleep(max(0.0, o['sleep']))
        self.stdout.write('')
        self.stdout.write('sent: %d   failed: %d' % (ok, fail))
