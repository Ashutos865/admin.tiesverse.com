"""Nightly: probation and internship notices (career_app.tenure.run_daily).

    manage.py tenure_alerts [--dry-run]
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Mail leads / founders about probations and internship terms that need a decision.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Show what would be sent; send and stamp nothing.')

    def handle(self, *args, **opts):
        from career_app import tenure
        counts = tenure.run_daily(out=self.stdout.write, dry_run=bool(opts.get('dry_run')))
        self.stdout.write(f'{"DRY RUN " if opts.get("dry_run") else ""}{counts}')
