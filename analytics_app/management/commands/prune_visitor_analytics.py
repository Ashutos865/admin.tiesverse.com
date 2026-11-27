from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from analytics_app.models import AnalyticsIdentity, VisitorEvent


class Command(BaseCommand):
    help = 'Delete visitor analytics events and identity links older than 30 days.'

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(days=30)
        events, _ = VisitorEvent.objects.filter(occurred_at__lt=cutoff).delete()
        links, _ = AnalyticsIdentity.objects.filter(linked_at__lt=cutoff).delete()
        self.stdout.write(f'Deleted {events} events and {links} identity links')
