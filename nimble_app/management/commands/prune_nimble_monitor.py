"""Expire Watchdog activity older than 11 days, without removing channels."""
from django.core.management.base import BaseCommand
from django.db.models import Q

from nimble_app.models import MonitorAlert, MonitorOwnPost
from nimble_app.services import RETENTION_DAYS, retention_cutoff


def expired(model, cutoff):
    return model.objects.filter(
        Q(published_at__lt=cutoff)
        | Q(published_at__isnull=True, created_at__lt=cutoff)
    )


class Command(BaseCommand):
    help = 'Delete Watchdog alerts and own-post logs older than 11 days.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Count expired records without deleting them.')

    def handle(self, *args, **options):
        cutoff = retention_cutoff()
        alerts = expired(MonitorAlert, cutoff)
        own_posts = expired(MonitorOwnPost, cutoff)
        alert_count = alerts.count()
        own_count = own_posts.count()
        if options['dry_run']:
            self.stdout.write(
                f'Watchdog {RETENTION_DAYS}-day dry run: '
                f'{alert_count} alert(s), {own_count} own-post log(s) would be deleted.')
            return
        alerts.delete()
        own_posts.delete()
        self.stdout.write(
            f'Watchdog {RETENTION_DAYS}-day retention: '
            f'deleted {alert_count} alert(s), {own_count} own-post log(s).')
