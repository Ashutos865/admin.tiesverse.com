"""Tell people when their content item has gone past its due date.

    manage.py content_overdue_reminders --dry-run   # who would be told
    manage.py content_overdue_reminders             # tell them

Runs each morning, just after the due-tomorrow job.

**Told once, not every day.** An item that slips by a fortnight would otherwise
produce fourteen identical notifications, and the fourteenth is worth less than
the first — people mute an app that does that. So a reminder goes out on the
day something becomes overdue, and again only when it has been overdue for a
week, and then a fortnight. After that the app stops nagging: at that point
somebody needs a conversation, not a notification.

Sends nothing unless notifications are switched on, and cannot change the
calendar in any way — it only reads.
"""
import datetime
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.utils import timezone

# Days overdue on which we say something. Chosen so a slip is flagged at once,
# then escalated at intervals a person actually notices, and never becomes
# background noise.
SPEAK_ON = (1, 7, 14)


class Command(BaseCommand):
    help = 'Notify assignees about content items that are past their due date.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Report who would be told and send nothing.')

    def handle(self, *args, **opts):
        from content_app.models import ContentItem
        from content_app import push

        dry = bool(opts.get('dry_run'))
        # Today in India, where the dates were set. In UTC this would pick the
        # wrong day for five and a half hours every night.
        today = timezone.now().astimezone(ZoneInfo('Asia/Kolkata')).date()

        if not push.enabled() and not dry:
            self.stdout.write('Notifications are off — nothing sent.')
            return

        # Anything past its due date and not finished. `published` is done, and
        # an archived item is off the board, so neither can be late.
        items = (ContentItem.objects
                 .filter(due_date__lt=today, archived_at__isnull=True)
                 .exclude(status='published')
                 .prefetch_related('content_assignees', 'editor_assignees', 'graphics_assignees'))

        told = 0
        looked = 0
        for item in items:
            days = (today - item.due_date).days
            if days not in SPEAK_ON:
                continue                      # not a day we speak on
            looked += 1
            people = push.item_audience(item)
            if not people:
                self.stdout.write(f'  {item.title[:45]}: nobody assigned')
                continue

            names = ', '.join(m.candidate_name or str(m.id) for m in people)
            if days == 1:
                body = f'{item.title} was due yesterday.'
            else:
                body = f'{item.title} is {days} days past its due date.'

            if dry:
                self.stdout.write(f'  WOULD TELL {names} ({days}d late) → {item.title[:45]}')
                told += len(people)
                continue

            told += push.notify_members(
                people, 'due', 'Overdue', body, item_id=item.id)
            self.stdout.write(f'  told {names} ({days}d late) → {item.title[:45]}')

        self.stdout.write(('DRY RUN ' if dry else '')
                          + f'{items.count()} overdue item(s), '
                            f'{looked} due a reminder today, {told} notification(s)')
