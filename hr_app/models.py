import uuid

from django.db import models


class RecruitmentCandidate(models.Model):
    STAGES = [
        ('applied', 'Applied'), ('screening', 'Screening'),
        ('interview', 'Interview'), ('assessment', 'Assessment'),
        ('selected', 'Selected'), ('offer_sent', 'Offer Sent'),
        ('offer_accepted', 'Offer Accepted'), ('joined', 'Joined'),
        ('rejected', 'Rejected'), ('withdrawn', 'Withdrawn'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    external_application_id = models.CharField(max_length=100, blank=True, db_index=True)
    full_name = models.CharField(max_length=255)
    email = models.EmailField()
    phone = models.CharField(max_length=40, blank=True)
    position = models.CharField(max_length=255)
    department = models.CharField(max_length=255, blank=True)
    employment_type = models.CharField(max_length=80, default='Full-time')
    source = models.CharField(max_length=120, blank=True)
    stage = models.CharField(max_length=30, choices=STAGES, default='applied', db_index=True)
    application_date = models.DateField(null=True, blank=True)
    interview_at = models.DateTimeField(null=True, blank=True)
    assigned_to = models.CharField(max_length=255, blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    expected_joining_date = models.DateField(null=True, blank=True)
    joining_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [
            models.Index(fields=['stage', '-updated_at']),
            models.Index(fields=['email']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['external_application_id'],
                condition=~models.Q(external_application_id=''),
                name='unique_nonempty_hr_external_application',
            ),
        ]

    def __str__(self):
        return f'{self.full_name} — {self.position}'


class InternVolunteer(models.Model):
    KINDS = [('intern', 'Intern'), ('volunteer', 'Volunteer')]
    STATUSES = [
        ('planned', 'Planned'), ('active', 'Active'), ('on_hold', 'On Hold'),
        ('completed', 'Completed'), ('terminated', 'Terminated'),
    ]
    CERTIFICATE_STATUSES = [
        ('not_eligible', 'Not Eligible'), ('pending', 'Pending'),
        ('issued', 'Issued'), ('revoked', 'Revoked'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=20, choices=KINDS, default='intern')
    full_name = models.CharField(max_length=255)
    email = models.EmailField()
    phone = models.CharField(max_length=40, blank=True)
    department = models.CharField(max_length=255)
    role = models.CharField(max_length=255)
    supervisor = models.CharField(max_length=255, blank=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUSES, default='planned', db_index=True)
    hours_completed = models.DecimalField(max_digits=8, decimal_places=1, default=0)
    certificate_status = models.CharField(
        max_length=20, choices=CERTIFICATE_STATUSES, default='pending'
    )
    certificate_number = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return f'{self.full_name} — {self.get_kind_display()}'


class HRCertificate(models.Model):
    CATEGORIES = [
        ('employment', 'Employment'), ('internship', 'Internship'),
        ('volunteer', 'Volunteer'), ('experience', 'Experience'),
        ('completion', 'Completion'), ('appreciation', 'Appreciation'),
        ('other', 'Other'),
    ]
    STATUSES = [('valid', 'Valid'), ('expired', 'Expired'), ('revoked', 'Revoked')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    certificate_number = models.CharField(max_length=100, unique=True)
    holder_name = models.CharField(max_length=255)
    holder_email = models.EmailField(blank=True)
    category = models.CharField(max_length=30, choices=CATEGORIES)
    title = models.CharField(max_length=255)
    issue_date = models.DateField()
    expiry_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUSES, default='valid')
    source_record_type = models.CharField(max_length=50, blank=True)
    source_record_id = models.CharField(max_length=100, blank=True)
    document_url = models.URLField(max_length=1000, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-issue_date', '-created_at']

    def __str__(self):
        return f'{self.certificate_number} — {self.holder_name}'


class OfferTemplate(models.Model):
    TYPES = [
        ('employment', 'Employment'), ('internship', 'Internship'),
        ('volunteer', 'Volunteer'), ('contract', 'Contract'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    offer_type = models.CharField(max_length=30, choices=TYPES, default='employment')
    subject = models.CharField(max_length=255, default='Offer from Tiesverse')
    body_template = models.TextField(
        help_text='Supports placeholders such as {{candidate_name}}, {{role}}, and {{joining_date}}.'
    )
    terms_template = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name', '-version']

    def __str__(self):
        return f'{self.name} v{self.version}'


class OfferLetterLog(models.Model):
    STATUSES = [
        ('draft', 'Draft'), ('approved', 'Approved'), ('sent', 'Sent'),
        ('accepted', 'Accepted'), ('declined', 'Declined'),
        ('expired', 'Expired'), ('revoked', 'Revoked'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    candidate = models.ForeignKey(
        RecruitmentCandidate, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='offer_letters'
    )
    template = models.ForeignKey(
        OfferTemplate, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='offer_letters'
    )
    candidate_name = models.CharField(max_length=255)
    candidate_email = models.EmailField()
    role = models.CharField(max_length=255)
    department = models.CharField(max_length=255, blank=True)
    compensation = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=10, default='INR')
    issue_date = models.DateField()
    joining_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUSES, default='draft', db_index=True)
    subject = models.CharField(max_length=255, blank=True)
    body = models.TextField(blank=True)
    terms = models.TextField(blank=True)
    document_url = models.URLField(max_length=1000, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-issue_date', '-created_at']

    def __str__(self):
        return f'Offer for {self.candidate_name} — {self.role}'
