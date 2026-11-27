from django.db import models


class VisitorEvent(models.Model):
    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)
    visitor_id = models.UUIDField(db_index=True)
    session_id = models.UUIDField()
    event = models.CharField(max_length=32)
    site = models.CharField(max_length=32)
    path = models.CharField(max_length=160)
    source = models.CharField(max_length=40, blank=True)
    medium = models.CharField(max_length=40, blank=True)
    campaign = models.CharField(max_length=40, blank=True)
    referrer_domain = models.CharField(max_length=120, blank=True)
    device = models.CharField(max_length=8)

    class Meta:
        indexes = [models.Index(fields=['occurred_at', 'event'])]


class AnalyticsIdentity(models.Model):
    """Server-verified registration reference, separate from anonymous events."""

    visitor_id = models.UUIDField(db_index=True)
    registration_id = models.CharField(max_length=64, unique=True)
    linked_at = models.DateTimeField(auto_now_add=True, db_index=True)
