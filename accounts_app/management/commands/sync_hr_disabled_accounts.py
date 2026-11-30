"""Deactivate login flags that disagree with HR membership and offboarding."""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from accounts_app.account_status import member_record_allows_access
from career_app.models import MemberAccount


class Command(BaseCommand):
    help = 'Report or deactivate accounts whose HR membership no longer permits portal access.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Deactivate mismatched accounts.')

    def handle(self, *args, **options):
        changed_users = changed_links = 0
        for user in get_user_model().objects.all().iterator():
            if member_record_allows_access(user):
                continue
            link = MemberAccount.objects.filter(user_id=user.pk).first()
            if user.is_active:
                changed_users += 1
                if options['apply']:
                    user.is_active = False
                    user.save(update_fields=['is_active'])
            if link and link.is_active:
                changed_links += 1
                if options['apply']:
                    link.is_active = False
                    link.save(update_fields=['is_active'])
        mode = 'Deactivated' if options['apply'] else 'Would deactivate'
        self.stdout.write(f'{mode} {changed_users} login(s) and {changed_links} member link(s).')
