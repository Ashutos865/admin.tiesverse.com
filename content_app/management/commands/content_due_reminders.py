"""Tell people, once, the day before their content item is due.

    manage.py content_due_reminders --dry-run   # who would be told
    manage.py content_due_reminders             # tell them

Runs each morning. One notification per person per item, never a repeat: the
job only ever looks at items due *tomorrow*, so a given item can only match on
one day of its life.

Sends nothing unless notifications are switched on, and cannot affect the
calendar in any way — it only reads.
"""
import datetime
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = 'Notify assignees about content items due tomorrow.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Report who would be told and send nothing.')

    def handle(self, *args, **opts):
        from content_app.models import ContentItem
        from content_app import push

        dry = bool(opts.get('dry_run'))
        # Tomorrow in India, where the dates were set — not in UTC, which would
        # pick the wrong day for five and a half hours each night.
        today = timezone.now().astimezone(ZoneInfo('Asia/Kolkata')).date()
        tomorrow = today + datetime.timedelta(days=1)

        if not push.enabled() and not dry:
            self.stdout.write('Notifications are off — nothing sent.')
            return

        items = (ContentItem.objects
                 .filter(release_date=tomorrow, archived_at__isnull=True)
                 .exclude(status='published')
                 .prefetch_related('content_assignees', 'editor_assignees', 'graphics_assignees'))

        told = 0
        for item in items:
            people = push.item_audience(item)
            if not people:
                self.stdout.write(f'  {item.title[:45]}: nobody assigned')
                continue
            names = ', '.join(m.candidate_name or str(m.id) for m in people)
            if dry:
                self.stdout.write(f'  WOULD TELL {names} → {item.title[:45]}')
                told += len(people)
                continue
            told += push.notify_members(
                people, 'due', 'Due tomorrow',
                f'{item.title} is due tomorrow.', item_id=item.id)
            self.stdout.write(f'  told {names} → {item.title[:45]}')

        self.stdout.write(('DRY RUN ' if dry else '')
                          + f'{items.count()} item(s) due {tomorrow:%d %b}, {told} notification(s)')
