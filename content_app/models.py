"""Content Calendar — the Content department's planning workspace.

A `ContentItem` is one planned piece of content: the row you see in the table,
the card you drag on the Kanban board, and the chip you drag on the calendar.

Two dates do different jobs and must not be conflated:
  * `due_date`     — when the writer/designer owes the work
  * `release_date` — when it goes out; this is what the calendar is keyed on

Each item may own a real `career_app.Task`, so assigned work shows up in the
person's normal task list instead of living in a second, invisible tracker.
Models live on turso_db (see config/routers.py); the FK to auth.User therefore
uses db_constraint=False, and is never select_related across the DB boundary.
"""
from django.conf import settings
from django.db import models

# Kanban columns, in board order. Deliberately richer than Task.STATUS_CHOICES —
# content has production stages a generic task does not; services.py maps between
# the two so the linked task still reads sensibly in the task tracker.
STATUS_IDEA = 'idea'
STATUS_SCRIPTING = 'scripting'
STATUS_DESIGN = 'design'
STATUS_EDITING = 'editing'
STATUS_REVIEW = 'review'
STATUS_SCHEDULED = 'scheduled'
STATUS_PUBLISHED = 'published'
STATUS_CHOICES = [
    (STATUS_IDEA, 'Idea'),
    (STATUS_SCRIPTING, 'Scripting'),
    (STATUS_DESIGN, 'Design'),
    (STATUS_EDITING, 'Editing'),
    (STATUS_REVIEW, 'Review'),
    (STATUS_SCHEDULED, 'Scheduled'),
    (STATUS_PUBLISHED, 'Published'),
]
BOARD_ORDER = [s for s, _ in STATUS_CHOICES]

CONTENT_TYPE_CHOICES = [
    ('carousel', 'Carousel / Static'),
    ('reel', 'Reel / Short'),
    ('story', 'Story'),
    ('article', 'Article'),
    ('video', 'Long-form Video'),
    ('podcast', 'Podcast'),
    ('report', 'Report'),
    ('other', 'Other'),
]

PRIORITY_CHOICES = [
    ('low', 'Low'),
    ('medium', 'Medium'),
    ('high', 'High'),
    ('urgent', 'Urgent'),
]

EFFORT_CHOICES = [
    ('s', 'Small'),
    ('m', 'Medium'),
    ('l', 'Large'),
]

# Offered in the UI; stored as a JSON list so a new platform needs no migration.
PLATFORM_OPTIONS = [
    'Instagram', 'LinkedIn', 'YouTube', 'X', 'Facebook',
    'Website', 'Substack', 'WhatsApp', 'Threads', 'Other',
]


class ContentItem(models.Model):
    # Legacy free-text brand. Kept so existing rows keep their value while the
    # category FK below becomes the real field; the API mirrors the two.
    brand = models.CharField(max_length=200, blank=True)
    category = models.ForeignKey(
        'ContentCategory', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='items')
    # Archived items leave the board but keep their record and their history.
    archived_at = models.DateTimeField(null=True, blank=True, db_index=True)
    # Work delivered at the end: images plus where it went live. Optional, and
    # the source for publishing this piece to the public Media page.
    assets = models.JSONField(default=list, blank=True)      # [url, ...]
    media_post_id = models.IntegerField(null=True, blank=True)
    title = models.CharField(max_length=500)
    content_type = models.CharField(
        max_length=20, choices=CONTENT_TYPE_CHOICES, default='other')
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_IDEA, db_index=True)

    # Two independent assignment tracks — the writing side and the design side
    # are usually different people and are scheduled separately.
    content_assignees = models.ManyToManyField(
        'career_app.OnboardingSubmission', blank=True,
        related_name='content_items_writing')
    # Editing is its own job, not a synonym for writing: one field for both
    # meant you could not tell who wrote a piece from who edited it.
    editor_assignees = models.ManyToManyField(
        'career_app.OnboardingSubmission', blank=True,
        related_name='content_items_editing')
    graphics_assignees = models.ManyToManyField(
        'career_app.OnboardingSubmission', blank=True,
        related_name='content_items_graphics')

    doc_url = models.URLField(max_length=1000, blank=True)      # Google Doc / design file
    extra_links = models.JSONField(default=list, blank=True)    # [{label, url}, …]

    due_date = models.DateField(null=True, blank=True)          # work owed by
    release_date = models.DateField(null=True, blank=True, db_index=True)  # drives the calendar

    platforms = models.JSONField(default=list, blank=True)      # ['Instagram', …]
    posting_url = models.URLField(max_length=1000, blank=True)  # where it went live

    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='medium')
    effort = models.CharField(max_length=1, choices=EFFORT_CHOICES, blank=True)
    notes = models.TextField(blank=True)

    # Linked tasks — ONE PER ASSIGNEE, because career_app.Task.assigned_to is a
    # ForeignKey and can only name one person. Three people on a piece of content
    # therefore means three tasks, so the work shows up for each of them.
    # `task` is kept as the "primary" task for backwards compatibility and for a
    # quick summary in the panel; `tasks` is the full set.
    task = models.ForeignKey(
        'career_app.Task', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='content_items')
    tasks = models.ManyToManyField(
        'career_app.Task', blank=True, related_name='content_items_all')

    # Manual position within a Kanban column (lower first).
    order = models.PositiveIntegerField(default=0)

    # Per-item switch: WhatsApp costs money per message, so notifying is a
    # deliberate choice rather than something that fires on every edit.
    notify_on_assign = models.BooleanField(default=True)

    created_by_admin = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        db_constraint=False, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'content_items'
        ordering = ['order', '-created_at']
        indexes = [
            models.Index(fields=['status', 'order']),
            models.Index(fields=['release_date']),
            models.Index(fields=['due_date']),
        ]

    def __str__(self):
        return f'{self.title} [{self.status}]'


class SocialOAuthApp(models.Model):
    provider = models.CharField(max_length=16, unique=True, choices=[
        ('instagram', 'Instagram'), ('youtube', 'YouTube')])
    client_id = models.CharField(max_length=300)
    client_secret_encrypted = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'content_social_oauth_apps'


class SocialAccount(models.Model):
    provider = models.CharField(max_length=16, choices=[
        ('instagram', 'Instagram'), ('youtube', 'YouTube')])
    provider_id = models.CharField(max_length=100)
    display_name = models.CharField(max_length=200)
    access_token_encrypted = models.TextField(blank=True)
    refresh_token_encrypted = models.TextField(blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    connected = models.BooleanField(default=True)
    connected_at = models.DateTimeField(auto_now_add=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    source_mode = models.CharField(max_length=16, default='oauth', choices=[
        ('oauth', 'Official API'), ('public', 'Public profile')])
    username = models.CharField(max_length=30, blank=True)
    connection_error = models.CharField(max_length=350, blank=True)
    oauth_scopes = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'content_social_accounts'
        constraints = [models.UniqueConstraint(
            fields=['provider', 'provider_id'], name='unique_social_provider_account')]

    def __str__(self):
        return f'{self.provider}: {self.display_name}'


class SocialRoute(models.Model):
    source = models.ForeignKey(SocialAccount, on_delete=models.PROTECT,
                               related_name='outgoing_routes')
    destination = models.ForeignKey(SocialAccount, on_delete=models.PROTECT,
                                    related_name='incoming_routes')
    enabled = models.BooleanField(default=False)
    enabled_at = models.DateTimeField(null=True, blank=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    interval_minutes = models.PositiveIntegerField(default=0)
    next_slot_at = models.DateTimeField(null=True, blank=True)
    last_uploaded_at = models.DateTimeField(null=True, blank=True)
    rewrite_metadata = models.BooleanField(default=True)
    editorial_context = models.TextField(blank=True)
    auto_approve = models.BooleanField(default=False)
    rights_confirmed = models.BooleanField(default=False)
    keep_original_audio = models.BooleanField(default=False)
    youtube_privacy = models.CharField(max_length=8, default='private', choices=[
        ('private', 'Private'), ('unlisted', 'Unlisted'), ('public', 'Public')])
    made_for_kids = models.BooleanField(default=False)
    post_first_comment = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'content_social_routes'
        constraints = [models.UniqueConstraint(
            fields=['source', 'destination'], name='unique_social_route')]


class SocialOAuthAttempt(models.Model):
    state_digest = models.CharField(max_length=64, unique=True)
    provider = models.CharField(max_length=16)
    admin_user_id = models.PositiveBigIntegerField()
    redirect_uri = models.URLField(max_length=500)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'content_social_oauth_attempts'


class SocialPublication(models.Model):
    """One Instagram post headed to one YouTube channel."""

    STATUS_CHOICES = [
        ('review', 'Needs review'),
        ('approved', 'Approved'),
        ('processing', 'Processing'),
        ('uploaded_private', 'Uploaded privately'),
        ('uploaded_unlisted', 'Uploaded unlisted'),
        ('published', 'Published'),
        ('failed', 'Needs attention'),
        ('skipped', 'Skipped'),
    ]

    content_item = models.ForeignKey(
        ContentItem, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='social_publications')
    route = models.ForeignKey(SocialRoute, on_delete=models.SET_NULL, null=True,
                              blank=True, related_name='publications')
    instagram_account_id = models.CharField(max_length=100)
    instagram_media_id = models.CharField(max_length=100)
    youtube_channel_id = models.CharField(max_length=100)
    instagram_url = models.URLField(max_length=1000, blank=True)
    media_type = models.CharField(max_length=32)
    instagram_caption = models.TextField(blank=True)
    source_timestamp = models.DateTimeField(null=True, blank=True)
    youtube_title = models.CharField(max_length=100)
    youtube_description = models.TextField(blank=True)
    alternate_titles = models.JSONField(default=list, blank=True)
    youtube_tags = models.JSONField(default=list, blank=True)
    youtube_hashtags = models.JSONField(default=list, blank=True)
    first_comment = models.TextField(blank=True)
    media_summary = models.TextField(blank=True)
    metadata_required = models.BooleanField(default=False)
    metadata_status = models.CharField(max_length=16, default='pending', choices=[
        ('pending', 'Pending'), ('processing', 'Generating'), ('ready', 'Ready'),
        ('needs_review', 'Needs context'), ('failed', 'Failed')])
    metadata_error = models.CharField(max_length=350, blank=True)
    metadata_claimed_at = models.DateTimeField(null=True, blank=True)
    metadata_retry_at = models.DateTimeField(null=True, blank=True)
    scheduled_for = models.DateTimeField(null=True, blank=True, db_index=True)
    uploaded_at = models.DateTimeField(null=True, blank=True)
    comment_started = models.BooleanField(default=False)
    youtube_comment_id = models.CharField(max_length=200, blank=True)
    comment_error = models.CharField(max_length=350, blank=True)
    youtube_privacy = models.CharField(max_length=8, choices=[
        ('private', 'Private'), ('unlisted', 'Unlisted'), ('public', 'Public')], default='private')
    made_for_kids = models.BooleanField(default=False)
    keep_original_audio = models.BooleanField(default=False)
    rights_confirmed = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='review', db_index=True)
    youtube_video_id = models.CharField(max_length=100, blank=True)
    upload_started = models.BooleanField(default=False)
    upload_started_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=500, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    claimed_at = models.DateTimeField(null=True, blank=True)
    approved_by_admin = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        db_constraint=False, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'content_social_publications'
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(
            fields=['instagram_account_id', 'instagram_media_id', 'youtube_channel_id'],
            name='unique_social_destination')]
        indexes = [models.Index(fields=['status', 'created_at'])]

    def __str__(self):
        return f'{self.instagram_media_id} -> {self.youtube_channel_id} ({self.status})'


class SocialAutomationConfig(models.Model):
    """The single admin-owned worker configuration. Secrets never leave the API."""

    enabled = models.BooleanField(default=False)
    sync_interval_minutes = models.PositiveSmallIntegerField(default=5)
    monthly_upload_limit = models.PositiveIntegerField(default=20)
    ai_model = models.CharField(max_length=200, default='openrouter/free')
    ai_key_encrypted = models.TextField(blank=True)
    system_prompt = models.TextField(blank=True)
    ai_daily_limit = models.PositiveSmallIntegerField(default=20)
    ai_usage_date = models.DateField(null=True, blank=True)
    ai_usage_count = models.PositiveIntegerField(default=0)
    sync_requested_at = models.DateTimeField(null=True, blank=True)
    last_discovery_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'content_social_automation_config'


class WhatsAppLog(models.Model):
    """Every WhatsApp notification attempt — sent, skipped or failed.

    Meta bills per message, so there is a record of exactly what went out and
    what did not. `skipped` is a first-class outcome, not an error: it covers a
    member with no opt-in, a missing number, the daily cap, and the normal state
    before any credentials exist — each with its reason in `error`.
    """
    STATUS_CHOICES = [
        ('sent', 'Sent'),
        ('skipped', 'Skipped'),
        ('failed', 'Failed'),
    ]

    member = models.ForeignKey(
        'career_app.OnboardingSubmission', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='whatsapp_logs')
    item = models.ForeignKey(
        'ContentItem', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='whatsapp_logs')
    to_number = models.CharField(max_length=20, blank=True)
    template = models.CharField(max_length=100, blank=True)
    params = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, db_index=True)
    error = models.CharField(max_length=500, blank=True)
    wamid = models.CharField(max_length=128, blank=True)   # Meta's message id
    sent_by_admin = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        db_constraint=False, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'content_whatsapp_logs'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['status', '-created_at'])]

    def __str__(self):
        return f'{self.status} → {self.to_number or "(no number)"}'


class ContentActivity(models.Model):
    """Audit trail + lightweight comments, shown in the detail panel.

    Every status move, reschedule and edit writes one row, so a piece of content
    carries its own history — who moved it, when, and from what.
    """
    VERB_CHOICES = [
        ('created', 'Created'),
        ('updated', 'Updated'),
        ('status_changed', 'Status changed'),
        ('rescheduled', 'Rescheduled'),
        ('assigned', 'Assignees changed'),
        ('commented', 'Commented'),
        ('task_linked', 'Task linked'),
        ('deleted', 'Deleted'),
    ]

    item = models.ForeignKey(
        ContentItem, on_delete=models.CASCADE, related_name='activity')
    actor_admin = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        db_constraint=False, related_name='+')
    actor_name = models.CharField(max_length=255, blank=True)
    verb = models.CharField(max_length=20, choices=VERB_CHOICES)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'content_activity'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['item', '-created_at'])]

    def __str__(self):
        return f'{self.verb} · {self.item_id}'


class ContentCategory(models.Model):
    """A brand or project a content item belongs to (TIES, FPI, a campaign).

    `brand` on ContentItem was free text, so every typo became a new "brand"
    and nothing could be grouped reliably. Categories are created from the
    panel itself (Notion-style: type a name, press create), so this stays a
    real list without anyone having to visit a settings screen.
    """
    name = models.CharField(max_length=120, unique=True)
    color = models.CharField(max_length=9, blank=True)      # '#fe7a00'
    order = models.IntegerField(default=0)
    archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'content_categories'
        ordering = ['order', 'name']
        verbose_name_plural = 'content categories'

    def __str__(self):
        return self.name


class PushDevice(models.Model):
    """One phone belonging to one member.

    A person may carry a phone and a tablet, so this is not one-to-one. The
    identifier is what Google needs to deliver a message; it is not a password
    and cannot be used to read anything.

    Rows are deactivated rather than deleted when Google reports a phone is
    gone, so the history of which devices existed is not silently rewritten.
    """
    member = models.ForeignKey(
        'career_app.OnboardingSubmission', on_delete=models.CASCADE,
        related_name='push_devices',
    )
    # Kept alongside the member so a notification can skip the person who
    # caused the event, which is the difference between useful and irritating.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        db_constraint=False, related_name='+',
    )
    token = models.CharField(max_length=255, unique=True, db_index=True)
    platform = models.CharField(max_length=20, default='android')
    device_name = models.CharField(max_length=120, blank=True)
    # {kind: false} for anything this person switched off. Absent means on, so
    # a phone registered before a new kind existed still receives it.
    prefs = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'content_push_devices'
        ordering = ['-last_used_at', '-created_at']

    def __str__(self):
        return f'{self.member_id}: {self.device_name or self.platform}'


class PushBroadcast(models.Model):
    """One notification sent by hand from the panel.

    Written down because sending to everybody's phone is not a small act: it
    should be possible, afterwards, to see who did it and what it said. Nothing
    reads these rows except the page that lists them.
    """
    sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        db_constraint=False, related_name='+',
    )
    sent_by_name = models.CharField(max_length=120, blank=True)
    title = models.CharField(max_length=200)
    body = models.TextField()
    # How many phones were addressed, and how many Firebase accepted. They
    # differ when a phone has gone away since it last registered.
    devices_targeted = models.PositiveIntegerField(default=0)
    devices_reached = models.PositiveIntegerField(default=0)
    # Who it went to, by name, so the record still reads sensibly after
    # somebody leaves and their member row is gone.
    recipients = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'content_push_broadcasts'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.created_at:%Y-%m-%d %H:%M} {self.title[:40]}'


class NotificationTone(models.Model):
    """The notification sound, uploaded from the panel.

    Only the newest row matters; the rest are kept so a previous sound can be
    looked at, and so it is clear who changed it and when.

    `version` is what the phone compares against. Android fixes a notification
    channel's sound when the channel is created and ignores later changes, so
    the app cannot swap the sound in place — it makes a new channel named after
    this version and deletes the old one. That is invisible to the person: the
    settings screen still shows a single entry.
    """
    version = models.PositiveIntegerField(unique=True)
    # The prepared file: mono, normalised, in a format Android will play.
    audio = models.BinaryField()
    filename = models.CharField(max_length=200, blank=True)
    duration_ms = models.PositiveIntegerField(default=0)
    size_bytes = models.PositiveIntegerField(default=0)
    uploaded_by_name = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'content_notification_tones'
        ordering = ['-version']

    def __str__(self):
        return f'tone v{self.version} ({self.filename})'
