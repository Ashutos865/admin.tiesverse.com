from django.core.management.base import BaseCommand, CommandError

from accounts_app.email_change import complete_verified_email_change
from accounts_app.models import PendingEmailChange


class Command(BaseCommand):
    help = 'Retry email changes that passed both inbox checks but need external synchronization.'

    def handle(self, *args, **options):
        completed = failed = 0
        ids = list(PendingEmailChange.objects.filter(verified_at__isnull=False)
                   .order_by('verified_at').values_list('user_id', flat=True)[:50])
        for user_id in ids:
            try:
                completed += bool(complete_verified_email_change(user_id))
            except Exception as exc:
                failed += 1
                self.stderr.write(f'Email change for user {user_id} could not finish: {exc}')
        self.stdout.write(f'email changes: completed={completed} failed={failed}')
        if failed:
            raise CommandError(f'{failed} verified email change(s) still need attention')
