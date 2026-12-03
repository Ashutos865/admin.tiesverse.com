from django.conf import settings
from django.db import models


class RoadmapItem(models.Model):
    class Kind(models.TextChoices):
        PRODUCT = 'Product', 'Product'
        FEATURE = 'Feature', 'Feature'

    class Status(models.TextChoices):
        IDEA = 'Ideas', 'Ideas'
        PLANNED = 'Planned', 'Planned'
        IN_PROGRESS = 'In progress', 'In progress'
        LAUNCHED = 'Launched', 'Launched'

    class Priority(models.TextChoices):
        LOW = 'Low', 'Low'
        MEDIUM = 'Medium', 'Medium'
        HIGH = 'High', 'High'

    title = models.CharField(max_length=120)
    description = models.TextField(blank=True, max_length=4000)
    kind = models.CharField(max_length=7, choices=Kind.choices, default=Kind.FEATURE)
    status = models.CharField(max_length=11, choices=Status.choices, default=Status.IDEA)
    priority = models.CharField(max_length=6, choices=Priority.choices, default=Priority.MEDIUM)
    target_date = models.DateField(null=True, blank=True)
    image_url = models.URLField(max_length=1000, blank=True)
    link_url = models.URLField(max_length=1000, blank=True)
    legacy_id = models.PositiveIntegerField(null=True, blank=True, unique=True, editable=False)
    is_published = models.BooleanField(default=False, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='roadmap_items_created')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='roadmap_items_updated')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('target_date', '-created_at')


class RoadmapSettings(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    cover_url = models.URLField(max_length=1000, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
