from django.core.management.base import BaseCommand, CommandError

from content_app.social_sync import SocialConfigError, social_settings, sync_owned_media


class Command(BaseCommand):
    help = 'Discover new posts on connected Instagram accounts with active routes.'

    def handle(self, *args, **options):
        if not social_settings()['enabled']:
            self.stdout.write('Social publishing disabled; sync skipped.')
            return
        try:
            result = sync_owned_media()
        except SocialConfigError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f'Instagram posts added to review queue: {result["discovered"]}')
        for error in result['errors']:
            self.stderr.write(error)
