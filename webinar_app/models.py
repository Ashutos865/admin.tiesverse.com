from django.db import models


class EventFormQuestion(models.Model):
    FIELD_TYPES = [
        ('text',     'Short Text'),
        ('textarea', 'Long Text'),
        ('email',    'Email'),
        ('phone',    'Phone'),
        ('select',   'Dropdown'),
        ('radio',    'Radio Buttons'),
        ('checkbox', 'Checkboxes'),
    ]
    event_key   = models.CharField(max_length=255)         # slugified title or id
    event_type  = models.CharField(max_length=20)          # 'event' | 'webinar'
    city_event = models.ForeignKey(
        'tiesverse_app.Event', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='form_questions',
    )
    registration_event = models.ForeignKey(
        'tiesverse_app.EventRegistration', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='form_questions',
    )
    event_title = models.CharField(max_length=255, blank=True)
    label       = models.CharField(max_length=255)
    field_type  = models.CharField(max_length=20, choices=FIELD_TYPES, default='text')
    placeholder = models.CharField(max_length=255, blank=True)
    options     = models.TextField(blank=True)             # comma-separated for select/radio/checkbox
    required    = models.BooleanField(default=True)
    order       = models.PositiveIntegerField(default=0)
    created_at  = models.DateTimeField(auto_now_add=True)

    # Which step of the form this question is asked on. Sections are named per
    # event, so they can be renamed, reordered or added to without touching the
    # questions themselves.
    section     = models.PositiveIntegerField(default=1)

    # The registration column this answer belongs in, when it is one the rest
    # of the system depends on. 'name' and 'email' are the two that matter:
    # every confirmation, reminder and certificate is addressed from those
    # columns, so a question carrying maps_to cannot be deleted or have its
    # binding changed — only its wording. Everything else has maps_to='' and
    # is stored as a free-form answer.
    maps_to     = models.CharField(max_length=40, blank=True, default='')

    # A locked question may be reworded and moved, never removed: without a
    # name and an email there is nobody to write to.
    LOCKED_FIELDS = ('name', 'email')

    @property
    def is_locked(self):
        return self.maps_to in self.LOCKED_FIELDS

    class Meta:
        db_table = 'event_form_questions'
        ordering = ['order', 'id']
        constraints = [models.CheckConstraint(
            condition=models.Q(city_event__isnull=True) | models.Q(registration_event__isnull=True),
            name='question_one_event_target',
        )]

    def __str__(self):
        return f'[{self.event_key}] {self.label}'


class EventFormSection(models.Model):
    """A step of the registration form.

    Sections exist per event so one webinar can ask in three steps and another
    in five. A question points at a section by number rather than by row, so
    renaming or reordering sections never orphans a question — and deleting a
    section moves its questions rather than taking them with it.
    """
    event_key  = models.CharField(max_length=255)
    event_type = models.CharField(max_length=20)
    city_event = models.ForeignKey(
        'tiesverse_app.Event', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='form_sections',
    )
    registration_event = models.ForeignKey(
        'tiesverse_app.EventRegistration', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='form_sections',
    )
    number     = models.PositiveIntegerField(default=1)     # matches question.section
    title      = models.CharField(max_length=120)
    subtitle   = models.CharField(max_length=255, blank=True)
    order      = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'event_form_sections'
        ordering = ['order', 'number', 'id']
        unique_together = [('event_key', 'event_type', 'number')]
        constraints = [models.CheckConstraint(
            condition=models.Q(city_event__isnull=True) | models.Q(registration_event__isnull=True),
            name='section_one_event_target',
        )]

    def __str__(self):
        return f'[{self.event_key}] {self.number}. {self.title}'


class EventFormAccess(models.Model):
    LEVELS = [('owner', 'Owner'), ('editor', 'Editor'), ('viewer', 'Viewer')]

    member = models.ForeignKey('career_app.OnboardingSubmission', on_delete=models.CASCADE)
    city_event = models.ForeignKey(
        'tiesverse_app.Event', null=True, blank=True, on_delete=models.CASCADE,
    )
    registration_event = models.ForeignKey(
        'tiesverse_app.EventRegistration', null=True, blank=True, on_delete=models.CASCADE,
    )
    level = models.CharField(max_length=10, choices=LEVELS)
    granted_by_user_id = models.PositiveBigIntegerField(null=True, blank=True)
    review_reference = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'event_form_access'
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(city_event__isnull=False, registration_event__isnull=True)
                    | models.Q(city_event__isnull=True, registration_event__isnull=False)
                ),
                name='access_exactly_one_event_target',
            ),
            models.CheckConstraint(
                condition=models.Q(level__in=['owner', 'editor', 'viewer']),
                name='access_known_level',
            ),
            models.UniqueConstraint(
                fields=['member', 'city_event'],
                condition=models.Q(city_event__isnull=False),
                name='access_unique_city_member',
            ),
            models.UniqueConstraint(
                fields=['member', 'registration_event'],
                condition=models.Q(registration_event__isnull=False),
                name='access_unique_registration_member',
            ),
        ]


# The three steps the form has always had. Used when an event has no sections
# of its own, so an existing webinar keeps the shape people already know.
DEFAULT_SECTIONS = [
    (1, 'Personal Info', ''),
    (2, 'Professional Details', ''),
    (3, 'Final Details', ''),
]


class WebinarEvent(models.Model):
    title = models.CharField(max_length=255)
    speaker = models.CharField(max_length=255)
    scheduled_time = models.DateTimeField()
    meeting_link = models.URLField(blank=True, null=True)

    def __str__(self):
        return self.title

class RegistrationForm(models.Model):
    PAYMENT_STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Success', 'Success'),
        ('Failed', 'Failed'),
    ]
    webinar = models.ForeignKey(WebinarEvent, on_delete=models.CASCADE)
    user_name = models.CharField(max_length=255)
    user_email = models.EmailField()
    date_of_filling = models.DateTimeField(auto_now_add=True)
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    payment_status = models.CharField(max_length=50, choices=PAYMENT_STATUS_CHOICES, default='Pending')
    is_accepted = models.BooleanField(default=False)
    notification_sent = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user_name} - {self.webinar.title}"

class CalendarEvent(models.Model):
    webinar = models.ForeignKey(WebinarEvent, on_delete=models.CASCADE)
    calendar_id = models.CharField(max_length=255)
    sync_status = models.BooleanField(default=False)

    def __str__(self):
        return f"Calendar sync for {self.webinar.title}"


class WebinarReminderSchedule(models.Model):
    """One administrator-scheduled reminder for a listed webinar or workshop.

    ``event_id`` refers to ``tiesverse_app.EventRegistration``. It is stored as
    an integer rather than a cross-app foreign key because both apps are routed
    to the same SQLite database but are also imported independently by the
    registration sync tools.
    """

    STATUS_SCHEDULED = 'scheduled'
    STATUS_SENDING = 'sending'
    STATUS_PARTIAL = 'partial'
    STATUS_SENT = 'sent'
    STATUS_CANCELLED = 'cancelled'
    STATUS_MISSED = 'missed'
    STATUS_CHOICES = [
        (STATUS_SCHEDULED, 'Scheduled'),
        (STATUS_SENDING, 'Sending'),
        (STATUS_PARTIAL, 'Retrying failed recipients'),
        (STATUS_SENT, 'Sent'),
        (STATUS_CANCELLED, 'Cancelled'),
        (STATUS_MISSED, 'Missed'),
    ]

    event_id = models.PositiveBigIntegerField(db_index=True)
    event_title = models.CharField(max_length=255)
    scheduled_for = models.DateTimeField(db_index=True)
    status = models.CharField(
        max_length=12, choices=STATUS_CHOICES, default=STATUS_SCHEDULED,
        db_index=True,
    )
    claimed_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    sent_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'webinar_reminder_schedules'
        ordering = ['scheduled_for', 'id']
        indexes = [
            models.Index(
                fields=['status', 'scheduled_for'],
                name='webinar_reminder_due',
            ),
        ]

    def __str__(self):
        return f'{self.event_title} at {self.scheduled_for}'


class WebinarTeamTask(models.Model):
    """One piece of Webinar team work, shown once even with several assignees."""
    title = models.CharField(max_length=500)
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=10, default='medium')
    due_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    links = models.JSONField(default=list, blank=True)
    event = models.ForeignKey('tiesverse_app.EventRegistration', null=True, blank=True,
                              on_delete=models.SET_NULL, related_name='team_tasks')
    owner = models.ForeignKey('career_app.OnboardingSubmission', on_delete=models.PROTECT,
                              related_name='owned_webinar_team_tasks')
    created_by = models.ForeignKey('career_app.OnboardingSubmission', null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'webinar_team_tasks'
        ordering = ['-created_at', '-id']


class WebinarTaskAssignment(models.Model):
    """A member's existing HQ task for one Webinar team task."""
    team_task = models.ForeignKey(WebinarTeamTask, on_delete=models.CASCADE,
                                  related_name='assignments')
    member = models.ForeignKey('career_app.OnboardingSubmission', on_delete=models.PROTECT,
                               related_name='webinar_task_assignments')
    task = models.OneToOneField('career_app.Task', on_delete=models.CASCADE,
                                related_name='webinar_assignment')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'webinar_task_assignments'
        constraints = [models.UniqueConstraint(fields=['team_task', 'member'],
                                                name='unique_webinar_task_member')]


class ShareEvent(models.Model):
    """One row per press of a share button on the post-registration screen.

    Crew status is resolved SERVER-side from the sharer's email at the moment
    of the click and stamped here — never read from the browser, and never
    looked up later. Someone who leaves the team in November keeps their
    October referrals attributed as crew, because that is what was true when
    they shared.

    Lives in turso_db (local) rather than the remote registrations table: this
    is high-volume, low-value telemetry and must never sit on the registration
    write path.
    """
    KIND_CREW = 'crew'
    KIND_PUBLIC = 'public'

    # Who shared — identified by the email they registered with.
    sharer_email = models.EmailField(db_index=True)
    sharer_name = models.CharField(max_length=255, blank=True)

    # Crew or not, decided at click time.
    sharer_kind = models.CharField(
        max_length=10, default=KIND_PUBLIC, db_index=True,
        choices=[(KIND_CREW, 'Crew'), (KIND_PUBLIC, 'Public')])
    # Set only for crew — the two ways to reach their record.
    sharer_crew_id = models.CharField(max_length=32, blank=True)
    sharer_member_id = models.IntegerField(null=True, blank=True)
    # Set only for non-crew — enough to name them without a second lookup.
    sharer_organization = models.CharField(max_length=255, blank=True)

    # What they shared.
    event_id = models.CharField(max_length=255, blank=True, db_index=True)
    event_title = models.CharField(max_length=255, blank=True)
    channel = models.CharField(max_length=24, blank=True)   # whatsapp|linkedin|x|copy|native

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    ip = models.CharField(max_length=64, blank=True)

    # Once the event is over, the list of WHO registered under this sharer is
    # deleted, but the credit is not. These bank the totals at that moment, so
    # "Ahalya brought 4" survives while the four names do not.
    referred_archived = models.IntegerField(default=0)
    referred_paid_archived = models.IntegerField(default=0)
    referrals_purged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'share_events'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.sharer_email} shared {self.event_title} via {self.channel}'
