from rest_framework import serializers
from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone


def safe_fk(obj, field):
    """Follow a foreign key that may point at a row which no longer exists.

    career_app tables live in turso_db while auth.User lives in the default
    database, so those FKs are declared db_constraint=False — SQLite cannot
    enforce integrity across two files. Deleting a user therefore leaves
    dangling ids behind, and Django raises DoesNotExist when the id is read.

    `if obj.assigned_by_admin:` does NOT guard against this: evaluating the
    attribute is what raises, before the `if` ever runs. Measured live — one
    task pointed at user 80, which does not exist, and it broke the entire
    Tasks list for every admin, not just that row.

    Returns None instead, so the caller renders "Unassigned".
    """
    try:
        return getattr(obj, field, None)
    except ObjectDoesNotExist:
        return None


def person_name(user):
    """A Django user's display name, or '' if the user is gone."""
    if user is None:
        return ''
    try:
        return user.get_full_name() or user.username
    except ObjectDoesNotExist:
        return ''
from .models import (
    Position, Enrollment, OfferLetter, HRDepartment, OnboardingSubmission,
    MemberAccount, DocumentAuditLog, AttendanceRecord, LeaveRequest, Asset, Task, TaskStep,
    WorkSession, OffboardingRequest, Policy, Form, FormResponse,
    Project, ProjectMember, ProjectDeadlineChange,
    ProjectChecklistItem, ProjectMessage, DirectMessage, ProjectNotification,
    ProjectTeam, ProjectMilestone, ProjectAttachment,
    PersonalNote,
)


class PersonalNoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = PersonalNote
        fields = ['id', 'content', 'checklist', 'color', 'order', 'updated_at']
        read_only_fields = ['id', 'updated_at']


class PositionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Position
        fields = '__all__'


class EnrollmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Enrollment
        fields = '__all__'


class OfferLetterSerializer(serializers.ModelSerializer):
    class Meta:
        model = OfferLetter
        fields = '__all__'


class HRDepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = HRDepartment
        fields = '__all__'
        read_only_fields = ['created_at']


class OnboardingSubmissionSerializer(serializers.ModelSerializer):
    docs_complete = serializers.SerializerMethodField()
    has_account = serializers.SerializerMethodField()
    account_username = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()

    # Fields the list endpoint does not need to send. Checked exhaustively
    # against all 149 frontend files before removing any of them: none is read
    # anywhere, and no PATCH sends the whole object back (every write names its
    # fields), so nothing round-trips through here.
    #
    # Two look risky and are not:
    #   candidate_id    — only ever WRITTEN, when onboarding is initiated
    #   notify_whatsapp — read by MyWork, but from getMyNotificationPrefs,
    #                     a different view that builds its own dict
    #
    # The storage keys are deliberate: they are internal paths to private
    # documents, and the UI fetches those through the audited /doc/ route, not
    # by building a URL from a key.
    LIST_EXCLUDE = (
        'aadhaar_key', 'college_id_key', 'photo_key',
        'candidate_id', 'notify_whatsapp', 'member_notes', 'deactivation_reason',
        'cert_internship_issued_by', 'cert_lor_issued_by', 'cert_noc_issued_by',
        'date_of_birth',
    )

    class Meta:
        model = OnboardingSubmission
        fields = '__all__'
        # Crew ID / identity fields are system-managed (minted + changed only via
        # dedicated flows) — never client-settable through this `__all__` serializer.
        read_only_fields = [
            'token', 'created_at', 'submitted_at', 'verified_at',
            'crew_id', 'legacy_id', 'account_status', 'identity_class',
            'certificate_ids', 'certificate_delivery',
            'cert_internship_issued_at', 'cert_internship_issued_by',
            'cert_lor_issued_at', 'cert_lor_issued_by',
            'cert_noc_issued_at', 'cert_noc_issued_by',
        ]

    def __init__(self, *args, **kwargs):
        """Drop the unused fields only when asked (`slim=True`).

        Off by default, so the detail view and every other caller keep the full
        object. The list view opts in.
        """
        slim = kwargs.pop('slim', False)
        include_birth_date = kwargs.pop('include_birth_date', False)
        super().__init__(*args, **kwargs)
        if not include_birth_date:
            self.fields.pop('date_of_birth', None)
        if slim:
            for name in self.LIST_EXCLUDE:
                self.fields.pop(name, None)

    def get_docs_complete(self, obj):
        # The college / institute ID is optional — not everyone joining is
        # studying — so a submission is complete without it.
        return obj.has_aadhaar and obj.has_photo

    # --- bulk lookup -------------------------------------------------
    # Member records live in turso_db; the login and profile they point at
    # live in the default database. SQLite cannot join across two files, so
    # asking per member costs 3 queries each (226 for 78 people). Instead the
    # view calls bulk_context() once and passes the two maps in, turning the
    # whole list into 3 queries.
    #
    # Every accessor below falls back to querying on its own when the maps are
    # absent, so OnboardingDetailView and any other caller that serializes a
    # single object keeps working untouched.

    @staticmethod
    def bulk_context(subs):
        """{'usernames': {user_id: username}, 'avatars': {user_id: url}}

        Safe on an empty list, and never raises: a failure here must degrade to
        the per-object path, not break the page.
        """
        ctx = {'usernames': {}, 'avatars': {}}
        try:
            uids = [s.account.user_id for s in subs
                    if getattr(s, 'account', None) and s.account.user_id]
            if not uids:
                return ctx
            uids = list(set(uids))
            from django.contrib.auth.models import User
            from accounts_app.models import UserProfile
            ctx['usernames'] = dict(
                User.objects.filter(id__in=uids).values_list('id', 'username'))
            ctx['avatars'] = dict(
                UserProfile.objects.filter(user_id__in=uids)
                .values_list('user_id', 'avatar_url'))
        except Exception:  # noqa: BLE001 — fall back to per-object lookups
            return {'usernames': {}, 'avatars': {}}
        return ctx

    def _account(self, obj):
        """The member's login record, or None. select_related makes this free."""
        try:
            return getattr(obj, 'account', None)
        except ObjectDoesNotExist:
            # hasattr() swallows this; getattr does not. A member with no
            # account is normal (5 of 78 today), not an error.
            return None

    def get_avatar_url(self, obj):
        # The member's profile picture (set in Profile settings, stored on UserProfile).
        acc = self._account(obj)
        if not acc or not acc.user_id:
            return ''
        avatars = self.context.get('avatars')
        if avatars is not None:
            return avatars.get(acc.user_id) or ''
        try:
            from accounts_app.models import UserProfile
            pr = UserProfile.objects.filter(user_id=acc.user_id).first()
            return (pr.avatar_url if pr else '') or ''
        except Exception:  # noqa: BLE001
            return ''

    def get_has_account(self, obj):
        return self._account(obj) is not None

    def get_account_username(self, obj):
        acc = self._account(obj)
        if not acc or not acc.user_id:
            return None
        usernames = self.context.get('usernames')
        if usernames is not None:
            # A map miss means the login row is gone; fall through rather than
            # reporting None, which the UI reads as "no account".
            hit = usernames.get(acc.user_id)
            if hit is not None:
                return hit
        try:
            return acc.user.username if acc.user else None
        except ObjectDoesNotExist:
            return None


class MemberAccountSerializer(serializers.ModelSerializer):
    # SerializerMethodField, not source='user.username': the FK crosses
    # databases and can dangle, and a source= traversal raises DoesNotExist
    # rather than yielding None. Same bug as the Tasks crash.
    username = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()
    member_name = serializers.CharField(source='submission.candidate_name', read_only=True)
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = MemberAccount
        fields = ['id', 'username', 'email', 'member_name', 'is_active', 'created_at', 'created_by_name']

    def get_username(self, obj):
        u = safe_fk(obj, 'user')
        return getattr(u, 'username', '') if u else ''

    def get_email(self, obj):
        u = safe_fk(obj, 'user')
        return getattr(u, 'email', '') if u else ''

    def get_created_by_name(self, obj):
        return person_name(safe_fk(obj, 'created_by'))


class DocumentAuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentAuditLog
        fields = '__all__'
        read_only_fields = ['performed_at']


class AttendanceRecordSerializer(serializers.ModelSerializer):
    member_name = serializers.CharField(source='member.candidate_name', read_only=True)
    member_email = serializers.CharField(source='member.candidate_email', read_only=True)
    member_dept = serializers.JSONField(source='member.assigned_departments', read_only=True)

    class Meta:
        model = AttendanceRecord
        fields = '__all__'
        read_only_fields = ['created_at', 'approved_at']


class LeaveRequestSerializer(serializers.ModelSerializer):
    member_name = serializers.CharField(source='member.candidate_name', read_only=True)
    member_email = serializers.CharField(source='member.candidate_email', read_only=True)
    member_dept = serializers.JSONField(source='member.assigned_departments', read_only=True)
    duration_days = serializers.SerializerMethodField()

    class Meta:
        model = LeaveRequest
        fields = '__all__'
        read_only_fields = ['applied_at', 'reviewed_at']

    def get_duration_days(self, obj):
        if obj.from_date and obj.to_date:
            return (obj.to_date - obj.from_date).days + 1
        return 0


class OffboardingRequestSerializer(serializers.ModelSerializer):
    member_name = serializers.CharField(source='member.candidate_name', read_only=True)
    member_email = serializers.CharField(source='member.candidate_email', read_only=True)
    member_dept = serializers.JSONField(source='member.assigned_departments', read_only=True)
    member_role = serializers.CharField(source='member.portal_role', read_only=True)
    member_status = serializers.CharField(source='member.status', read_only=True)
    member_certificate_id = serializers.SerializerMethodField()
    member_certificate_status = serializers.SerializerMethodField()

    def get_member_certificate_id(self, obj):
        return (obj.member.certificate_ids or {}).get('internship_cert', '')

    def get_member_certificate_status(self, obj):
        from .certificate_delivery import delivery_state
        return delivery_state(obj.member, 'internship_cert')['status']

    class Meta:
        model = OffboardingRequest
        fields = '__all__'
        read_only_fields = [
            'applied_at', 'reviewed_at', 'reviewed_by_name', 'reviewed_by_user',
            'last_working_day', 'revoked_at', 'revoked_by_name',
        ]


class AssetSerializer(serializers.ModelSerializer):
    assigned_to_name = serializers.SerializerMethodField()

    class Meta:
        model = Asset
        fields = '__all__'
        read_only_fields = ['added_at', 'returned_at']

    def get_assigned_to_name(self, obj):
        member = safe_fk(obj, 'assigned_to')
        return member.candidate_name if member else None


class TaskSerializer(serializers.ModelSerializer):
    assigned_to_name = serializers.SerializerMethodField()
    assigned_by_name = serializers.SerializerMethodField()
    steps_total = serializers.SerializerMethodField()
    steps_done = serializers.SerializerMethodField()
    actual_hours = serializers.SerializerMethodField()
    # Where this task came from, when it came from the content calendar.
    #
    # The link is a reverse relation declared on ContentItem, and `fields =
    # '__all__'` covers concrete columns only — so a task arrived carrying no
    # sign it was content work at all, and the tracker could not offer the
    # production stages or a way back to the piece.
    content_item = serializers.SerializerMethodField()
    webinar_team_task = serializers.SerializerMethodField()

    class Meta:
        model = Task
        fields = '__all__'
        # The mail link is stamped by the mail app when a message becomes a
        # task; it is provenance, so nothing editing a task may rewrite it.
        read_only_fields = ['created_at', 'completed_at', 'source_mail_message',
                            'source_mail_subject', 'source_mail_from']

    def get_actual_hours(self, obj):
        mins = sum(s.duration_minutes for s in obj.work_sessions.all())
        return round(mins / 60, 1) if mins else 0

    def get_steps_total(self, obj):
        return obj.steps.count()

    def get_steps_done(self, obj):
        return obj.steps.filter(is_done=True).count()

    def get_content_item(self, obj):
        """The content item behind this task: id, title, stage, draft link.

        None for an ordinary task, which is what tells the UI not to show the
        content controls at all.
        """
        try:
            from content_app.services import items_for_task
            item = items_for_task(obj.id).first()
            if not item:
                return None
            return {
                'id': item.id,
                'title': item.title,
                'status': item.status,
                'doc_url': item.doc_url or '',
                'release_date': item.release_date,
            }
        except Exception:  # noqa: BLE001 — a task must still render without it
            return None

    def get_webinar_team_task(self, obj):
        assignment = getattr(obj, 'webinar_assignment', None)
        return assignment.team_task_id if assignment else None

    def get_assigned_to_name(self, obj):
        member = safe_fk(obj, 'assigned_to')
        return member.candidate_name if member else None

    def get_assigned_by_name(self, obj):
        member = safe_fk(obj, 'assigned_by')
        if member:
            return member.candidate_name
        return person_name(safe_fk(obj, 'assigned_by_admin')) or None


class TaskStepSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaskStep
        fields = ['id', 'task', 'text', 'is_done', 'order', 'done_at', 'created_at']
        read_only_fields = ['id', 'done_at', 'created_at']


class WorkSessionSerializer(serializers.ModelSerializer):
    task_title = serializers.SerializerMethodField(read_only=True)
    task_progress = serializers.SerializerMethodField(read_only=True)
    member_name = serializers.SerializerMethodField(read_only=True)
    duration_minutes = serializers.IntegerField(read_only=True)

    class Meta:
        model = WorkSession
        fields = ['id', 'member', 'member_name', 'date', 'check_in', 'check_out', 'task',
                  'task_title', 'task_progress', 'custom_task', 'note', 'completed_task',
                  'progress_after', 'auto_closed', 'duration_minutes', 'created_at',
                  'approval_status', 'approved_by_name', 'approved_at', 'approval_note']
        read_only_fields = ['id', 'member_name', 'task_title', 'task_progress', 'duration_minutes', 'created_at', 'approved_at']

    def get_task_title(self, obj):
        return obj.task.title if obj.task else (obj.custom_task or None)

    def get_task_progress(self, obj):
        return obj.task.progress if obj.task else None

    def get_member_name(self, obj):
        return obj.member.candidate_name if obj.member else None


class PolicySerializer(serializers.ModelSerializer):
    created_by_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Policy
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at', 'created_by_user']

    def get_created_by_name(self, obj):
        return person_name(safe_fk(obj, 'created_by_user'))


class FormSerializer(serializers.ModelSerializer):
    """Full form representation for the builder + management screens."""
    created_by_name = serializers.SerializerMethodField(read_only=True)
    response_count = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Form
        fields = [
            'id', 'title', 'description', 'schema', 'theme', 'settings',
            'visibility', 'is_published', 'token', 'created_by_name',
            'response_count', 'created_at', 'updated_at',
            'owner_email', 'created_via',
        ]
        read_only_fields = ['owner_email', 'created_via']
        read_only_fields = ['id', 'token', 'created_by_name', 'response_count', 'created_at', 'updated_at']

    def validate_settings(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError('Settings must be an object.')
        if 'is_career' in value and type(value['is_career']) is not bool:
            raise serializers.ValidationError('Career-related must be true or false.')
        return value

    def get_created_by_name(self, obj):
        return person_name(safe_fk(obj, 'created_by_user'))

    def get_response_count(self, obj):
        # The view annotates this so a list of N forms costs one query, not
        # N. Falling back to .count() keeps every single-object caller
        # working unchanged — two forms today, but this is 200 queries at
        # 200 forms.
        n = getattr(obj, 'response_n', None)
        return n if n is not None else obj.responses.count()


class PublicFormSerializer(serializers.ModelSerializer):
    """Slim, safe representation exposed to anyone filling a form.
    Never leaks token/responses/creator or the accepting/close internals."""
    anonymous = serializers.SerializerMethodField()
    settings = serializers.SerializerMethodField()

    class Meta:
        model = Form
        fields = ['id', 'title', 'description', 'schema', 'theme', 'visibility',
                  'anonymous', 'settings']

    # Presentation only. Everything else in settings stays server-side:
    # `accepting` and `close_date` decide whether the form is served at all
    # (checked in the view), `require_login` and `one_response` are enforced on
    # submit, and none of them is the browser's business.
    PUBLIC_SETTING_KEYS = (
        'multi_page', 'pages',
        'thank_you', 'thank_you_title', 'thank_you_emoji',
        'thank_you_button_text', 'thank_you_button_url',
        'show_footer', 'collect_email', 'anonymous',
        'is_career',
    )

    def get_settings(self, obj):
        """The keys the renderer needs to draw the form, and only those.

        Without this a multi-page form silently collapsed into one long page:
        the field `page` indexes arrived but `multi_page` did not, so
        pageCount() returned 1.
        """
        src = obj.settings or {}
        return {k: src[k] for k in self.PUBLIC_SETTING_KEYS if k in src}

    def get_anonymous(self, obj):
        # Kept as its own field for the callers that already read it.
        return bool((obj.settings or {}).get('anonymous'))


class FormResponseSerializer(serializers.ModelSerializer):
    class Meta:
        model = FormResponse
        fields = [
            'id', 'form', 'answers', 'submitter_name', 'submitter_email',
            'submitted_by_user', 'submitted_at', 'edited_at', 'edit_count',
            'utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'referrer',
            # Hiring state. Without these the reviewer panel could book an
            # interview and then show no sign of it on the next read.
            'stage', 'stage_changed_at', 'reviewer_note',
            'interview_at', 'interview_duration_min', 'interview_link',
            'interviewer_name', 'interviewer_email',
        ]
        read_only_fields = ['id', 'submitted_at', 'edited_at', 'edit_count']


# ── Projects ──────────────────────────────────────────────────────────────────

class ProjectMemberSerializer(serializers.ModelSerializer):
    member_name = serializers.SerializerMethodField(read_only=True)
    member_departments = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ProjectMember
        fields = ['id', 'project', 'member', 'member_name', 'member_departments', 'role', 'teams', 'added_at']
        read_only_fields = ['id', 'added_at']

    def get_member_name(self, obj):
        return obj.member.candidate_name if obj.member else None

    def get_member_departments(self, obj):
        return (obj.member.assigned_departments or []) if obj.member else []


class ProjectTeamSerializer(serializers.ModelSerializer):
    member_count = serializers.SerializerMethodField(read_only=True)
    lead_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ProjectTeam
        fields = ['id', 'project', 'name', 'description', 'lead', 'lead_name', 'color', 'order', 'member_count', 'created_at']
        read_only_fields = ['id', 'lead_name', 'member_count', 'created_at']

    def get_member_count(self, obj):
        return obj.members.count()

    def get_lead_name(self, obj):
        return obj.lead.candidate_name if obj.lead else None


class ProjectMilestoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectMilestone
        fields = ['id', 'project', 'title', 'due_date', 'is_done', 'order', 'created_at']
        read_only_fields = ['id', 'created_at']


class ProjectAttachmentSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ProjectAttachment
        fields = ['id', 'project', 'name', 'url', 'uploaded_by_name', 'created_at']
        read_only_fields = ['id', 'uploaded_by_name', 'created_at']

    def get_uploaded_by_name(self, obj):
        if obj.uploaded_by:
            return obj.uploaded_by.candidate_name
        if obj.uploaded_by_admin:
            return obj.uploaded_by_admin.get_full_name() or obj.uploaded_by_admin.username
        return None


class ProjectDeadlineChangeSerializer(serializers.ModelSerializer):
    changed_by_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ProjectDeadlineChange
        fields = ['id', 'project', 'old_deadline', 'new_deadline', 'reason', 'changed_by_name', 'created_at']
        read_only_fields = fields

    def get_changed_by_name(self, obj):
        if obj.changed_by:
            return obj.changed_by.candidate_name
        if obj.changed_by_admin:
            return obj.changed_by_admin.get_full_name() or obj.changed_by_admin.username
        return None


class ProjectSerializer(serializers.ModelSerializer):
    created_by_name = serializers.SerializerMethodField(read_only=True)
    member_count = serializers.SerializerMethodField(read_only=True)
    task_stats = serializers.SerializerMethodField(read_only=True)
    progress = serializers.SerializerMethodField(read_only=True)
    days_left = serializers.SerializerMethodField(read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)
    chat_purge_at = serializers.DateTimeField(read_only=True)
    members = ProjectMemberSerializer(many=True, read_only=True)
    teams = ProjectTeamSerializer(many=True, read_only=True)
    can_manage = serializers.SerializerMethodField(read_only=True)
    can_delete = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Project
        fields = [
            'id', 'title', 'description', 'scope', 'departments', 'department_priorities',
            'priority', 'status', 'start_date', 'deadline', 'original_deadline',
            'completed_at', 'chat_purge_after_days', 'chat_purge_at',
            'created_by', 'created_by_admin', 'created_by_name', 'owner_role',
            'member_count', 'task_stats', 'progress', 'days_left', 'is_overdue',
            'members', 'teams', 'can_manage', 'can_delete', 'created_at', 'updated_at',
        ]

    def _user(self):
        req = self.context.get('request')
        return req.user if req else None

    def get_can_manage(self, obj):
        from career_app import access
        u = self._user()
        return bool(u and access.can_manage_project(u, obj))

    def get_can_delete(self, obj):
        u = self._user()
        return bool(u and self.get_can_manage(obj) and (getattr(u, 'is_superuser', False) or u.has_perm('career_app.delete_project')))
        read_only_fields = [
            'id', 'created_by', 'created_by_admin', 'created_by_name', 'owner_role',
            'original_deadline', 'completed_at', 'created_at', 'updated_at',
        ]

    def get_created_by_name(self, obj):
        member = safe_fk(obj, 'created_by')
        if member:
            return member.candidate_name
        return person_name(safe_fk(obj, 'created_by_admin')) or None

    def get_member_count(self, obj):
        return obj.members.count()

    def get_task_stats(self, obj):
        stats = {'total': 0, 'todo': 0, 'in_progress': 0, 'review': 0, 'done': 0, 'cancelled': 0}
        for t in obj.tasks.all():
            stats['total'] += 1
            stats[t.status] = stats.get(t.status, 0) + 1
        return stats

    def get_progress(self, obj):
        s = self.get_task_stats(obj)
        active = s['total'] - s.get('cancelled', 0)
        return round(100 * s.get('done', 0) / active) if active else 0

    def get_days_left(self, obj):
        if not obj.deadline:
            return None
        return (obj.deadline - timezone.localdate()).days


class ProjectChecklistItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectChecklistItem
        fields = ['id', 'project', 'text', 'is_done', 'order', 'done_at', 'created_at']
        read_only_fields = ['id', 'done_at', 'created_at']


def _member_name(member):
    return member.candidate_name if member else None


class ProjectMessageSerializer(serializers.ModelSerializer):
    sender_name = serializers.SerializerMethodField(read_only=True)
    mention_names = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ProjectMessage
        fields = ['id', 'project', 'team', 'sender', 'sender_name', 'body', 'mentions', 'mention_names', 'pinned', 'reply_to', 'created_at']
        read_only_fields = ['id', 'sender', 'sender_name', 'mention_names', 'created_at']

    def get_sender_name(self, obj):
        if obj.sender:
            return obj.sender.candidate_name
        if obj.sender_admin:
            return obj.sender_admin.get_full_name() or obj.sender_admin.username
        return 'Unknown'

    def get_mention_names(self, obj):
        ids = obj.mentions or []
        if not ids:
            return []
        names = OnboardingSubmission.objects.filter(id__in=ids).values_list('id', 'candidate_name')
        return [{'id': i, 'name': n} for i, n in names]


def _admin_name(u):
    return (u.get_full_name() or u.username) if u else None


class DirectMessageSerializer(serializers.ModelSerializer):
    sender_name = serializers.SerializerMethodField(read_only=True)
    recipient_name = serializers.SerializerMethodField(read_only=True)
    sender_key = serializers.SerializerMethodField(read_only=True)
    is_mine = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = DirectMessage
        fields = ['id', 'project', 'sender_key', 'sender_name', 'recipient_name', 'is_mine', 'body', 'read_at', 'created_at']
        read_only_fields = fields

    def get_sender_name(self, obj):
        return _member_name(obj.sender) or _admin_name(obj.sender_admin)

    def get_recipient_name(self, obj):
        return _member_name(obj.recipient) or _admin_name(obj.recipient_admin)

    def get_sender_key(self, obj):
        return f"m{obj.sender_id}" if obj.sender_id else f"u{obj.sender_admin_id}"

    def get_is_mine(self, obj):
        req = self.context.get('request')
        if not req:
            return False
        from career_app import access
        me = access.get_member_for_user(req.user)
        if me:
            return obj.sender_id == me.id
        return obj.sender_admin_id == req.user.id


class ProjectNotificationSerializer(serializers.ModelSerializer):
    project_title = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ProjectNotification
        fields = ['id', 'kind', 'text', 'link', 'is_read', 'project', 'project_title', 'created_at']
        read_only_fields = fields

    def get_project_title(self, obj):
        return obj.project.title if obj.project else None
