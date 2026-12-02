from datetime import timedelta
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


class Position(models.Model):
    title = models.CharField(max_length=255)
    department = models.CharField(max_length=255)
    description = models.TextField()
    is_open = models.BooleanField(default=True)

    def __str__(self):
        return self.title


class Enrollment(models.Model):
    STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Reviewed', 'Reviewed'),
        ('Accepted', 'Accepted'),
        ('Rejected', 'Rejected'),
    ]
    position = models.ForeignKey(Position, on_delete=models.CASCADE)
    applicant_name = models.CharField(max_length=255)
    email = models.EmailField()
    resume = models.FileField(upload_to='resumes/')
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='Pending')

    def __str__(self):
        return f"{self.applicant_name} - {self.position.title}"


class OfferLetter(models.Model):
    applicant = models.ForeignKey(Enrollment, on_delete=models.CASCADE)
    salary = models.DecimalField(max_digits=10, decimal_places=2)
    joining_date = models.DateField()
    generated_pdf = models.FileField(upload_to='offers/', blank=True, null=True)

    def __str__(self):
        return f"Offer for {self.applicant.applicant_name}"


class HRDepartment(models.Model):
    name = models.CharField(max_length=255, unique=True)
    description = models.TextField(blank=True)
    lead_name = models.CharField(max_length=255, blank=True)
    co_lead_name = models.CharField(max_length=255, blank=True)
    # Leadership by LINK, not by spelling. The *_name text fields above remain
    # the editor's input and the display value, but access is resolved through
    # these links (dept_links.py keeps them in sync from the names): a member
    # who is renamed keeps every lead power, which the lower-cased string
    # comparison silently lost (access audit, gap R1). db_constraint=False
    # matches the codebase style on turso_db, where FK enforcement is off.
    lead = models.ForeignKey('OnboardingSubmission', null=True, blank=True,
                             on_delete=models.SET_NULL, related_name='+',
                             db_constraint=False)
    co_lead = models.ForeignKey('OnboardingSubmission', null=True, blank=True,
                                on_delete=models.SET_NULL, related_name='+',
                                db_constraint=False)
    is_active = models.BooleanField(default=True)
    # A restricted department is invisible to HR: it is filtered out of the
    # department list and cannot be assigned to a member by anyone except a
    # superadmin. Finance is restricted, so HR cannot see it exists, let alone
    # put someone in it.
    is_restricted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'hr_departments'
        ordering = ['name']

    def __str__(self):
        return self.name


# ── Employment & Role choices ──────────────────────────────────────────────────

EMPLOYMENT_TYPE_CHOICES = [
    ('Intern', 'Intern'),
    ('Full-Time', 'Full-Time'),
    ('Part-Time', 'Part-Time'),
    ('Freelance', 'Freelance'),
    ('Volunteer', 'Volunteer'),
]

PORTAL_ROLE_CHOICES = [
    ('member', 'Member'),
    ('intern', 'Intern'),
    ('team_lead', 'Team Lead'),
    ('advisory', 'Advisory'),
    ('hr', 'HR'),
    ('admin', 'Admin'),
    ('contractual', 'Contractual'),
    ('superuser', 'Super User'),   # full access — sets Django is_superuser
]


# ── Crew ID Standard: identity class + account status ──────────────────────────
# The 11 identity classes from the Ties HQ Crew ID Standard. Stored SEPARATELY
# from the Crew ID (the ID never encodes class); a person's class can change
# while their Crew ID stays permanent.
IDENTITY_CLASS_CHOICES = [
    ('EMP', 'Employee'),
    ('INT', 'Intern'),
    ('TRN', 'Trainee'),
    ('CON', 'Contractor'),
    ('FRL', 'Freelancer'),
    ('CNS', 'Consultant'),
    ('CLI', 'Client'),
    ('PRT', 'Partner'),
    ('INS', 'Instructor'),
    ('GST', 'Guest'),
    ('ALM', 'Alumni'),
]

# The 7 account statuses from the standard. This is the identity-standard view of
# a person's lifecycle; the existing lowercase `status` field stays operational.
ACCOUNT_STATUS_CHOICES = [
    ('PENDING', 'Pending'),        # created but activation incomplete
    ('ACTIVE', 'Active'),          # currently authorized
    ('SUSPENDED', 'Suspended'),    # temporarily blocked; identity retained
    ('EXPIRED', 'Expired'),        # temporary engagement/invite expired
    ('OFFBOARDED', 'Offboarded'),  # active relationship ended
    ('ARCHIVED', 'Archived'),      # retained for history/audit/legal
    ('CANCELLED', 'Cancelled'),    # cancelled pre-activation; number reserved, not reused
]

# Default identity class derived from the existing employment_type at mint time.
# HR can override afterwards; this is only the starting value.
EMPLOYMENT_TYPE_TO_CLASS = {
    'Intern': 'INT',
    'Full-Time': 'EMP',
    'Part-Time': 'EMP',
    'Freelance': 'FRL',
    'Volunteer': 'GST',
}


class OnboardingSubmission(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_SUBMITTED = 'submitted'
    STATUS_VERIFIED = 'verified'
    STATUS_REJECTED = 'rejected'
    STATUS_OFFBOARDED = 'offboarded'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_SUBMITTED, 'Submitted'),
        (STATUS_VERIFIED, 'Verified'),
        (STATUS_REJECTED, 'Rejected'),
        (STATUS_OFFBOARDED, 'Offboarded'),
    ]

    # Candidate reference
    candidate_id = models.CharField(max_length=100)
    candidate_name = models.CharField(max_length=255)
    candidate_email = models.EmailField()
    date_of_birth = models.DateField(null=True, blank=True)

    # Which of the two letter designs this person's documents use.
    #
    # Never inferred from a name. Indian names are frequently ambiguous, and a
    # wrong guess prints the wrong pronoun into somebody's permanent
    # professional record. Blank means "not recorded yet": the release screen
    # asks once and saves the answer, so nothing has to be back-filled for the
    # people already in the system.
    GENDER_CHOICES = [('', 'Not recorded'), ('male', 'Male'), ('female', 'Female')]
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES, blank=True)
    role_offered = models.CharField(max_length=255, blank=True)

    # ── Proper structured fields (replacing hr_notes JSON blob) ───────────────
    employment_type = models.CharField(
        max_length=20, choices=EMPLOYMENT_TYPE_CHOICES, blank=True,
    )
    joining_date = models.DateField(null=True, blank=True)
    portal_role = models.CharField(
        max_length=20, choices=PORTAL_ROLE_CHOICES, blank=True,
        help_text='Portal access level assigned by HR on verify',
    )
    member_notes = models.TextField(blank=True, help_text='HR notes about this member')

    # Certificate issuance dates (null = not yet issued)
    cert_internship_issued_at = models.DateTimeField(null=True, blank=True)
    cert_internship_issued_by = models.CharField(max_length=255, blank=True)
    cert_lor_issued_at = models.DateTimeField(null=True, blank=True)
    cert_lor_issued_by = models.CharField(max_length=255, blank=True)
    cert_noc_issued_at = models.DateTimeField(null=True, blank=True)
    cert_noc_issued_by = models.CharField(max_length=255, blank=True)
    # Auto-generated certificate ID/number per doc type: {cert_key: "TIES-..."}.
    # Populated when a certificate is generated from a template that has an
    # auto-generation (generator_enabled) variable.
    certificate_ids = models.JSONField(default=dict, blank=True)
    # Per-document delivery state. An ID is permanent even if email fails;
    # sent_at is recorded separately so HR can finish delivery after exit.
    certificate_delivery = models.JSONField(default=dict, blank=True)
    # ──────────────────────────────────────────────────────────────────────────

    # ── Crew ID Standard (permanent internal identity) ────────────────────────
    # CRW-<Series>-<NNNN>. System-generated, unique, permanent (survives class
    # change / offboarding / rejoin). null until minted so existing rows are
    # valid pre-backfill (SQLite treats multiple NULLs as distinct under UNIQUE).
    crew_id = models.CharField(max_length=12, unique=True, null=True, blank=True, db_index=True)
    # Probation and internship term — the clock that starts at approval
    # (career_app.tenure). Statuses: probation on_probation/confirmed/released;
    # internship active/ended_awaiting/ended/released. The *_at stamps make
    # the nightly notices idempotent.
    probation_days = models.PositiveSmallIntegerField(default=15)
    probation_ends_on = models.DateField(null=True, blank=True)
    probation_status = models.CharField(max_length=16, blank=True, default='')
    probation_lead_notified_at = models.DateTimeField(null=True, blank=True)
    probation_escalated_at = models.DateTimeField(null=True, blank=True)
    internship_term_days = models.PositiveSmallIntegerField(null=True, blank=True)
    internship_ends_on = models.DateField(null=True, blank=True)
    internship_status = models.CharField(max_length=16, blank=True, default='')
    internship_lead_notified_at = models.DateTimeField(null=True, blank=True)
    # The evening-before warning: 'tomorrow is their last day'. Separate
    # from the 7-day notice so one cannot suppress the other, and so the
    # automatic ending can refuse to run when this was never delivered.
    internship_final_notice_at = models.DateTimeField(null=True, blank=True)
    internship_escalated_at = models.DateTimeField(null=True, blank=True)
    identity_class = models.CharField(max_length=3, choices=IDENTITY_CLASS_CHOICES, blank=True)
    account_status = models.CharField(max_length=12, choices=ACCOUNT_STATUS_CHOICES, default='PENDING')
    legacy_id = models.CharField(max_length=100, blank=True)  # old id at migration; never replaces crew_id
    deactivation_reason = models.TextField(blank=True)
    # ──────────────────────────────────────────────────────────────────────────

    # Secure one-time token for upload link
    token = models.CharField(max_length=64, unique=True)

    # Emergency contact (filled by candidate)
    emergency_name = models.CharField(max_length=255, blank=True)
    emergency_phone = models.CharField(max_length=20, blank=True)
    emergency_relation = models.CharField(max_length=100, blank=True)

    # The member's OWN contact number for work notifications. Deliberately
    # separate from emergency_phone, which belongs to their next of kin —
    # sending someone's task reminders to their parent would be wrong.
    # Stored in E.164 (+919876543210) because that is what WhatsApp requires.
    whatsapp_number = models.CharField(max_length=20, blank=True)
    # Opt-in is explicit: no tick, no message.
    notify_whatsapp = models.BooleanField(default=False)

    # Cloudflare R2 object keys
    aadhaar_key = models.CharField(max_length=500, blank=True)
    college_id_key = models.CharField(max_length=500, blank=True)
    photo_key = models.CharField(max_length=500, blank=True)

    has_aadhaar = models.BooleanField(default=False)
    has_college_id = models.BooleanField(default=False)
    has_photo = models.BooleanField(default=False)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)

    assigned_departments = models.JSONField(default=list, blank=True)

    # Legacy — kept for backward compat with any old data; use structured fields above
    hr_notes = models.TextField(blank=True)

    verified_by = models.CharField(max_length=255, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'onboarding_submissions'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.candidate_name} ({self.status})"

    def set_certificate_id(self, cert_key, cert_id):
        """Record the auto-generated ID for a certificate type (e.g. 'internship_cert')."""
        ids = dict(self.certificate_ids or {})
        if ids.get(cert_key) and ids[cert_key] != cert_id:
            raise ValueError('An issued certificate number cannot be replaced.')
        ids[cert_key] = cert_id
        self.certificate_ids = ids
        self.save(update_fields=['certificate_ids'])


# ── Portal user account linked to a verified member ───────────────────────────

class MemberAccount(models.Model):
    submission = models.OneToOneField(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='account',
    )
    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name='member_account', db_constraint=False,
    )
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name='accounts_created', db_constraint=False,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'member_accounts'

    def __str__(self):
        return f"Account: {self.submission.candidate_name}"


# ── Crew ID series counter (atomic sequential number reservation) ──────────────

class CrewSeries(models.Model):
    """One row per Crew ID series (A, B, …, AA, …). `current_number` is the last
    number reserved in this series; the next Crew ID reserves current_number + 1.
    Exactly one series is active at a time. The reservation is done inside a
    write transaction so SQLite's file-level write lock makes it atomic (no
    duplicate numbers even under concurrent provisioning). See career_app.crew_id.
    """
    MAX_PER_SERIES = 9999      # 0001–9999 (0000 is never issued)
    PREPARE_THRESHOLD = 9000   # pre-create the next series at 90% capacity

    series_code = models.CharField(max_length=2, unique=True)   # 'A' … 'ZZ'
    current_number = models.PositiveIntegerField(default=0)     # last reserved (0 = none yet)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'crew_series'
        verbose_name_plural = 'Crew series'

    def __str__(self):
        return f"Series {self.series_code} @ {self.current_number}/{self.MAX_PER_SERIES}"

    @staticmethod
    def next_series_code(code):
        """Successor of a series code: A→B, Z→AA, AZ→BA, ZZ→AAA (unbounded)."""
        code = (code or '').upper()
        if not code:
            return 'A'
        chars = list(code)
        i = len(chars) - 1
        while i >= 0:
            if chars[i] != 'Z':
                chars[i] = chr(ord(chars[i]) + 1)
                return ''.join(chars)
            chars[i] = 'A'
            i -= 1
        return 'A' + ''.join(chars)   # rolled over every position → prepend 'A'


# ── Document / certificate audit log ──────────────────────────────────────────

class DocumentAuditLog(models.Model):
    DOC_OFFER_LETTER = 'offer_letter'
    DOC_INTERNSHIP_CERT = 'internship_cert'
    DOC_LOR = 'lor'
    DOC_NOC = 'noc'
    # Crew ID Standard audit events (identity, not documents).
    DOC_CREW_ID = 'crew_id'
    DOC_IDENTITY_CLASS = 'identity_class'
    DOC_ACCOUNT_STATUS = 'account_status'
    DOC_TENURE = 'tenure'
    DOC_CHOICES = [
        (DOC_OFFER_LETTER, 'Offer Letter'),
        (DOC_INTERNSHIP_CERT, 'Internship Certificate'),
        (DOC_LOR, 'Letter of Recommendation'),
        (DOC_NOC, 'No Objection Certificate'),
        (DOC_CREW_ID, 'Crew ID'),
        (DOC_IDENTITY_CLASS, 'Identity Class'),
        (DOC_ACCOUNT_STATUS, 'Account Status'),
        (DOC_TENURE, 'Probation / Internship'),
    ]
    ACTION_ISSUED = 'issued'
    ACTION_REVOKED = 'revoked'
    ACTION_CHANGED = 'changed'
    ACTION_CHOICES = [
        (ACTION_ISSUED, 'Issued'),
        (ACTION_REVOKED, 'Revoked'),
        (ACTION_CHANGED, 'Changed'),
    ]

    submission = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='doc_audit_logs',
    )
    doc_type = models.CharField(max_length=30, choices=DOC_CHOICES)
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    performed_by_name = models.CharField(max_length=255)
    performed_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
    )
    performed_at = models.DateTimeField(auto_now_add=True)
    note = models.TextField(blank=True)

    class Meta:
        db_table = 'document_audit_logs'
        ordering = ['-performed_at']

    def __str__(self):
        return f"{self.doc_type} {self.action} for {self.submission.candidate_name}"


# ── Attendance ─────────────────────────────────────────────────────────────────

class AttendanceRecord(models.Model):
    STATUS_PRESENT = 'present'
    STATUS_ABSENT = 'absent'
    STATUS_LATE = 'late'
    STATUS_HALF_DAY = 'half_day'
    STATUS_ON_LEAVE = 'on_leave'
    STATUS_HOLIDAY = 'holiday'
    STATUS_CHOICES = [
        (STATUS_PRESENT, 'Present'),
        (STATUS_ABSENT, 'Absent'),
        (STATUS_LATE, 'Late'),
        (STATUS_HALF_DAY, 'Half Day'),
        (STATUS_ON_LEAVE, 'On Leave'),
        (STATUS_HOLIDAY, 'Holiday'),
    ]

    APPROVAL_PENDING = 'pending'
    APPROVAL_APPROVED = 'approved'
    APPROVAL_REJECTED = 'rejected'
    APPROVAL_CHOICES = [
        (APPROVAL_PENDING, 'Pending'),
        (APPROVAL_APPROVED, 'Approved'),
        (APPROVAL_REJECTED, 'Rejected'),
    ]

    member = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='attendance_records',
    )
    date = models.DateField()
    check_in = models.DateTimeField(null=True, blank=True)
    check_out = models.DateTimeField(null=True, blank=True)

    # Work report submitted at checkout
    work_report = models.TextField(blank=True, help_text='What the member did today')

    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default=STATUS_PRESENT)

    # Team lead approval
    approval_status = models.CharField(
        max_length=10, choices=APPROVAL_CHOICES, default=APPROVAL_PENDING,
    )
    approved_by_name = models.CharField(max_length=255, blank=True)
    approved_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approval_note = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'attendance_records'
        unique_together = ('member', 'date')
        ordering = ['-date']

    def __str__(self):
        return f"{self.member.candidate_name} — {self.date} ({self.status})"


# ── Leave Management ──────────────────────────────────────────────────────────

class LeaveRequest(models.Model):
    # All leave is unpaid — these are categories of reason only, not paid entitlements.
    TYPE_SICK = 'sick'
    TYPE_CASUAL = 'casual'
    TYPE_PERSONAL = 'personal'
    TYPE_UNPAID = 'unpaid'
    TYPE_OTHER = 'other'
    LEAVE_TYPE_CHOICES = [
        (TYPE_SICK, 'Sick'),
        (TYPE_CASUAL, 'Casual'),
        (TYPE_PERSONAL, 'Personal'),
        (TYPE_UNPAID, 'Unpaid'),
        (TYPE_OTHER, 'Other'),
    ]

    STATUS_PENDING = 'pending'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_APPROVED, 'Approved'),
        (STATUS_REJECTED, 'Rejected'),
        (STATUS_CANCELLED, 'Cancelled'),
    ]

    member = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='leave_requests',
    )
    leave_type = models.CharField(max_length=10, choices=LEAVE_TYPE_CHOICES)
    from_date = models.DateField()
    to_date = models.DateField()
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)

    reviewed_by_name = models.CharField(max_length=255, blank=True)
    reviewed_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)

    applied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'leave_requests'
        ordering = ['-applied_at']
        permissions = [
            ('can_review_leave', 'Can approve or reject leave requests (HR only)'),
        ]

    def __str__(self):
        return f"{self.member.candidate_name} — {self.leave_type} ({self.from_date} to {self.to_date})"


# ── Offboarding ───────────────────────────────────────────────────────────────

class OffboardingRequest(models.Model):
    TYPE_RESIGNATION = 'resignation'
    TYPE_END_INTERNSHIP = 'end_of_internship'
    TYPE_TERMINATION = 'termination'
    TYPE_OTHER = 'other'
    TYPE_CHOICES = [
        (TYPE_RESIGNATION, 'Resignation'),
        (TYPE_END_INTERNSHIP, 'End of internship'),
        (TYPE_TERMINATION, 'Termination'),
        (TYPE_OTHER, 'Other'),
    ]

    STATUS_PENDING = 'pending'       # member applied, awaiting HR
    STATUS_APPROVED = 'approved'     # HR approved + set notice; serving notice
    STATUS_REJECTED = 'rejected'
    STATUS_CANCELLED = 'cancelled'
    STATUS_COMPLETED = 'completed'   # last working day passed, access revoked
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_APPROVED, 'Approved'),
        (STATUS_REJECTED, 'Rejected'),
        (STATUS_CANCELLED, 'Cancelled'),
        (STATUS_COMPLETED, 'Completed'),
    ]

    member = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='offboarding_requests',
    )
    offboard_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_RESIGNATION)
    reason = models.TextField(blank=True)
    desired_last_day = models.DateField(null=True, blank=True)   # member's requested date

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)

    # HR review + notice period
    notice_period_days = models.IntegerField(null=True, blank=True)
    last_working_day = models.DateField(null=True, blank=True)   # set on approval
    reviewed_by_name = models.CharField(max_length=255, blank=True)
    reviewed_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='offboardings_reviewed',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)

    # Access revocation
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by_name = models.CharField(max_length=255, blank=True)

    applied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'offboarding_requests'
        ordering = ['-applied_at']
        permissions = [
            ('can_review_offboarding', 'Can approve, reject or revoke offboarding (HR only)'),
        ]

    def __str__(self):
        return f"{self.member.candidate_name} — offboarding ({self.status})"


# ── Asset Management ──────────────────────────────────────────────────────────

class Asset(models.Model):
    CAT_LAPTOP = 'laptop'
    CAT_PHONE = 'phone'
    CAT_ID_CARD = 'id_card'
    CAT_CHARGER = 'charger'
    CAT_HEADSET = 'headset'
    CAT_MONITOR = 'monitor'
    CAT_OTHER = 'other'
    CATEGORY_CHOICES = [
        (CAT_LAPTOP, 'Laptop'),
        (CAT_PHONE, 'Phone'),
        (CAT_ID_CARD, 'ID Card'),
        (CAT_CHARGER, 'Charger'),
        (CAT_HEADSET, 'Headset'),
        (CAT_MONITOR, 'Monitor'),
        (CAT_OTHER, 'Other'),
    ]

    COND_NEW = 'new'
    COND_GOOD = 'good'
    COND_FAIR = 'fair'
    COND_POOR = 'poor'
    CONDITION_CHOICES = [
        (COND_NEW, 'New'),
        (COND_GOOD, 'Good'),
        (COND_FAIR, 'Fair'),
        (COND_POOR, 'Poor'),
    ]

    STATUS_AVAILABLE = 'available'
    STATUS_ASSIGNED = 'assigned'
    STATUS_REPAIR = 'under_repair'
    STATUS_RETIRED = 'retired'
    STATUS_CHOICES = [
        (STATUS_AVAILABLE, 'Available'),
        (STATUS_ASSIGNED, 'Assigned'),
        (STATUS_REPAIR, 'Under Repair'),
        (STATUS_RETIRED, 'Retired'),
    ]

    name = models.CharField(max_length=255)
    category = models.CharField(max_length=15, choices=CATEGORY_CHOICES, default=CAT_OTHER)
    serial_number = models.CharField(max_length=255, blank=True)
    condition = models.CharField(max_length=10, choices=CONDITION_CHOICES, default=COND_GOOD)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default=STATUS_AVAILABLE)
    notes = models.TextField(blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    # Assignment
    assigned_to = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='assets',
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    assigned_by_name = models.CharField(max_length=255, blank=True)
    assigned_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
    )
    returned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'assets'
        ordering = ['category', 'name']

    def __str__(self):
        return f"{self.name} ({self.get_status_display()})"


# ── Task Management ───────────────────────────────────────────────────────────

class Task(models.Model):
    PRIORITY_LOW = 'low'
    PRIORITY_MED = 'medium'
    PRIORITY_HIGH = 'high'
    PRIORITY_URGENT = 'urgent'
    PRIORITY_CHOICES = [
        (PRIORITY_LOW, 'Low'),
        (PRIORITY_MED, 'Medium'),
        (PRIORITY_HIGH, 'High'),
        (PRIORITY_URGENT, 'Urgent'),
    ]

    STATUS_TODO = 'todo'
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_REVIEW = 'review'
    STATUS_DONE = 'done'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_TODO, 'To Do'),
        (STATUS_IN_PROGRESS, 'In Progress'),
        (STATUS_REVIEW, 'In Review'),
        (STATUS_DONE, 'Done'),
        (STATUS_CANCELLED, 'Cancelled'),
    ]

    title = models.CharField(max_length=500)
    description = models.TextField(blank=True)

    # Who created/assigned the task
    assigned_by = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='tasks_assigned',
    )
    assigned_by_admin = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='tasks_created',
    )

    # Assignment: either a specific member or a whole department
    assigned_to = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='tasks_received',
    )
    assigned_to_department = models.CharField(max_length=255, blank=True,
                                               help_text='If set, task goes to full department')

    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default=PRIORITY_MED)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default=STATUS_TODO)

    # Optional link to a Project (career_app.Project). Nullable so all existing
    # standalone tasks are unaffected.
    project = models.ForeignKey(
        'Project', on_delete=models.SET_NULL, null=True, blank=True, related_name='tasks',
    )
    # Optional link to a sub-team within the project (all its members see the task).
    project_team = models.ForeignKey(
        'ProjectTeam', on_delete=models.SET_NULL, null=True, blank=True, related_name='tasks',
    )
    # Lead's estimate of how many hours the task should take (actual comes from work sessions).
    estimated_hours = models.FloatField(null=True, blank=True)
    # Completion percent 0–100 (100 = Done). Updated at checkout for assigned tasks;
    # status is kept in sync (0 → To Do, 1–99 → In Progress, 100 → Done).
    progress = models.PositiveSmallIntegerField(default=0)
    # Set when the overdue-deadline escalation email has gone to Advisory, so each
    # overdue task is escalated only once (not re-emailed every night).
    overdue_escalated_at = models.DateTimeField(null=True, blank=True)

    due_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    completion_note = models.TextField(blank=True)

    # Where this task came from, when it was made out of an email in TIES Mail.
    # A real FK: mail_app and career_app share turso_db. SET_NULL because
    # deleting the mail must not take the work item with it — the task outlives
    # the message it came from. Kept alongside the address/subject so the task
    # still says where it came from once the message is gone.
    source_mail_message = models.ForeignKey(
        'mail_app.MailMessage', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='tasks',
    )
    source_mail_subject = models.CharField(max_length=500, blank=True)
    source_mail_from = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = 'tasks'
        ordering = ['-created_at']

    def __str__(self):
        return self.title


# ── Weekly Team-Lead Updates (submitted to Advisory via the portal) ───────────

class WeeklyUpdate(models.Model):
    """A team lead's weekly update, submitted through the portal to Advisory."""
    team_lead = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='weekly_updates',
    )
    week_ending = models.DateField(help_text='Date the reported week ends')
    summary = models.TextField(help_text='What the team did this week')
    wins = models.TextField(blank=True, help_text='Key wins / highlights')
    blockers = models.TextField(blank=True, help_text='Blockers / needs attention')
    submitted_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='weekly_updates_submitted',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'weekly_updates'
        ordering = ['-week_ending', '-created_at']

    def __str__(self):
        return f"{self.team_lead.candidate_name} - week of {self.week_ending}"


class WeeklyUpdateComment(models.Model):
    """Advisory feedback left on a team lead's weekly update."""
    update = models.ForeignKey(
        WeeklyUpdate, on_delete=models.CASCADE, related_name='comments',
    )
    author_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='weekly_update_comments',
    )
    author_name = models.CharField(max_length=200, blank=True)
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'weekly_update_comments'
        ordering = ['created_at']

    def __str__(self):
        return f"comment on WU#{self.update_id} by {self.author_name}"


# ── Self-service signup (hashed link -> OTP -> HR approval) ───────────────────

class SelfSignup(models.Model):
    """A person who self-registered via the shared hashed link. They verify their
    email by OTP, then wait for HR to approve + assign a role/department, which
    provisions their real member account."""
    STATUS_OTP = 'otp_pending'       # submitted, must verify email OTP
    STATUS_VERIFIED = 'verified'     # OTP done, awaiting HR approval
    STATUS_APPROVED = 'approved'     # HR approved -> member account created
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_OTP, 'OTP pending'), (STATUS_VERIFIED, 'Awaiting HR'),
        (STATUS_APPROVED, 'Approved'), (STATUS_REJECTED, 'Rejected'),
    ]

    name = models.CharField(max_length=255)
    email = models.EmailField()
    date_of_birth = models.DateField(null=True, blank=True)
    # Carried to the member record on approval, so the letter designs have it
    # from the start rather than being asked for at the end.
    gender = models.CharField(max_length=10, blank=True)
    photo_url = models.URLField(blank=True)
    otp_code = models.CharField(max_length=6, blank=True)
    otp_expires_at = models.DateTimeField(null=True, blank=True)
    otp_attempts = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_OTP)
    reviewed_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='signups_reviewed',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'self_signups'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} <{self.email}> ({self.status})"


# ── Projects (Advisory + Team Leads create; tasks, deadlines, chat) ───────────

class Project(models.Model):
    """A project owned by Advisory (org-wide / chosen departments) or a Team Lead
    (their own team). Tasks link to it; participants come from the chosen
    departments plus manual adds. Group chat + DMs (Phase 2) are auto-purged
    `chat_purge_after_days` after the project completes."""

    PRIORITY_LOW = 'low'
    PRIORITY_MED = 'medium'
    PRIORITY_HIGH = 'high'
    PRIORITY_URGENT = 'urgent'
    PRIORITY_CHOICES = [
        (PRIORITY_LOW, 'Low'), (PRIORITY_MED, 'Medium'),
        (PRIORITY_HIGH, 'High'), (PRIORITY_URGENT, 'Urgent'),
    ]

    STATUS_PLANNING = 'planning'
    STATUS_ACTIVE = 'active'
    STATUS_ON_HOLD = 'on_hold'
    STATUS_COMPLETED = 'completed'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_PLANNING, 'Planning'), (STATUS_ACTIVE, 'Active'),
        (STATUS_ON_HOLD, 'On hold'), (STATUS_COMPLETED, 'Completed'),
        (STATUS_CANCELLED, 'Cancelled'),
    ]

    SCOPE_ALL = 'all'                 # org-wide (every department)
    SCOPE_DEPARTMENTS = 'departments'  # only the listed departments
    SCOPE_CHOICES = [(SCOPE_ALL, 'All departments'), (SCOPE_DEPARTMENTS, 'Selected departments')]

    title = models.CharField(max_length=500)
    description = models.TextField(blank=True)

    # Creator (a member, e.g. Advisory/Team Lead) and/or the admin user account.
    created_by = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='projects_created',
    )
    created_by_admin = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='projects_created',
    )
    owner_role = models.CharField(max_length=20, blank=True, help_text="'advisory' or 'team_lead'")

    # Which departments the project is for, and each one's priority.
    scope = models.CharField(max_length=15, choices=SCOPE_CHOICES, default=SCOPE_DEPARTMENTS)
    departments = models.JSONField(default=list, blank=True)             # ['Research', ...]
    department_priorities = models.JSONField(default=dict, blank=True)   # {'Research': 'high'}
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default=PRIORITY_MED)

    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default=STATUS_PLANNING)

    start_date = models.DateField(null=True, blank=True)
    deadline = models.DateField(null=True, blank=True)
    original_deadline = models.DateField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    chat_purge_after_days = models.PositiveIntegerField(default=15)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'projects'
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    @property
    def chat_purge_at(self):
        """When this project's chats/DMs should be erased (None until completed)."""
        if self.completed_at:
            return self.completed_at + timedelta(days=self.chat_purge_after_days or 15)
        return None

    @property
    def is_overdue(self):
        return bool(
            self.deadline and self.status not in (self.STATUS_COMPLETED, self.STATUS_CANCELLED)
            and self.deadline < timezone.localdate()
        )


class ProjectMember(models.Model):
    """A participant in a project. Auto-added from the project's departments,
    plus any manual additions."""
    ROLE_LEAD = 'lead'
    ROLE_MEMBER = 'member'
    ROLE_VIEWER = 'viewer'
    ROLE_CHOICES = [(ROLE_LEAD, 'Lead'), (ROLE_MEMBER, 'Member'), (ROLE_VIEWER, 'Viewer')]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='members')
    member = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='project_memberships',
    )
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default=ROLE_MEMBER)
    teams = models.ManyToManyField('ProjectTeam', related_name='members', blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'project_members'
        unique_together = ('project', 'member')
        ordering = ['role', 'added_at']

    def __str__(self):
        return f"{self.member.candidate_name} in {self.project.title}"


class ProjectDeadlineChange(models.Model):
    """Audit trail of every deadline extension/change on a project."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='deadline_changes')
    old_deadline = models.DateField(null=True, blank=True)
    new_deadline = models.DateField(null=True, blank=True)
    reason = models.TextField(blank=True)
    changed_by = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='project_deadline_changes',
    )
    changed_by_admin = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='project_deadline_changes',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'project_deadline_changes'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.project.title}: {self.old_deadline} → {self.new_deadline}"


class ProjectChecklistItem(models.Model):
    """A pinned 'what to do' item for the whole project — the shared to-do/agenda
    every participant sees (separate from assigned Kanban tasks)."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='checklist')
    text = models.CharField(max_length=1000)
    is_done = models.BooleanField(default=False)
    order = models.IntegerField(default=0)
    created_by = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    created_by_admin = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False, related_name='+',
    )
    done_by = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    done_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'project_checklist_items'
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.project_id}: {self.text[:40]}"


class ProjectMessage(models.Model):
    """A chat message in a project. team=null is the whole-project group chat;
    team=<ProjectTeam> is that sub-team's private channel. Erased 15 days after
    the project ends."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='messages')
    team = models.ForeignKey(
        'ProjectTeam', on_delete=models.CASCADE, null=True, blank=True, related_name='messages',
    )
    sender = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL, null=True, blank=True, related_name='project_messages',
    )
    sender_admin = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False, related_name='+',
    )
    body = models.TextField()
    mentions = models.JSONField(default=list, blank=True)   # list of OnboardingSubmission ids
    pinned = models.BooleanField(default=False)
    reply_to = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='replies')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'project_messages'
        ordering = ['created_at']

    def __str__(self):
        return f"{self.project_id}: {self.body[:40]}"


class DirectMessage(models.Model):
    """A 1:1 message between two people in a project context. Each side is either a
    member (OnboardingSubmission) or an admin user (auth.User). Erased with the
    project's group chat, 15 days after the project ends."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='dms')
    sender = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, null=True, blank=True, related_name='dms_sent',
    )
    sender_admin = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True, db_constraint=False, related_name='+',
    )
    recipient = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, null=True, blank=True, related_name='dms_received',
    )
    recipient_admin = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True, db_constraint=False, related_name='+',
    )
    body = models.TextField()
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'project_direct_messages'
        ordering = ['created_at']

    def __str__(self):
        return f"{self.sender_id or self.sender_admin_id}->{self.recipient_id or self.recipient_admin_id}: {self.body[:30]}"


class ProjectNotification(models.Model):
    """An in-app notification for a member (mention, chat, DM, task, deadline)."""
    KIND_MENTION = 'mention'
    KIND_MESSAGE = 'message'
    KIND_DM = 'dm'
    KIND_TASK = 'task'
    KIND_DEADLINE = 'deadline'
    KIND_CHOICES = [
        (KIND_MENTION, 'Mention'), (KIND_MESSAGE, 'Message'), (KIND_DM, 'Direct message'),
        (KIND_TASK, 'Task'), (KIND_DEADLINE, 'Deadline'),
    ]

    recipient = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='project_notifications',
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE, null=True, blank=True, related_name='notifications')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_MESSAGE)
    text = models.CharField(max_length=500)
    link = models.CharField(max_length=300, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'project_notifications'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.recipient_id}: {self.text[:40]}"


class ProjectTeam(models.Model):
    """A sub-team inside a project. Participants can be split into teams and tasks
    can be assigned to a whole team."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='teams')
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    lead = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    color = models.CharField(max_length=20, blank=True)
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'project_teams'
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.project_id}: {self.name}"


class ProjectMilestone(models.Model):
    """A dated milestone/phase within a project."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='milestones')
    title = models.CharField(max_length=300)
    due_date = models.DateField(null=True, blank=True)
    is_done = models.BooleanField(default=False)
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'project_milestones'
        ordering = ['order', 'due_date', 'id']

    def __str__(self):
        return f"{self.project_id}: {self.title}"


class WorkSession(models.Model):
    """One check-in → check-out work session. A person can have several per day,
    each optionally tied to a task. The day's total = sum of its sessions.

    Approval lives PER SESSION (each session is reviewed on its own): while a day
    is live the Attendance view shows one row per session, each independently
    approved/rejected; once the day is finalized the sessions collapse into a
    single day summary. The matching AttendanceRecord still carries the day-level
    identity for backward compatibility."""
    APPROVAL_PENDING = 'pending'
    APPROVAL_APPROVED = 'approved'
    APPROVAL_REJECTED = 'rejected'
    APPROVAL_CHOICES = [
        (APPROVAL_PENDING, 'Pending'),
        (APPROVAL_APPROVED, 'Approved'),
        (APPROVAL_REJECTED, 'Rejected'),
    ]

    member = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='work_sessions',
    )
    date = models.DateField()
    check_in = models.DateTimeField()
    check_out = models.DateTimeField(null=True, blank=True)
    task = models.ForeignKey(
        Task, on_delete=models.SET_NULL, null=True, blank=True, related_name='work_sessions',
    )
    custom_task = models.CharField(max_length=300, blank=True)   # ad-hoc task label (not an assigned Task)
    note = models.TextField(blank=True)
    completed_task = models.BooleanField(default=False)   # marked the task done at checkout
    progress_after = models.PositiveSmallIntegerField(null=True, blank=True)  # task progress % set at this checkout
    auto_closed = models.BooleanField(default=False)   # system-closed at day end (member forgot to check out)

    # Team-lead approval, per session.
    approval_status = models.CharField(
        max_length=10, choices=APPROVAL_CHOICES, default=APPROVAL_PENDING,
    )
    approved_by_name = models.CharField(max_length=255, blank=True)
    approved_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='+',
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approval_note = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'work_sessions'
        ordering = ['-check_in']

    @property
    def duration_minutes(self):
        if self.check_in and self.check_out:
            return max(0, int((self.check_out - self.check_in).total_seconds() // 60))
        return 0

    def __str__(self):
        return f"{self.member_id} {self.date} ({self.duration_minutes}m)"


class DailyWorkSummary(models.Model):
    """A locked end-of-day snapshot of a member's work — total time, session count,
    and a per-task breakdown. Written once by the nightly `finalize_work_day`
    command so the day's numbers can't drift afterwards and the lead has a stable
    record to review."""
    member = models.ForeignKey(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='work_summaries',
    )
    date = models.DateField()
    total_minutes = models.PositiveIntegerField(default=0)
    session_count = models.PositiveIntegerField(default=0)
    first_check_in = models.DateTimeField(null=True, blank=True)
    last_check_out = models.DateTimeField(null=True, blank=True)
    auto_closed_count = models.PositiveIntegerField(default=0)
    # [{task_id, title, minutes, progress, custom(bool), note}]
    tasks = models.JSONField(default=list, blank=True)
    finalized_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'daily_work_summaries'
        unique_together = ('member', 'date')
        ordering = ['-date']

    def __str__(self):
        return f"{self.member_id} {self.date} — {self.total_minutes}m (locked)"


class PersonalNote(models.Model):
    """A member's own free-text sticky note — the personal pinboard on the
    dashboard. Each note belongs to one user; they only ever see their own."""
    owner_user = models.ForeignKey(
        User, on_delete=models.CASCADE, db_constraint=False, related_name='personal_notes',
    )
    content = models.TextField(blank=True)
    checklist = models.JSONField(default=list, blank=True)   # [{text, done}]
    color = models.CharField(max_length=16, default='#fff7cc')
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'personal_notes'
        ordering = ['order', 'created_at']

    def __str__(self):
        return f"note#{self.id} by user {self.owner_user_id}"


class CareerAccess(models.Model):
    """Per-member access to the Career Portal (positions, applications, offer
    letters, form gates, onboarding), granted on its Portal Access page by a
    superadmin or the Career/Recruitment lead — the Career twin of
    WebinarAccess. See career_app/career_access.py."""
    member = models.OneToOneField(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='career_access',
    )
    capabilities = models.JSONField(default=list, blank=True)
    granted_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='career_access_grants',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'career_access'

    def __str__(self):
        return f"{self.member_id}: {', '.join(self.capabilities or []) or 'none'}"


class ContentAccess(models.Model):
    """Per-member access to the Content Calendar, granted on its Portal Access
    page by a superadmin or the Content lead - the Content twin of
    CareerAccess / WebinarAccess.

    Before this existed, a Content-department member could open the calendar
    but could only edit items they were personally assigned to, with no way to
    widen that short of making them the lead. See content_app/content_access.py.
    """
    member = models.OneToOneField(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='content_access',
    )
    capabilities = models.JSONField(default=list, blank=True)
    granted_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='content_access_grants',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'content_access'

    def __str__(self):
        return f"{self.member_id}: {', '.join(self.capabilities or []) or 'none'}"


class WebinarAccess(models.Model):
    """Per-member granular access to the Webinar portal, granted by the Webinar
    lead (or admin). Webinar-department members get 'view' by default; explicit
    capabilities listed here add edit / questions / emails / etc. and persist
    until revoked. Admin / Advisory / the Webinar lead always have everything."""
    member = models.OneToOneField(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='webinar_access',
    )
    capabilities = models.JSONField(default=list, blank=True)   # subset of the capability keys
    granted_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='webinar_access_grants',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'webinar_access'

    def __str__(self):
        return f"{self.member_id}: {', '.join(self.capabilities or []) or 'none'}"


class WorkshopAccess(models.Model):
    """Explicit Workshop portal capabilities; independent of WebinarAccess."""
    member = models.OneToOneField(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='workshop_access',
    )
    capabilities = models.JSONField(default=list, blank=True)
    granted_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='workshop_access_grants',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'workshop_access'

    def __str__(self):
        return f"{self.member_id}: {', '.join(self.capabilities or []) or 'none'}"


class EventAccess(models.Model):
    """Explicit Events portal capabilities, independent of hosted sessions."""
    member = models.OneToOneField(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='event_access',
    )
    capabilities = models.JSONField(default=list, blank=True)
    granted_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='event_access_grants',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'event_access'

    def __str__(self):
        return f"{self.member_id}: {', '.join(self.capabilities or []) or 'none'}"


class TaskStep(models.Model):
    """An ordered step in a task's workflow — 'how this work is done'. The task's
    assignee (or a project manager) adds steps and ticks them off."""
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name='steps')
    text = models.CharField(max_length=500)
    is_done = models.BooleanField(default=False)
    order = models.IntegerField(default=0)
    done_by = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    done_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'task_steps'
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.task_id}: {self.text[:40]}"


class ProjectAttachment(models.Model):
    """A file/link attached to a project (uploaded image URL or a pasted link)."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='attachments')
    name = models.CharField(max_length=300)
    url = models.URLField(max_length=1000)
    uploaded_by = models.ForeignKey(
        OnboardingSubmission, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    uploaded_by_admin = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False, related_name='+',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'project_attachments'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.project_id}: {self.name}"


class Policy(models.Model):
    """A company policy published by HR. Simple shared library: every member
    sees every published policy (no per-team targeting, no acknowledgement)."""
    title = models.CharField(max_length=255)
    category = models.CharField(max_length=80, blank=True, default='General')
    summary = models.CharField(max_length=300, blank=True)
    body = models.TextField(blank=True)
    is_published = models.BooleanField(default=True)
    order = models.IntegerField(default=0)
    created_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='policies_created',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'policies'
        ordering = ['order', '-updated_at']

    def __str__(self):
        return self.title


class Form(models.Model):
    """A custom form (Google-Forms / Tally style). Fields, theme and settings are
    stored as JSON so the builder is fully flexible. HR/Advisory build them; they
    can be filled internally (logged-in) or via a public hashed link."""
    VIS_INTERNAL = 'internal'
    VIS_PUBLIC = 'public'
    VISIBILITY_CHOICES = [(VIS_INTERNAL, 'Internal (logged-in members)'), (VIS_PUBLIC, 'Public link')]

    title = models.CharField(max_length=255, default='Untitled form')
    description = models.TextField(blank=True)
    schema = models.JSONField(default=list, blank=True)      # [{id,type,label,help,required,options,...}]
    theme = models.JSONField(default=dict, blank=True)       # {bg_type,bg_color,bg_image,accent,font,layout,button_text}
    settings = models.JSONField(default=dict, blank=True)    # {accepting,require_login,one_response,thank_you,close_date,collect_email}
    # form.tiesverse.com: who owns this form on the portal (empty = panel-only)
    # and where it was born, so the panel can label portal-created forms.
    owner_email = models.EmailField(blank=True, db_index=True)
    created_via = models.CharField(max_length=10, default='admin')   # 'admin' | 'portal'
    visibility = models.CharField(max_length=10, choices=VISIBILITY_CHOICES, default=VIS_INTERNAL)
    is_published = models.BooleanField(default=False)
    token = models.CharField(max_length=64, unique=True, blank=True)
    created_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='forms_created',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'forms'
        ordering = ['-updated_at']

    def save(self, *args, **kwargs):
        if not self.token:
            import secrets
            self.token = secrets.token_urlsafe(12)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class FormPortalAccess(models.Model):
    """A portal-wide key for form.tiesverse.com: this email may sign in, and
    (with can_create) build forms of their own. Granted from the admin panel
    only. Deactivation takes effect on the holder's next request."""
    email = models.EmailField(unique=True)
    can_create = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    granted_by_name = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'form_portal_access'

    def save(self, *args, **kwargs):
        self.email = (self.email or '').lower().strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.email} ({"create" if self.can_create else "edit-only"})'


class FormShare(models.Model):
    """A single-form key: this email may open ONE form — edit it and read its
    responses. The share itself is an invitation; no portal-wide key needed."""
    form = models.ForeignKey('Form', on_delete=models.CASCADE,
                             related_name='portal_shares')
    email = models.EmailField()
    can_edit = models.BooleanField(default=True)
    created_by_email = models.EmailField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'form_portal_shares'
        unique_together = [('form', 'email')]

    def save(self, *args, **kwargs):
        self.email = (self.email or '').lower().strip()
        super().save(*args, **kwargs)


class FormResponse(models.Model):
    form = models.ForeignKey(Form, on_delete=models.CASCADE, related_name='responses')
    answers = models.JSONField(default=dict, blank=True)     # {field_id: value}
    submitted_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='form_responses',
    )
    submitter_name = models.CharField(max_length=255, blank=True)
    submitter_email = models.EmailField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    # Lets one person reopen their own response from the receipt email, and
    # nobody else's. Only issued when the form allows editing; the column is
    # indexed because the edit endpoint looks a response up by it.
    edit_token = models.CharField(max_length=64, blank=True, default='', db_index=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    edit_count = models.PositiveIntegerField(default=0)
    # Which shared link brought this person here. Captured from the query
    # string on arrival, so it answers "where should we post next time" with
    # something better than a guess.
    utm_source = models.CharField(max_length=80, blank=True, default='', db_index=True)
    utm_medium = models.CharField(max_length=80, blank=True, default='')
    utm_campaign = models.CharField(max_length=120, blank=True, default='')
    utm_content = models.CharField(max_length=120, blank=True, default='')
    referrer = models.CharField(max_length=300, blank=True, default='')

    # --- shortlisting & interviews -------------------------------------
    # A response is not only data to read: for a hiring form it is a person to
    # decide about. These live on the response rather than in a separate table
    # so a reviewer sees the decision and the answers in one place, and so
    # deleting a response cannot orphan its interview.
    STAGE_NEW = 'new'
    STAGE_SHORTLISTED = 'shortlisted'
    STAGE_INTERVIEW = 'interview'
    STAGE_SELECTED = 'selected'
    STAGE_REJECTED = 'rejected'
    STAGE_CHOICES = [
        (STAGE_NEW, 'New'), (STAGE_SHORTLISTED, 'Shortlisted'),
        (STAGE_INTERVIEW, 'Interview scheduled'), (STAGE_SELECTED, 'Selected'),
        (STAGE_REJECTED, 'Not selected'),
    ]
    stage = models.CharField(max_length=16, choices=STAGE_CHOICES, default=STAGE_NEW,
                             db_index=True)
    interview_at = models.DateTimeField(null=True, blank=True)
    interview_duration_min = models.PositiveSmallIntegerField(default=30)
    interview_link = models.CharField(max_length=500, blank=True, default='')
    interview_event_id = models.CharField(max_length=255, blank=True, default='')
    interviewer_name = models.CharField(max_length=255, blank=True, default='')
    interviewer_email = models.CharField(max_length=500, blank=True, default='')
    reviewer_note = models.TextField(blank=True, default='')
    stage_changed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'form_responses'
        ordering = ['-submitted_at']

    def __str__(self):
        return f"Response to {self.form_id} @ {self.submitted_at}"


class HRAccess(models.Model):
    """Per-member access to the HR Portal (team directory, onboarding,
    attendance, leave, offboarding, certificates, assets), granted on its
    Portal Access page by a superadmin or the HR lead — the HR twin of
    CareerAccess. See career_app/hr_access.py.

    Being in the HR department already implies read access; this row is what
    grants anything beyond looking."""
    member = models.OneToOneField(
        OnboardingSubmission, on_delete=models.CASCADE, related_name='hr_access',
    )
    capabilities = models.JSONField(default=list, blank=True)
    granted_by_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='hr_access_grants',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'hr_access'

    def __str__(self):
        return f"{self.member_id}: {', '.join(self.capabilities or []) or 'none'}"


class CertificateSlot(models.Model):
    """Which certificate design each automated document uses.

    Every automation that issues a certificate reads its template id from here
    instead of carrying one in code or in a server environment variable. Before
    this, the internship certificate's design lived in an env var — changing it
    meant a developer and a deploy — while the offer letter had no design at
    all and was refused for having no verifiable id.

    Slots are created by the code that needs them (see `ensure_slots`), so a
    future automation registers a key and appears on the Super Admin page by
    itself, with nothing new to build.

    Only a superadmin may change these. A certificate lands in somebody's
    permanent professional record, so the set of people who can decide which
    design that is stays as small as possible.
    """
    key = models.CharField(max_length=60, unique=True)
    label = models.CharField(max_length=120)
    # What this document is for, shown on the page so somebody choosing a
    # design knows what they are choosing it for.
    description = models.CharField(max_length=255, blank=True)
    # Which portal it belongs to, purely for grouping on the page.
    area = models.CharField(max_length=40, default='hr')

    template_id = models.CharField(max_length=120, blank=True)
    template_name = models.CharField(max_length=200, blank=True)

    # The variable the generator turns into the certificate id. Left blank to
    # let the generator pick its first auto-generated variable, which is what
    # every existing path does.
    id_var = models.CharField(max_length=60, blank=True)

    # The last render check: what it said, and when. Stored rather than
    # recomputed so the page loads without calling the generator five times.
    last_check_ok = models.BooleanField(null=True, blank=True)
    last_check_note = models.TextField(blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)

    updated_by_name = models.CharField(max_length=120, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'certificate_slots'
        ordering = ['area', 'label']

    def __str__(self):
        return f'{self.key} → {self.template_name or "(not set)"}'

    @property
    def is_ready(self):
        """Usable for a real send: a design is chosen and its last check passed."""
        return bool(self.template_id) and self.last_check_ok is not False
