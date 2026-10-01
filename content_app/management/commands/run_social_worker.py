import time
import os
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from content_app.social_worker import discover_if_due, prepare_one_metadata, process_one, recover_stale_jobs


@contextmanager
def worker_lock():
    path = Path(settings.BASE_DIR) / '.social-worker.lock'
    with open(path, 'a+b') as handle:
        try:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0)
                if not handle.read(1):
                    handle.write(b'0')
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            from django.core.management.base import CommandError
            raise CommandError('Another social worker is already running.') from exc
        yield


class Command(BaseCommand):
    help = 'Run one capped Instagram-to-YouTube publishing worker.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='Process at most one post and exit.')

    def handle(self, *args, **options):
        with worker_lock():
            self.run_worker(options)

    def run_worker(self, options):
        recover_stale_jobs()
        if options['once']:
            discover_if_due()
            prepare_one_metadata()
            result = process_one()
            self.stdout.write(f'Processed publication: {result or "none"}')
            return
        self.stdout.write('Social publishing worker started.')
        while True:
            discover_if_due()
            prepared = prepare_one_metadata()
            result = process_one()
            if result is None and prepared is None:
                time.sleep(30)
            else:
                self.stdout.write(f'Publication processed: {result}')
