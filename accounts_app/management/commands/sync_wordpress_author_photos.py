from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from config.wordpress_authors import AuthorError, WordPressClient, sync_author_photo


class Command(BaseCommand):
    help = 'Preview or sync public Admin profile photos to email-matched WordPress authors.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Write matched photos to WordPress.')

    def handle(self, *args, **options):
        try:
            client = WordPressClient()
            rows = client.users()
        except AuthorError as exc:
            raise CommandError(str(exc)) from exc
        matched = 0
        synced = 0
        failed = 0
        users = User.objects.filter(is_active=True).exclude(profile__avatar_url='').select_related('profile')
        for user in users.iterator():
            email = (user.email or '').strip().lower()
            if sum(str(row.get('email') or '').strip().lower() == email for row in rows) != 1:
                continue
            matched += 1
            if options['apply']:
                try:
                    sync_author_photo(user, client, rows)
                    synced += 1
                except AuthorError as exc:
                    failed += 1
                    self.stderr.write(f'User {user.pk}: {exc}')
        self.stdout.write(f'Matched: {matched}; synced: {synced}; failed: {failed}; dry run: {not options["apply"]}')
