from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from accounts_app.email_change_notices import send_change_notices
from accounts_app.models import AccountEmailHistory


class Command(BaseCommand):
    help = 'Send or retry confirmation emails to both addresses after an account email change.'

    def handle(self, *args, **options):
        pending = AccountEmailHistory.objects.filter(
            Q(previous_notice_sent_at__isnull=True) | Q(new_notice_sent_at__isnull=True),
        ).filter(
            Q(notice_claim_until__isnull=True) | Q(notice_claim_until__lte=timezone.now()),
        ).order_by('changed_at').values_list('pk', flat=True)[:50]
        sent = failed = 0
        for history_id in list(pending):
            accepted, rejected = send_change_notices(history_id)
            sent += accepted
            failed += rejected
        if sent or failed:
            self.stdout.write(f'email-change notices: accepted={sent} failed={failed}')
        if failed:
            raise CommandError(f'{failed} email-change notice(s) await retry')
