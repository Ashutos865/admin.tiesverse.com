import time

from django.core.management.base import BaseCommand

from content_app.social_worker import process_one, recover_stale_jobs


class Command(BaseCommand):
    help = 'Run one capped Instagram-to-YouTube publishing worker.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='Process at most one post and exit.')

    def handle(self, *args, **options):
        recover_stale_jobs()
        if options['once']:
            result = process_one()
            self.stdout.write(f'Processed publication: {result or "none"}')
            return
        self.stdout.write('Social publishing worker started.')
        while True:
            result = process_one()
            if result is None:
                time.sleep(30)
            else:
                self.stdout.write(f'Publication processed: {result}')
