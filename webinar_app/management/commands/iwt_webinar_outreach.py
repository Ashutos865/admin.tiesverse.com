"""IWT Dialogue registrants -> the master sheet.

Every registrant of the IWT Dialogue (the Data API store `iwt-summit-2026`)
becomes a MailContact tagged with the IWT event, so new sign-ups appear on
the master sheet — and in every broadcast audience — within one cron tick.
Idempotent: safe to run as often as cron likes. Sends no email.

    7-59/15 * * * *  manage.py iwt_webinar_outreach --sync

(The one-off webinar invitation and reminder jobs this command once carried
for the 27 Aug 2026 webinar were removed after the event; attendee reminders
for every webinar are now `send_webinar_reminders`.)
"""
import json

from django.core.management.base import BaseCommand
from django.utils.dateparse import parse_datetime

from accounts_app.models import MailContact, MailContactEvent

IWT_STORE_SLUG = 'iwt-summit-2026'
IWT_EVENT_KEY = 'iwt-dialogue-2026'
IWT_EVENT_TITLE = 'Indus Waters Treaty Dialogue 2026'
IWT_EVENT_DATE = '19 September 2026'


class Command(BaseCommand):
    help = 'Copy IWT Dialogue registrants into the master sheet (MailContact).'

    def add_arguments(self, parser):
        parser.add_argument('--sync', action='store_true', help='(kept for the existing cron line; the default action)')
        parser.add_argument('--dry-run', action='store_true')

    def iwt_people(self):
        """One entry per email address from the IWT registration store."""
        from tiesverse_app.models import DataRecord, DataStore
        store = DataStore.objects.filter(slug=IWT_STORE_SLUG).first()
        if store is None:
            raise SystemExit(f'Data store {IWT_STORE_SLUG!r} not found')
        people = {}
        rows = DataRecord.objects.filter(store=store).order_by('created_at').values_list('data', 'created_at')
        for data, created in rows:
            data = data or {}
            payload = data.get('payload')
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except ValueError:
                    payload = {}
            payload = payload if isinstance(payload, dict) else {}
            if payload.get('deleted') or data.get('deleted'):
                continue
            email = str(data.get('email') or payload.get('email') or '').strip().lower()
            if not email or '@' not in email:
                continue
            name = str(payload.get('fullName') or data.get('fullName') or '').strip()
            submitted = parse_datetime(str(data.get('submittedAt') or payload.get('submittedAt') or '')) or created
            people[email] = {'email': email, 'name': name, 'submitted_at': submitted}
        return list(people.values())

    def handle(self, *args, **opts):
        from accounts_app.unsubscribe import get_or_create_contact
        people = self.iwt_people()
        created = linked = 0
        for p in people:
            if opts['dry_run']:
                continue
            existed = MailContact.objects.filter(email=p['email']).exists()
            contact = get_or_create_contact(p['email'], name=p['name'])
            if contact is None:
                continue
            created += 0 if existed else 1
            _, new = MailContactEvent.objects.update_or_create(
                contact=contact, event_key=IWT_EVENT_KEY,
                defaults={'event_title': IWT_EVENT_TITLE, 'event_date': IWT_EVENT_DATE,
                          'registered_at': p['submitted_at']})
            linked += 1 if new else 0
        self.stdout.write(f'sync: {len(people)} IWT registrants; new contacts {created}, newly linked {linked}'
                          + (' (dry run: nothing written)' if opts['dry_run'] else ''))
