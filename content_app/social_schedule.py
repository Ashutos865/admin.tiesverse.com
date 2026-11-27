"""Reserve route slots under short SQLite transactions, without network work."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import SocialPublication, SocialRoute


def reserve_slot(publication):
    with transaction.atomic(using='turso_db'):
        item = SocialPublication.objects.get(pk=publication.pk)
        if item.scheduled_for:
            return item.scheduled_for
        route = SocialRoute.objects.get(pk=item.route_id)
        now = timezone.now()
        slot = max(now, route.starts_at or now, route.next_slot_at or now)
        item.scheduled_for = slot
        item.save(update_fields=['scheduled_for', 'updated_at'])
        route.next_slot_at = slot + timedelta(minutes=route.interval_minutes)
        route.save(update_fields=['next_slot_at'])
        return slot


def due_at(publication, now=None):
    now = now or timezone.now()
    route = publication.route
    if not route or (route.ends_at and route.ends_at <= now):
        return None
    due = max(publication.scheduled_for or now, route.starts_at or now)
    if route.last_uploaded_at:
        due = max(due, route.last_uploaded_at + timedelta(minutes=route.interval_minutes))
    return due if not route.ends_at or due < route.ends_at else None
