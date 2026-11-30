import secrets
import string

from django.contrib.auth.models import User, Group
from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, Http404
from django.db import transaction
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.decorators import (
    action, api_view, authentication_classes, permission_classes, throttle_classes,
)
from rest_framework.permissions import DjangoModelPermissions, IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, AnonRateThrottle
from rest_framework.views import APIView

from .models import (
    Position, Enrollment, OfferLetter, HRDepartment, OnboardingSubmission,
    MemberAccount, DocumentAuditLog, AttendanceRecord, LeaveRequest, Asset, Task,
    OffboardingRequest, WeeklyUpdate, WeeklyUpdateComment, SelfSignup, Policy,
    Form, FormResponse, WorkSession, PersonalNote,
)
from .serializers import (
    PositionSerializer, EnrollmentSerializer, OfferLetterSerializer,
    HRDepartmentSerializer, OnboardingSubmissionSerializer,
    MemberAccountSerializer, DocumentAuditLogSerializer,
    AttendanceRecordSerializer, LeaveRequestSerializer,
    AssetSerializer, TaskSerializer, OffboardingRequestSerializer, PolicySerializer,
    FormSerializer, PublicFormSerializer, FormResponseSerializer,
    PersonalNoteSerializer,
)
from . import cloudflare_proxy
from . import access
from . import offboarding as offboarding_lib
from . import career_access
from .birth_date import parse_birth_date
import datetime
from .providers import CloudflareD1Provider, R2Storage, ProviderError


class StaffModelPermissions(DjangoModelPermissions):
    perms_map = {
        'GET': ['%(app_label)s.view_%(model_name)s'],
        'OPTIONS': [], 'HEAD': [],
        'POST': ['%(app_label)s.add_%(model_name)s'],
        'PUT': ['%(app_label)s.change_%(model_name)s'],
        'PATCH': ['%(app_label)s.change_%(model_name)s'],
        'DELETE': ['%(app_label)s.delete_%(model_name)s'],
    }


def _perm_denied(request, perm):
    """Guard for APIView methods that DjangoModelPermissions doesn't cover.
    Returns a 403 Response if the user lacks `career_app.<perm>`, else None.
    Superusers always pass. Use: `d = _perm_denied(request, 'add_task'); if d: return d`."""
    u = request.user
    if getattr(u, 'is_superuser', False) or u.has_perm(f'career_app.{perm}'):
        return None
    return Response({'error': 'You do not have permission to perform this action.'}, status=403)


def _find_possible_duplicates(email, name, exclude_pk=None):
    """Crew ID Standard pre-issuance duplicate check. Returns a list of existing
    members that may be the same person, so HR can recover their Crew ID rather
    than mint a new one. Matches on exact email (any case), close name match, and
    flags alumni (identity_class='ALM') for rejoin recovery."""
    matches = {}

    def _add(sub, why):
        if not sub or sub.pk == exclude_pk:
            return
        m = matches.setdefault(sub.pk, {
            'id': sub.pk, 'name': sub.candidate_name, 'email': sub.candidate_email,
            'crew_id': sub.crew_id, 'identity_class': sub.identity_class,
            'account_status': sub.account_status, 'reasons': [],
        })
        if why not in m['reasons']:
            m['reasons'].append(why)

    email = (email or '').strip()
    name = (name or '').strip()
    if email:
        for sub in OnboardingSubmission.objects.filter(candidate_email__iexact=email):
            _add(sub, 'same email')
    if name:
        # normalized case-insensitive name equality (cheap, SQLite-safe)
        norm = ' '.join(name.lower().split())
        for sub in OnboardingSubmission.objects.filter(candidate_name__icontains=name.split()[0] if name.split() else name)[:50]:
            if ' '.join((sub.candidate_name or '').lower().split()) == norm:
                _add(sub, 'same name')
    out = list(matches.values())
    for m in out:
        if m.get('identity_class') == 'ALM':
            m['reasons'].append('alumni — recover Crew ID')
    return out


def _onboarding_denied(request, pk):
    """Row-scope guard for reading ONE OnboardingSubmission (its id == the member
    id). Org-wide roles see all; a lead sees their team; a member sees only their
    own. Returns a 404 Response when out of scope (so existence isn't leaked)."""
    scope, member = access.get_access_scope(request.user)
    if scope == 'all' or career_access.career_can(request.user, 'manage_onboarding'):
        return None
    if member and (member.id == int(pk) or (scope == 'team' and int(pk) in access.team_member_ids(member))):
        return None
    return Response({'error': 'Not found'}, status=404)


def _member_row_denied(request, member_id):
    """Row-scope guard for an object owned by a member (its member_id). Org-wide
    sees all; a lead sees their team; a member sees only their own. Returns a 404
    Response when out of scope (so existence isn't leaked), else None."""
    if member_id is None:
        return None
    scope, me = access.get_access_scope(request.user)
    if scope == 'all':
        return None
    if me and (me.id == member_id or (scope == 'team' and member_id in access.team_member_ids(me))):
        return None
    return Response({'error': 'Not found'}, status=404)


def _task_in_lead_scope(task, member):
    """True if `task` is within a team lead's scope: assigned to someone on their
    team, created by them, or targeted at one of their led departments."""
    return (
        task.assigned_to_id in access.team_member_ids(member)
        or task.assigned_by_id == member.id
        or (task.assigned_to_department in access.led_department_names(member))
    )


def _actor_name(user):
    return user.get_full_name() or user.username


def _generate_password(length=12):
    alphabet = string.ascii_letters + string.digits + '!@#$'
    while True:
        pwd = ''.join(secrets.choice(alphabet) for _ in range(length))
        # Ensure at least one of each required type
        if (any(c.isupper() for c in pwd) and any(c.islower() for c in pwd)
                and any(c.isdigit() for c in pwd)):
            return pwd


ROLE_LABELS = {
    'intern': 'Intern', 'member': 'Member', 'team_lead': 'Team Lead',
    'advisory': 'Advisory', 'hr': 'HR', 'admin': 'Admin', 'contractual': 'Contractual',
    'superuser': 'Super User',
}


def _credentials_email_html(first, role_label, username, password, login_url):
    """Bespoke, branded credentials email: prominent login-ID + password card,
    clear CTA, and a security note. Email-safe (table layout, inline styles)."""
    accent = '#FE7A00'
    return f"""\
<!doctype html>
<html>
<body style="margin:0;padding:0;background:#f4f5f7;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f5f7;padding:32px 12px;">
<tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff;border-radius:18px;overflow:hidden;box-shadow:0 2px 8px rgba(16,24,40,.06);font-family:'Helvetica Neue',Helvetica,Arial,sans-serif;">
  <tr><td style="background:linear-gradient(135deg,#FF9A3D 0%,{accent} 55%,#E85D00 100%);padding:26px 32px;">
    <span style="font-size:19px;font-weight:800;color:#ffffff;letter-spacing:.01em;">tiesverse</span>
  </td></tr>
  <tr><td style="padding:32px 32px 6px;">
    <h1 style="margin:0 0 6px;font-size:22px;font-weight:800;color:#101014;letter-spacing:-.01em;">Your account is ready</h1>
    <p style="margin:0;font-size:15px;line-height:1.6;color:#4b5563;">Hi {first}, your Tiesverse portal access has been approved and created. Here are your login details.</p>
    <p style="margin:14px 0 0;"><span style="display:inline-block;background:#FFE9D3;color:#c2410c;font-size:12px;font-weight:700;padding:5px 12px;border-radius:999px;letter-spacing:.02em;">Role &middot; {role_label}</span></p>
  </td></tr>
  <tr><td style="padding:20px 32px 4px;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid #eceef2;border-radius:14px;overflow:hidden;">
      <tr><td style="padding:16px 20px;background:#fafafa;">
        <div style="font-size:11px;font-weight:700;color:#8a94a6;text-transform:uppercase;letter-spacing:.06em;margin-bottom:5px;">Login ID</div>
        <div style="font-size:17px;font-weight:700;color:#101014;font-family:Menlo,Consolas,monospace;word-break:break-all;">{username}</div>
      </td></tr>
      <tr><td style="padding:16px 20px;border-top:1px solid #eceef2;">
        <div style="font-size:11px;font-weight:700;color:#8a94a6;text-transform:uppercase;letter-spacing:.06em;margin-bottom:5px;">Temporary password</div>
        <div style="font-size:17px;font-weight:700;color:{accent};font-family:Menlo,Consolas,monospace;letter-spacing:.5px;word-break:break-all;">{password}</div>
      </td></tr>
    </table>
  </td></tr>
  <tr><td style="padding:22px 32px 6px;">
    <table role="presentation" cellpadding="0" cellspacing="0"><tr>
      <td style="border-radius:12px;background:{accent};">
        <a href="{login_url}" target="_blank" style="display:inline-block;padding:13px 30px;font-size:15px;font-weight:700;color:#ffffff;text-decoration:none;border-radius:12px;">Log in to the portal &rarr;</a>
      </td>
    </tr></table>
  </td></tr>
  <tr><td style="padding:12px 32px 4px;">
    <p style="margin:0;font-size:13px;line-height:1.6;color:#6b7280;background:#fff7ed;border:1px solid #ffedd5;border-radius:10px;padding:12px 14px;">
      <strong style="color:#c2410c;">Keep this safe.</strong> For your security, please change your password right after your first login.
    </p>
  </td></tr>
  <tr><td style="padding:18px 32px 30px;">
    <p style="margin:0;font-size:14px;line-height:1.6;color:#374151;">Warm regards,<br><strong>Tiesverse HR Team</strong></p>
  </td></tr>
  <tr><td style="padding:18px 32px;background:#fafafa;border-top:1px solid #eef0f3;">
    <p style="margin:0;font-size:12px;color:#9ca3af;">&copy; Tiesverse. This is an automated message, please do not reply.</p>
  </td></tr>
</table>
</td></tr>
</table>
</body>
</html>"""


def _send_credentials_email(email, name, username, password, portal_role):
    """Send a member their portal login ID + temporary password in the bespoke
    branded format. Sent directly via SES (enabled=True) so the layout is
    guaranteed regardless of the managed-template row's state."""
    from django.conf import settings as dj_settings
    from config.email_utils import send_email

    role_label = ROLE_LABELS.get(portal_role, (portal_role or 'Member').title())
    login_url = f"{getattr(dj_settings, 'ADMIN_PORTAL_URL', 'https://admin.tiesverse.com').rstrip('/')}/login"
    first = (name or 'there').split()[0] if name else 'there'

    # The house design (config/ties_mail_shell.py), so this matches every other
    # HR email. Falls back to the older bespoke layout if anything goes wrong —
    # a member must never be left without their login.
    try:
        from config.ties_mail_shell import html_for
        from config.email_templates import render_tokens
        html = render_tokens(html_for('onboarding_credentials'), {
            'name': first, 'username': username, 'password': password,
            'role_label': role_label, 'login_url': login_url,
        })
    except Exception:  # noqa: BLE001
        html = _credentials_email_html(first, role_label, username, password, login_url)
    text = (
        f"Hi {first},\n\n"
        f"Your Tiesverse portal account is ready.\n\n"
        f"Login ID: {username}\n"
        f"Temporary password: {password}\n"
        f"Role: {role_label}\n\n"
        f"Sign in: {login_url}\n\n"
        f"For your security, please change your password after your first login.\n\n"
        f"Tiesverse HR Team"
    )
    return send_email(email, 'Your Tiesverse portal login', html, text_body=text, enabled=True, career_related=True)


def _reset_password_and_send(account):
    """Reset a provisioned member's password to a fresh temp one and email it.
    Stored passwords are one-way hashed, so re-sending means re-issuing. Returns
    the username on success, or None if skipped (staff/superuser or no email)."""
    user = getattr(account, 'user', None)
    sub = getattr(account, 'submission', None)
    if not user or not sub or user.is_staff or user.is_superuser:
        return None
    to_email = sub.candidate_email or user.email
    if not to_email:
        return None
    new_pwd = _generate_password()
    user.set_password(new_pwd)
    user.save(update_fields=['password'])
    _send_credentials_email(
        to_email, sub.candidate_name or user.get_full_name(),
        user.username, new_pwd, sub.portal_role or 'intern',
    )
    return user.username


GROUP_NAME_MAP = {
    'intern': 'Interns', 'member': 'Members', 'team_lead': 'Team Leads',
    'advisory': 'Advisory', 'hr': 'HR', 'admin': 'Admins', 'contractual': 'Contractual',
    'superuser': 'Admins',   # also an Admin; the real grant is is_superuser below
}


def _sync_member_group(sub):
    """Make the member's Django Group + superuser flag match their current
    portal_role, so changing a role in the Team Directory editor is a real access
    change (not just a label). Removes every other role group first, so demotions
    actually drop permissions; the Super User role toggles Django is_superuser
    (full access). The caller must gate who is allowed to set/clear 'superuser'."""
    user = getattr(getattr(sub, 'account', None), 'user', None)
    if not user:
        return
    target = GROUP_NAME_MAP.get(sub.portal_role or 'member', 'Members')
    role_groups = set(GROUP_NAME_MAP.values())
    for g in user.groups.filter(name__in=role_groups).exclude(name=target):
        user.groups.remove(g)
    group, _ = Group.objects.get_or_create(name=target)
    user.groups.add(group)
    # Super User ⇒ Django superuser (sees/does everything); any other role clears it.
    want_super = (sub.portal_role == 'superuser')
    if user.is_superuser != want_super:
        user.is_superuser = want_super
        user.save(update_fields=['is_superuser'])
    try:
        from .role_permissions import sync_group_permissions
        sync_group_permissions()
    except Exception:  # noqa: BLE001 — never block a role change on this
        pass


def _ensure_hr_departments(names):
    """Make sure every department a member is assigned to exists as an HRDepartment,
    so the Team Directory and HR Departments never disagree (no orphan departments)."""
    for raw in (names or []):
        name = (raw or '').strip()
        if name and not HRDepartment.objects.filter(name__iexact=name).exists():
            HRDepartment.objects.create(name=name)


def _provision_member_account(sub, created_by_user):
    """Create a portal login (User + MemberAccount) for a member if one doesn't
    already exist. Shared by the verify-onboarding and manual-add flows so both
    produce a working login. Returns the temp password, or None if skipped."""
    if not sub.candidate_email or hasattr(sub, 'account'):
        return None

    username = sub.candidate_email
    if User.objects.filter(username=username).exists():
        username = f"{sub.candidate_email.split('@')[0]}_{sub.id}"

    temp_password = _generate_password()
    name_parts = (sub.candidate_name or '').split()
    user = User.objects.create_user(
        username=username, email=sub.candidate_email, password=temp_password,
        first_name=name_parts[0] if name_parts else '',
        last_name=' '.join(name_parts[1:]),
    )
    user.is_staff = False
    user.is_active = True
    user.save()

    MemberAccount.objects.create(submission=sub, user=user, created_by=created_by_user)

    # The photo approved during onboarding becomes their portal avatar.
    # Without this a verified member starts with blank initials even though HR
    # has just approved a perfectly good photograph.
    #
    # It is copied to Cloudinary rather than pointed at the private document
    # endpoint: avatars render in plain <img> tags all over the panel, and an
    # <img> cannot send the JWT the document endpoint requires. Only the
    # headshot is copied; the ID documents stay private.
    if sub.photo_key:
        try:
            import cloudinary.uploader
            from django.conf import settings as dj_settings

            from accounts_app.models import UserProfile
            from .providers import R2Storage

            prof, _ = UserProfile.objects.get_or_create(user_id=user.id)
            if not prof.avatar_url:
                res = cloudinary.uploader.upload(
                    R2Storage().get_object(sub.photo_key),
                    folder=getattr(dj_settings, 'CLOUDINARY_UPLOAD_FOLDER', ''),
                    public_id=f'avatar-{sub.id}',
                    overwrite=True, resource_type='image', format='webp',
                )
                if res.get('secure_url'):
                    prof.avatar_url = res['secure_url']
                    prof.save(update_fields=['avatar_url'])
        except Exception as exc:  # noqa: BLE001 — never block provisioning
            print(f'[ONBOARDING] avatar not set for {sub.candidate_email}: {exc}')

    # ── Crew ID Standard: mint a permanent Crew ID (once) ─────────────────────
    # Idempotent — a member already carrying a Crew ID (e.g. a rejoin) keeps it,
    # so a retried provision never burns a second number.
    if not sub.crew_id:
        try:
            from .crew_id import generate_crew_id
            from .models import EMPLOYMENT_TYPE_TO_CLASS
            sub.crew_id = generate_crew_id()
            sub.account_status = 'ACTIVE'
            if not sub.identity_class:
                sub.identity_class = EMPLOYMENT_TYPE_TO_CLASS.get(sub.employment_type or '', 'EMP')
            sub.save(update_fields=['crew_id', 'account_status', 'identity_class'])
            DocumentAuditLog.objects.create(
                submission=sub, doc_type='crew_id', action='issued',
                performed_by_name=_actor_name(created_by_user), performed_by_user=created_by_user,
                note=f"Crew ID {sub.crew_id} issued (class {sub.identity_class}).",
            )
        except Exception as exc:  # noqa: BLE001 — never block provisioning on this
            print(f"[CREW ID] mint error for submission {sub.id}: {exc}")

    # The same fallback _sync_member_group uses. These two disagreed ('intern'
    # here, 'member' there), so somebody verified with no role landed in the
    # Interns group while their record showed nothing — and a later edit moved
    # them somewhere else entirely. One default, both places.
    group_name = GROUP_NAME_MAP.get(sub.portal_role or 'member', 'Members')
    group, _ = Group.objects.get_or_create(name=group_name)
    user.groups.add(group)
    # Auto-grant the role's default permissions (attendance/leave/offboarding/team
    # view etc.) so a new member of this role works without manual permission setup.
    try:
        from .role_permissions import sync_group_permissions
        sync_group_permissions()
    except Exception:  # noqa: BLE001 — never block provisioning on this
        pass

    DocumentAuditLog.objects.create(
        submission=sub, doc_type='offer_letter', action='issued',
        performed_by_name=_actor_name(created_by_user), performed_by_user=created_by_user,
        note=f"Portal account created. Username: {username}",
    )
    try:
        _send_credentials_email(
            sub.candidate_email, sub.candidate_name, username, temp_password,
            sub.portal_role or 'intern',
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[CREDENTIALS EMAIL] Error: {exc}")

    return temp_password


class PositionViewSet(viewsets.ModelViewSet):
    queryset = Position.objects.all()
    serializer_class = PositionSerializer
    # Django model permission OR a Career Portal capability (career_access).
    permission_classes = [IsAuthenticated, career_access.CareerPortalPermission]


def _interview_mail_context(cand, *, interview_at='', duration_min=30,
                            meet_link='', previous_at=''):
    """Shared context for the three interview templates."""
    from datetime import datetime

    def _split(iso):
        try:
            d = datetime.fromisoformat(str(iso))
            return f'{d.day} {d.strftime("%B %Y")}', d.strftime('%I:%M %p').lstrip('0')
        except Exception:  # noqa: BLE001
            return str(iso or ''), ''

    date_txt, time_txt = _split(interview_at)
    prev_date, prev_time = _split(previous_at) if previous_at else ('', '')
    name = f"{cand.get('first_name', '')} {cand.get('last_name', '')}".strip()
    return {
        'name': name or (cand.get('email') or 'there'),
        'role': cand.get('roles') or cand.get('department') or 'the role',
        'department': cand.get('department') or '',
        'interview_date': date_txt,
        'interview_time': time_txt,
        'previous_date': prev_date,
        'previous_time': prev_time,
        'duration': f'{int(duration_min or 30)} minutes',
        'meet_link': meet_link or cand.get('meeting_link') or '',
        'interviewer': cand.get('interviewer') or 'the Tiesverse team',
    }


class InterviewMailMixin:
    """Endpoints that email a candidate about their interview.

    Kept separate from scheduling so the joining link can be sent when the
    interview is close, rather than days ahead where it is lost in an old
    thread or forwarded on.
    """

    @staticmethod
    def _interviewer_emails_from_names(names_csv):
        """Directory emails for a comma-separated interviewer-name list.

        The tracker stores interviewer NAMES only, so nothing downstream ever
        knew an interviewer's address: they were not on the calendar event and
        no mail could reach them. Each name is resolved against the team
        directory; a name that matches nothing (or several people ambiguously)
        is skipped rather than guessed.
        """
        from career_app.models import OnboardingSubmission
        out = []
        for name in [n.strip() for n in str(names_csv or '').split(',') if n.strip()]:
            qs = OnboardingSubmission.objects.filter(candidate_name__iexact=name)
            if qs.count() != 1:
                qs = OnboardingSubmission.objects.filter(candidate_name__icontains=name)
            if qs.count() == 1:
                em = (qs.first().candidate_email or '').strip()
                if em and em.lower() not in {e.lower() for e in out}:
                    out.append(em)
        return out

    @action(detail=True, methods=['post'], url_path='join-interview-as-host', permission_classes=[IsAuthenticated])
    def join_interview_as_host(self, request, pk=None):
        """Exchange the signed-in interviewer's email for a short-lived host ticket."""
        from config import ties_meet_interviews

        candidates = cloudflare_proxy.get_candidates()
        if candidates is None:
            return Response({'error': 'Candidate tracker unavailable.'}, status=503)
        cand = next((c for c in candidates if str(c.get('id')) == str(pk)), None)
        if not cand or not str(cand.get('meeting_link') or '').startswith(
                settings.TIES_MEET_BASE_URL.rstrip('/') + '/interview/'):
            return Response({'error': 'Ties Meet interview not found.'}, status=404)
        email = (getattr(request.user, 'email', '') or '').strip().lower()
        panel = [e.strip() for e in str(cand.get('interviewer_email') or '').split(',') if e.strip()]
        if email not in {e.lower() for e in panel}:
            return Response({'error': 'Only listed interviewers can host.'}, status=403)
        try:
            url = ties_meet_interviews.host_launch('candidate', pk, email,
                request.user.get_full_name() or email, panel, cand.get('meeting_link'))
        except Exception:
            return Response({'error': 'Could not open the host session. Try again.'}, status=502)
        return Response({'launch_url': url})

    @action(detail=True, methods=['post'], url_path='send-interview-link')
    def send_interview_link(self, request, pk=None):
        """Email the joining link, from Tiesverse rather than from Google."""
        from config.email_templates import send_template_email

        candidates = cloudflare_proxy.get_candidates()
        if candidates is None:
            return Response({'error': 'Cloudflare D1 unreachable'}, status=503)
        cand = next((c for c in candidates if str(c.get('id')) == str(pk)), None)
        if not cand:
            return Response({'error': 'Candidate not found'}, status=404)

        to = str(cand.get('email') or '').strip()
        if not to:
            return Response({'error': 'This candidate has no email address.'}, status=400)
        meet_link = str(cand.get('meeting_link') or '').strip()
        if not meet_link:
            return Response({'error': 'Schedule the interview first — there is no link to send.'},
                            status=400)

        ctx = _interview_mail_context(
            cand, interview_at=cand.get('interview_at') or '',
            duration_min=request.data.get('duration_min') or 30, meet_link=meet_link)
        ok = send_template_email('interview_link', to, ctx)
        # The panel gets the same particulars. Not the candidate's template —
        # a mail congratulating an interviewer on their interview would read
        # as a mistake — but one plain note per interviewer with the joining
        # link. Best-effort: the candidate's mail already succeeded.
        panel = self._interviewer_emails_from_names(cand.get('interviewer'))
        if ok and panel:
            from config.email_utils import send_email as _send
            when_txt = str(cand.get('interview_at') or '').replace('T', ' ')
            body = (
                '<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.6;color:#111827">'
                f'<p>You are on the interview panel for '
                f'<strong>{cand.get("first_name", "")} {cand.get("last_name", "")}</strong> '
                f'({(cand.get("roles") or "").split(",")[0].strip()}).</p>'
                f'<p><strong>When:</strong> {when_txt}<br>'
                f'<strong>Join:</strong> <a href="{meet_link}">{meet_link}</a></p>'
                '<p style="color:#6b7280;font-size:12px">Sent from the Tiesverse careers tracker.</p></div>'
            )
            for em in panel:
                try:
                    _send(em, f'Interview panel — {cand.get("first_name", "Candidate")} '
                              f'on {when_txt}', body, enabled=True)
                except Exception:  # noqa: BLE001
                    pass
        if not ok:
            # Name the cause. This exact branch spent a morning as a bare 502
            # while the real problem was the template's off switch: sends were
            # stubbed to the console and HR had nothing to go on.
            from accounts_app.models import EmailTemplate
            tpl = EmailTemplate.objects.filter(key='interview_link').first()
            if tpl is not None and not tpl.is_enabled:
                return Response({'error': 'The "Interview link" email template is DISABLED. '
                                          'Enable it in Accounts → Email Templates, then resend.'},
                                status=422)
            return Response({'error': 'The mail service refused the send — check the address and try again.'},
                            status=502)
        return Response({'status': 'sent', 'to': to, 'meet_link': meet_link})

    @action(detail=True, methods=['post'], url_path='reschedule-interview')
    def reschedule_interview(self, request, pk=None):
        """Move an interview, replacing its room if the previous call ended."""
        from config import google_calendar
        from config.email_templates import send_template_email

        candidates = cloudflare_proxy.get_candidates()
        if candidates is None:
            return Response({'error': 'Cloudflare D1 unreachable'}, status=503)
        cand = next((c for c in candidates if str(c.get('id')) == str(pk)), None)
        if not cand:
            return Response({'error': 'Candidate not found'}, status=404)

        new_at = str(request.data.get('interview_at') or '').strip()
        if not new_at:
            return Response({'error': 'Pick the new date and time.'}, status=400)

        event_id = str(cand.get('calendar_event_id') or '').strip()
        previous_at = str(cand.get('interview_at') or '')
        meet_link = str(cand.get('meeting_link') or '')
        duration = int(request.data.get('duration_min') or 30)
        from config import ties_meet_interviews
        ties_link = meet_link.startswith(settings.TIES_MEET_BASE_URL.rstrip('/') + '/interview/')
        link_unchanged = True
        previous_panel = [e.strip().lower() for e in str(cand.get('interviewer_email') or '').split(',') if e.strip()]
        interviewer = str(request.data.get('interviewer', cand.get('interviewer') or '')).strip()
        panel = [e.strip().lower() for e in str(request.data.get('interviewer_email',
                 cand.get('interviewer_email') or '')).split(',') if e.strip()]
        for address in self._interviewer_emails_from_names(interviewer):
            if address.lower() not in panel:
                panel.append(address.lower())
        panel = list(dict.fromkeys(panel))
        if ties_link:
            from django.core.exceptions import ValidationError
            from django.core.validators import validate_email
            if not panel:
                return Response({'error': 'Add at least one interviewer email to host the meeting.'}, status=400)
            try:
                for address in panel:
                    validate_email(address)
            except ValidationError:
                return Response({'error': 'Enter a valid email for every interviewer.'}, status=400)
        if ties_link:
            try:
                moved = ties_meet_interviews.reschedule_interview('candidate', pk,
                    f"Tiesverse Interview — {cand.get('first_name', '')} {cand.get('last_name', '')}",
                    new_at, duration, 'Career interview', panel, meet_link)
                meet_link = moved['link']
                link_unchanged = moved['link_unchanged']
            except (RuntimeError, ValueError) as exc:
                return Response({'error': f'Could not move the Ties Meet interview: {exc}'}, status=502)
        notify = str(request.data.get('notify', 'true')).lower() not in ('false', '0', 'no')

        note = ''
        if event_id and google_calendar.is_configured():
            try:
                res = google_calendar.reschedule_event(
                    event_id=event_id, start_iso=new_at,
                    duration_min=request.data.get('duration_min'),
                    # 'all': Google tells every attendee the time moved and
                    # updates the event already sitting on their calendars.
                    send_updates='all', meet_uri=meet_link if ties_link else None,
                    attendees=[str(cand.get('email') or '').strip(), *panel] if ties_link else None)
            except Exception as exc:  # noqa: BLE001
                return Response({'error': f'Could not move the calendar event: {exc}'}, status=502)
            if res:
                meet_link = meet_link if ties_link else (res.get('meet_link') or meet_link)
                previous_at = res.get('previous_start') or previous_at
        else:
            note = ('No calendar event to move, so only the saved time changed. '
                    'The candidate was still told.')

        if ties_link and link_unchanged:
            try:
                ties_meet_interviews.revoke_removed_hosts('candidate', pk, previous_panel, panel, meet_link)
            except RuntimeError as exc:
                return Response({'error': f'Could not update interviewer access: {exc}'}, status=502)

        ok = cloudflare_proxy.set_interview(
            row_id=pk, interview_at=new_at, meeting_link=meet_link,
            calendar_event_id=event_id,
            interviewer_email=','.join(panel) if ties_link else cand.get('interviewer_email') or '',
            interview_status=str(request.data.get('interview_status')
                                 or cand.get('interview_status') or 'Interview Rescheduled'),
            interviewer=interviewer if ties_link else cand.get('interviewer') or '')
        if not ok:
            return Response({'error': 'Moved the event but could not update the record.'},
                            status=503)

        mailed = False
        to = str(cand.get('email') or '').strip()
        if notify and to:
            ctx = _interview_mail_context(
                cand, interview_at=new_at, duration_min=duration,
                meet_link=meet_link, previous_at=previous_at)
            mailed = bool(send_template_email('interview_rescheduled', to, ctx))

        return Response({
            'status': 'rescheduled', 'interview_at': new_at, 'previous_at': previous_at,
            'meet_link': meet_link, 'link_unchanged': link_unchanged, 'emailed': mailed, 'note': note,
            'interviewer': interviewer, 'interviewer_email': ','.join(panel),
        })


def _can_touch_remark(user, remark):
    """The author may edit or delete their own remark; an admin may edit or
    delete anyone's. Everyone signed in may read and add."""
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    mine = {str(user.email or '').strip().lower(), str(user.username or '').strip().lower()} - {''}
    return str(remark.get('author_email') or '').strip().lower() in mine


def _with_can_edit(remark, user):
    remark['can_edit'] = _can_touch_remark(user, remark)
    return remark


def _attach_remarks(candidates, user, by_candidate=None):
    """Put each candidate's remarks (newest first) on its row: `remarks`,
    `remarks_count`, `latest_remark`, each remark carrying `can_edit` for the
    caller. One D1 query for the whole list, never one per candidate; a
    remarks outage leaves the tracker usable with empty lists."""
    if by_candidate is None:
        by_candidate = cloudflare_proxy.list_remarks([c.get('id') for c in candidates]) or {}
    can_view_resume = career_access.allowed(user, 'change_enrollment')
    for c in candidates:
        if not can_view_resume:
            c['resume_link'] = ''
        remarks = [_with_can_edit(r, user) for r in by_candidate.get(int(c.get('id') or 0), [])]
        c['remarks'] = remarks
        c['remarks_count'] = len(remarks)
        c['latest_remark'] = remarks[0] if remarks else None
    return candidates


class EnrollmentViewSet(InterviewMailMixin, viewsets.ViewSet):
    # Reads need view_enrollment or the 'view' capability; writes need
    # change_enrollment or 'manage_applications'. Was IsAuthenticated only.
    permission_classes = [IsAuthenticated, career_access.CareerPortalPermission]
    career_model_name = 'enrollment'

    def list(self, request):
        # Two D1 round trips (candidates, remarks) in parallel: the remarks
        # then cost the tracker no extra wait at all, instead of ~0.3 s.
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            candidates_job = pool.submit(cloudflare_proxy.get_candidates)
            remarks_job = pool.submit(cloudflare_proxy.list_remarks)
            candidates = candidates_job.result()
            by_candidate = remarks_job.result()
        if candidates is None:
            return Response({'error': 'Cloudflare D1 unreachable', 'results': []}, status=503)
        return Response(_attach_remarks(candidates, request.user, by_candidate or {}))

    def retrieve(self, request, pk=None):
        candidates = cloudflare_proxy.get_candidates()
        if candidates is None:
            return Response({'error': 'Cloudflare D1 unreachable'}, status=503)
        match = next((c for c in candidates if str(c.get('id')) == str(pk)), None)
        if not match:
            return Response({'error': 'Not found'}, status=404)
        return Response(_attach_remarks([match], request.user)[0])

    # ── Remarks: what the interviewer actually thought ──────────────────────
    # A star rating says how much; a remark says why. Each remark is its own
    # row with an author and a time, added as soon as it is posted (no "Save
    # Evaluation" needed), so several interviewers can each leave one.

    @staticmethod
    def _clean_remark(data):
        text = str(data.get('text') or '').strip()
        if not text:
            return None, None, 'Write the remark first.'
        if len(text) > cloudflare_proxy.REMARK_MAX_LEN:
            return None, None, f'A remark can be at most {cloudflare_proxy.REMARK_MAX_LEN} characters.'
        kind = str(data.get('kind') or 'interview').strip().lower()
        if kind not in cloudflare_proxy.REMARK_KINDS:
            kind = 'interview'
        return text, kind, None

    @action(detail=True, methods=['get', 'post'])
    def remarks(self, request, pk=None):
        if not str(pk).lstrip('-').isdigit():
            return Response({'error': 'Not found'}, status=404)
        if request.method == 'GET':
            by_candidate = cloudflare_proxy.list_remarks([pk])
            if by_candidate is None:
                return Response({'error': 'Cloudflare D1 unreachable'}, status=503)
            return Response({'remarks': [_with_can_edit(r, request.user) for r in by_candidate.get(int(pk), [])]})
        text, kind, err = self._clean_remark(request.data or {})
        if err:
            return Response({'error': err}, status=400)
        user = request.user
        remark = cloudflare_proxy.add_remark(
            pk, text, kind=kind,
            author_email=(user.email or user.username or '').strip().lower(),
            author_name=_actor_name(user),
        )
        if remark is None:
            return Response({'error': 'The remark could not be saved.'}, status=503)
        return Response({'status': 'added', 'remark': _with_can_edit(remark, user)}, status=201)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'remarks/(?P<remark_id>\d+)')
    def remark(self, request, pk=None, remark_id=None):
        current = cloudflare_proxy.get_remark(remark_id)
        if not current or str(current.get('candidate_id')) != str(pk):
            return Response({'error': 'Remark not found'}, status=404)
        if not _can_touch_remark(request.user, current):
            return Response({'error': 'Only the person who wrote this remark, or an admin, can change it.'}, status=403)
        if request.method == 'DELETE':
            if not cloudflare_proxy.delete_remark(remark_id):
                return Response({'error': 'The remark could not be deleted.'}, status=503)
            return Response({'status': 'deleted', 'id': int(remark_id)})
        text, kind, err = self._clean_remark({**current, **(request.data or {})})
        if err:
            return Response({'error': err}, status=400)
        if not cloudflare_proxy.update_remark(remark_id, text, kind):
            return Response({'error': 'The remark could not be saved.'}, status=503)
        return Response({'status': 'updated', 'remark': _with_can_edit(cloudflare_proxy.get_remark(remark_id), request.user)})

    @action(detail=True, methods=['patch'])
    def update_status(self, request, pk=None):
        cand = cloudflare_proxy.get_candidate(pk)
        if cand is None:
            return Response({'error': 'Cloudflare D1 unreachable'}, status=503)
        if not cand:
            return Response({'error': 'Candidate not found'}, status=404)

        interviewer = str(request.data.get('interviewer', cand.get('interviewer') or '')).strip()
        interviewer_email = str(request.data.get('interviewer_email', cand.get('interviewer_email') or '')).strip()
        interview_at = str(request.data.get('interview_at', cand.get('interview_at') or '')).strip()
        if len(interviewer_email) > 500 or len(interview_at) > 40:
            return Response({'error': 'Interview details are too long.'}, status=400)
        if interview_at:
            try:
                datetime.datetime.fromisoformat(interview_at.replace('Z', '+00:00'))
            except ValueError:
                return Response({'error': 'Invalid interview date and time.'}, status=400)

        if cand.get('calendar_event_id') and (
            interviewer != (cand.get('interviewer') or '').strip()
            or interviewer_email != (cand.get('interviewer_email') or '').strip()
            or interview_at[:16] != str(cand.get('interview_at') or '')[:16]
        ):
            return Response({'error': 'This interview is already on the calendar. Use Reschedule to change its time; the panel cannot be changed here.'}, status=409)

        final_decision = request.data.get('final_decision', 'Under Review')
        ok = cloudflare_proxy.update_candidate(
            row_id=pk,
            interview_status=request.data.get('interview_status', ''),
            interviewer=interviewer,
            interviewer_email=interviewer_email,
            interview_at=interview_at,
            rating=request.data.get('rating', 0),
            final_decision=final_decision,
        )
        if not ok:
            return Response({'error': 'Update failed'}, status=503)

        # Saving a Rejected decision tells the candidate. Only on the change to
        # Rejected: re-saving an already-rejected row must not mail them twice.
        rejection_email = None
        if str(final_decision).strip().lower() in ('rejected', 'not selected'):
            rejection_email = self._send_rejection_email(pk, request.data)

        return Response({'status': 'updated', 'rejection_email': rejection_email})

    @staticmethod
    def _send_rejection_email(pk, payload):
        """Mail the candidate that they were not selected.

        Returns 'sent', 'skipped: <why>' or 'failed: <why>' so the tracker can
        say what happened instead of implying an email that never left. A mail
        failure never fails the status save; the decision is already stored.
        """
        from config.email_templates import send_template_email

        try:
            candidates = cloudflare_proxy.get_candidates() or []
            cand = next((c for c in candidates if str(c.get('id')) == str(pk)), None)
            if not cand:
                return 'skipped: candidate not found'

            # An already-rejected row that is saved again should not re-notify.
            if str(payload.get('previous_decision') or '').strip().lower() == 'rejected':
                return 'skipped: already rejected'

            email = str(cand.get('email') or '').strip()
            if not email:
                return 'skipped: no email on file'

            name = f"{cand.get('first_name', '')} {cand.get('last_name', '')}".strip() or 'there'
            sent = send_template_email('application_rejected', email, {
                'name': name,
                'role': cand.get('roles') or cand.get('department') or '',
            })
            return 'sent' if sent else 'failed: mailer disabled or unavailable'
        except Exception as exc:  # noqa: BLE001
            print(f'[REJECTION] email failed for candidate {pk}: {exc}')
            return f'failed: {exc}'

    @action(detail=True, methods=['post'])
    def schedule_interview(self, request, pk=None):
        """Book a Calendar event with a Ties Meet interview link."""
        from config import google_calendar

        candidates = cloudflare_proxy.get_candidates()
        if candidates is None:
            return Response({'error': 'Cloudflare D1 unreachable'}, status=503)
        cand = next((c for c in candidates if str(c.get('id')) == str(pk)), None)
        if not cand:
            return Response({'error': 'Candidate not found'}, status=404)

        interview_at = str(request.data.get('interview_at') or '').strip()  # 'YYYY-MM-DDTHH:MM'
        if not interview_at:
            return Response({'error': 'Pick an interview date and time.'}, status=400)
        interviewer_email = str(request.data.get('interviewer_email') or '').strip()
        interviewer = str(request.data.get('interviewer') or cand.get('interviewer') or '').strip()
        # One or more interviewers may be chosen (comma-separated). All valid
        # emails are invited to the calendar event.
        interviewer_emails = [e.strip() for e in interviewer_email.split(',') if e.strip()]
        # Names picked in the panel resolve to directory addresses, so every
        # interviewer lands on the event and gets Google's Yes/No invite.
        for em in self._interviewer_emails_from_names(interviewer):
            if em.lower() not in {e.lower() for e in interviewer_emails}:
                interviewer_emails.append(em)
        duration = int(request.data.get('duration_min') or 30)
        status_label = str(request.data.get('interview_status') or 'Interview Scheduled').strip()

        cand_name = f"{cand.get('first_name', '')} {cand.get('last_name', '')}".strip()
        cand_email = str(cand.get('email') or '').strip()
        role = cand.get('roles') or cand.get('department') or ''

        from config import ties_meet_interviews
        if cand.get('calendar_event_id'):
            return Response({'error': 'This interview is already booked. Use Reschedule.'}, status=409)
        if not google_calendar.is_configured():
            return Response({'error': 'Google Calendar is not configured. Ask an administrator to connect it before scheduling.'}, status=503)
        try:
            meet_link = ties_meet_interviews.create_interview(
                'candidate', pk, f'Tiesverse Interview — {cand_name or cand_email} ({role})',
                interview_at, duration, f'Interview for {role}', interviewer_emails)
        except (RuntimeError, ValueError) as exc:
            return Response({'error': str(exc)}, status=502)
        event_id, note = '', ''
        if google_calendar.is_configured():
            try:
                res = google_calendar.create_interview_event(
                    summary=f"Tiesverse Interview — {cand_name or cand_email} ({role})",
                    description=f"Interview for {role}.\nCandidate: {cand_name} <{cand_email}>\nInterviewers: open this interview from Tiesverse Admin to receive host controls.",
                    start_iso=interview_at,
                    duration_min=duration,
                    meet_uri=meet_link,
                    attendees=[cand_email, *interviewer_emails,
                               *([_b] if (_b := (getattr(request.user, 'email', '') or '').strip())
                                 and _b.lower() not in {e.lower() for e in [cand_email, *interviewer_emails]}
                                 else [])],
                    # 'all': every attendee gets Google's own invitation with
                    # the Yes / No / Maybe buttons and the event on their
                    # calendar; the branded Tiesverse mails still go alongside.
                    send_updates='all',
                )
                meet_link, event_id = res['meet_link'], res['event_id']
            except Exception as exc:  # noqa: BLE001
                return Response({'error': f'Could not create the calendar event: {exc}'}, status=502)

        ok = cloudflare_proxy.set_interview(
            row_id=pk, interview_at=interview_at, meeting_link=meet_link,
            calendar_event_id=event_id, interviewer_email=','.join(interviewer_emails),
            interview_status=status_label, interviewer=interviewer,
        )
        if not ok:
            return Response({'error': 'Created the event but could not update the candidate record.'}, status=503)

        # Tell the candidate they are through, WITHOUT the link. The joining
        # link goes out separately nearer the time, so it cannot be lost in an
        # old thread or forwarded before the interview. Opt out with
        # notify=false; a mail failure must not undo a booked interview.
        mailed = False
        notify = str(request.data.get('notify', 'true')).lower() not in ('false', '0', 'no')
        if notify and cand_email:
            try:
                from config.email_templates import send_template_email
                mailed = bool(send_template_email(
                    'interview_shortlisted', cand_email,
                    _interview_mail_context(cand, interview_at=interview_at,
                                            duration_min=duration)))
            except Exception:  # noqa: BLE001
                mailed = False

        return Response({
            'status': 'scheduled', 'meet_link': meet_link, 'event_id': event_id,
            'interview_at': interview_at, 'note': note, 'shortlist_emailed': mailed,
        })


class OfferLetterViewSet(viewsets.ModelViewSet):
    queryset = OfferLetter.objects.all()
    serializer_class = OfferLetterSerializer
    permission_classes = [IsAuthenticated, career_access.CareerPortalPermission]

    @action(detail=False, methods=['post'])
    def generate(self, request):
        applicant_id = request.data.get('applicant')
        salary = request.data.get('salary')
        joining_date = request.data.get('joining_date')
        try:
            applicant = Enrollment.objects.get(id=applicant_id)
            offer = OfferLetter.objects.create(
                applicant=applicant, salary=salary, joining_date=joining_date,
            )
            return Response({'status': 'Offer letter generated', 'offer_id': offer.id})
        except Enrollment.DoesNotExist:
            return Response({'error': 'Applicant not found'}, status=404)


def _guard_restricted_departments(incoming, existing, user):
    """Stop a non-superadmin adding or removing a restricted department.

    HR cannot see that Finance exists, so it must not be possible to put someone
    into it — or, just as importantly, to quietly drop someone out of it by
    saving a member form that never contained it.
    """
    incoming = [str(d) for d in (incoming or [])]
    if getattr(user, 'is_superuser', False):
        return incoming

    restricted = {
        n.strip().lower() for n in
        HRDepartment.objects.filter(is_restricted=True).values_list('name', flat=True)
    }
    if not restricted:
        return incoming

    # Drop any restricted name they tried to add…
    kept = [d for d in incoming if d.strip().lower() not in restricted]
    # …and preserve any they already had, which their form could not show them.
    for d in (existing or []):
        if str(d).strip().lower() in restricted and d not in kept:
            kept.append(d)
    return kept


class HRDepartmentViewSet(viewsets.ModelViewSet):
    queryset = HRDepartment.objects.all()
    serializer_class = HRDepartmentSerializer
    # Was IsAuthenticated only (any logged-in user could create/edit/delete
    # departments). Now: read needs view_hrdepartment, and create/edit/delete
    # need add/change/delete_hrdepartment — i.e. HR/Admin only. Team Leads (view
    # only) can't manage departments, and the page is hidden from them.
    permission_classes = [IsAuthenticated, StaffModelPermissions]

    def get_queryset(self):
        """Restricted departments (Finance) are invisible to everyone but a
        superadmin — HR must not see that the department exists, so filtering it
        out of the queryset also blocks retrieve/update/delete by id."""
        qs = HRDepartment.objects.all()
        if not getattr(self.request.user, 'is_superuser', False):
            qs = qs.exclude(is_restricted=True)
        return qs

    def perform_create(self, serializer):
        # Only a superadmin may mark a department restricted.
        if not getattr(self.request.user, 'is_superuser', False):
            serializer.validated_data.pop('is_restricted', None)
        serializer.save()

    def perform_update(self, serializer):
        if not getattr(self.request.user, 'is_superuser', False):
            serializer.validated_data.pop('is_restricted', None)
        serializer.save()


# ── Onboarding — email helper ─────────────────────────────────────────────────

def _send_onboarding_email(email, name, upload_link, role, attachments=None):
    """Send the document-upload onboarding invite via the managed
    'onboarding_invite' template.

    `attachments` is an optional list of {url, filename, bytes} — the offer
    letter, and anything else HR wants to hand over at the same time (a policy
    PDF, a welcome pack). Optional on purpose: an invite with nothing attached
    is still the normal case.
    """
    from config.email_templates import send_template_email
    files = None
    if attachments:
        from config.attachments import fetch_url_attachments
        got = fetch_url_attachments(attachments)
        files = got[0] if isinstance(got, tuple) else got
    return bool(send_template_email('onboarding_invite', email, {
        'name': name or 'there',
        'role': role or 'the team',
        'upload_link': upload_link,
    }, attachments=files or None, force=True))


# ── Onboarding — admin views ──────────────────────────────────────────────────

class InitiateOnboardingView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        denied = _perm_denied(request, 'add_onboardingsubmission')   # HR/Admin, or the Career capability
        if denied and career_access.career_can(request.user, 'manage_onboarding'):
            denied = None
        if denied:
            return denied
        from django.conf import settings as dj_settings
        candidate_id = str(request.data.get('candidate_id', '') or '')
        candidate_name = request.data.get('candidate_name', '')
        candidate_email = (request.data.get('candidate_email', '') or '').strip()
        role_offered = request.data.get('role_offered', '')

        if not candidate_email:
            return Response({'error': 'candidate_email is required'}, status=400)

        # One email = one member account. If a member with this email already
        # exists, return it (don't create a duplicate).
        existing = (OnboardingSubmission.objects.filter(candidate_id=candidate_id).first()
                    or OnboardingSubmission.objects.filter(candidate_email__iexact=candidate_email).first())
        if existing:
            website_url = getattr(dj_settings, 'WEBSITE_URL', 'https://tiesverse.com')
            upload_link = f"{website_url}/onboarding/{existing.token}"
            # Re-initiating for someone who already has a record used to return
            # the link silently, so "send it again" never actually sent
            # anything. Anyone still waiting on documents gets the email again.
            emailed = False
            if existing.status == 'pending':
                try:
                    _send_onboarding_email(
                        existing.candidate_email, existing.candidate_name,
                        upload_link, existing.role_offered,
                        attachments=request.data.get('attachments'),
                    )
                    emailed = True
                except Exception as exc:  # noqa: BLE001
                    print(f"[ONBOARDING] Resend failed for {existing.candidate_email}: {exc}")
            return Response({
                **OnboardingSubmissionSerializer(existing).data,
                'upload_link': upload_link,
                'email_sent': emailed,
            })

        token = secrets.token_urlsafe(32)
        sub = OnboardingSubmission.objects.create(
            candidate_id=candidate_id, candidate_name=candidate_name,
            candidate_email=candidate_email, role_offered=role_offered, token=token,
        )
        website_url = getattr(dj_settings, 'WEBSITE_URL', 'https://tiesverse.com')
        upload_link = f"{website_url}/onboarding/{token}"
        try:
            _send_onboarding_email(candidate_email, candidate_name, upload_link, role_offered,
                                   attachments=request.data.get('attachments'))
        except Exception as exc:
            print(f"[ONBOARDING] Email error: {exc}")
        return Response(
            {**OnboardingSubmissionSerializer(sub).data, 'upload_link': upload_link},
            status=201,
        )


class OnboardingListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Team directory scoping: leads see their team, members see themselves,
        # org-wide roles see everyone. `id` is the member itself here.
        scope, member = access.get_access_scope(request.user)
        if scope != 'all' and career_access.career_can(request.user, 'manage_onboarding'):
            scope = 'all'   # the Career Portal's Onboarding capability

        # The cache key carries the member id, not just the scope name: two
        # leads both have scope 'team' and see DIFFERENT rows (measured: four
        # leads see 34, 34, 9 and 28 members). Keying on the scope alone would
        # serve one lead another lead's list.
        from . import list_cache
        ck = f'onbl:v1:{list_cache.generation()}:{scope}:{member.id if member else 0}'
        cached = cache.get(ck)
        if cached is not None:
            return self._maybe_304(request, cached)

        # select_related pulls the login record in the same query — it lives in
        # the same database. The username and avatar do not, so they are
        # fetched in two bulk lookups instead of two per member.
        subs = OnboardingSubmission.objects.select_related('account')
        if scope == 'team' and member:
            subs = subs.filter(id__in=access.team_member_ids(member))
        elif scope == 'self':
            subs = subs.filter(id=member.id) if member else subs.none()
        subs = list(subs)
        data = OnboardingSubmissionSerializer(
            subs, many=True, slim=True,
            context=OnboardingSubmissionSerializer.bulk_context(subs),
        ).data
        # 30s only. Long enough that a page with several widgets pays for the
        # list once; short enough that an HR edit shows up almost immediately
        # even if a signal is ever missed. Writes clear it explicitly.
        cache.set(ck, data, 30)
        return self._maybe_304(request, data)

    @staticmethod
    def _maybe_304(request, data):
        """Send 304 when the browser already has this exact list.

        The tag is a hash of the response the caller would receive, so it
        cannot go stale: different data always produces a different tag.
        """
        import hashlib
        import json as _json
        try:
            tag = '"%s"' % hashlib.md5(
                _json.dumps(data, sort_keys=True, default=str).encode()
            ).hexdigest()
        except Exception:  # noqa: BLE001 — never fail a page over a cache header
            return Response(data)
        if request.headers.get('If-None-Match') == tag:
            return Response(status=304, headers={'ETag': tag})
        return Response(data, headers={'ETag': tag})


class OnboardingDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        denied = _onboarding_denied(request, pk)
        if denied:
            return denied
        try:
            sub = OnboardingSubmission.objects.get(pk=pk)
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        can_view_birth_date = (
            request.user.is_superuser
            or request.user.has_perm('career_app.add_onboardingsubmission')
        )
        return Response(OnboardingSubmissionSerializer(
            sub, include_birth_date=can_view_birth_date).data)


class OnboardingVerifyView(APIView):
    """HR verifies documents, assigns departments/role, and creates portal account."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        denied = _perm_denied(request, 'add_onboardingsubmission')   # HR/Admin only
        if denied:
            return denied
        try:
            sub = OnboardingSubmission.objects.get(pk=pk)
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        try:
            birth_date = parse_birth_date(request.data.get('date_of_birth')) if 'date_of_birth' in request.data else sub.date_of_birth
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)

        new_status = request.data.get('status')
        creating_account = new_status == 'verified' and sub.status != 'verified'

        if new_status in ('verified', 'rejected'):
            sub.status = new_status
            if new_status == 'verified':
                sub.verified_at = timezone.now()
                sub.verified_by = _actor_name(request.user)

        if 'assigned_departments' in request.data:
            sub.assigned_departments = _guard_restricted_departments(
                request.data['assigned_departments'], sub.assigned_departments,
                request.user)
        if 'hr_notes' in request.data:
            sub.hr_notes = request.data['hr_notes']
        if 'role_offered' in request.data:
            sub.role_offered = request.data['role_offered']
        if 'candidate_name' in request.data:
            sub.candidate_name = request.data['candidate_name']
        if 'date_of_birth' in request.data:
            sub.date_of_birth = birth_date

        # ── Structured fields ─────────────────────────────────────────────
        if 'employment_type' in request.data:
            sub.employment_type = request.data['employment_type']
        if 'joining_date' in request.data:
            sub.joining_date = request.data['joining_date'] or None
        role_changed = False
        if 'portal_role' in request.data:
            new_role = request.data['portal_role'] or ''
            old_role = sub.portal_role or ''
            role_changed = new_role != old_role
            # Only an existing Super User may grant or revoke Super User access,
            # so HR/Admin can't self-escalate to full Django superuser.
            if role_changed and 'superuser' in (new_role, old_role) and not request.user.is_superuser:
                return Response(
                    {'error': 'Only a Super User can grant or remove Super User access.'},
                    status=403,
                )
            sub.portal_role = new_role
        if 'member_notes' in request.data:
            sub.member_notes = request.data['member_notes']

        sub.save()

        # A previously verified member can be rejected from this HR screen.
        # Keep the linked login and lifecycle in step with that decision.
        if new_status == 'rejected' and MemberAccount.objects.filter(submission=sub).exists():
            from .crew_identity import set_account_status
            set_account_status(sub, 'CANCELLED', actor=request.user)

        # Crew ID Standard: identity class is managed here (the Edit Member flow),
        # not in a separate panel. Setting it writes an audit row; the Crew ID
        # itself is never touched. Guarded so a pre-migration DB can't 500.
        if 'identity_class' in request.data and request.data.get('identity_class'):
            try:
                from .crew_identity import set_identity_class
                set_identity_class(sub, request.data['identity_class'], actor=request.user)
            except ValueError:
                return Response({'error': 'Invalid identity class.'}, status=400)
            except Exception as exc:  # noqa: BLE001 — never block the edit on this
                print(f"[CREW ID] identity_class set skipped for {sub.id}: {exc}")

        # Keep HR Departments in sync with whatever this member is assigned to.
        _ensure_hr_departments(sub.assigned_departments)

        # Create the portal login on first verification.
        temp_password = _provision_member_account(sub, request.user) if creating_account else None
        if creating_account:
            from . import tenure as _tenure
            _tenure.start_tenure(sub, probation_days=request.data.get('probation_days'),
                                 internship_days=request.data.get('internship_days'), actor=_actor_name(request.user))

        # Editing the role must move the member's Django Group + superuser flag so
        # the access level truly changes (the "role won't update" fix). Runs after
        # provisioning too, so a member verified straight into a role is synced.
        if role_changed:
            _sync_member_group(sub)

        # ── The offer letter, the moment their documents are verified ────────
        #
        # This is the step that used to be done by hand and often was not: the
        # two older "Send Offer" buttons built a PDF in the browser with no
        # certificate design, so the server refused them for having no
        # verifiable number and nothing went out at all.
        #
        # It is wrapped because a document must never break the thing that
        # triggered it: verifying somebody's account has to succeed even when
        # their letter does not, and the reason comes back in the response so
        # HR sees it instead of it failing silently.
        offer_note = ''
        if creating_account:
            try:
                from . import hr_documents
                cert_id, offer_err = hr_documents.send_offer_letter(
                    sub, actor=_actor_name(request.user),
                    remark=str(request.data.get('remark') or '').strip())
                offer_note = offer_err or ''
                if cert_id:
                    print(f'[OFFER AUTO] sent to {sub.candidate_email} ({cert_id})', flush=True)
            except Exception as exc:  # noqa: BLE001
                offer_note = f'The offer letter could not be sent: {exc}'
                print(f'[OFFER AUTO FAILED] {sub.id}: {exc!r}', flush=True)

        source = OnboardingSubmission.objects.get(pk=sub.pk) if temp_password else sub
        resp_data = OnboardingSubmissionSerializer(source, include_birth_date=True).data
        if temp_password:
            resp_data['_temp_password'] = temp_password
            resp_data['_account_created'] = True
        # Said plainly rather than swallowed: HR can send it by hand.
        if offer_note:
            resp_data['_offer_letter_error'] = offer_note
        elif creating_account:
            resp_data['_offer_letter_sent'] = True
        return Response(resp_data)


class ManualAddMemberView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        denied = _perm_denied(request, 'add_onboardingsubmission')   # HR/Admin only
        if denied:
            return denied
        name = (request.data.get('candidate_name') or '').strip()
        email = (request.data.get('candidate_email') or '').strip()
        if not name or not email:
            return Response({'error': 'candidate_name and candidate_email are required.'}, status=400)
        try:
            birth_date = parse_birth_date(request.data.get('date_of_birth'))
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        if OnboardingSubmission.objects.filter(candidate_email=email).exists():
            return Response({'error': 'A record with this email already exists.'}, status=400)
        # Crew ID Standard: flag possible duplicates for review before minting a new
        # identity, so a returning person recovers their Crew ID. HR can proceed by
        # re-submitting with force=true (a genuinely new person).
        if not request.data.get('force'):
            dups = _find_possible_duplicates(email, name)
            if dups:
                return Response({
                    'possible_duplicates': dups,
                    'message': 'Possible existing member(s) found. Review before creating a new identity, '
                               'or resubmit with force=true if this is a genuinely new person.',
                }, status=409)

        token = secrets.token_urlsafe(32)
        sub = OnboardingSubmission.objects.create(
            candidate_id=email, candidate_name=name, candidate_email=email,
            date_of_birth=birth_date,
            role_offered=request.data.get('role_offered', ''),
            employment_type=request.data.get('employment_type', ''),
            portal_role=request.data.get('portal_role', ''),
            token=token, status=OnboardingSubmission.STATUS_VERIFIED,
            assigned_departments=request.data.get('assigned_departments', []),
            hr_notes=request.data.get('hr_notes', ''),
            member_notes=request.data.get('member_notes', ''),
            verified_by=_actor_name(request.user),
            verified_at=timezone.now(),
        )

        # Same as verify-onboarding: register departments + create a portal login.
        _ensure_hr_departments(sub.assigned_departments)
        temp_password = _provision_member_account(sub, request.user)
        from . import tenure as _tenure
        _tenure.start_tenure(sub, probation_days=request.data.get('probation_days'),
                             internship_days=request.data.get('internship_days'), actor=_actor_name(request.user))

        source = OnboardingSubmission.objects.get(pk=sub.pk) if temp_password else sub
        resp_data = OnboardingSubmissionSerializer(source, include_birth_date=True).data
        if temp_password:
            resp_data['_temp_password'] = temp_password
            resp_data['_account_created'] = True
        return Response(resp_data, status=201)


class OnboardingDocView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk, doc_type):
        denied = _onboarding_denied(request, pk)
        if denied:
            return denied
        try:
            sub = OnboardingSubmission.objects.get(pk=pk)
        except OnboardingSubmission.DoesNotExist:
            raise Http404
        key_map = {
            'aadhaar': sub.aadhaar_key,
            'college_id': sub.college_id_key,
            'photo': sub.photo_key,
        }
        key = key_map.get(doc_type)
        if not key:
            raise Http404('Document not yet uploaded.')
        try:
            content = R2Storage().get_object(key)
        except Exception as exc:
            return HttpResponse(str(exc), status=500)
        ext = key.rsplit('.', 1)[-1].lower() if '.' in key else 'bin'
        # webp was missing here, so every profile photo (uploads are converted
        # to webp) fell through to octet-stream and the browser downloaded it
        # instead of showing it.
        content_type = {
            'pdf': 'application/pdf', 'jpg': 'image/jpeg',
            'jpeg': 'image/jpeg', 'png': 'image/png', 'gif': 'image/gif',
            'webp': 'image/webp', 'heic': 'image/heic', 'bmp': 'image/bmp',
        }.get(ext, 'application/octet-stream')
        resp = HttpResponse(content, content_type=content_type)
        resp['Content-Disposition'] = f'inline; filename="{doc_type}.{ext}"'
        return resp


# ── Certificate issuance ──────────────────────────────────────────────────────

class CertificateNumberView(APIView):
    """Give a member's certificate a number without sending anything.

    HR often records a document that was handed over in person or signed
    elsewhere — it still needs a verifiable ID. This mints one collision-free
    ID, writes the public verify record, and ticks the matrix cell. No PDF is
    built and no email goes out, so the verify record is stored as
    'not_sent' rather than pretending a mail was delivered.
    """
    permission_classes = [IsAuthenticated]

    # Offer Letter has no issued_at pair on the model — its cell is driven by
    # the ID map alone, so it is valid here even though CERT_FIELD_MAP omits it.
    DOC_LABELS = {
        'offer_letter':    'Offer Letter',
        'internship_cert': 'Internship Certificate',
        'lor':             'Letter of Recommendation',
        'noc':             'No Objection Certificate',
    }

    def post(self, request, pk):
        denied = _perm_denied(request, 'add_onboardingsubmission')   # HR/Admin only
        if denied:
            return denied
        try:
            sub = OnboardingSubmission.objects.get(pk=pk)
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        cert_key = request.data.get('cert_key')
        if cert_key not in self.DOC_LABELS:
            return Response({'error': 'Invalid cert_key'}, status=400)

        # Never overwrite a number that already exists — an issued ID is
        # permanent, and a second click must not burn a new one.
        existing = (sub.certificate_ids or {}).get(cert_key)
        if existing:
            return Response({'certificate_id': existing, 'created': False,
                             'certificate_ids': sub.certificate_ids or {}})

        from accounts_app.campaign_jobs import _fallback_cert_id
        cert_id = _fallback_cert_id()
        if not cert_id:
            return Response({'error': 'Could not generate a unique number.'}, status=503)

        label = self.DOC_LABELS[cert_key]
        actor = _actor_name(request.user)

        # Record first: an ID nobody can verify is worse than no ID at all.
        recorded = False
        try:
            from config.certificate_workflow import record_certificate
            avatar = ''
            try:
                if getattr(sub, 'account', None) and sub.account.user_id:
                    from accounts_app.models import UserProfile
                    pr = UserProfile.objects.filter(user_id=sub.account.user_id).first()
                    avatar = (pr.avatar_url if pr else '') or ''
            except Exception:  # noqa: BLE001 — avatar is decoration on the verify page
                avatar = ''
            recorded = record_certificate(
                cert_id, sub.candidate_name or sub.candidate_email, label,
                source_type='hr',
                source_ref=f'matrix:{sub.pk}:{cert_key}',
                person_email=sub.candidate_email or '',
                position=sub.role_offered or '',
                extra={'doc_type': label, 'avatar_url': avatar,
                       'issued_by': actor, 'issued_without_email': True},
                email_status='not_sent',
            )
        except Exception:  # noqa: BLE001 — verify store down must not lose the number
            recorded = False

        sub.set_certificate_id(cert_key, cert_id)

        # Mark the issue date for the three types that track one, so the cell
        # reads as issued even if the ID map is later cleared.
        at_field = {'internship_cert': 'cert_internship_issued_at',
                    'lor': 'cert_lor_issued_at',
                    'noc': 'cert_noc_issued_at'}.get(cert_key)
        if at_field and not getattr(sub, at_field, None):
            by_field = at_field.replace('_issued_at', '_issued_by')
            setattr(sub, at_field, timezone.now())
            setattr(sub, by_field, actor)
            sub.save(update_fields=[at_field, by_field])

        DocumentAuditLog.objects.create(
            submission=sub,
            doc_type=cert_key,
            action=DocumentAuditLog.ACTION_ISSUED,
            performed_by_name=actor,
            performed_by_user=request.user,
            note=f'Number generated without sending: {cert_id}',
        )

        return Response({'certificate_id': cert_id, 'created': True,
                         'recorded': recorded,
                         'certificate_ids': sub.certificate_ids or {}})


class CertificateIssueView(APIView):
    """Issue or revoke a certificate for a verified member, with full audit trail."""
    permission_classes = [IsAuthenticated]

    CERT_FIELD_MAP = {
        'internship_cert': ('cert_internship_issued_at', 'cert_internship_issued_by'),
        'lor':             ('cert_lor_issued_at',         'cert_lor_issued_by'),
        'noc':             ('cert_noc_issued_at',         'cert_noc_issued_by'),
    }

    def patch(self, request, pk):
        denied = _perm_denied(request, 'add_onboardingsubmission')   # HR/Admin only
        if denied:
            return denied
        try:
            sub = OnboardingSubmission.objects.get(pk=pk)
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        cert_key = request.data.get('cert_key')       # 'internship_cert' | 'lor' | 'noc'
        action_type = request.data.get('action')       # 'issue' | 'revoke'

        if cert_key not in self.CERT_FIELD_MAP:
            return Response({'error': 'Invalid cert_key'}, status=400)
        if action_type not in ('issue', 'revoke'):
            return Response({'error': 'action must be issue or revoke'}, status=400)

        at_field, by_field = self.CERT_FIELD_MAP[cert_key]
        actor = _actor_name(request.user)

        if action_type == 'issue':
            setattr(sub, at_field, timezone.now())
            setattr(sub, by_field, actor)
            audit_action = DocumentAuditLog.ACTION_ISSUED
        else:
            setattr(sub, at_field, None)
            setattr(sub, by_field, '')
            audit_action = DocumentAuditLog.ACTION_REVOKED

        sub.save()

        DocumentAuditLog.objects.create(
            submission=sub,
            doc_type=cert_key,
            action=audit_action,
            performed_by_name=actor,
            performed_by_user=request.user,
            note=request.data.get('note', ''),
        )

        # Email the member when a certificate is issued. `send_email` (default
        # true for an explicit "Mark Issued") force-sends even if the template
        # toggle is off, so issuing always delivers.
        cert_email = 'not_sent'
        if action_type == 'issue' and sub.candidate_email:
            send = request.data.get('send_email', True)
            cert_email = self._email_member(sub, cert_key, actor, force=send)

        resp = OnboardingSubmissionSerializer(sub).data
        resp['_cert_email'] = cert_email          # 'sent' | 'stubbed' | 'no_email' | 'not_sent'
        return Response(resp)

    CERT_LABELS = {
        'internship_cert': 'Internship Certificate',
        'lor': 'Letter of Recommendation',
        'noc': 'No Objection Certificate',
    }

    def _email_member(self, sub, cert_key, actor, force=True):
        from django.conf import settings as dj_settings
        from config.email_templates import send_template_email

        if not sub.candidate_email:
            return 'no_email'
        label = self.CERT_LABELS.get(cert_key, 'Certificate')
        try:
            ok = send_template_email('certificate_issue', sub.candidate_email, {
                'name': sub.candidate_name or 'there',
                'document': label,
                'issued_by': actor,
                'portal_url': f"{getattr(dj_settings, 'ADMIN_PORTAL_URL', '').rstrip('/')}/login",
            }, force=force)
            return 'sent' if ok else 'stubbed'
        except Exception as exc:  # noqa: BLE001
            print(f"[CERT EMAIL] Error: {exc}")
            return 'stubbed'


class SendCertificateEmailView(APIView):
    """Send a certificate/letter to a member using a CHOSEN template, with an
    optional PDF attachment. Gives HR full control over which template + PDF."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        denied = _perm_denied(request, 'add_onboardingsubmission')   # HR/Admin only
        if denied:
            return denied
        import base64
        from django.conf import settings as dj_settings
        from config.email_templates import get_template, render_tokens, resolve_from
        from config.email_utils import send_email

        try:
            sub = OnboardingSubmission.objects.get(pk=pk)
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        if not sub.candidate_email:
            return Response({'error': 'This member has no email address on file.'}, status=400)

        template_key = request.data.get('template_key') or 'certificate_issue'
        cert_key = request.data.get('cert_key') or ''
        DOC_LABELS = {**CertificateIssueView.CERT_LABELS, 'offer_letter': 'Offer Letter'}
        label = DOC_LABELS.get(cert_key, 'Certificate')
        tpl = get_template(template_key)
        if tpl is None:
            return Response({'error': 'Unknown template.'}, status=400)

        ctx = {
            'name': sub.candidate_name or 'there',
            'document': label,
            'issued_by': _actor_name(request.user),
            'portal_url': f"{getattr(dj_settings, 'ADMIN_PORTAL_URL', '').rstrip('/')}/login",
            'subject_title': label,
            'certificate_id': '',
            'role': sub.role_offered or '',
            'department': ', '.join(sub.assigned_departments or []),
        }
        # Any email variables the sender filled/edited on the form override the
        # auto-values (blank overrides are ignored so we never wipe a good default).
        for k, v in (request.data.get('email_values') or {}).items():
            if str(v).strip() != '':
                ctx[str(k)] = v
        attachments = None
        cert_id = ''
        fname = request.data.get('filename') or f'{label}.pdf'

        # 1) A certificate config → generate the PDF the reliable way (stamp real
        #    values + capture the auto-generated certificate ID).
        cert_cfg = request.data.get('certificate') or None
        if cert_cfg and cert_cfg.get('template_id'):
            from accounts_app.campaign_jobs import (generate_single_certificate,
                                                    preflight_certificate_values)
            # Nothing is generated or emailed if a printed field would be blank.
            blank = preflight_certificate_values(
                cert_cfg.get('template_id'), cert_cfg.get('values') or {},
                id_var=cert_cfg.get('id_var') or None)
            if blank:
                return Response({'error': blank}, status=400)
            pdf_bytes, cert_id, gen_err = generate_single_certificate(
                cert_cfg.get('template_id'),
                cert_cfg.get('values') or {},
                id_var=cert_cfg.get('id_var') or None,
            )
            if pdf_bytes is None:
                return Response({'error': gen_err or 'Certificate generation failed.'}, status=502)
            attachments = [(fname, pdf_bytes, 'pdf')]
        else:
            # 2) Fallback: a manually-uploaded PDF. It is already fully rendered,
            #    so we only compress it toward the size cap (a heavy upload must
            #    not go out as a multi-MB attachment). Compression never fails.
            pdf_base64 = request.data.get('pdf_base64') or ''
            if pdf_base64:
                try:
                    from accounts_app.campaign_jobs import compress_pdf
                    raw = base64.b64decode(pdf_base64)
                    raw = compress_pdf(raw, target_kb=int(getattr(dj_settings, 'CERT_MAX_KB', 500)))
                    attachments = [(fname, raw, 'pdf')]
                except Exception:  # noqa: BLE001
                    attachments = None

        # Every issued document MUST carry a verifiable certificate ID. A plain
        # uploaded PDF (no certificate template) produces none, so reject it and
        # tell the user to issue via a certificate template that generates an ID.
        if not cert_id:
            return Response({
                'error': 'This document has no certificate ID. Choose a certificate '
                         'template (which auto-generates the ID) before sending, so '
                         'the document can be verified.',
                'code': 'missing_cert_id',
            }, status=400)

        ctx['certificate_id'] = cert_id
        subject = render_tokens(tpl.subject, ctx)
        body = render_tokens(tpl.body_html, ctx)
        try:
            _sz = sum(len(a[1]) for a in (attachments or []))
            print(f"[HRCERT SEND] to={sub.candidate_email} path=generate id={cert_id} attach={_sz/1024:.1f}KB", flush=True)
        except Exception:  # noqa: BLE001
            pass
        ok = send_email(
            sub.candidate_email, subject, body,
            from_email=resolve_from(tpl), attachments=attachments, enabled=True, career_related=True,
        )
        # On a successful send, mark the certificate ISSUED (so it counts in the
        # Master Directory) and persist its auto-generated ID. Sending IS issuing —
        # the member now has the document — so we no longer require a separate
        # "Mark Issued" click.
        if ok and cert_key:
            try:
                fields = CertificateIssueView.CERT_FIELD_MAP.get(cert_key)
                if fields:
                    at_field, by_field = fields
                    if not getattr(sub, at_field, None):   # don't overwrite an earlier issue date
                        setattr(sub, at_field, timezone.now())
                        setattr(sub, by_field, _actor_name(request.user))
                        sub.save(update_fields=[at_field, by_field])
                if cert_id:
                    sub.set_certificate_id(cert_key, cert_id)
            except Exception:  # noqa: BLE001
                pass
        # Record the certificate so the public /verify page can confirm it (name,
        # title, position, ID). Only when we actually issued one with an ID.
        if ok and cert_id:
            try:
                from config.certificate_workflow import record_certificate
                # The member's profile picture (public Cloudinary URL from their
                # UserProfile) — shown on the verification page.
                avatar = ''
                try:
                    if hasattr(sub, 'account') and sub.account and sub.account.user_id:
                        from accounts_app.models import UserProfile
                        pr = UserProfile.objects.filter(user_id=sub.account.user_id).first()
                        avatar = (pr.avatar_url if pr else '') or ''
                except Exception:  # noqa: BLE001
                    avatar = ''
                record_certificate(
                    cert_id, sub.candidate_name, label,
                    source_type='hr', source_ref=str(sub.id),
                    person_email=sub.candidate_email,
                    template_id=(cert_cfg or {}).get('template_id', '') if cert_cfg else '',
                    position=sub.role_offered or '',
                    extra={'doc_type': label, 'avatar_url': avatar},
                )
                print(f"[CERT RECORDED] {cert_id} ({label}) for {sub.candidate_email}", flush=True)
            except Exception as exc:  # noqa: BLE001
                # Never block the send, but make the failure visible — the nightly
                # reconcile_cert_records backfills it from the member's stored ID.
                print(f"[CERT RECORD FAILED] {cert_id}: {exc!r}", flush=True)
        # Log the send for the paper trail.
        DocumentAuditLog.objects.create(
            submission=sub, doc_type=cert_key or 'offer_letter',
            action=DocumentAuditLog.ACTION_ISSUED,
            performed_by_name=_actor_name(request.user), performed_by_user=request.user,
            note=f"{label} emailed via template '{tpl.name}'"
                 + (f' · ID {cert_id}' if cert_id else '')
                 + (' with PDF' if attachments else ''),
        )
        return Response({'sent': bool(ok), 'to': sub.candidate_email,
                         'template': tpl.name, 'certificate_id': cert_id})


class DocumentAuditLogListView(APIView):
    """Return audit log for a specific member."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        logs = DocumentAuditLog.objects.filter(submission_id=pk)
        return Response(DocumentAuditLogSerializer(logs, many=True).data)


# ── Current member ("me") ─────────────────────────────────────────────────────

class MeView(APIView):
    """The logged-in user's own member profile and access scope. Powers the
    role-aware navigation and the member self-service ("My Work") screens."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        scope, member = access.get_access_scope(request.user)
        from accounts_app.article_permissions import article_capabilities, can_manage_article_access
        # Article/report (WordPress) access tier: 'full' | 'draft' | 'none'.
        article_tier, _ = access.get_article_access(request.user)
        # Nimble Monitor portal access tier: 'full' | 'none'.
        nimble_tier, _ = access.get_nimble_access(request.user)
        blog_tier, _ = access.get_blog_access(request.user)
        # TIES Mail: 'admin' | 'user' | 'none', plus the addresses they can open.
        mail_tier, mailboxes = access.get_mail_access(request.user)
        content_tier, _ = access.get_content_calendar_access(request.user)
        finance_tier, _ = access.get_finance_access(request.user)
        # Can this user manage others' article access (open the Manage-access panel)?
        can_manage_articles = can_manage_article_access(request.user)
        return Response({
            'user': {
                'username': request.user.username,
                'email': request.user.email,
                'full_name': request.user.get_full_name(),
                'is_superuser': request.user.is_superuser,
                'is_staff': request.user.is_staff,
            },
            'scope': scope,                       # 'all' | 'team' | 'self'
            'is_lead': scope == 'team',
            'is_advisory': _is_advisory(request.user),
            'is_developer': _is_developer(request.user),
            'is_member': member is not None,
            'article_access': article_tier,       # 'full' | 'draft' | 'none'
            'article_capabilities': sorted(article_capabilities(request.user)),
            'nimble_access': nimble_tier,          # 'full' | 'none'
            'blog_access': blog_tier,              # 'admin' | 'advisory' | 'granted' | 'none'
            'mail_access': mail_tier,              # 'admin' | 'user' | 'none'
            'content_access': content_tier,        # 'full' | 'member' | 'none'
            'finance_access': finance_tier,        # 'admin' | 'finance' | 'advisory' | 'none'
            'mail_addresses': [b.address for b in mailboxes],
            'can_manage_articles': can_manage_articles,
            # May this person approve or reject leave? The same check
            # LeaveReviewView makes, surfaced so a client can show the review
            # screen only to the people it will actually work for rather than
            # offering it to everybody and failing on the tap.
            'can_review_leave': bool(
                request.user.is_superuser
                or request.user.has_perm('career_app.can_review_leave')),
            # Does this person reach the HR portal, and the Career portal?
            #
            # Both are gated on Django permissions rather than an access tier,
            # so a client had no way to ask — it would have had to guess, or
            # open the section and read a 403. These mirror the sidebar's own
            # `perms` lists (Sidebar.jsx, the 'hr' and 'career' portals) so the
            # phone menu and the website sidebar agree about who gets them, and
            # somebody granted access later simply has it next time they open
            # the app. Nothing here grants anything: every endpoint still
            # checks for itself.
            'hr_portal': bool(
                request.user.is_superuser
                or any(request.user.has_perm(f'career_app.{p}') for p in (
                    'view_onboardingsubmission',
                    'view_attendancerecord', 'add_attendancerecord', 'change_attendancerecord',
                    'view_leaverequest', 'add_leaverequest', 'change_leaverequest',
                    'view_offboardingrequest', 'can_review_offboarding',
                    'view_task', 'add_task', 'change_task', 'delete_task',
                ))),
            'career_portal': bool(
                request.user.is_superuser
                or career_access.member_capabilities(request.user)
                or any(request.user.has_perm(f'career_app.{p}') for p in (
                    'view_position', 'add_position', 'change_position',
                    'view_enrollment', 'add_enrollment', 'change_enrollment',
                    'view_offerletter', 'add_offerletter', 'change_offerletter',
                    'view_onboardingsubmission', 'add_onboardingsubmission',
                    'change_onboardingsubmission',
                ))),
            'member': OnboardingSubmissionSerializer(member).data if member else None,
            'led_departments': sorted(access.led_department_names(member)) if member else [],
            'career_access': sorted(career_access.member_capabilities(request.user)),
            'career_can_grant': career_access.can_grant(request.user),
            # What this person may do in the webinar portal, decided by the same
            # rules the webinar API enforces.
            #
            # The sidebar used to gate the Webinar Portal on Django model
            # permissions instead, which are a different system entirely: the
            # webinar lead of the department had every capability the API
            # recognises and still could not see the menu item, because nobody
            # had also ticked view_eventregistration for her. Reading the real
            # capabilities here means the menu and the API finally agree.
            'webinar_access': sorted(_webinar_caps(request.user)),
            'workshop_access': sorted(_webinar_caps(request.user, 'workshop')),
            'event_access': sorted(_webinar_caps(request.user, 'event')),
            'webinar_can_grant': _webinar_can_grant(request.user),
            'workshop_can_grant': _webinar_can_grant(request.user, 'workshop'),
            'event_can_grant': _webinar_can_grant(request.user, 'event'),
        })


# ── Crew ID identity management (HR/admin) ────────────────────────────────────

def _crew_admin_denied(request):
    """Only HR-capable users may change a member's identity class/status.
    Superuser or the `change_onboardingsubmission` permission (HR) passes."""
    u = request.user
    if getattr(u, 'is_superuser', False) or u.has_perm('career_app.change_onboardingsubmission'):
        return None
    return Response({'error': 'Only HR/admin can change identity class or status.'}, status=403)


class MemberIdentityClassView(APIView):
    """POST {class} — change a member's identity class (Crew ID unchanged)."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        denied = _crew_admin_denied(request)
        if denied:
            return denied
        member = OnboardingSubmission.objects.filter(pk=pk).first()
        if not member:
            return Response({'error': 'Member not found.'}, status=404)
        from .crew_identity import set_identity_class
        try:
            set_identity_class(member, request.data.get('class'), actor=request.user)
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        member.refresh_from_db()
        return Response(OnboardingSubmissionSerializer(member).data)


class MemberAccountStatusView(APIView):
    """POST {status, reason?} — change a member's account status (+ enforce login)."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        denied = _crew_admin_denied(request)
        if denied:
            return denied
        member = OnboardingSubmission.objects.filter(pk=pk).first()
        if not member:
            return Response({'error': 'Member not found.'}, status=404)
        from .crew_identity import set_account_status
        try:
            set_account_status(member, request.data.get('status'),
                               actor=request.user, reason=request.data.get('reason', ''))
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        member.refresh_from_db()
        return Response(OnboardingSubmissionSerializer(member).data)


class MyNotificationPrefsView(APIView):
    """A member's own WhatsApp number and opt-in.

    Separate from the HR edit path on purpose: consent to be messaged should be
    the member's to give, and this lets them set it without HR involvement. Only
    ever touches the caller's own record.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        member = access.get_member_for_user(request.user)
        if member is None:
            return Response({'error': 'No member profile.'}, status=404)
        return Response({
            'whatsapp_number': member.whatsapp_number,
            'notify_whatsapp': member.notify_whatsapp,
        })

    def patch(self, request):
        member = access.get_member_for_user(request.user)
        if member is None:
            return Response({'error': 'No member profile.'}, status=404)

        fields = []
        if 'whatsapp_number' in request.data:
            from content_app.whatsapp import normalize_number
            raw = (request.data.get('whatsapp_number') or '').strip()
            if raw:
                num = normalize_number(raw)
                if not num:
                    return Response(
                        {'error': 'That does not look like a valid number. '
                                  'Use the full number with country code, e.g. +91 98765 43210.'},
                        status=400)
                member.whatsapp_number = num
            else:
                member.whatsapp_number = ''
                member.notify_whatsapp = False      # no number, no opt-in
                fields.append('notify_whatsapp')
            fields.append('whatsapp_number')

        if 'notify_whatsapp' in request.data:
            want = bool(request.data.get('notify_whatsapp'))
            if want and not member.whatsapp_number:
                return Response({'error': 'Add your WhatsApp number first.'}, status=400)
            member.notify_whatsapp = want
            if 'notify_whatsapp' not in fields:
                fields.append('notify_whatsapp')

        if fields:
            member.save(update_fields=fields)
        return Response({
            'whatsapp_number': member.whatsapp_number,
            'notify_whatsapp': member.notify_whatsapp,
        })


class MemberCrewIdView(APIView):
    """Superadmin-only manual Crew ID edit/assign with automatic swap.

    GET  ?crew_id=CRW-A-0007  → preview what would happen (assign/swap/fresh).
    POST {crew_id}            → apply it (assign, or swap with the current holder,
                                or give the displaced member a fresh ID).

    Crew IDs are normally permanent; this is the one deliberate override, so it is
    locked to true superusers only (NOT the broader HR change permission)."""
    permission_classes = [IsAuthenticated]

    def _denied(self, request):
        if getattr(request.user, 'is_superuser', False):
            return None
        return Response({'error': 'Only a superadmin can edit Crew IDs.'}, status=403)

    def get(self, request, pk):
        denied = self._denied(request)
        if denied:
            return denied
        member = OnboardingSubmission.objects.filter(pk=pk).first()
        if not member:
            return Response({'error': 'Member not found.'}, status=404)
        from .crew_identity import preview_crew_id_change
        try:
            return Response(preview_crew_id_change(member, request.query_params.get('crew_id')))
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)

    def post(self, request, pk):
        denied = self._denied(request)
        if denied:
            return denied
        member = OnboardingSubmission.objects.filter(pk=pk).first()
        if not member:
            return Response({'error': 'Member not found.'}, status=404)
        from .crew_identity import set_crew_id
        try:
            result = set_crew_id(member, request.data.get('crew_id'), actor=request.user)
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        member.refresh_from_db()
        return Response({'result': result, 'member': OnboardingSubmissionSerializer(member).data})


class MemberIdentityHistoryView(APIView):
    """GET — the Crew ID / class / status audit timeline for a member."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        member = OnboardingSubmission.objects.filter(pk=pk).first()
        if not member:
            return Response({'error': 'Member not found.'}, status=404)
        rows = (member.doc_audit_logs
                .filter(doc_type__in=[
                    DocumentAuditLog.DOC_CREW_ID,
                    DocumentAuditLog.DOC_IDENTITY_CLASS,
                    DocumentAuditLog.DOC_ACCOUNT_STATUS,
                ])
                .order_by('-performed_at')[:100])
        return Response({'history': [{
            'type': r.doc_type,
            'action': r.action,
            'by': r.performed_by_name,
            'at': r.performed_at,
            'note': r.note,
        } for r in rows]})


class CrewReportingView(APIView):
    """Crew ID reporting dashboard — cheap ORM aggregates over members + the
    active series capacity. HR/admin only."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        denied = _crew_admin_denied(request)
        if denied:
            return denied
        from django.db.models import Count
        from .models import CrewSeries

        qs = OnboardingSubmission.objects.all()
        by_status = {r['account_status'] or 'UNSET': r['n']
                     for r in qs.values('account_status').annotate(n=Count('id'))}
        by_class = {r['identity_class'] or 'UNSET': r['n']
                    for r in qs.values('identity_class').annotate(n=Count('id'))}

        # by department (assigned_departments is a JSON name list — count in Python)
        by_dept = {}
        for m in qs.only('assigned_departments').iterator():
            for d in (m.assigned_departments or []):
                by_dept[d] = by_dept.get(d, 0) + 1

        privileged = qs.filter(portal_role__in=['admin', 'superuser', 'hr', 'advisory']).count()
        with_crew_id = qs.exclude(crew_id__isnull=True).count()
        total = qs.count()

        series = CrewSeries.objects.filter(is_active=True).order_by('created_at', 'id').first()
        capacity = None
        if series:
            capacity = {
                'series_code': series.series_code,
                'current_number': series.current_number,
                'max': CrewSeries.MAX_PER_SERIES,
                'percent': round(series.current_number / CrewSeries.MAX_PER_SERIES * 100, 1),
                'at_threshold': series.current_number >= CrewSeries.PREPARE_THRESHOLD,
            }

        return Response({
            'total_members': total,
            'with_crew_id': with_crew_id,
            'without_crew_id': total - with_crew_id,
            'active': by_status.get('ACTIVE', 0),
            'pending': by_status.get('PENDING', 0),
            'suspended': by_status.get('SUSPENDED', 0),
            'expired': by_status.get('EXPIRED', 0),
            'offboarded': by_status.get('OFFBOARDED', 0),
            'archived': by_status.get('ARCHIVED', 0),
            'cancelled': by_status.get('CANCELLED', 0),
            'privileged': privileged,
            'by_status': by_status,
            'by_class': by_class,
            'by_department': by_dept,
            'series_capacity': capacity,
        })


class ArticleAccessManagementView(APIView):
    """Manage Articles & Reports capabilities for active staff."""
    permission_classes = [IsAuthenticated]

    def _guard(self, request):
        from accounts_app.article_permissions import can_manage_article_access
        tier, _ = access.get_article_access(request.user)
        return can_manage_article_access(request.user), tier

    def _perm(self, codename):
        from django.contrib.auth.models import Permission
        return Permission.objects.filter(codename=codename, content_type__app_label='accounts_app').first()

    def get(self, request):
        allowed, _ = self._guard(request)
        if not allowed:
            return Response({'detail': 'Only a Content lead or admin can manage access.'}, status=403)
        from accounts_app.article_permissions import CAPABILITIES, article_capabilities, is_article_manager
        from accounts_app.account_status import account_access_allowed
        from django.contrib.auth import get_user_model
        User = get_user_model()
        write_perm = self._perm('can_edit_articles')
        pub_perm = self._perm('can_publish_articles')
        grant_perm = self._perm('can_delegate_permissions')
        writers = set(User.objects.filter(user_permissions=write_perm).values_list('id', flat=True)) if write_perm else set()
        publishers = set(User.objects.filter(user_permissions=pub_perm).values_list('id', flat=True)) if pub_perm else set()
        granters = set(User.objects.filter(user_permissions=grant_perm).values_list('id', flat=True)) if grant_perm else set()
        # Only a superuser may hand out the "can grant access" power (it's stronger).
        can_edit_grant = bool(request.user.is_superuser)
        rows = []
        for candidate in User.objects.filter(is_active=True).order_by('username'):
            if not account_access_allowed(candidate):
                continue
            m = access.get_member_for_user(candidate)
            if not request.user.is_superuser and not access._in_content_department(m):
                continue
            from accounts_app.models import UserProfile
            profile = UserProfile.objects.filter(user=candidate).first()
            rows.append({
                'member_id': m.id if m else None,
                'user_id': candidate.id,
                'name': m.candidate_name if m else candidate.get_full_name() or candidate.username,
                'email': candidate.email,
                'can_write': candidate.id in writers or candidate.id in publishers,
                'can_publish': candidate.id in publishers,
                'can_grant': candidate.id in granters,
                'capabilities': sorted(article_capabilities(candidate)),
                'explicit_capabilities': profile.article_capabilities if profile else None,
                'inherited': is_article_manager(candidate),
            })
        rows.sort(key=lambda r: r['name'].casefold())
        return Response({'members': rows, 'can_edit_grant': can_edit_grant,
                         'capability_labels': dict(CAPABILITIES)})

    def post(self, request):
        allowed, _ = self._guard(request)
        if not allowed:
            return Response({'detail': 'Only a Content lead or admin can manage access.'}, status=403)
        from django.contrib.auth import get_user_model
        User = get_user_model()
        user_id = request.data.get('user_id')
        member_id = request.data.get('member_id')
        if type(user_id) is not int or user_id <= 0:
            return Response({'detail': 'Choose a valid portal user.'}, status=400)
        u = User.objects.filter(pk=user_id).first()
        if not u:
            return Response({'detail': 'User not found.'}, status=404)
        member = access.get_member_for_user(u)
        from accounts_app.account_status import account_access_allowed
        from accounts_app.article_permissions import CAP_KEYS, article_capabilities, is_article_manager
        if (not account_access_allowed(u) or is_article_manager(u)
                or (not request.user.is_superuser and not access._in_content_department(member))
                or (member_id is not None and (member is None or member_id != member.id))):
            return Response({'detail': 'Only active, eligible staff grants can be changed here.'}, status=403)
        if 'capabilities' in request.data:
            chosen = request.data['capabilities']
            if not isinstance(chosen, list) or any(not isinstance(key, str) or key not in CAP_KEYS for key in chosen):
                return Response({'detail': 'Choose valid article capabilities.'}, status=400)
            from accounts_app.models import UserProfile
            profile, _ = UserProfile.objects.get_or_create(user=u)
            profile.article_capabilities = sorted(set(chosen))
            profile.save(update_fields=['article_capabilities'])
            return Response({'ok': True, 'user_id': u.pk,
                             'capabilities': sorted(article_capabilities(u)),
                             'explicit_capabilities': profile.article_capabilities})
        from accounts_app.models import UserProfile
        if isinstance(UserProfile.objects.filter(user=u).values_list('article_capabilities', flat=True).first(), list):
            return Response({'detail': 'This account uses the new access controls. Refresh the portal.'}, status=409)
        keys = {'can_write', 'can_publish', 'can_grant'} & set(request.data)
        if not keys or any(type(request.data[key]) is not bool for key in keys):
            return Response({'detail': 'Send at least one true/false access setting.'}, status=400)
        if 'can_grant' in keys and not request.user.is_superuser:
            return Response({'detail': 'Only an admin can change who may grant access.'}, status=403)
        write = self._perm('can_edit_articles')
        publish = self._perm('can_publish_articles')
        grant = self._perm('can_delegate_permissions')
        if not all((write, publish, grant)):
            return Response({'detail': 'Article permissions are not installed. Run migrations.'}, status=503)

        if request.data.get('can_write') is False and request.data.get('can_publish') is True:
            return Response({'detail': 'Publishing requires writing access.'}, status=400)
        from django.db import transaction
        with transaction.atomic():
            if request.data.get('can_write') is False:
                u.user_permissions.remove(write, publish)
            elif request.data.get('can_write') is True:
                u.user_permissions.add(write)
            if request.data.get('can_publish') is True:
                u.user_permissions.add(write, publish)
            elif request.data.get('can_publish') is False:
                u.user_permissions.remove(publish)
            if 'can_grant' in keys:
                (u.user_permissions.add if request.data['can_grant'] else u.user_permissions.remove)(grant)
        return Response({'ok': True, 'user_id': user_id,
                         'can_write': u.user_permissions.filter(pk=write.pk).exists(),
                         'can_publish': u.user_permissions.filter(pk=publish.pk).exists(),
                         'can_grant': u.user_permissions.filter(pk=grant.pk).exists()})


# ── Master Directory (unified people search) ──────────────────────────────────

class DirectorySearchView(APIView):
    """One searchable master sheet across the whole system. Search a name or email
    and get a 360° view: member/employee details, webinar registrations, and
    certificates — aggregated per person by email. Org-wide roles only."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        scope, _ = access.get_access_scope(request.user)
        if scope != 'all':
            return Response({'error': 'Not allowed.'}, status=403)

        q = (request.query_params.get('q') or '').strip().lower()
        people = {}

        def bucket(email, name):
            email = (email or '').strip()
            key = email.lower() or f'name:{(name or "").strip().lower()}'
            if not key or key == 'name:':
                key = f'row:{len(people)}'
            if key not in people:
                people[key] = {
                    'email': email, 'name': name or '', 'is_member': False, 'member': None,
                    'registrations': 0, 'registered_events': [],
                    'certificates': 0, 'certificate_list': [], 'attendance_days': 0,
                }
            return people[key]

        def matches(name, email):
            return (not q) or q in f"{name or ''} {email or ''}".lower()

        # 1) Members / employees
        #
        # Two bulk lookups replace two queries per member. select_related pulls
        # the login record in the same query (same database); the present-day
        # counts come back as one grouped query instead of one per person.
        member_rows = [
            s for s in OnboardingSubmission.objects.select_related('account')
            if matches(s.candidate_name, s.candidate_email)
        ]
        from django.db.models import Count
        present_days = dict(
            AttendanceRecord.objects
            .filter(member_id__in=[s.id for s in member_rows],
                    status=AttendanceRecord.STATUS_PRESENT)
            .values_list('member_id')
            .annotate(n=Count('id'))
            .values_list('member_id', 'n')
        )
        for s in member_rows:
            if not matches(s.candidate_name, s.candidate_email):
                continue
            b = bucket(s.candidate_email, s.candidate_name)
            b['is_member'] = True
            b['name'] = b['name'] or s.candidate_name
            certs = {
                'internship_cert': bool(s.cert_internship_issued_at),
                'lor': bool(s.cert_lor_issued_at),
                'noc': bool(s.cert_noc_issued_at),
            }
            b['member'] = {
                'id': s.id, 'role': s.role_offered, 'portal_role': s.portal_role,
                'employment_type': s.employment_type, 'status': s.status,
                'departments': s.assigned_departments or [],
                'joined': (s.joining_date.isoformat() if s.joining_date
                           else (s.verified_at.isoformat() if s.verified_at else None)),
                # hasattr(), not s.account: a one-to-one with no row RAISES
                # RelatedObjectDoesNotExist rather than returning None, and 5
                # of 78 members have no login account. select_related has
                # already loaded it, so this costs no query.
                'has_account': hasattr(s, 'account'), 'certs': certs,
            }
            # .get() not [] — a member with no present days is absent from the
            # grouped result, which is not an error.
            b['attendance_days'] = present_days.get(s.id, 0)
            cert_ids = s.certificate_ids or {}
            for title, key, val in [('Internship Certificate', 'internship_cert', s.cert_internship_issued_at),
                                    ('Letter of Recommendation', 'lor', s.cert_lor_issued_at),
                                    ('No Objection Certificate', 'noc', s.cert_noc_issued_at)]:
                if val:
                    b['certificates'] += 1
                    b['certificate_list'].append({'title': title, 'status': 'issued',
                                                  'id': cert_ids.get(key, '')})

        # 2) Webinar registrations + 3) certificate records (remote Turso)
        try:
            from webinar_app import turso_client
            if turso_client.is_configured():
                turso_client.setup_tables()
                for r in turso_client.execute(
                        'SELECT name,email,event_title FROM registrations ORDER BY registered_at DESC LIMIT 3000'):
                    if not matches(r.get('name'), r.get('email')):
                        continue
                    b = bucket(r.get('email'), r.get('name'))
                    b['name'] = b['name'] or str(r.get('name') or '')
                    b['registrations'] += 1
                    if r.get('event_title'):
                        b['registered_events'].append(str(r.get('event_title')))
                try:
                    for r in turso_client.execute(
                            'SELECT person_name,person_email,subject_title,certificate_id,email_status '
                            'FROM certificate_records ORDER BY created_at DESC LIMIT 3000'):
                        if not matches(r.get('person_name'), r.get('person_email')):
                            continue
                        b = bucket(r.get('person_email'), r.get('person_name'))
                        b['name'] = b['name'] or str(r.get('person_name') or '')
                        b['certificates'] += 1
                        b['certificate_list'].append({
                            'title': str(r.get('subject_title') or 'Certificate'),
                            'id': str(r.get('certificate_id') or ''),
                            'status': str(r.get('email_status') or ''),
                        })
                except Exception:  # noqa: BLE001 — certificate_records may not exist yet
                    pass
        except Exception as exc:  # noqa: BLE001 — Turso optional
            print(f"[DIRECTORY] Turso lookup skipped: {exc}")

        results = sorted(
            people.values(),
            key=lambda p: (not p['is_member'], -(p['registrations'] + p['certificates']), (p['name'] or '').lower()),
        )
        return Response({'count': len(results), 'results': results[:300]})


# ── Attendance ────────────────────────────────────────────────────────────────

class AttendanceListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = AttendanceRecord.objects.select_related('member')
        member_id = request.query_params.get('member')
        date = request.query_params.get('date')
        month = request.query_params.get('month')    # YYYY-MM
        dept = request.query_params.get('dept')
        approval = request.query_params.get('approval')

        if member_id:
            qs = qs.filter(member_id=member_id)
        if date:
            qs = qs.filter(date=date)
        if month:
            year, mon = month.split('-')
            qs = qs.filter(date__year=year, date__month=mon)
        if dept:
            qs = qs.filter(member__assigned_departments__contains=dept)
        if approval:
            qs = qs.filter(approval_status=approval)

        qs = access.scope_member_queryset(qs, request.user)
        return Response(AttendanceRecordSerializer(qs, many=True).data)

    def post(self, request):
        """HR/admin manually creates an attendance record."""
        denied = _perm_denied(request, 'add_attendancerecord')   # HR/Admin only
        if denied:
            return denied
        ser = AttendanceRecordSerializer(data=request.data)
        if ser.is_valid():
            ser.save()
            return Response(ser.data, status=201)
        return Response(ser.errors, status=400)


class AttendanceCheckInView(APIView):
    """Member checks in for today."""
    permission_classes = [IsAuthenticated]

    def post(self, request, member_id):
        try:
            sub = OnboardingSubmission.objects.get(pk=member_id, status='verified')
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Member not found'}, status=404)

        # A self-scope member may only check themselves in.
        scope, me = access.get_access_scope(request.user)
        if scope == 'self' and (me is None or me.id != sub.id):
            return Response({'error': 'You can only check in for yourself.'}, status=403)

        today = timezone.now().date()
        record, created = AttendanceRecord.objects.get_or_create(
            member=sub, date=today,
            defaults={'status': AttendanceRecord.STATUS_PRESENT},
        )
        if record.check_in:
            return Response({'error': 'Already checked in today'}, status=400)
        record.check_in = timezone.now()
        record.save()
        return Response(AttendanceRecordSerializer(record).data, status=201 if created else 200)


class AttendanceCheckOutView(APIView):
    """Member checks out and submits work report."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, member_id):
        try:
            sub = OnboardingSubmission.objects.get(pk=member_id, status='verified')
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Member not found'}, status=404)

        # A self-scope member may only check themselves out.
        scope, me = access.get_access_scope(request.user)
        if scope == 'self' and (me is None or me.id != sub.id):
            return Response({'error': 'You can only check out for yourself.'}, status=403)

        today = timezone.now().date()
        try:
            record = AttendanceRecord.objects.get(member=sub, date=today)
        except AttendanceRecord.DoesNotExist:
            return Response({'error': 'No check-in record for today'}, status=404)

        if record.check_out:
            return Response({'error': 'Already checked out today'}, status=400)

        work_report = (request.data.get('work_report') or '').strip()
        if not work_report:
            return Response({'error': 'work_report is required on checkout'}, status=400)

        now = timezone.now()

        # This day record and the member's live WorkSession(s) are the SAME day of
        # work tracked two ways. Checking out here must also close any open session,
        # otherwise the member's MyWork timer keeps running after a lead checks them
        # out. Put the report on the open session as its note so it isn't lost.
        from .models import WorkSession
        open_sessions = WorkSession.objects.filter(
            member=sub, date=today, check_out__isnull=True)
        for s in open_sessions:
            s.check_out = now
            if not (s.note or '').strip():
                s.note = work_report
            s.save(update_fields=['check_out', 'note'])

        record.check_out = now
        record.work_report = work_report
        # Team leads / advisory mark their own attendance without needing review.
        from .work_sessions import member_self_approves
        if member_self_approves(sub):
            record.approval_status = AttendanceRecord.APPROVAL_APPROVED
            record.approved_by_name = 'Auto (team lead / advisory)'
            record.approved_at = now
        else:
            record.approval_status = AttendanceRecord.APPROVAL_PENDING
        record.save()
        return Response(AttendanceRecordSerializer(record).data)


class AttendanceApproveView(APIView):
    """Team lead approves / rejects a member's daily attendance and work report."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        try:
            record = AttendanceRecord.objects.get(pk=pk)
        except AttendanceRecord.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        # Only leads (for their team) and org-wide roles may review attendance.
        scope, me = access.get_access_scope(request.user)
        if scope == 'self':
            return Response({'error': 'You are not allowed to review attendance.'}, status=403)
        if scope == 'team' and record.member_id not in access.team_member_ids(me):
            return Response({'error': 'You can only review your own team.'}, status=403)

        decision = request.data.get('decision')  # 'approved' | 'rejected'
        if decision not in ('approved', 'rejected'):
            return Response({'error': 'decision must be approved or rejected'}, status=400)

        record.approval_status = decision
        record.approved_by_name = _actor_name(request.user)
        record.approved_by_user = request.user
        record.approved_at = timezone.now()
        record.approval_note = request.data.get('note', '')
        record.save()
        return Response(AttendanceRecordSerializer(record).data)


class AttendanceDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            record = AttendanceRecord.objects.get(pk=pk)
        except AttendanceRecord.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        denied = _member_row_denied(request, record.member_id)
        if denied:
            return denied
        return Response(AttendanceRecordSerializer(record).data)

    def patch(self, request, pk):
        try:
            record = AttendanceRecord.objects.get(pk=pk)
        except AttendanceRecord.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        # Editing an attendance record needs change_attendancerecord, and a
        # team-scoped lead may only edit their OWN team's records.
        denied = _perm_denied(request, 'change_attendancerecord')
        if denied:
            return denied
        scope, me = access.get_access_scope(request.user)
        if scope == 'team' and (me is None or record.member_id not in access.team_member_ids(me)):
            return Response({'error': 'You can only edit your own team.'}, status=403)
        ser = AttendanceRecordSerializer(record, data=request.data, partial=True)
        if ser.is_valid():
            ser.save()
            return Response(ser.data)
        return Response(ser.errors, status=400)


# ── Leave Management ──────────────────────────────────────────────────────────

class LeaveListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = LeaveRequest.objects.select_related('member')
        member_id = request.query_params.get('member')
        leave_status = request.query_params.get('status')
        dept = request.query_params.get('dept')
        range_from = request.query_params.get('from')   # YYYY-MM-DD
        range_to = request.query_params.get('to')       # YYYY-MM-DD

        if member_id:
            qs = qs.filter(member_id=member_id)
        if leave_status:
            qs = qs.filter(status=leave_status)
        if dept:
            qs = qs.filter(member__assigned_departments__contains=dept)
        # Calendar range: any leave overlapping [from, to]
        if range_from:
            qs = qs.filter(to_date__gte=range_from)
        if range_to:
            qs = qs.filter(from_date__lte=range_to)

        qs = access.scope_member_queryset(qs, request.user)
        return Response(LeaveRequestSerializer(qs, many=True).data)

    def post(self, request):
        data = request.data.copy()
        # A self-scope member can only file leave for themselves.
        scope, me = access.get_access_scope(request.user)
        if scope == 'self':
            if me is None:
                return Response({'error': 'No member profile linked to your account.'}, status=403)
            data['member'] = me.id
            # A request one files for oneself always starts pending, whatever was
            # posted: otherwise leave could simply be filed pre-approved, which is
            # the same hole the PATCH above closes.
            data['status'] = LeaveRequest.STATUS_PENDING
            for f in ('reviewed_by_name', 'reviewed_by_user', 'reviewed_at', 'review_note'):
                data.pop(f, None)
        ser = LeaveRequestSerializer(data=data)
        if ser.is_valid():
            ser.save()
            return Response(ser.data, status=201)
        return Response(ser.errors, status=400)


class LeaveDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            leave = LeaveRequest.objects.get(pk=pk)
        except LeaveRequest.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        denied = _member_row_denied(request, leave.member_id)
        if denied:
            return denied
        return Response(LeaveRequestSerializer(leave).data)

    # What somebody may change about their OWN leave request.
    #
    # Approving leave is HR's decision, through /review/, which checks
    # `can_review_leave`. This view only checked WHOSE row was being edited and
    # never WHICH fields — and the serializer exposes every field — so a member
    # could PATCH {"status": "approved"} on their own request and it was granted.
    # Confirmed on the live server as a real member: 200, and the leave was
    # approved. The /review/ route refused the same person, as it should.
    #
    # Withdrawing is genuinely theirs, so 'cancelled' is allowed here; every
    # other status, and the whole review trail, stays with HR.
    MEMBER_WRITABLE = {'leave_type', 'from_date', 'to_date', 'reason', 'status'}
    MEMBER_STATUSES = {'cancelled'}

    def patch(self, request, pk):
        try:
            leave = LeaveRequest.objects.get(pk=pk)
        except LeaveRequest.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        # A self-scope member may only edit their own leave request.
        scope, me = access.get_access_scope(request.user)
        data = request.data
        if scope == 'self':
            if me is None or leave.member_id != me.id:
                return Response({'error': 'You can only edit your own leave requests.'}, status=403)
            if str(data.get('status', '')) not in ('', *self.MEMBER_STATUSES):
                return Response(
                    {'error': 'Only HR can approve or reject leave. '
                              'You can withdraw a request you have not taken yet.'},
                    status=403)
            refused = [k for k in data.keys() if k not in self.MEMBER_WRITABLE]
            if refused:
                data = {k: v for k, v in data.items() if k in self.MEMBER_WRITABLE}
                if not data:
                    return Response(
                        {'error': 'You can change the dates, the type and the reason '
                                  'of your own leave request.'}, status=403)
        ser = LeaveRequestSerializer(leave, data=data, partial=True)
        if ser.is_valid():
            ser.save()
            return Response(ser.data)
        return Response(ser.errors, status=400)


class LeaveReviewView(APIView):
    """Only HR (users with career_app.can_review_leave) can approve/reject a leave
    request. Team leads can view leave requests but cannot review them."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not (request.user.is_superuser
                or request.user.has_perm('career_app.can_review_leave')):
            return Response(
                {'error': 'Only HR can approve or reject leave requests.'},
                status=403,
            )

        try:
            leave = LeaveRequest.objects.get(pk=pk)
        except LeaveRequest.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        decision = request.data.get('decision')
        if decision not in ('approved', 'rejected', 'cancelled'):
            return Response({'error': 'decision must be approved, rejected, or cancelled'}, status=400)

        leave.status = decision
        leave.reviewed_by_name = _actor_name(request.user)
        leave.reviewed_by_user = request.user
        leave.reviewed_at = timezone.now()
        leave.review_note = request.data.get('note', '')
        leave.save()
        return Response(LeaveRequestSerializer(leave).data)


# ── Offboarding ───────────────────────────────────────────────────────────────

def _is_offboarding_hr(user):
    return user.is_superuser or user.has_perm('career_app.can_review_offboarding')


def _open_assets_for(member):
    return Asset.objects.filter(assigned_to=member, returned_at__isnull=True)


def _open_tasks_for(member):
    return Task.objects.filter(assigned_to=member).exclude(
        status__in=[Task.STATUS_DONE, Task.STATUS_CANCELLED])


def _notify_offboarding(off, key):
    """Fire an offboarding email (flag-gated in the template registry). Never raises."""
    try:
        from config.email_templates import send_template_email
        send_template_email(key, off.member.candidate_email, {
            'name': off.member.candidate_name,
            'last_working_day': str(off.last_working_day or ''),
            'notice_days': str(off.notice_period_days or ''),
        })
    except Exception:  # noqa: BLE001
        pass


class OffboardingListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = OffboardingRequest.objects.select_related('member')
        member_id = request.query_params.get('member')
        st = request.query_params.get('status')
        if member_id:
            qs = qs.filter(member_id=member_id)
        if st:
            qs = qs.filter(status=st)
        qs = access.scope_member_queryset(qs, request.user)
        return Response(OffboardingRequestSerializer(qs, many=True).data)

    def post(self, request):
        data = request.data.copy()
        scope, me = access.get_access_scope(request.user)
        if scope == 'self':
            if me is None:
                return Response({'error': 'No member profile linked to your account.'}, status=403)
            data['member'] = me.id
        reason = str(data.get('reason') or '').strip()
        if not reason:
            return Response({'reason': ['Please provide a reason for leaving.']}, status=400)
        data['reason'] = reason
        member_id = data.get('member')
        if member_id and OffboardingRequest.objects.filter(
                member_id=member_id, status__in=['pending', 'approved']).exists():
            return Response({'error': 'There is already an active offboarding request for this member.'}, status=400)
        ser = OffboardingRequestSerializer(data=data)
        if ser.is_valid():
            ser.save(status='pending')
            return Response(ser.data, status=201)
        return Response(ser.errors, status=400)


class OffboardingDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            off = OffboardingRequest.objects.get(pk=pk)
        except OffboardingRequest.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        denied = _member_row_denied(request, off.member_id)
        if denied:
            return denied
        data = OffboardingRequestSerializer(off).data
        data['assets_to_return'] = AssetSerializer(_open_assets_for(off.member), many=True).data
        data['tasks_to_handover'] = TaskSerializer(_open_tasks_for(off.member), many=True).data
        return Response(data)

    def patch(self, request, pk):
        try:
            off = OffboardingRequest.objects.get(pk=pk)
        except OffboardingRequest.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        denied = _member_row_denied(request, off.member_id)
        if denied:
            return denied
        scope, me = access.get_access_scope(request.user)
        if scope == 'self':
            if me is None or off.member_id != me.id:
                return Response({'error': 'You can only edit your own request.'}, status=403)
            if off.status != 'pending':
                return Response({'error': 'This request can no longer be edited.'}, status=400)
        if any(field not in {'offboard_type', 'reason', 'desired_last_day'} for field in request.data):
            return Response({'error': 'Review fields can only change through the review action.'}, status=403)
        if off.status != 'pending':
            return Response({'error': 'This request can no longer be edited.'}, status=400)
        data = request.data.copy()
        if 'reason' in data:
            reason = str(data.get('reason') or '').strip()
            if not reason:
                return Response({'reason': ['Please provide a reason for leaving.']}, status=400)
            data['reason'] = reason
        ser = OffboardingRequestSerializer(off, data=data, partial=True)
        if ser.is_valid():
            ser.save()
            return Response(ser.data)
        return Response(ser.errors, status=400)


class OffboardingReviewView(APIView):
    """HR-only: approve (with notice period), reject, or cancel. Team leads can
    view offboarding requests but cannot review them (no can_review_offboarding perm)."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not _is_offboarding_hr(request.user):
            return Response({'error': 'Only HR can review offboarding requests.'}, status=403)
        try:
            off = OffboardingRequest.objects.get(pk=pk)
        except OffboardingRequest.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        decision = request.data.get('decision')
        if decision not in ('approved', 'rejected', 'cancelled'):
            return Response({'error': 'decision must be approved, rejected, or cancelled'}, status=400)

        off.status = decision
        off.reviewed_by_name = _actor_name(request.user)
        off.reviewed_by_user = request.user
        off.reviewed_at = timezone.now()
        off.review_note = request.data.get('note', '')

        if decision == 'approved':
            today = timezone.now().date()
            lwd = request.data.get('last_working_day')
            days = request.data.get('notice_period_days')
            if lwd:
                off.last_working_day = lwd
                try:
                    d = datetime.date.fromisoformat(str(lwd))
                    off.notice_period_days = (d - today).days
                except (TypeError, ValueError):
                    pass
            else:
                try:
                    days = int(days)
                except (TypeError, ValueError):
                    days = 30
                off.notice_period_days = max(0, days)
                off.last_working_day = today + datetime.timedelta(days=off.notice_period_days)
        off.save()

        if decision == 'approved':
            _notify_offboarding(off, 'offboarding_approved')
        return Response(OffboardingRequestSerializer(off).data)


class OffboardingRevokeView(APIView):
    """HR-only: immediately revoke portal access (the member's record is kept)."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _is_offboarding_hr(request.user):
            return Response({'error': 'Only HR can revoke access.'}, status=403)
        try:
            off = OffboardingRequest.objects.get(pk=pk)
        except OffboardingRequest.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        if off.status not in ('approved', 'completed'):
            return Response({'error': 'Approve the request before revoking access.'}, status=400)
        offboarding_lib.revoke_member_access(off, actor_name=_actor_name(request.user))
        _notify_offboarding(off, 'offboarding_revoked')
        return Response(OffboardingRequestSerializer(off).data)


class OffboardingReactivateView(APIView):
    """HR-only: undo an offboarding — restore login + verified status (rehire)."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _is_offboarding_hr(request.user):
            return Response({'error': 'Only HR can reactivate a member.'}, status=403)
        try:
            off = OffboardingRequest.objects.get(pk=pk)
        except OffboardingRequest.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        offboarding_lib.reactivate_member(off.member, actor_name=_actor_name(request.user))
        return Response({'reactivated': True, 'member': off.member_id})


class OffboardingTerminateView(APIView):
    """HR-only: end someone's engagement and cut access in one step.

    Offboarding normally starts with the member applying. A removal decided by
    the organisation has no such request to review, and doing it by hand means
    create -> approve -> revoke, where a failure part-way leaves a member half
    offboarded: marked as leaving but still able to log in. One transaction
    instead, so it either fully happens or does not.

    The member's record and Crew ID are kept, exactly as in the normal flow —
    this removes access, it does not erase a person.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not _is_offboarding_hr(request.user):
            return Response({'error': 'Only HR can remove a member.'}, status=403)

        member_id = request.data.get('member')
        if not member_id:
            return Response({'error': 'member is required.'}, status=400)
        try:
            member = OnboardingSubmission.objects.get(pk=member_id)
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        # Typing the name is the confirmation step: it is what stops the wrong
        # row being actioned from a long directory.
        typed = str(request.data.get('confirm_name') or '').strip().lower()
        if typed != (member.candidate_name or '').strip().lower():
            return Response(
                {'error': "The typed name does not match this member's name."}, status=400)

        # Removing yourself would revoke the access needed to undo it.
        me = access.get_member_for_user(request.user)
        if me is not None and me.id == member.id:
            return Response({'error': 'You cannot remove yourself.'}, status=400)

        reason = str(request.data.get('reason') or '').strip()
        offboard_type = request.data.get('offboard_type') or OffboardingRequest.TYPE_TERMINATION
        if offboard_type not in dict(OffboardingRequest.TYPE_CHOICES):
            offboard_type = OffboardingRequest.TYPE_TERMINATION

        actor = _actor_name(request.user)
        today = timezone.now().date()

        with transaction.atomic():
            # An existing request becomes this decision rather than a second
            # one, so a member's history stays a single thread. `completed` is
            # included deliberately: re-running a removal on someone already
            # removed should be a no-op on the record, not a duplicate row.
            off = (OffboardingRequest.objects
                   .filter(member=member, status__in=['pending', 'approved', 'completed'])
                   .order_by('-applied_at').first())
            if off is None:
                off = OffboardingRequest(member=member)

            if off.pk is None:
                off.offboard_type = offboard_type
                off.reason = reason
                off.desired_last_day = today
            # Preserve the applicant's reason and requested date on an existing
            # request. The HR removal note is stored separately below.
            off.status = OffboardingRequest.STATUS_APPROVED
            off.notice_period_days = 0
            off.last_working_day = today
            off.reviewed_by_name = actor
            off.reviewed_by_user = request.user
            off.reviewed_at = timezone.now()
            off.review_note = reason
            off.save()

            offboarding_lib.revoke_member_access(off, actor_name=actor)

        # Outside the transaction: a mail failure must not undo the removal.
        try:
            _notify_offboarding(off, 'offboarding_revoked')
        except Exception:  # noqa: BLE001
            pass

        return Response(OffboardingRequestSerializer(off).data, status=201)


# ── Asset Management ──────────────────────────────────────────────────────────

class AssetListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = Asset.objects.select_related('assigned_to')
        asset_status = request.query_params.get('status')
        category = request.query_params.get('category')
        member_id = request.query_params.get('member')
        if asset_status:
            qs = qs.filter(status=asset_status)
        if category:
            qs = qs.filter(category=category)
        if member_id:
            qs = qs.filter(assigned_to_id=member_id)
        qs = access.scope_member_queryset(qs, request.user, field='assigned_to')
        return Response(AssetSerializer(qs, many=True).data)

    def post(self, request):
        denied = _perm_denied(request, 'add_asset')   # HR/Admin only
        if denied:
            return denied
        ser = AssetSerializer(data=request.data)
        if ser.is_valid():
            ser.save()
            return Response(ser.data, status=201)
        return Response(ser.errors, status=400)


class AssetDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            asset = Asset.objects.get(pk=pk)
        except Asset.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        denied = _member_row_denied(request, asset.assigned_to_id)
        if denied:
            return denied
        return Response(AssetSerializer(asset).data)

    def patch(self, request, pk):
        denied = _perm_denied(request, 'change_asset')   # HR/Admin only
        if denied:
            return denied
        try:
            asset = Asset.objects.get(pk=pk)
        except Asset.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        ser = AssetSerializer(asset, data=request.data, partial=True)
        if ser.is_valid():
            ser.save()
            return Response(ser.data)
        return Response(ser.errors, status=400)

    def delete(self, request, pk):
        denied = _perm_denied(request, 'delete_asset')   # HR/Admin only
        if denied:
            return denied
        try:
            asset = Asset.objects.get(pk=pk)
        except Asset.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        asset.delete()
        return Response(status=204)


class AssetAssignView(APIView):
    """Assign or unassign an asset to/from a member."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        denied = _perm_denied(request, 'change_asset')   # HR/Admin only
        if denied:
            return denied
        try:
            asset = Asset.objects.get(pk=pk)
        except Asset.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        member_id = request.data.get('member_id')
        if member_id:
            try:
                member = OnboardingSubmission.objects.get(pk=member_id, status='verified')
            except OnboardingSubmission.DoesNotExist:
                return Response({'error': 'Member not found'}, status=404)
            asset.assigned_to = member
            asset.assigned_at = timezone.now()
            asset.assigned_by_name = _actor_name(request.user)
            asset.assigned_by_user = request.user
            asset.returned_at = None
            asset.status = Asset.STATUS_ASSIGNED
        else:
            # Unassign / return
            asset.returned_at = timezone.now()
            asset.assigned_to = None
            asset.status = Asset.STATUS_AVAILABLE

        asset.save()
        return Response(AssetSerializer(asset).data)


# ── Task Management ───────────────────────────────────────────────────────────

class TaskListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = Task.objects.select_related('assigned_to', 'assigned_by').prefetch_related('webinar_assignment')
        member_id = request.query_params.get('member')
        dept = request.query_params.get('dept')
        task_status = request.query_params.get('status')
        assigned_by = request.query_params.get('assigned_by')
        project_id = request.query_params.get('project')

        # An id filter that is not a number is a caller mistake, not a server
        # fault: '?assigned_by=None' used to reach the database and raise,
        # answering a perfectly ordinary request with a 500. An unreadable id
        # now simply matches nothing.
        def _as_id(raw):
            try:
                return int(str(raw).strip())
            except (TypeError, ValueError):
                return None

        if member_id:
            mid = _as_id(member_id)
            qs = qs.filter(assigned_to_id=mid) if mid is not None else qs.none()
        if dept:
            qs = qs.filter(assigned_to_department=dept)
        if task_status:
            qs = qs.filter(status=task_status)
        if assigned_by:
            aid = _as_id(assigned_by)
            qs = qs.filter(assigned_by_id=aid) if aid is not None else qs.none()
        if project_id:
            pid = _as_id(project_id)
            qs = qs.filter(project_id=pid) if pid is not None else qs.none()
        project_team_id = request.query_params.get('project_team')
        if project_team_id:
            ptid = _as_id(project_team_id)
            qs = qs.filter(project_team_id=ptid) if ptid is not None else qs.none()

        # A project's board shows the whole board to every participant (project
        # visibility is already scoped), so sub-team-assigned tasks are visible.
        if project_id:
            from .project_views import visible_project_ids
            try:
                if int(project_id) in visible_project_ids(request.user):
                    return Response(TaskSerializer(qs, many=True).data)
            except (TypeError, ValueError):
                pass

        # Scope: a task belongs to you if it's assigned to you, to one of your
        # departments, or (for leads) to anyone on your team or created by you.
        scope, me = access.get_access_scope(request.user)
        if scope != 'all' and me is not None:
            from django.db.models import Q
            if scope == 'team':
                led = access.led_department_names(me)
                cond = Q(assigned_to_id__in=access.team_member_ids(me)) | Q(assigned_by_id=me.id)
                if led:
                    cond |= Q(assigned_to_department__in=list(led))
            else:  # self
                cond = Q(assigned_to_id=me.id)
                if me.assigned_departments:
                    cond |= Q(assigned_to_department__in=list(me.assigned_departments))
            qs = qs.filter(cond)

        return Response(TaskSerializer(qs, many=True).data)

    def post(self, request):
        # Assigning tasks needs add_task (members can't). A team-scoped lead may
        # only assign to their OWN team members / their led departments.
        denied = _perm_denied(request, 'add_task')
        if denied:
            return denied
        data = request.data.copy()
        scope, me = access.get_access_scope(request.user)
        if scope == 'team' and me is not None:
            led = access.led_department_names(me)
            team_ids = access.team_member_ids(me)
            to_raw = data.get('assigned_to')
            to_dept = data.get('assigned_to_department')
            ok = False
            try:
                if to_raw and int(to_raw) in team_ids:
                    ok = True
            except (TypeError, ValueError):
                pass
            if to_dept and to_dept in led:
                ok = True
            if not ok:
                return Response({'error': 'You can only assign tasks to your own team.'}, status=403)
        # Tag which admin created this task
        ser = TaskSerializer(data=data)
        if ser.is_valid():
            task = ser.save(assigned_by_admin=request.user)
            return Response(TaskSerializer(task).data, status=201)
        return Response(ser.errors, status=400)


class TaskDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            task = Task.objects.get(pk=pk)
        except Task.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        scope, me = access.get_access_scope(request.user)
        if scope != 'all' and not (me and (task.assigned_to_id == me.id or task.assigned_by_id == me.id or _task_in_lead_scope(task, me))):
            return Response({'error': 'Not found'}, status=404)
        return Response(TaskSerializer(task).data)

    def patch(self, request, pk):
        try:
            task = Task.objects.get(pk=pk)
        except Task.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        # Shared Webinar metadata belongs to the team tracker. My Work can
        # update only this assignee's progress, so the group never drifts.
        from webinar_app.models import WebinarTaskAssignment
        is_webinar_team_task = WebinarTaskAssignment.objects.filter(task_id=pk).exists()
        if is_webinar_team_task:
            from webinar_app.team_tasks import _manager as webinar_task_manager
            member = access.get_member_for_user(request.user)
            if task.assigned_to_id != getattr(member, 'id', None) and not webinar_task_manager(request.user):
                return Response({'error': 'You can update only your own Webinar task.'}, status=403)
        if is_webinar_team_task and not set(request.data).issubset(
                {'status', 'progress', 'completion_note'}):
            return Response({'error': 'Edit shared task details in the Webinar Task Tracker.'}, status=403)

        # A self-scope member may only update their own (or their dept's) tasks;
        # a team-scoped lead may only touch their own team's tasks.
        scope, me = access.get_access_scope(request.user)
        if scope == 'self':
            own = me and (
                task.assigned_to_id == me.id
                or task.assigned_to_department in (me.assigned_departments or [])
            )
            if not own:
                return Response({'error': 'You can only update your own tasks.'}, status=403)
        elif scope == 'team' and me is not None and not _task_in_lead_scope(task, me):
            return Response({'error': "You can only update your own team's tasks."}, status=403)

        data = request.data.copy()

        # What a member may change on their OWN task.
        #
        # The permission check above asks whether this person may touch this
        # task at all; it never asked which parts. With the serializer exposing
        # every field, an assignee could un-assign themselves or set their own
        # task to urgent — confirmed against a real task before this was added.
        #
        # A member reports on their work: how far along it is, what they did,
        # and its status. Who it belongs to, what it is worth and when it is due
        # remain the lead's to set, exactly as before. Leads and admins are not
        # restricted here at all.
        # The content stage travels beside the task's own fields and is applied
        # after the save, so it is pulled out before the serializer sees it —
        # Task has no such column.
        content_status = data.pop('content_status', None)
        if isinstance(content_status, list):      # QueryDict gives a list
            content_status = content_status[0] if content_status else None

        if scope == 'self':
            MEMBER_WRITABLE = {'status', 'progress', 'completion_note'}
            refused = [k for k in data.keys() if k not in MEMBER_WRITABLE]
            for k in refused:
                data.pop(k, None)
            if refused and not data:
                return Response(
                    {'error': 'You can update the status, progress and notes of '
                              'your own task. Ask a lead to change anything else.'},
                    status=403)

        # Progress and status say the same thing two ways, so they are kept in
        # step rather than allowed to contradict each other on the card: 0 is
        # To Do, 1-99 is In Progress, 100 is Done. Only inferred when the
        # caller sent one and not the other, so setting both explicitly still
        # does exactly what was asked.
        if 'progress' in data and 'status' not in data:
            try:
                pct = max(0, min(100, int(data.get('progress'))))
                data['status'] = ('done' if pct == 100
                                  else ('todo' if pct == 0 else 'in_progress'))
            except (TypeError, ValueError):
                pass                      # a bad number is the serializer's to refuse
        elif data.get('status') == 'done' and 'progress' not in data:
            data['progress'] = 100

        if is_webinar_team_task:
            # A reopened task must no longer carry its prior completion time.
            if data.get('status') and data['status'] != 'done':
                task.completed_at = None
            if data.get('status') == 'done':
                data['progress'] = 100
            elif data.get('status') == 'todo':
                data['progress'] = 0
            elif data.get('status') in ('in_progress', 'review') and (
                    'progress' not in data or str(data['progress']) in ('0', '100')):
                data['progress'] = 1

        if data.get('status') == 'done' and not task.completed_at:
            task.completed_at = timezone.now()
            task.save()
        # Moving the stage and nothing else is a normal thing to do from the
        # tracker, and there is no task field to save for it. Apply it and
        # return, rather than handing the serializer an empty payload.
        if content_status and not data:
            from content_app import services as content_services
            content_services.set_stage_from_task(task, content_status, request.user)
            task.refresh_from_db()
            return Response(TaskSerializer(task).data)

        ser = TaskSerializer(task, data=data, partial=True)
        if ser.is_valid():
            ser.save()

            # A task made from a content item carries that piece of work, so
            # finishing it here has to move the piece on the calendar too —
            # otherwise somebody marks their work done in My Work and the board
            # still shows it as outstanding.
            #
            # content_app.services.sync_from_task has always existed for this
            # and was never called by anything, so the link only ever ran one
            # way. It is deliberately conservative: only 'review' and 'done'
            # move the item, and a piece is Published only once EVERY assignee
            # is finished.
            #
            # Wrapped, because a calendar that cannot be updated must not cost
            # somebody the task update they just made.
            try:
                task.refresh_from_db()
                from content_app import services as content_services
                content_services.sync_from_task(task, request.user)
                # The status was only ever half of it. What somebody writes in
                # 'What you did' — usually the link to the draft they just
                # finished — was staying on the task, so the calendar showed an
                # untouched card for work that was done. Only when this request
                # actually carried a note, so re-saving a task for some other
                # reason does not repost the last one.
                if 'completion_note' in data:
                    content_services.sync_progress_from_task(
                        task, request.user, note=data.get('completion_note'))
                # Applied last, and deliberately after sync_from_task: an exact
                # stage chosen by a person beats a stage guessed from the five
                # blunt task states, so it must not be overwritten by the guess.
                if content_status:
                    content_services.set_stage_from_task(
                        task, content_status, request.user)
            except Exception as exc:  # noqa: BLE001
                import logging
                logging.getLogger(__name__).warning(
                    'content calendar sync failed for task %s: %s', task.id, exc)

            return Response(ser.data)
        return Response(ser.errors, status=400)

    def delete(self, request, pk):
        try:
            task = Task.objects.get(pk=pk)
        except Task.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        from webinar_app.models import WebinarTaskAssignment
        if WebinarTaskAssignment.objects.filter(task_id=pk).exists():
            return Response({'error': 'Remove this assignment in the Webinar Task Tracker.'}, status=403)
        # Members can't delete tasks; leads only their own team's; org-wide any.
        scope, me = access.get_access_scope(request.user)
        if scope == 'self':
            return Response({'error': 'You are not allowed to delete tasks.'}, status=403)
        if scope == 'team' and me is not None and not _task_in_lead_scope(task, me):
            return Response({'error': "You can only delete your own team's tasks."}, status=403)
        task.delete()
        return Response(status=204)


# ── Onboarding — public views ─────────────────────────────────────────────────

class OnboardingPublicInfoView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, token):
        try:
            sub = OnboardingSubmission.objects.get(token=token)
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Invalid or expired link.'}, status=404)
        return Response({
            'candidate_name': sub.candidate_name, 'role_offered': sub.role_offered,
            'status': sub.status, 'has_aadhaar': sub.has_aadhaar,
            'has_college_id': sub.has_college_id, 'has_photo': sub.has_photo,
            'emergency_name': sub.emergency_name, 'emergency_phone': sub.emergency_phone,
            'emergency_relation': sub.emergency_relation, 'submitted_at': sub.submitted_at,
            'date_of_birth': sub.date_of_birth if sub.status in (
                OnboardingSubmission.STATUS_PENDING, OnboardingSubmission.STATUS_SUBMITTED,
            ) else None,
        })


# Onboarding uploads come from a public link, so the limits live server-side.
# 5 MB covers a phone photo or a scanned document; anything larger is a mistake
# or an attempt to fill the bucket.
_ONBOARDING_MAX_BYTES = 5 * 1024 * 1024
_ONBOARDING_ALLOWED_EXT = {'pdf', 'jpg', 'jpeg', 'png', 'webp', 'heic', 'heif', 'bmp'}

# How an ID IMAGE is stored once accepted. The 5 MB above is what someone may
# send; this is what we keep, and the two are deliberately different — nobody
# should be told their Aadhaar photo is too big when we can simply store it
# properly.
#
# 1600px on the longest side, and a 600 KB ceiling that in practice is never
# reached (the largest real ID lands at 48 KB). Chosen by measuring the stored
# documents rather than by taste: at 1600px a 2522px Aadhaar keeps 97.8% of its
# text-edge sharpness, and most IDs arrive smaller than this and are not
# resized at all.
_ID_MAX_DIM = 1600
_ID_TARGET_BYTES = 600 * 1024
_DOC_LABELS = {'aadhaar': 'Aadhaar card', 'college_id': 'College ID', 'photo': 'Profile photo'}

# A profile photo has no business being a PDF, and it is re-encoded to WebP
# anyway, so it is held to a tighter limit and image types only. ID documents
# may legitimately be a multi-page scan.
_DOC_RULES = {
    'photo': {'max_bytes': 3 * 1024 * 1024, 'ext': {'jpg', 'jpeg', 'png', 'webp', 'heic', 'heif', 'bmp'}},
    'aadhaar': {'max_bytes': _ONBOARDING_MAX_BYTES, 'ext': _ONBOARDING_ALLOWED_EXT},
    'college_id': {'max_bytes': _ONBOARDING_MAX_BYTES, 'ext': _ONBOARDING_ALLOWED_EXT},
}


class OnboardingPublicUploadView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request, token):
        try:
            sub = OnboardingSubmission.objects.get(token=token)
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Invalid or expired link.'}, status=404)
        if sub.status == 'verified':
            return Response({'error': 'Documents already verified by HR.'}, status=400)

        birth_date = None
        if 'date_of_birth' in request.data:
            if sub.status not in (OnboardingSubmission.STATUS_PENDING, OnboardingSubmission.STATUS_SUBMITTED):
                return Response({'error': 'Date of birth cannot be changed after review.'}, status=400)
            try:
                birth_date = parse_birth_date(request.data['date_of_birth'])
            except ValueError as exc:
                return Response({'error': str(exc)}, status=400)

        r2 = None
        updated = False
        if birth_date is not None and birth_date != sub.date_of_birth:
            sub.date_of_birth = birth_date
            updated = True
        for field_name, r2_name, flag_attr, key_attr in [
            ('aadhaar',    'aadhaar',    'has_aadhaar',    'aadhaar_key'),
            ('college_id', 'college_id', 'has_college_id', 'college_id_key'),
            ('photo',      'photo',      'has_photo',      'photo_key'),
        ]:
            file_obj = request.FILES.get(field_name)
            if file_obj:
                # This endpoint is public (anyone with the link), so it must
                # refuse oversized uploads rather than trust the browser: a
                # phone photo is ~2-5 MB and a scanned PDF rarely exceeds 5 MB.
                rules = _DOC_RULES.get(field_name, {
                    'max_bytes': _ONBOARDING_MAX_BYTES, 'ext': _ONBOARDING_ALLOWED_EXT})
                label = _DOC_LABELS.get(field_name, field_name)
                if file_obj.size and file_obj.size > rules['max_bytes']:
                    return Response({
                        'error': f'{label} is {file_obj.size / 1024 / 1024:.1f} MB. The limit is '
                                 f'{rules["max_bytes"] // (1024 * 1024)} MB.',
                    }, status=400)
                ext = file_obj.name.rsplit('.', 1)[-1].lower() if '.' in file_obj.name else 'bin'
                if ext not in rules['ext']:
                    allowed = 'an image (JPG, PNG, WebP, HEIC)' if field_name == 'photo' \
                        else 'a PDF or an image (JPG, PNG, WebP, HEIC)'
                    return Response({
                        'error': f'{label}: .{ext} files are not accepted. Upload {allowed}.',
                    }, status=400)
                content_type = file_obj.content_type or 'application/octet-stream'
                # Any IMAGE is re-encoded to WebP; a PDF is stored as sent.
                #
                # Only the photo used to be compressed, so an ID photographed
                # on a phone was kept exactly as the camera produced it — the
                # largest on record was a 1.2 MB Aadhaar, against 54 KB for a
                # profile photo of the same person. Measured across the real
                # documents, converting them saves 86%.
                #
                # 1600px is a deliberate floor, not a guess: an Aadhaar number
                # has to stay readable months later. Checked against the
                # largest stored ID (2522px), a 1600px WebP keeps 97.8% of the
                # text-edge sharpness of the original at 48 KB instead of
                # 1265 KB. Most IDs arrive under 1600px anyway, so for them
                # nothing is resized at all and the saving is WebP's alone.
                #
                # A scanned PDF is left untouched: it is often the more legible
                # copy, and rasterising it would lose the text layer.
                data = file_obj
                if content_type.startswith('image/'):
                    try:
                        from tiesverse_app.media_views import to_webp
                        file_obj.seek(0)
                        data = to_webp(file_obj, max_dim=_ID_MAX_DIM,
                                       target_bytes=_ID_TARGET_BYTES).read()
                        content_type, ext = 'image/webp', 'webp'
                    except Exception:  # noqa: BLE001 — fall back to the original
                        file_obj.seek(0)
                        data = file_obj
                if r2 is None:
                    r2 = R2Storage()
                r2_key = f"onboarding/{token[:16]}/{r2_name}.{ext}"
                r2.put_object(r2_key, data, content_type)
                setattr(sub, key_attr, r2_key)
                setattr(sub, flag_attr, True)
                updated = True
        for field, attr in [
            ('emergency_name', 'emergency_name'),
            ('emergency_phone', 'emergency_phone'),
            ('emergency_relation', 'emergency_relation'),
        ]:
            val = request.data.get(field, '').strip()
            if val:
                setattr(sub, attr, val)
                updated = True
        if updated:
            if sub.has_aadhaar or sub.has_college_id or sub.has_photo:
                sub.status = OnboardingSubmission.STATUS_SUBMITTED
                if not sub.submitted_at:
                    sub.submitted_at = timezone.now()
            sub.save()
        return Response({
            'status': sub.status, 'has_aadhaar': sub.has_aadhaar,
            'has_college_id': sub.has_college_id, 'has_photo': sub.has_photo,
        })


# ── Other existing views ──────────────────────────────────────────────────────

class CandidateListView(APIView):
    permission_classes = [IsAuthenticated, career_access.CareerPortalPermission]
    career_model_name = 'enrollment'

    def get(self, request):
        try:
            provider = CloudflareD1Provider()
            candidates = provider.get_candidates()
            return Response({'status': 'success', 'data': candidates})
        except ProviderError as e:
            return Response({'status': 'error', 'message': str(e)}, status=500)


class CandidateDetailView(APIView):
    permission_classes = [IsAuthenticated, career_access.CareerPortalPermission]
    career_model_name = 'enrollment'

    def put(self, request, pk):
        try:
            provider = CloudflareD1Provider()
            result = provider.update_candidate(pk, request.data)
            return Response(result)
        except ProviderError as e:
            return Response({'status': 'error', 'message': str(e)}, status=500)


def _form_gates_denied(request, write=False):
    """Form Gates: HR (Django onboarding perms) or a Career Portal capability."""
    u = request.user
    if getattr(u, 'is_superuser', False):
        return None
    if write:
        ok = u.has_perm('career_app.change_onboardingsubmission') or career_access.career_can(u, 'manage_form_gates')
    else:
        ok = u.has_perm('career_app.view_onboardingsubmission') or career_access.career_can(u, 'view')
    return None if ok else Response({'error': 'You do not have access to Form Gates.'}, status=403)


class FormGateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        denied = _form_gates_denied(request)
        if denied:
            return denied
        try:
            provider = CloudflareD1Provider()
            return Response({
                'status': 'success',
                'gates': provider.read_form_gates(),
                'openings': provider.read_openings(),
                'departments': provider.all_departments(),
                'custom_departments': provider.read_departments(),
            })
        except ProviderError as e:
            return Response({'status': 'error', 'message': str(e)}, status=500)

    def post(self, request):
        """Toggle gates, or create / edit / delete a custom opening.

        One endpoint rather than four: the screen already holds an admin
        session for it, and an opening and its gate are always saved together.
        """
        action = str(request.data.get('action') or '').strip().lower()
        try:
            provider = CloudflareD1Provider()

            if action in ('create_opening', 'update_opening'):
                # Creating or renaming an opening changes what the public
                # careers form offers, so it is held to the same bar as
                # editing a member record.
                denied = _perm_denied(request, 'add_onboardingsubmission')
                if denied:
                    return denied
                result = provider.save_opening(
                    request.data, creating=(action == 'create_opening'))
                status = 200 if result.get('status') == 'success' else 400
                return Response(result, status=status)

            if action == 'create_department':
                denied = _perm_denied(request, 'add_onboardingsubmission')
                if denied:
                    return denied
                result = provider.create_department(request.data)
                return Response(result, status=200 if result.get('status') == 'success' else 400)

            if action == 'delete_department':
                denied = _perm_denied(request, 'add_onboardingsubmission')
                if denied:
                    return denied
                result = provider.delete_department(request.data.get('name'))
                return Response(result, status=200 if result.get('status') == 'success' else 400)

            if action == 'delete_opening':
                denied = _perm_denied(request, 'add_onboardingsubmission')
                if denied:
                    return denied
                result = provider.delete_opening(request.data.get('key'))
                status = 200 if result.get('status') == 'success' else 400
                return Response(result, status=status)

            denied = _form_gates_denied(request, write=True)
            if denied:
                return denied
            result = provider.write_form_gates(request.data.get('gates', {}))
            return Response(result)
        except ProviderError as e:
            return Response({'status': 'error', 'message': str(e)}, status=500)


class SendOfferLetterView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        denied = _perm_denied(request, 'add_onboardingsubmission')   # HR/Admin only
        if denied:
            return denied
        import base64
        from config.email_templates import get_template, render_tokens, resolve_from
        from config.email_utils import send_email

        email = (request.data.get('email') or '').strip()
        name = request.data.get('name') or 'Candidate'
        pdf_base64 = request.data.get('pdf_base64') or ''

        # Log to audit if submission_id provided
        submission_id = request.data.get('submission_id')
        if submission_id:
            try:
                sub = OnboardingSubmission.objects.get(pk=submission_id)
                DocumentAuditLog.objects.create(
                    submission=sub,
                    doc_type=DocumentAuditLog.DOC_OFFER_LETTER,
                    action=DocumentAuditLog.ACTION_ISSUED,
                    performed_by_name=_actor_name(request.user),
                    performed_by_user=request.user,
                    note='Offer letter emailed to candidate',
                )
            except OnboardingSubmission.DoesNotExist:
                pass

        if not email:
            return Response({'status': 'error', 'message': 'Recipient email is required.'}, status=400)

        # The mail template drives sender/subject/body. Default to the managed
        # 'offer_letter' template, but allow a chosen one (template_key) like the
        # HR certificate flow.
        template_key = request.data.get('template_key') or 'offer_letter'
        tpl = get_template(template_key) or get_template('offer_letter')
        today = timezone.now().strftime('%d %B %Y')
        ctx = {
            'name': name,
            'role': request.data.get('role') or 'Tiesverse',
            'department': request.data.get('department') or 'N/A',
            'status': request.data.get('status') or 'Selected',
            'effective_date': request.data.get('effective_date') or today,
            'document': 'Offer Letter',
            'certificate_id': '',
        }
        # Sender-filled email variables override auto-values (blank ignored).
        for k, v in (request.data.get('email_values') or {}).items():
            if str(v).strip() != '':
                ctx[str(k)] = v

        attachments = None
        cert_id = ''
        # A certificate config → generate the offer-letter PDF the reliable way
        # (stamp real values + auto-generate the certificate ID + verify QR), just
        # like the HR page. Candidates have no member id, so we key by email/name.
        cert_cfg = request.data.get('certificate') or None
        if cert_cfg and cert_cfg.get('template_id'):
            from accounts_app.campaign_jobs import (generate_single_certificate,
                                                    preflight_certificate_values)
            blank = preflight_certificate_values(
                cert_cfg.get('template_id'), cert_cfg.get('values') or {},
                id_var=cert_cfg.get('id_var') or None)
            if blank:
                return Response({'status': 'error', 'message': blank}, status=400)
            pdf_bytes, cert_id, gen_err = generate_single_certificate(
                cert_cfg.get('template_id'),
                cert_cfg.get('values') or {},
                id_var=cert_cfg.get('id_var') or None,
            )
            if pdf_bytes is None:
                return Response({'status': 'error', 'message': gen_err or 'Certificate generation failed.'}, status=502)
            attachments = [(f'Offer Letter - {name}.pdf', pdf_bytes, 'pdf')]
        elif pdf_base64:
            # Fallback: a manually-built/uploaded PDF (the old jsPDF path). Already
            # rendered, so we only compress it toward the size cap before attaching.
            try:
                from django.conf import settings as dj_settings
                from accounts_app.campaign_jobs import compress_pdf
                _raw = compress_pdf(base64.b64decode(pdf_base64),
                                    target_kb=int(getattr(dj_settings, 'CERT_MAX_KB', 500)))
            except Exception:  # noqa: BLE001
                _raw = base64.b64decode(pdf_base64)
            attachments = [('Offer-Letter.pdf', _raw, 'pdf')]

        # Every offer letter MUST carry a verifiable certificate ID. The plain
        # jsPDF path produces none, so reject it and ask for a certificate template.
        if not cert_id:
            return Response({
                'status': 'error',
                'message': 'This offer letter has no certificate ID. Choose a '
                           'certificate template (which auto-generates the ID) '
                           'before sending, so it can be verified.',
                'code': 'missing_cert_id',
            }, status=400)

        ctx['certificate_id'] = cert_id
        subject = request.data.get('subject') or render_tokens(tpl.subject, ctx)
        body_html = render_tokens(tpl.body_html, ctx)

        if not tpl.is_enabled:
            print(f"[OFFER EMAIL STUB] would send to {email}")
            return Response({
                'status': 'stubbed',
                'message': f"The mail template is disabled — nothing sent to {email}.",
            })

        try:
            _sz = sum(len(a[1]) for a in (attachments or []))
            _path = 'generate' if (cert_cfg and cert_cfg.get('template_id')) else ('upload' if pdf_base64 else 'none')
            print(f"[OFFER SEND] to={email} path={_path} attach={_sz/1024:.1f}KB", flush=True)
        except Exception:  # noqa: BLE001
            pass
        res = send_email(
            email, subject, body_html,
            from_email=resolve_from(tpl), attachments=attachments, enabled=True,
            detailed=True, career_related=True,
        )
        ok = res.get('ok')
        if not ok:
            # Surface the real SES reason (e.g. unverified sender) as a clean 400 —
            # NOT a 502 (which Cloudflare replaces with its own error page).
            reason = (res.get('error') or 'The email could not be sent.')
            msg = 'The email could not be sent.'
            if 'not verified' in reason.lower() or 'MessageRejected' in reason:
                msg = ('The sender address is not verified in AWS SES, so the email '
                       'was rejected. Verify the sender domain/address in SES, or pick '
                       'an email template whose sender is already verified.')
            return Response({'status': 'error', 'message': msg, 'detail': reason[:300]}, status=400)
        # Record the offer letter so it verifies (name, position, ID, QR target).
        if cert_id:
            # Find/attach the member this offer belongs to, so it shows in the HR
            # Certificates matrix (offer_letter column) with its ID.
            member = None
            try:
                if submission_id:
                    member = OnboardingSubmission.objects.filter(pk=submission_id).first()
                if not member and email:
                    member = OnboardingSubmission.objects.filter(candidate_email__iexact=email).order_by('-id').first()
            except Exception:  # noqa: BLE001
                member = None
            try:
                from config.certificate_workflow import record_certificate
                # avatar for the verify page, if the member has a linked profile
                avatar = ''
                if member and hasattr(member, 'account') and member.account and member.account.user_id:
                    from accounts_app.models import UserProfile
                    pr = UserProfile.objects.filter(user_id=member.account.user_id).first()
                    avatar = (pr.avatar_url if pr else '') or ''
                record_certificate(
                    cert_id, name, 'Offer Letter',
                    source_type='hr', source_ref=str(member.id if member else (submission_id or '')),
                    person_email=email,
                    position=request.data.get('role') or '',
                    extra={'doc_type': 'Offer Letter', 'avatar_url': avatar},
                )
                print(f"[CERT RECORDED] {cert_id} (Offer Letter) for {email}", flush=True)
            except Exception as exc:  # noqa: BLE001
                # Never block the send; nightly reconcile backfills from the member ID.
                print(f"[CERT RECORD FAILED] {cert_id}: {exc!r}", flush=True)
            # Store the ID on the member so the HR Certificates matrix ticks it.
            if member:
                try:
                    member.set_certificate_id('offer_letter', cert_id)
                except Exception:  # noqa: BLE001
                    pass
        return Response({'status': 'sent', 'message': f'Offer letter sent to {email}.',
                         'certificate_id': cert_id})


class ResumeDownloadView(APIView):
    permission_classes = [IsAuthenticated, career_access.CareerPortalPermission]
    career_model_name = 'enrollment'

    def get(self, request, pk):
        if not career_access.allowed(request.user, 'change_enrollment'):
            return Response({'error': 'Only application managers may download resumes.'}, status=403)
        try:
            provider = CloudflareD1Provider()
            result = provider.get_resume(pk)
            if result.get('status') == 'error':
                raise Http404(result.get('message'))
            from io import BytesIO
            import re
            from django.http import FileResponse
            content = result.get('content')
            if not isinstance(content, bytes):
                raise Http404('Resume not found')
            filename = re.split(r'[\\/]', str(result.get('resume_name') or 'resume.pdf'))[-1]
            filename = re.sub(r'[\x00-\x1f\x7f]', '', filename) or 'resume.pdf'
            response = FileResponse(BytesIO(content), as_attachment=True, filename=filename,
                                    content_type='application/octet-stream')
            response['X-Content-Type-Options'] = 'nosniff'
            response['Cache-Control'] = 'private, no-store'
            return response
        except ProviderError:
            return HttpResponse('Resume storage is temporarily unavailable.', status=503)


# ── Advisory oversight + weekly team-lead updates ─────────────────────────────

def _is_advisory(user):
    """True for Advisory members, superusers, and the Admins group."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser or user.groups.filter(name__in=['Advisory', 'Admins']).exists():
        return True
    m = access.get_member_for_user(user)
    return bool(m and (m.portal_role or '') in ('advisory', 'admin'))


def _is_developer(user):
    """True for the developer account(s) + superusers (see DEVELOPER_EMAILS)."""
    from config.tech_stats import is_developer
    return is_developer(user)


def _webinar_caps(user, portal_kind='webinar'):
    """What this user may do in the webinar portal.

    Imported inside the function: webinar_app imports from career_app, so a
    module-level import here would close the circle and neither app would load.
    Failing soft is deliberate — the webinar portal not answering must never
    take down /me, which every screen in the panel depends on.
    """
    try:
        from webinar_app.webinar_access import member_capabilities
        return member_capabilities(user, portal_kind) or set()
    except Exception:  # noqa: BLE001
        return set()


def _webinar_can_grant(user, portal_kind='webinar'):
    try:
        from webinar_app.webinar_access import can_grant
        return can_grant(user, portal_kind)
    except Exception:  # noqa: BLE001
        return False


class AdvisoryTaskOversightView(APIView):
    """Advisory-only: every completed task with its team lead + completer + detail."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _is_advisory(request.user):
            return Response({'detail': 'Advisory access only.'}, status=status.HTTP_403_FORBIDDEN)
        tasks = Task.objects.filter(status='done').select_related('assigned_by', 'assigned_to')[:500]
        data = [{
            'id': t.id,
            'title': t.title,
            'description': t.description,
            'team_lead': (t.assigned_by.candidate_name if t.assigned_by_id else ''),
            'completer': (t.assigned_to.candidate_name if t.assigned_to_id else (t.assigned_to_department or '')),
            'department': ((t.assigned_to.assigned_departments if t.assigned_to_id else None)
                           or ([t.assigned_to_department] if t.assigned_to_department else [])),
            'priority': t.priority,
            'completed_at': t.completed_at,
            'completion_note': t.completion_note,
        } for t in tasks]
        return Response({'tasks': data})


class AdvisoryDailyUpdatesView(APIView):
    """Advisory-only: daily check-out work reports across the org."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _is_advisory(request.user):
            return Response({'detail': 'Advisory access only.'}, status=status.HTTP_403_FORBIDDEN)
        qs = AttendanceRecord.objects.exclude(work_report='').select_related('member').order_by('-date')[:500]
        data = [{
            'id': r.id,
            'member': (r.member.candidate_name if r.member_id else ''),
            'department': (r.member.assigned_departments if r.member_id else []),
            'date': r.date,
            'work_report': r.work_report,
            'check_out': r.check_out,
        } for r in qs]
        return Response({'updates': data})


def _hours_for_members(member_ids, start, end):
    """Total worked hours per member id in [start, end] inclusive, from WorkSessions.
    Returns {member_id: hours(float, 1dp)}. Members with no sessions are absent."""
    ids = list(member_ids or [])
    if not ids or not start or not end:
        return {}
    mins = {}
    for s in WorkSession.objects.filter(member_id__in=ids, date__gte=start, date__lte=end):
        mins[s.member_id] = mins.get(s.member_id, 0) + s.duration_minutes
    return {mid: round(m / 60, 1) for mid, m in mins.items()}


class WeeklyUpdateView(APIView):
    """Team leads submit weekly updates (POST); Advisory sees all, a lead sees their own (GET).

    Each update also carries the lead's hours that week, the team members' hours
    (names + hours only — never their work details), and any Advisory comments.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        member = access.get_member_for_user(request.user)
        if _is_advisory(request.user):
            qs = WeeklyUpdate.objects.select_related('team_lead').prefetch_related('comments').all()[:500]
        elif member:
            qs = (WeeklyUpdate.objects.filter(team_lead=member)
                  .select_related('team_lead').prefetch_related('comments')[:500])
        else:
            qs = WeeklyUpdate.objects.none()

        # Precompute verified members once — used to build each lead's team roster.
        verified = list(OnboardingSubmission.objects.filter(status='verified'))

        data = []
        for w in qs:
            lead = w.team_lead if w.team_lead_id else None
            # The reported week runs Mon–Sun ending on week_ending (a Sunday).
            monday = (w.week_ending - datetime.timedelta(days=6)) if w.week_ending else None

            # Team = verified members sharing a department the lead leads (+ the lead).
            team_ids = set()
            if lead:
                led = access.led_department_names(lead)
                if led:
                    for m in verified:
                        if any(d in (m.assigned_departments or []) for d in led):
                            team_ids.add(m.id)
                team_ids.add(lead.id)

            hours_map = _hours_for_members(team_ids, monday, w.week_ending)
            lead_hours = hours_map.get(lead.id, 0.0) if lead else 0.0

            team_rows = []
            for m in verified:
                if m.id in team_ids and not (lead and m.id == lead.id):
                    team_rows.append({'name': m.candidate_name, 'hours': hours_map.get(m.id, 0.0)})
            team_rows.sort(key=lambda r: (r['name'] or '').lower())

            comments = [{
                'id': c.id,
                'author': c.author_name or (c.author_user.get_username() if c.author_user_id else 'Advisory'),
                'text': c.text,
                'created_at': c.created_at,
            } for c in w.comments.all()]

            data.append({
                'id': w.id,
                'team_lead': (lead.candidate_name if lead else ''),
                'department': (lead.assigned_departments if lead else []),
                'week_ending': w.week_ending,
                'summary': w.summary,
                'wins': w.wins,
                'blockers': w.blockers,
                'created_at': w.created_at,
                'lead_hours': lead_hours,
                'team': team_rows,
                'comments': comments,
            })
        return Response({'updates': data})

    def post(self, request):
        member = access.get_member_for_user(request.user)
        if not member:
            return Response({'detail': 'No member profile linked to your account.'},
                            status=status.HTTP_403_FORBIDDEN)
        if not (access.is_lead(member) or _is_advisory(request.user)):
            return Response({'detail': 'Only team leads submit weekly updates.'},
                            status=status.HTTP_403_FORBIDDEN)
        d = request.data
        if not (d.get('week_ending') and d.get('summary')):
            return Response({'detail': 'week_ending and summary are required.'},
                            status=status.HTTP_400_BAD_REQUEST)
        w = WeeklyUpdate.objects.create(
            team_lead=member,
            week_ending=d['week_ending'],
            summary=d['summary'],
            wins=d.get('wins', ''),
            blockers=d.get('blockers', ''),
            submitted_by_user=request.user if request.user.is_authenticated else None,
        )
        return Response({'id': w.id, 'status': 'submitted'}, status=status.HTTP_201_CREATED)


class WeeklyUpdateCommentView(APIView):
    """Advisory posts feedback on a team lead's weekly update (POST)."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _is_advisory(request.user):
            return Response({'detail': 'Only Advisory can comment on weekly updates.'},
                            status=status.HTTP_403_FORBIDDEN)
        w = WeeklyUpdate.objects.filter(pk=pk).first()
        if not w:
            return Response({'detail': 'Weekly update not found.'}, status=status.HTTP_404_NOT_FOUND)
        text = (request.data.get('text') or '').strip()
        if not text:
            return Response({'detail': 'Comment text is required.'}, status=status.HTTP_400_BAD_REQUEST)
        member = access.get_member_for_user(request.user)
        author_name = (member.candidate_name if member else '') or request.user.get_username() or 'Advisory'
        c = WeeklyUpdateComment.objects.create(
            update=w,
            author_user=request.user if request.user.is_authenticated else None,
            author_name=author_name,
            text=text,
        )
        return Response({
            'id': c.id, 'author': c.author_name, 'text': c.text, 'created_at': c.created_at,
        }, status=status.HTTP_201_CREATED)


# ── Self-service signup: hashed link -> OTP -> HR approval ────────────────────

def _signup_hash_ok(link_hash):
    from django.conf import settings as dj
    expected = getattr(dj, 'SIGNUP_LINK_HASH', '') or ''
    return bool(expected) and str(link_hash or '') == expected


def _send_otp_email(email, name, otp):
    from django.conf import settings as dj
    key_id = getattr(dj, 'AWS_SES_ACCESS_KEY_ID', '')
    secret = getattr(dj, 'AWS_SES_SECRET_ACCESS_KEY', '')
    region = getattr(dj, 'AWS_SES_REGION', 'ap-south-1')
    from_email = getattr(dj, 'SES_CAREERS_FROM_EMAIL', 'noreply-career@mail.tiesverse.com')
    if not all([key_id, secret, from_email]):
        return False
    try:
        import boto3
        ses = boto3.client('ses', region_name=region, aws_access_key_id=key_id, aws_secret_access_key=secret)
        html = (
            '<div style="font-family:sans-serif;max-width:520px;margin:0 auto;color:#1a1a1a">'
            '<div style="background:#FE7A00;padding:20px 28px"><span style="color:#fff;font-size:20px;font-weight:700">.tiesverse</span></div>'
            '<div style="padding:28px"><h2 style="margin:0 0 12px">Verify your email</h2>'
            f'<p style="margin:0 0 8px">Hi {name or "there"}, use this code to verify your Tiesverse signup:</p>'
            f'<div style="font-size:34px;font-weight:800;letter-spacing:8px;color:#FE7A00;margin:16px 0">{otp}</div>'
            '<p style="margin:0;color:#666;font-size:13px">This code expires in 15 minutes. If you did not request it, ignore this email.</p>'
            '</div></div>'
        )
        ses.send_email(
            Source=from_email, Destination={'ToAddresses': [email]},
            Message={'Subject': {'Data': 'Your Tiesverse verification code'},
                     'Body': {'Html': {'Data': html}, 'Text': {'Data': f'Your Tiesverse code: {otp} (expires in 15 minutes).'}}},
        )
        return True
    except Exception as exc:  # noqa: BLE001
        print(f'[SIGNUP OTP] SES error: {exc}')
        return False


class PublicSignupView(APIView):
    """Public: with the shared hashed link, submit name/email/photo -> emails an OTP."""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'signup'

    def post(self, request, link_hash):
        if not _signup_hash_ok(link_hash):
            return Response({'error': 'Invalid or expired signup link.'}, status=403)
        from config.turnstile import verify_turnstile
        if not verify_turnstile(request, request.data.get('cf_turnstile_token') or ''):
            return Response({'error': 'Human verification failed. Please try again.'}, status=403)
        name = (request.data.get('name') or '').strip()
        email = (request.data.get('email') or '').strip().lower()
        try:
            birth_date = parse_birth_date(request.data.get('date_of_birth'))
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        photo_url = (request.data.get('photo_url') or '').strip()
        # A multipart `photo` file -> convert to WebP (< 820 KB) -> Cloudinary
        photo_file = request.FILES.get('photo')
        if photo_file and photo_file.size and photo_file.size > 25 * 1024 * 1024:
            return Response({'error': 'Photo too large (max 25 MB).'}, status=400)
        if photo_file and not photo_url:
            try:
                from tiesverse_app.media_views import to_webp
                import cloudinary.uploader
                from django.conf import settings as dj
                webp = to_webp(photo_file)
                res = cloudinary.uploader.upload(
                    webp, folder=getattr(dj, 'CLOUDINARY_UPLOAD_FOLDER', 'tiesverse_admin'),
                    resource_type='image', format='webp')
                photo_url = res.get('secure_url') or ''
            except Exception as exc:  # noqa: BLE001
                print(f'[SIGNUP PHOTO] {exc}')
        if not name or not email:
            return Response({'error': 'Name and email are required.'}, status=400)
        if OnboardingSubmission.objects.filter(candidate_email__iexact=email).exists():
            return Response({'error': 'This email is already registered. Please contact HR.'}, status=409)
        import random
        otp = f'{random.randint(0, 999999):06d}'
        defaults = {
                'name': name, 'photo_url': photo_url, 'otp_code': otp,
                'otp_expires_at': timezone.now() + datetime.timedelta(minutes=15),
                'otp_attempts': 0, 'status': SelfSignup.STATUS_OTP,
        }
        if birth_date is not None:
            defaults['date_of_birth'] = birth_date
        signup, _ = SelfSignup.objects.update_or_create(email=email, defaults=defaults)
        _send_otp_email(email, name, otp)
        return Response({'status': 'otp_sent', 'signup_id': signup.id})


class VerifySignupOtpView(APIView):
    """Public: verify the emailed OTP -> signup moves to 'awaiting HR'."""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'otp'

    def post(self, request, link_hash):
        if not _signup_hash_ok(link_hash):
            return Response({'error': 'Invalid link.'}, status=403)
        email = (request.data.get('email') or '').strip().lower()
        otp = (request.data.get('otp') or '').strip()
        signup = SelfSignup.objects.filter(email=email, status=SelfSignup.STATUS_OTP).order_by('-created_at').first()
        if not signup:
            return Response({'error': 'No pending signup for this email.'}, status=404)
        if signup.otp_attempts >= 6:
            return Response({'error': 'Too many attempts. Please sign up again.'}, status=429)
        if not signup.otp_expires_at or timezone.now() > signup.otp_expires_at:
            return Response({'error': 'Code expired. Please sign up again.'}, status=400)
        signup.otp_attempts += 1
        if otp != signup.otp_code:
            signup.save(update_fields=['otp_attempts'])
            return Response({'error': 'Incorrect code.'}, status=400)
        signup.status = SelfSignup.STATUS_VERIFIED
        signup.otp_code = ''
        signup.save(update_fields=['status', 'otp_code', 'otp_attempts'])
        return Response({'status': 'verified'})


class SignupListView(APIView):
    """HR: list self-signups awaiting review (verified + otp_pending), newest first."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        denied = _perm_denied(request, 'add_onboardingsubmission')   # HR/Admin only
        if denied:
            return denied
        qs = SelfSignup.objects.exclude(
            status__in=[SelfSignup.STATUS_APPROVED, SelfSignup.STATUS_REJECTED]
        ).order_by('-created_at')[:500]
        data = [{
            'id': s.id, 'name': s.name, 'email': s.email, 'photo_url': s.photo_url,
            'date_of_birth': s.date_of_birth,
            'status': s.status, 'created_at': s.created_at,
        } for s in qs]
        from django.conf import settings as dj
        base = getattr(dj, 'ADMIN_PORTAL_URL', 'https://admin.tiesverse.com').rstrip('/')
        h = getattr(dj, 'SIGNUP_LINK_HASH', '')
        signup_url = f'{base}/signup/{h}' if h else ''
        return Response({'signups': data, 'signup_url': signup_url})


class ApproveSignupView(APIView):
    """HR: approve a verified signup -> create member record + provision login,
    assigning the role + departments HR chose."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        # Approving provisions a login and assigns a role (incl. possibly admin),
        # so it must be HR/Admin only — never a Team Lead or ordinary member.
        denied = _perm_denied(request, 'add_onboardingsubmission')
        if denied:
            return denied
        try:
            signup = SelfSignup.objects.get(pk=pk)
        except SelfSignup.DoesNotExist:
            return Response({'error': 'Not found.'}, status=404)
        if signup.status == SelfSignup.STATUS_APPROVED:
            return Response({'error': 'Already approved.'}, status=400)
        # One email = one member account. Don't create a second member for an
        # email that already has one.
        if OnboardingSubmission.objects.filter(candidate_email__iexact=signup.email).exists():
            return Response({'error': f'A member with the email {signup.email} already exists.'}, status=409)
        portal_role = (request.data.get('portal_role') or 'intern').strip()
        departments = request.data.get('assigned_departments') or []
        if isinstance(departments, str):
            departments = [d.strip() for d in departments.split(',') if d.strip()]

        sub = OnboardingSubmission.objects.create(
            candidate_id=f'signup-{signup.id}',
            candidate_name=signup.name,
            candidate_email=signup.email,
            date_of_birth=signup.date_of_birth,
            portal_role=portal_role,
            assigned_departments=departments,
            status=OnboardingSubmission.STATUS_VERIFIED,
            token=secrets.token_urlsafe(32),
            has_photo=bool(signup.photo_url),
        )
        _ensure_hr_departments(departments)
        _provision_member_account(sub, request.user)
        # Probation (15 days unless HR typed another number) and, for an
        # intern, the term: the nightly job chases the lead from here on.
        from . import tenure as _tenure
        _tenure.start_tenure(sub, probation_days=request.data.get('probation_days'),
                             internship_days=request.data.get('internship_days'), actor=_actor_name(request.user))
        # Carry the photo they uploaded at signup into their portal avatar.
        if signup.photo_url:
            try:
                from accounts_app.models import UserProfile
                acc = MemberAccount.objects.filter(submission=sub).first()
                if acc and acc.user_id:
                    prof, _ = UserProfile.objects.get_or_create(user_id=acc.user_id)
                    prof.avatar_url = signup.photo_url
                    prof.save(update_fields=['avatar_url'])
            except Exception:  # noqa: BLE001
                pass

        signup.status = SelfSignup.STATUS_APPROVED
        signup.reviewed_by_user = request.user
        signup.reviewed_at = timezone.now()
        signup.save(update_fields=['status', 'reviewed_by_user', 'reviewed_at'])
        return Response({'status': 'approved', 'member_id': sub.id})


class RejectSignupView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        denied = _perm_denied(request, 'add_onboardingsubmission')   # HR/Admin only
        if denied:
            return denied
        try:
            signup = SelfSignup.objects.get(pk=pk)
        except SelfSignup.DoesNotExist:
            return Response({'error': 'Not found.'}, status=404)
        signup.status = SelfSignup.STATUS_REJECTED
        signup.reviewed_by_user = request.user
        signup.reviewed_at = timezone.now()
        signup.save(update_fields=['status', 'reviewed_by_user', 'reviewed_at'])
        return Response({'status': 'rejected'})


class ResendCredentialsView(APIView):
    """HR/admin: (re)send portal login details to provisioned members. Because
    stored passwords are one-way hashed and cannot be read back, this RESETS the
    password to a fresh one and emails it in the new branded format.
    POST {submission_id: N} for one member, or {all: true} for every member."""
    permission_classes = [IsAuthenticated]

    def _allowed(self, user):
        return (
            user.is_superuser
            or user.has_perm('career_app.add_onboardingsubmission')
            or user.has_perm('career_app.change_onboardingsubmission')
            or _is_advisory(user)
        )

    def get(self, request):
        """List the provisioned members eligible to receive login details, so the
        UI can offer a per-person picker. Staff/superusers are omitted (they are
        never reset here). `.user` is fetched lazily (cross-DB), never joined."""
        if not self._allowed(request.user):
            return Response({'error': 'You do not have permission to do this.'}, status=403)
        members = []
        for acc in MemberAccount.objects.select_related('submission').filter(is_active=True):
            user = acc.user
            if user.is_staff or user.is_superuser:
                continue
            sub = acc.submission
            members.append({
                'submission_id': sub.id,
                'name': sub.candidate_name,
                'email': sub.candidate_email or user.email,
                'role': ROLE_LABELS.get(sub.portal_role, (sub.portal_role or 'Member').title()),
            })
        members.sort(key=lambda m: (m['name'] or '').lower())
        return Response({'members': members})

    def post(self, request):
        if not self._allowed(request.user):
            return Response({'error': 'You do not have permission to do this.'}, status=403)

        # NOTE: never select_related('user') — User lives in the `default` DB and
        # MemberAccount in turso_db, so a join would fail. Fetch `.user` lazily.
        if request.data.get('all'):
            accounts = MemberAccount.objects.select_related('submission').filter(is_active=True)
            sent, skipped = 0, 0
            for acc in accounts:
                if _reset_password_and_send(acc):
                    sent += 1
                else:
                    skipped += 1
            return Response({'status': 'ok', 'sent': sent, 'skipped': skipped, 'total': sent + skipped})

        sub_id = request.data.get('submission_id')
        if not sub_id:
            return Response({'error': 'submission_id or all is required.'}, status=400)
        acc = MemberAccount.objects.select_related('submission').filter(submission_id=sub_id).first()
        if not acc:
            return Response({'error': 'No portal account exists for this member yet.'}, status=404)
        username = _reset_password_and_send(acc)
        if not username:
            return Response({'error': 'Skipped (staff/superuser accounts are not reset here).'}, status=400)
        return Response({'status': 'ok', 'sent': 1, 'username': username})


class PolicyViewSet(viewsets.ModelViewSet):
    """Company policies. Everyone (authenticated) can read published policies;
    only org-wide roles (HR / admin / advisory / superuser) can create/edit."""
    serializer_class = PolicySerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ['get', 'post', 'patch', 'put', 'delete', 'head', 'options']

    def _can_manage(self):
        return access.get_access_scope(self.request.user)[0] == 'all'

    def get_queryset(self):
        qs = Policy.objects.all().order_by('order', '-updated_at')
        if not self._can_manage():
            qs = qs.filter(is_published=True)   # members only see published
        return qs

    def _deny_if_reader(self):
        if not self._can_manage():
            return Response({'error': 'Only HR can manage policies.'}, status=403)
        return None

    def create(self, request, *args, **kwargs):
        denied = self._deny_if_reader()
        if denied:
            return denied
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        denied = self._deny_if_reader()
        if denied:
            return denied
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        denied = self._deny_if_reader()
        if denied:
            return denied
        return super().destroy(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(created_by_user=self.request.user)


# ---------------------------------------------------------------------------
# Custom form builder (Google-Forms / Tally style)
# ---------------------------------------------------------------------------
import csv as _csv
import html as _html


def _resolve_confirmation_email(form, request, user):
    """The address a receipt should go to, or '' for none.

    An Email question owns this decision: the builder asks, per email field,
    whether a receipt goes to whatever is typed there (`send_receipt`). A field
    that says no is treated as data collection, not a contact address, so we do
    not mail it. Defaults to True, since an admin who adds an email question and
    says nothing almost always means "reply to this".

    The identity email captured by the form's own settings, and a logged-in
    member's own address, are still honoured first.
    """
    supplied = (request.data.get('submitter_email') or '').strip()
    if supplied:
        return supplied
    if user and getattr(user, 'email', ''):
        return user.email
    answers = request.data.get('answers') or {}
    if isinstance(answers, dict):
        for field in (form.schema or []):
            if field.get('type') != 'email':
                continue
            if field.get('send_receipt') is False:
                continue
            val = answers.get(str(field.get('id')))
            if val:
                return str(val).strip()
    return ''


def _send_form_confirmation(form, to_email, name, answers=None, edit_url=''):
    """Email the submitter a short receipt. Never raises: a mail failure must
    not fail the submission, which is already saved by the time we get here.

    Deliberately no answers. Email is not a private channel, a receipt often
    sits in an inbox for years, and a form can ask for things nobody should
    keep re-reading in plain text. It confirms what was received and when.
    """
    try:
        from config.email_utils import render_email, send_email, verified_sender_domains
    except Exception:  # noqa: BLE001
        return

    settings_json = form.settings or {}
    title = form.title or 'our form'

    # A receipt written for THIS form, in the builder, wins over the generic
    # one below. It is stored on the form (not in the shared template
    # library) because it belongs to the form: delete the form and its
    # wording goes with it, and the library never fills up with one-off
    # copies. Only {{name}} and {{email}} are filled — never the answers,
    # for the reason stated in this function's docstring.
    own = (settings_json.get('receipt_email') or {}) if isinstance(
        settings_json.get('receipt_email'), dict) else {}
    if own.get('enabled') and str(own.get('html') or '').strip():
        try:
            from config.email_templates import render_tokens
            ctx = {
                'name': name or 'there',
                'email': to_email,
                'form_title': title,
                'edit_url': edit_url or '',
                'submitted_at': timezone.localtime(timezone.now()).strftime(
                    '%d %B %Y at %H:%M'),
            }
            subject = render_tokens(
                str(own.get('subject') or '').strip() or f'We received your response - {title}',
                ctx)
            body = render_tokens(str(own['html']), ctx)
            from_addr = None
            chosen = (settings_json.get('from_email') or '').strip()
            if chosen and '@' in chosen and chosen.split('@', 1)[1].lower() in verified_sender_domains():
                from_name = (settings_json.get('from_name') or '').strip()
                from_addr = f'"{from_name}" <{chosen}>' if from_name else chosen
            send_email(to=to_email, subject=subject, html_body=body,
                       from_email=from_addr, enabled=True,
                       career_related=settings_json.get('is_career') is True)
            return
        except Exception:  # noqa: BLE001 — fall through to the built-in receipt
            pass

    # Only honour a custom sender under a domain SES has verified; a typo'd
    # address would otherwise be rejected silently and nobody would know.
    from_addr = None
    chosen = (settings_json.get('from_email') or '').strip()
    if chosen and '@' in chosen and chosen.split('@', 1)[1].lower() in verified_sender_domains():
        from_name = (settings_json.get('from_name') or '').strip()
        from_addr = f'"{from_name}" <{chosen}>' if from_name else chosen

    greeting = f'Thanks, {name}!' if name else 'Thanks for your response'
    when = timezone.localtime(timezone.now()).strftime('%d %B %Y at %H:%M')
    paragraphs = [
        f'We have received your response to <strong>{_html.escape(title)}</strong> on {when}.',
    ]
    thank_you = (settings_json.get('thank_you') or '').strip()
    if thank_you:
        paragraphs.append(_html.escape(str(thank_you)))
    if edit_url:
        paragraphs.append(
            'Need to change something? You can edit your response using the button below '
            'for as long as this form is open.'
        )

    html_body, text_body = render_email(
        heading=greeting,
        paragraphs=paragraphs,
        button_label=('Edit your response' if edit_url else None),
        button_url=(edit_url or None),
        footer_note='If you did not submit this form, you can safely ignore this email.',
        preheader=f'We received your response to {title}',
        career_related=settings_json.get('is_career') is True,
    )
    send_email(
        to=to_email,
        subject=f'We received your response - {title}',
        html_body=html_body,
        text_body=text_body,
        from_email=from_addr,
        career_related=settings_json.get('is_career') is True,
    )


class _PublicFormThrottle(AnonRateThrottle):
    scope = 'public_form'


def _form_edit_url(form, resp):
    """Absolute link that reopens one response, or '' when editing is off."""
    if not resp.edit_token:
        return ''
    from django.conf import settings as dj_settings
    base = (getattr(dj_settings, 'FORMS_BASE_URL', '') or 'https://forms.tiesverse.com').rstrip('/')
    return f'{base}/f/{form.token}/edit/{resp.edit_token}'


def _identity_from_answers(form, answers):
    """(name, email) pulled from the form's own questions.

    A form that asks "Full name" and "Email" as real questions should not also
    need the identity block above it — asking twice is what people notice.
    The first email field wins for the address; for the name, a field whose
    label mentions name, and otherwise the first short text answer.

    Never raises: a response must be saved even if this cannot work anything out.
    """
    name = email = ''
    try:
        if not isinstance(answers, dict):
            return '', ''
        for field in (form.schema or []):
            fid = str(field.get('id') or '')
            val = str(answers.get(fid) or '').strip()
            if not val:
                continue
            ftype = field.get('type')
            label = str(field.get('label') or '').lower()
            if not email and ftype == 'email':
                email = val
            elif not name and ftype in ('short_text', 'text') and 'name' in label:
                name = val
        if not name:
            for field in (form.schema or []):
                if field.get('type') in ('short_text', 'text'):
                    val = str(answers.get(str(field.get('id') or '')) or '').strip()
                    if val:
                        name = val
                        break
    except Exception:  # noqa: BLE001 — never lose a response over this
        return '', ''
    return name, email


def _form_is_open(form):
    """(open, message). Editing follows the form: once it stops accepting, a
    response can no longer be changed, so nobody can rewrite an answer after
    the reviewing has started."""
    settings_json = form.settings or {}
    if not form.is_published:
        return False, 'This form is not available.'
    if settings_json.get('accepting') is False:
        return False, 'This form is no longer accepting responses.'
    close_date = settings_json.get('close_date')
    if close_date:
        try:
            cd = datetime.date.fromisoformat(str(close_date)[:10])
            if timezone.now().date() > cd:
                return False, 'This form is closed.'
        except (ValueError, TypeError):
            pass
    # A cap on total responses. Hiring 6-8 people does not need 900
    # applications, and a form that quietly keeps collecting after you have
    # stopped reading is worse than one that closes itself.
    #
    # Counted at submit rather than tracked on the form, so it cannot drift out
    # of step with reality if responses are deleted.
    try:
        limit = int(settings_json.get('max_responses') or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit > 0 and form.responses.count() >= limit:
        return False, (settings_json.get('limit_message')
                       or 'We have received the maximum number of applications. '
                          'This form is now closed.')
    return True, ''


def _find_editable_response(form_token, edit_token):
    """(response, error). Both tokens must match the same response, so a valid
    token for one form cannot open a response on another."""
    if not edit_token or len(edit_token) < 20:
        return None, 'This link is not valid.'
    resp = FormResponse.objects.filter(edit_token=edit_token).select_related('form').first()
    if resp is None or resp.form.token != form_token:
        return None, 'This link is not valid.'
    ok, msg = _form_is_open(resp.form)
    if not ok:
        return None, msg
    return resp, ''


@api_view(['GET'])
@authentication_classes([])          # see public_form_view: a stale token 401'd this
@permission_classes([AllowAny])
@throttle_classes([_PublicFormThrottle])
def public_form_response_edit(request, token, edit_token):
    """The form plus this person's own answers, for the edit screen."""
    resp, err = _find_editable_response(token, edit_token)
    if err:
        return Response({'error': err}, status=404)
    return Response({
        'form': PublicFormSerializer(resp.form).data,
        'answers': resp.answers or {},
        'submitted_at': resp.submitted_at,
        'edited_at': resp.edited_at,
    })


@api_view(['POST'])
@authentication_classes([])          # see public_form_view: a stale token 401'd this
@permission_classes([AllowAny])
@throttle_classes([_PublicFormThrottle])
def public_form_response_update(request, token, edit_token):
    """Replace this response's answers. Required questions are re-checked, so
    an edit cannot leave a form less complete than the original submission."""
    resp, err = _find_editable_response(token, edit_token)
    if err:
        return Response({'error': err}, status=404)

    answers = request.data.get('answers') or {}
    if not isinstance(answers, dict):
        return Response({'error': 'Invalid answers payload.'}, status=400)

    missing = []
    for field in (resp.form.schema or []):
        if field.get('type') in ('heading', 'section', 'paragraph'):
            continue
        if field.get('required'):
            val = answers.get(str(field.get('id')))
            if val in (None, '', []) or (isinstance(val, list) and not val):
                missing.append(field.get('label') or 'Untitled question')
    if missing:
        return Response({'error': 'Please answer all required questions.', 'missing': missing}, status=400)

    resp.answers = answers
    resp.edited_at = timezone.now()
    resp.edit_count = (resp.edit_count or 0) + 1
    resp.save(update_fields=['answers', 'edited_at', 'edit_count'])
    _sync_sheet_quietly(resp.form)
    return Response({'ok': True, 'edited_at': resp.edited_at,
                     'thank_you': (resp.form.settings or {}).get('thank_you') or ''})


def _sync_form_to_sheet(form):
    """Rewrite the form's linked spreadsheet from the database.

    Columns follow the form's current questions, so a renamed question renames
    its column rather than silently writing under the old one.
    """
    from config import google_sheets

    sheet_id = (form.settings or {}).get('sheet_id')
    if not sheet_id:
        return 0

    fields = [f for f in (form.schema or [])
              if f.get('type') not in ('heading', 'section', 'paragraph')]
    header = (['Submitted at', 'Name', 'Email']
              + [str(f.get('label') or 'Untitled')[:120] for f in fields]
              + ['Source', 'Medium', 'Campaign', 'Edited at'])

    rows = []
    for r in form.responses.all().order_by('submitted_at'):
        answers = r.answers or {}
        row = [
            timezone.localtime(r.submitted_at).strftime('%Y-%m-%d %H:%M') if r.submitted_at else '',
            r.submitter_name or '',
            r.submitter_email or '',
        ]
        for f in fields:
            val = answers.get(str(f.get('id')))
            if isinstance(val, list):
                val = ', '.join(str(v) for v in val)
            elif isinstance(val, dict):
                val = val.get('filename') or val.get('url') or ''
            row.append('' if val is None else str(val))
        row += [
            r.utm_source or '', r.utm_medium or '', r.utm_campaign or '',
            timezone.localtime(r.edited_at).strftime('%Y-%m-%d %H:%M') if r.edited_at else '',
        ]
        rows.append(row)

    google_sheets.write_rows(sheet_id, header, rows)
    return len(rows)


def _sync_sheet_quietly(form):
    """Mirror after a submission. A Sheets outage must never cost a response,
    which is already saved by the time this runs."""
    try:
        if (form.settings or {}).get('sheet_id'):
            _sync_form_to_sheet(form)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Sheet sync failed for form %s: %s', form.id, exc)


def _accept_form_response(request, form, is_public):
    """Shared validation + persistence for both internal and public submissions."""
    settings_json = form.settings or {}

    if not form.is_published:
        return Response({'error': 'This form is not accepting responses.'}, status=400)
    if settings_json.get('accepting') is False:
        return Response({'error': 'This form is no longer accepting responses.'}, status=400)

    close_date = settings_json.get('close_date')
    if close_date:
        try:
            cd = datetime.date.fromisoformat(str(close_date)[:10])
            if timezone.now().date() > cd:
                return Response({'error': 'This form is closed.'}, status=400)
        except (ValueError, TypeError):
            pass

    user = request.user if request.user and request.user.is_authenticated else None
    if settings_json.get('require_login') and not user:
        return Response({'error': 'You must be logged in to submit this form.'}, status=401)

    # One-response-per-person (only enforceable for logged-in submitters).
    if settings_json.get('one_response') and user:
        if FormResponse.objects.filter(form=form, submitted_by_user=user).exists():
            return Response({'error': 'You have already submitted this form.'}, status=409)

    answers = request.data.get('answers') or {}
    if not isinstance(answers, dict):
        return Response({'error': 'Invalid answers payload.'}, status=400)

    # Validate required fields from the schema.
    missing = []
    for field in (form.schema or []):
        if field.get('type') in ('heading', 'section', 'paragraph'):
            continue
        if field.get('required'):
            val = answers.get(str(field.get('id')))
            if val in (None, '', []) or (isinstance(val, list) and not val):
                missing.append(field.get('label') or 'Untitled question')
    if missing:
        return Response({'error': 'Please answer all required questions.', 'missing': missing}, status=400)

    # Name and email are stored on the response itself even when the form asks
    # for them as its OWN questions rather than through the identity block.
    # Without this they would be blank on a form that collects them properly,
    # and every downstream consumer — the responses table, the sheet export,
    # the confirmation receipt, and anything that mails these people later —
    # reads THESE columns, not an answer whose field id it cannot know.
    sub_name = (request.data.get('submitter_name') or '').strip()
    sub_email = (request.data.get('submitter_email') or '').strip()
    if not sub_name or not sub_email:
        guess_name, guess_email = _identity_from_answers(form, answers)
        sub_name = sub_name or guess_name
        sub_email = sub_email or guess_email

    resp = FormResponse.objects.create(
        form=form,
        answers=answers,
        submitted_by_user=user,
        submitter_name=sub_name[:255],
        submitter_email=sub_email[:254],
        # Only mint a token when the form actually allows editing. A response
        # on a form that does not cannot be reopened even if a token leaked,
        # because there is nothing to leak.
        edit_token=(secrets.token_urlsafe(32) if settings_json.get('allow_edit') else ''),
        # Trimmed: these arrive from a query string anyone can edit.
        utm_source=str(request.data.get('utm_source') or '')[:80],
        utm_medium=str(request.data.get('utm_medium') or '')[:80],
        utm_campaign=str(request.data.get('utm_campaign') or '')[:120],
        utm_content=str(request.data.get('utm_content') or '')[:120],
        referrer=str(request.data.get('referrer') or '')[:300],
    )

    # Send the submitter a confirmation receipt (opt-out via settings).
    if settings_json.get('send_confirmation', True):
        to_email = _resolve_confirmation_email(form, request, user)
        if to_email:
            _send_form_confirmation(
                form, to_email, resp.submitter_name,
                edit_url=_form_edit_url(form, resp),
            )

    _sync_sheet_quietly(form)
    return Response({'ok': True, 'id': resp.id,
                     'thank_you': settings_json.get('thank_you') or ''}, status=201)


def _forms_manager(request):
    """Panel-side gate for the forms-portal admin screens: same people who
    manage forms today (org-wide scope)."""
    return access.get_access_scope(request.user)[0] == 'all'


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def panel_portal_access(request):
    """The 'Portal access' screen: who may sign in at forms.tiesverse.com.

    GET  -> every key, with counts.  POST {email, can_create?} -> invite.
    """
    if not _forms_manager(request):
        return Response({'error': 'Only HR / Advisory manage portal access.'}, status=403)
    from .models import Form, FormPortalAccess, FormShare
    if request.method == 'POST':
        email = (request.data.get('email') or '').lower().strip()
        if '@' not in email:
            return Response({'error': 'Give a valid email address.'}, status=400)
        row, _made = FormPortalAccess.objects.update_or_create(
            email=email,
            defaults={'can_create': bool(request.data.get('can_create', True)),
                      'is_active': True,
                      'granted_by_name': request.user.get_full_name() or request.user.username})
    rows = []
    for r in FormPortalAccess.objects.all().order_by('email'):
        rows.append({'id': r.id, 'email': r.email, 'can_create': r.can_create,
                     'is_active': r.is_active, 'granted_by': r.granted_by_name,
                     'created_at': r.created_at,
                     'forms_owned': Form.objects.filter(owner_email__iexact=r.email).count()})
    share_only = (FormShare.objects.exclude(
        email__in=[r['email'] for r in rows]).values_list('email', flat=True).distinct())
    return Response({'keys': rows, 'share_only_emails': sorted(set(share_only))})


@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def panel_portal_access_detail(request, pk):
    """PATCH {can_create?|is_active?} toggles a key; DELETE removes it.
    Either takes effect on the holder's next request (signal-flushed cache)."""
    if not _forms_manager(request):
        return Response({'error': 'Only HR / Advisory manage portal access.'}, status=403)
    from .models import FormPortalAccess
    row = FormPortalAccess.objects.filter(pk=pk).first()
    if not row:
        return Response({'error': 'Not found.'}, status=404)
    if request.method == 'DELETE':
        row.delete()
        return Response({'ok': True})
    for f in ('can_create', 'is_active'):
        if f in request.data:
            setattr(row, f, bool(request.data[f]))
    row.save()
    return Response({'ok': True, 'can_create': row.can_create, 'is_active': row.is_active})


@api_view(['GET', 'POST', 'DELETE'])
@permission_classes([IsAuthenticated])
def panel_form_shares(request, pk):
    """Panel managers hand out single-form keys too (owners do it from the
    portal; this is the admin-side door for the same FormShare rows)."""
    if not _forms_manager(request):
        return Response({'error': 'Only HR / Advisory manage form sharing.'}, status=403)
    from .models import Form, FormShare
    form = Form.objects.filter(pk=pk).first()
    if not form:
        return Response({'error': 'Not found.'}, status=404)
    if request.method == 'POST':
        email = (request.data.get('email') or '').lower().strip()
        if '@' not in email:
            return Response({'error': 'Give a valid email address.'}, status=400)
        FormShare.objects.update_or_create(
            form=form, email=email,
            defaults={'can_edit': bool(request.data.get('can_edit', True)),
                      'created_by_email': (request.user.email or request.user.username)})
    elif request.method == 'DELETE':
        FormShare.objects.filter(
            form=form, email=(request.data.get('email') or '').lower().strip()).delete()
    return Response({'shares': [
        {'email': sh.email, 'can_edit': sh.can_edit, 'added_by': sh.created_by_email}
        for sh in form.portal_shares.all().order_by('email')]})


class FormViewSet(viewsets.ModelViewSet):
    """Custom forms. HR / advisory / admin build & manage them; published forms
    can be filled internally (logged-in) or via a public hashed link."""
    serializer_class = FormSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ['get', 'post', 'patch', 'put', 'delete', 'head', 'options']

    def _can_manage(self):
        return access.get_access_scope(self.request.user)[0] == 'all'

    def get_queryset(self):
        # Count responses in the same query instead of one COUNT(*) per form.
        # Two forms today makes this invisible; at 200 forms it is 200 queries.
        from django.db.models import Count
        return (Form.objects.all()
                .annotate(response_n=Count('responses'))
                .order_by('-updated_at'))

    def _deny_if_reader(self):
        if not self._can_manage():
            return Response({'error': 'Only HR / Advisory can manage forms.'}, status=403)
        return None

    def list(self, request, *args, **kwargs):
        denied = self._deny_if_reader()
        if denied:
            return denied
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        form = self.get_object()
        if self._can_manage():
            return Response(FormSerializer(form).data)
        # A logged-in member filling an internal form: only if published + internal.
        if form.is_published and form.visibility == Form.VIS_INTERNAL:
            return Response(PublicFormSerializer(form).data)
        return Response({'error': 'This form is not available.'}, status=404)

    def create(self, request, *args, **kwargs):
        denied = self._deny_if_reader()
        if denied:
            return denied
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        denied = self._deny_if_reader()
        if denied:
            return denied
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        denied = self._deny_if_reader()
        if denied:
            return denied
        return super().destroy(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(created_by_user=self.request.user)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated])
    def submit(self, request, pk=None):
        """Internal submission by a logged-in member."""
        form = self.get_object()
        if not (form.is_published and form.visibility == Form.VIS_INTERNAL) and not self._can_manage():
            return Response({'error': 'This form is not available.'}, status=404)
        return _accept_form_response(request, form, is_public=False)

    @action(detail=False, methods=['get'])
    def senders(self, request):
        """SES-verified 'from' aliases a form manager can pick for confirmations."""
        if not self._can_manage():
            return Response({'error': 'Only HR / Advisory can manage forms.'}, status=403)
        from config.email_utils import list_ses_senders
        return Response(list_ses_senders())

    @action(detail=True, methods=['get'])
    def responses(self, request, pk=None):
        if not self._can_manage():
            return Response({'error': 'Only HR / Advisory can view responses.'}, status=403)
        form = self.get_object()
        qs = form.responses.all().order_by('-submitted_at')
        # Paginated (Tier 0.3): this used to serialize EVERY response on every
        # visit — the Forms section's one real inefficiency. The full export
        # still exists as the separate CSV endpoint.
        try:
            page = max(1, int(request.query_params.get('page', 1)))
        except (TypeError, ValueError):
            page = 1
        size = 50
        count = qs.count()
        pages = max(1, -(-count // size))
        page = min(page, pages)
        data = FormResponseSerializer(qs[(page - 1) * size: page * size], many=True).data
        return Response({'form': FormSerializer(form).data, 'responses': data,
                         'count': count, 'page': page, 'pages': pages, 'page_size': size})

    @action(detail=True, methods=['get'])
    def summary(self, request, pk=None):
        """Google-Forms-style per-question summary (Tier 0.2); the engine
        lives in form_summary.py and is shared with the form-portal."""
        if not self._can_manage():
            return Response({'error': 'Only HR / Advisory can view responses.'}, status=403)
        from .form_summary import build_form_summary
        return Response(build_form_summary(self.get_object()))

    # ── Google Sheets mirror ──────────────────────────────────────────
    @action(detail=True, methods=['post'], url_path='sheet-connect')
    def sheet_connect(self, request, pk=None):
        """Attach a spreadsheet to this form: create a new one, or adopt an
        existing one from its link. Writes the responses so far immediately, so
        the sheet is useful the moment it appears rather than after the next
        submission."""
        if not self._can_manage():
            return Response({'error': 'Only HR / Advisory can manage forms.'}, status=403)
        from config import google_sheets

        if not google_sheets.is_configured():
            return Response({'error': 'Google is not configured on the server.'}, status=400)

        form = self.get_object()
        existing = google_sheets.sheet_id_from_url(request.data.get('sheet_url') or '')
        try:
            if existing:
                sheet = {'id': existing,
                         'url': f'https://docs.google.com/spreadsheets/d/{existing}/edit'}
            else:
                sheet = google_sheets.create_spreadsheet(f'{form.title} - responses')
                share_with = (request.data.get('share_with') or '').strip()
                if share_with:
                    google_sheets.share_with(sheet['id'], share_with)
        except google_sheets.SheetsError as exc:
            return Response({'error': str(exc)}, status=502)

        form.settings = {**(form.settings or {}),
                         'sheet_id': sheet['id'], 'sheet_url': sheet['url']}
        form.save(update_fields=['settings'])

        try:
            count = _sync_form_to_sheet(form)
        except google_sheets.SheetsError as exc:
            # The sheet is linked; only the first write failed, and the message
            # says why, so this is not a reason to unlink it.
            return Response({'sheet_url': sheet['url'], 'synced': 0,
                             'warning': str(exc)}, status=200)
        return Response({'sheet_url': sheet['url'], 'synced': count})

    @action(detail=True, methods=['post'], url_path='sheet-sync')
    def sheet_sync(self, request, pk=None):
        """Rewrite the linked sheet from the database."""
        if not self._can_manage():
            return Response({'error': 'Only HR / Advisory can manage forms.'}, status=403)
        from config import google_sheets
        form = self.get_object()
        if not (form.settings or {}).get('sheet_id'):
            return Response({'error': 'This form is not connected to a spreadsheet.'}, status=400)
        try:
            count = _sync_form_to_sheet(form)
        except google_sheets.SheetsError as exc:
            return Response({'error': str(exc)}, status=502)
        return Response({'synced': count, 'sheet_url': (form.settings or {}).get('sheet_url', '')})

    @action(detail=True, methods=['post'], url_path='sheet-disconnect')
    def sheet_disconnect(self, request, pk=None):
        """Stop mirroring. The spreadsheet itself is left alone - deleting
        someone's data because they unlinked a form would be a surprise."""
        if not self._can_manage():
            return Response({'error': 'Only HR / Advisory can manage forms.'}, status=403)
        form = self.get_object()
        settings_json = {**(form.settings or {})}
        settings_json.pop('sheet_id', None)
        settings_json.pop('sheet_url', None)
        form.settings = settings_json
        form.save(update_fields=['settings'])
        return Response({'ok': True})

    @action(detail=True, methods=['get'], url_path='responses-csv')
    def responses_csv(self, request, pk=None):
        if not self._can_manage():
            return Response({'error': 'Only HR / Advisory can export responses.'}, status=403)
        form = self.get_object()
        fields = [f for f in (form.schema or [])
                  if f.get('type') not in ('heading', 'section', 'paragraph')]

        response = HttpResponse(content_type='text/csv')
        safe_title = ''.join(c for c in (form.title or 'form') if c.isalnum() or c in ' -_').strip() or 'form'
        response['Content-Disposition'] = 'attachment; filename="' + safe_title + '-responses.csv"'
        writer = _csv.writer(response)

        header = ['Submitted at', 'Name', 'Email'] + [f.get('label') or 'Untitled' for f in fields]
        writer.writerow(header)
        for r in form.responses.all().order_by('submitted_at'):
            row = [
                r.submitted_at.strftime('%Y-%m-%d %H:%M') if r.submitted_at else '',
                r.submitter_name or '',
                r.submitter_email or '',
            ]
            for f in fields:
                val = (r.answers or {}).get(str(f.get('id')))
                if isinstance(val, list):
                    val = ', '.join(str(v) for v in val)
                row.append('' if val is None else str(val))
            writer.writerow(row)
        return response


def _parse_dt(value):
    """'YYYY-MM-DDTHH:MM' as an aware datetime, or None. Never raises."""
    from datetime import datetime
    try:
        dt = datetime.fromisoformat(str(value))
        return timezone.make_aware(dt) if timezone.is_naive(dt) else dt
    except Exception:  # noqa: BLE001
        return None


def _split_dt(value):
    """('4 September 2026', '3:30 PM') for the email templates."""
    from datetime import datetime
    try:
        d = datetime.fromisoformat(str(value))
        return f'{d.day} {d.strftime("%B %Y")}', d.strftime('%I:%M %p').lstrip('0')
    except Exception:  # noqa: BLE001
        return str(value), ''


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def form_response_stage(request, pk):
    """Move a response through the hiring stages, or leave a note.

    Separate from scheduling so a reviewer can shortlist or reject without
    booking anything, which is most of what reviewing actually is.
    """
    denied = _perm_denied(request, 'add_onboardingsubmission')
    if denied:
        return denied
    resp = FormResponse.objects.filter(pk=pk).select_related('form').first()
    if resp is None:
        return Response({'error': 'No such response.'}, status=404)

    stage = str(request.data.get('stage') or '').strip()
    valid = {c[0] for c in FormResponse.STAGE_CHOICES}
    fields = []
    if stage:
        if stage not in valid:
            return Response({'error': f'Unknown stage. Use one of: {", ".join(sorted(valid))}.'},
                            status=400)
        resp.stage = stage
        resp.stage_changed_at = timezone.now()
        fields += ['stage', 'stage_changed_at']
    if 'reviewer_note' in request.data:
        resp.reviewer_note = str(request.data.get('reviewer_note') or '')[:5000]
        fields.append('reviewer_note')
    if not fields:
        return Response({'error': 'Nothing to change.'}, status=400)
    resp.save(update_fields=fields)
    return Response({'ok': True, 'stage': resp.stage})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def form_response_interview(request, pk):
    """Book a form response interview in Calendar with a Ties Meet link."""
    from config import google_calendar

    denied = _perm_denied(request, 'add_onboardingsubmission')
    if denied:
        return denied
    resp = FormResponse.objects.filter(pk=pk).select_related('form').first()
    if resp is None:
        return Response({'error': 'No such response.'}, status=404)
    if not google_calendar.is_configured():
        return Response({'error': 'Google Calendar is not configured. Ask an administrator to connect it before scheduling.'}, status=503)

    when = str(request.data.get('interview_at') or '').strip()   # YYYY-MM-DDTHH:MM
    if not when:
        return Response({'error': 'Pick an interview date and time.'}, status=400)
    duration = max(5, min(int(request.data.get('duration_min') or 30), 240))
    interviewer = str(request.data.get('interviewer') or '').strip()[:255]
    emails = [e.strip() for e in str(request.data.get('interviewer_email') or '').split(',')
              if e.strip()]
    host_emails = list(dict.fromkeys(e.lower() for e in emails))
    if not host_emails:
        return Response({'error': 'Add at least one interviewer email to host the meeting.'}, status=400)
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email
    try:
        for email in host_emails:
            validate_email(email)
    except ValidationError:
        return Response({'error': 'Enter a valid email for every interviewer.'}, status=400)
    # The booker receives a calendar event, but host access is reserved for
    # the interviewer email list even when HR booked for someone else.
    booker = (getattr(request.user, 'email', '') or '').strip()
    if booker and booker.lower() not in {e.lower() for e in emails}:
        emails.append(booker)

    # The applicant's own email answer is the contact address — the same
    # resolution the confirmation receipt uses, so both always agree.
    to_email = (resp.submitter_email or '').strip()
    name = (resp.submitter_name or '').strip() or to_email or 'Candidate'
    if not to_email:
        return Response({'error': 'This response has no email address to invite.'}, status=400)

    from config import ties_meet_interviews
    title = f'Tiesverse Interview — {name} ({resp.form.title[:60]})'
    description = f'Interview for {resp.form.title}. Candidate: {name}'
    existing_ties = (resp.interview_link or '').startswith(
        settings.TIES_MEET_BASE_URL.rstrip('/') + '/interview/')
    try:
        if existing_ties:
            moved = ties_meet_interviews.reschedule_interview(
                'form', pk, title, when, duration, description, host_emails, resp.interview_link)
            link = moved['link']
            if moved['link_unchanged']:
                ties_meet_interviews.revoke_removed_hosts('form', pk,
                    (resp.interviewer_email or '').split(','), host_emails, link)
        else:
            link = ties_meet_interviews.create_interview(
                'form', pk, title, when, duration, description, host_emails)
    except (RuntimeError, ValueError) as exc:
        return Response({'error': str(exc)}, status=502)
    event_id, note = resp.interview_event_id or '', ''
    if google_calendar.is_configured():
        try:
            if event_id and existing_ties:
                res = google_calendar.reschedule_event(
                    event_id=event_id, start_iso=when, duration_min=duration,
                    meet_uri=link, attendees=[to_email, *emails], send_updates='all')
            else:
                res = google_calendar.create_interview_event(
                summary=title,
                description=f'Interview for {resp.form.title}.\nCandidate: {name} <{to_email}>\nInterviewers: open this interview from Tiesverse Admin to receive host controls.',
                start_iso=when,
                duration_min=duration,
                attendees=[to_email, *emails], meet_uri=link,
                # 'all': Google sends every attendee its own invitation with the
                # Yes / No / Maybe buttons and puts the event on their calendars.
                # This was 'none' ("the candidate hears from Tiesverse instead")
                # and the result was interviews nobody could RSVP to and events
                # that sat on no one's calendar — the exact complaint. The
                # branded Tiesverse mail still goes out alongside; Google's
                # invite is what carries the RSVP.
                send_updates='all',
                )
            link, event_id = res['meet_link'], res['event_id']
        except Exception as exc:  # noqa: BLE001
            return Response({'error': f'Could not create the calendar event: {exc}'}, status=502)

    resp.interview_at = _parse_dt(when)
    resp.interview_duration_min = duration
    resp.interview_link = link
    resp.interview_event_id = event_id
    resp.interviewer_name = interviewer
    resp.interviewer_email = ','.join(host_emails)[:500]
    resp.stage = FormResponse.STAGE_INTERVIEW
    resp.stage_changed_at = timezone.now()
    resp.save(update_fields=[
        'interview_at', 'interview_duration_min', 'interview_link', 'interview_event_id',
        'interviewer_name', 'interviewer_email', 'stage', 'stage_changed_at'])

    # Tell the candidate, using the templates the rest of the system uses.
    mailed = False
    tpl_key = ''
    if str(request.data.get('notify', 'true')).lower() not in ('false', '0', 'no'):
        try:
            from config.email_templates import get_template, send_template_email
            date_txt, time_txt = _split_dt(when)
            # Each form may pick its own invite template (settings.email_templates
            # .interview) — an interview form and an event form should not have
            # to share one wording. Unset, or set to a template that no longer
            # exists, falls back to the shared default.
            tpl_key = str(((resp.form.settings or {}).get('email_templates') or {})
                          .get('interview') or '').strip() or 'interview_shortlisted'
            if get_template(tpl_key) is None:
                tpl_key = 'interview_shortlisted'
            mailed = bool(send_template_email(tpl_key, to_email, {
                'name': name,
                'role': resp.form.title,
                'department': '',
                'interview_date': date_txt,
                'interview_time': time_txt,
                'duration': f'{duration} minutes',
                'meet_link': link,
                'interviewer': interviewer or 'the Tiesverse team',
            }, force=True, career_related=True))
        except Exception:  # noqa: BLE001 — a mail failure must not undo a booking
            mailed = False

    return Response({'ok': True, 'meet_link': link, 'event_id': event_id,
                     'interview_at': when, 'emailed': mailed, 'note': note,
                     'template_used': (tpl_key if mailed else ''),
                     'attendees': [to_email, *emails]})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def form_response_interview_host(request, pk):
    """Host access follows the listed interviewer emails, not the booker."""
    from config import ties_meet_interviews

    resp = FormResponse.objects.filter(pk=pk).first()
    if not resp or not (resp.interview_link or '').startswith(
            settings.TIES_MEET_BASE_URL.rstrip('/') + '/interview/'):
        return Response({'error': 'Ties Meet interview not found.'}, status=404)
    panel = [e.strip() for e in (resp.interviewer_email or '').split(',') if e.strip()]
    email = (getattr(request.user, 'email', '') or '').strip().lower()
    if email not in {e.lower() for e in panel}:
        return Response({'error': 'Only listed interviewers can host.'}, status=403)
    try:
        url = ties_meet_interviews.host_launch('form', pk, email,
            request.user.get_full_name() or email, panel, resp.interview_link)
    except Exception:
        return Response({'error': 'Could not open the host session. Try again.'}, status=502)
    return Response({'launch_url': url})


@api_view(['GET'])
# No authentication at all, not merely "anyone is permitted".
#
# DRF authenticates BEFORE it checks permissions, so with the default
# JWTAuthentication a stale or expired Bearer token in the browser made this
# endpoint answer 401 — and the page showed "This form is not available."
# AllowAny never got a say. Anybody who had ever signed in to the forms portal
# on that browser therefore could not open ANY public form once their token
# aged out, while a stranger with no token could.
#
# A public form must not care who is asking, so the credential is not read.
@authentication_classes([])
@permission_classes([AllowAny])
def public_form_view(request, token):
    """Fetch a published PUBLIC form by its hashed token (no login required)."""
    form = Form.objects.filter(token=token, is_published=True,
                               visibility=Form.VIS_PUBLIC).first()
    if not form:
        return Response({'error': 'This form is not available.'}, status=404)
    if (form.settings or {}).get('accepting') is False:
        return Response({'error': 'This form is no longer accepting responses.',
                         'closed': True}, status=200)
    return Response(PublicFormSerializer(form).data)


@api_view(['POST'])
@authentication_classes([])          # see public_form_view: a stale token 401'd this
@permission_classes([AllowAny])
@throttle_classes([_PublicFormThrottle])
def public_form_submit(request, token):
    """Accept a submission for a published PUBLIC form (no login required)."""
    form = Form.objects.filter(token=token, is_published=True,
                               visibility=Form.VIS_PUBLIC).first()
    if not form:
        return Response({'error': 'This form is not available.'}, status=404)
    return _accept_form_response(request, form, is_public=True)


class PersonalNoteViewSet(viewsets.ModelViewSet):
    """A member's own sticky notes — each user sees and edits only their own."""
    serializer_class = PersonalNoteSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return PersonalNote.objects.filter(owner_user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(owner_user=self.request.user)


# ── Probation & internship terms ─────────────────────────────────────────────

def _tenure_scope(request):
    """(scope, allowed member ids or None). Leads see their own team; HR,
    admins and superusers see everyone; everyone else sees nothing."""
    scope, me = access.get_access_scope(request.user)
    if scope == 'all':
        return 'all', None
    if scope == 'team' and me is not None:
        return 'team', access.team_member_ids(me)
    return 'none', set()


class TenureListView(APIView):
    """GET /api/career/tenure/ — everyone on probation or on an internship
    term (plus the recently decided), scoped to what the caller may act on."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from . import tenure
        scope, ids = _tenure_scope(request)
        if scope == 'none':
            return Response({'scope': scope, 'members': []})
        qs = (OnboardingSubmission.objects
              .exclude(probation_status='', internship_status='')
              .order_by('probation_ends_on', 'internship_ends_on', 'candidate_name'))
        if ids is not None:
            qs = qs.filter(id__in=list(ids))
        members = [tenure.summary(m) for m in qs]
        return Response({'scope': scope, 'members': members,
                         'founders': tenure.founder_emails() if scope == 'all' else []})


class TenureActionView(APIView):
    """POST /api/career/tenure/<pk>/ {action: confirm | release | extend,
    days?, reason?} — a lead decides for their team; HR for anyone."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from . import tenure
        scope, ids = _tenure_scope(request)
        try:
            sub = OnboardingSubmission.objects.get(pk=pk)
        except OnboardingSubmission.DoesNotExist:
            return Response({'error': 'Not found.'}, status=404)
        if scope == 'none' or (ids is not None and sub.id not in ids):
            return Response({'error': 'You can only decide for members of your own team.'}, status=403)
        me = access.get_member_for_user(request.user)
        if me is not None and me.id == sub.id:
            return Response({'error': 'You cannot decide your own probation or term.'}, status=400)
        action = str(request.data.get('action') or '').strip().lower()
        actor = _actor_name(request.user)
        from . import cert_slots, hr_documents
        # What the documents did, so the screen can say so rather than leaving
        # somebody to wonder whether a certificate went out.
        notes = {}
        try:
            if action == 'confirm':
                tenure.confirm_probation(sub, actor=actor)

            elif action == 'extend':
                tenure.extend_internship(sub, request.data.get('days'), actor=actor)
                # Extending issues no certificate — nothing has ended — but the
                # person is now told, which used to happen silently.
                notes['extension_email'] = tenure.notify_extended(sub, actor=actor)

            elif action == 'to_member':
                # The intern stays, as a member. No completion certificate by
                # default: they have not finished. The box is there for the
                # long-served intern who has earned one anyway.
                if sub.status != OnboardingSubmission.STATUS_VERIFIED:
                    return Response({'error': 'This member is not active.'}, status=400)
                tenure.convert_to_member(sub, actor=actor,
                                         role=str(request.data.get('role') or 'member'))
                if request.data.get('send_certificate'):
                    cid, err = hr_documents.send_internship_certificate(sub, actor=actor)
                    notes['certificate'] = cid or ''
                    if err:
                        notes['certificate_error'] = err

            elif action == 'release':
                if sub.status != OnboardingSubmission.STATUS_VERIFIED:
                    return Response({'error': 'This member is not active.'}, status=400)

                # A letter of recommendation is only ever sent because somebody
                # chose to send it, and the two designs differ by pronoun — so
                # the gender has to be known rather than guessed from a name.
                # The completion certificate is worded he or she, so the gender
                # recorded here decides which design is used — and is saved, so
                # nobody is asked twice about the same person. Nothing recorded
                # still sends, on the neutral design, rather than blocking.
                want_lor = bool(request.data.get('send_lor'))
                gender = str(request.data.get('gender') or '').strip().lower()
                if gender in ('male', 'female') and (sub.gender or '') != gender:
                    sub.gender = gender
                    sub.save(update_fields=['gender'])   # asked once, never again

                off = tenure.release(sub, actor=actor, reason=str(request.data.get('reason') or '').strip(),
                                     actor_user=request.user)
                try:
                    _notify_offboarding(off, 'offboarding_revoked')
                except Exception:  # noqa: BLE001
                    pass

                # The completion certificate, unless somebody said not to.
                if request.data.get('send_certificate', True):
                    cid, err = hr_documents.send_internship_certificate(sub, actor=actor)
                    notes['certificate'] = cid or ''
                    if err:
                        notes['certificate_error'] = err
                if want_lor:
                    lid, lerr = hr_documents.send_lor(sub, actor=actor)
                    notes['lor'] = lid or ''
                    if lerr:
                        notes['lor_error'] = lerr
            else:
                return Response(
                    {'error': 'action must be confirm, extend, to_member or release.'},
                    status=400)
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        sub.refresh_from_db()
        out = tenure.summary(sub)
        if notes:
            out['_documents'] = notes
        return Response(out)


# ── Career Portal access (the Portal Access page) ─────────────────────────────

class CareerMyAccessView(APIView):
    """GET /api/career/my-access/ — the caller's own Career capabilities."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({
            'capabilities': sorted(career_access.member_capabilities(request.user)),
            'can_grant': career_access.can_grant(request.user),
            'all_capabilities': [{'key': k, 'label': label} for k, label in career_access.CAPABILITIES],
        })


class CareerAccessAdminView(APIView):
    """GET: every verified member with their Career capabilities (granters
    only). POST {member_id, capabilities:[...]}: set them (empty = revoke)."""
    permission_classes = [IsAuthenticated]

    def _denied(self, request):
        if career_access.can_grant(request.user):
            return None
        return Response({'error': 'Only a superadmin or the Career lead can manage Career Portal access.'}, status=403)

    def get(self, request):
        from .models import CareerAccess
        denied = self._denied(request)
        if denied:
            return denied
        rows = {ca.member_id: (ca.capabilities or []) for ca in CareerAccess.objects.all()}
        members = [{
            'id': m.id,
            'name': m.candidate_name or m.candidate_email or f'Member {m.id}',
            'email': m.candidate_email or '',
            'departments': m.assigned_departments or [],
            'role': m.portal_role or '',
            'in_portal_dept': career_access._in_portal_dept(m),
            'implied': career_access._is_org_admin_member(m) or career_access._leads_portal(m),
            'capabilities': rows.get(m.id, []),
        } for m in OnboardingSubmission.objects.filter(status='verified').order_by('candidate_name')]
        return Response({'members': members, 'granted_ids': sorted(rows),
                         'all_capabilities': [{'key': k, 'label': label} for k, label in career_access.CAPABILITIES]})

    def post(self, request):
        from .models import CareerAccess
        denied = self._denied(request)
        if denied:
            return denied
        mid = request.data.get('member_id') or request.data.get('member')
        caps = [c for c in (request.data.get('capabilities') or []) if c in career_access.CAP_KEYS]
        member = OnboardingSubmission.objects.filter(pk=mid, status='verified').first()
        if not member:
            return Response({'error': 'Member not found.'}, status=404)
        if caps:
            row, _ = CareerAccess.objects.update_or_create(
                member=member, defaults={'capabilities': caps, 'granted_by_user': request.user})
            try:
                DocumentAuditLog.objects.create(submission=member, doc_type=DocumentAuditLog.DOC_ACCOUNT_STATUS,
                                                action=DocumentAuditLog.ACTION_CHANGED, performed_by_name=_actor_name(request.user),
                                                note=f'Career Portal access: {", ".join(caps)}')
            except Exception:  # noqa: BLE001
                pass
            return Response({'member_id': member.id, 'capabilities': row.capabilities})
        CareerAccess.objects.filter(member=member).delete()
        try:
            DocumentAuditLog.objects.create(submission=member, doc_type=DocumentAuditLog.DOC_ACCOUNT_STATUS,
                                            action=DocumentAuditLog.ACTION_CHANGED, performed_by_name=_actor_name(request.user),
                                            note='Career Portal access removed')
        except Exception:  # noqa: BLE001
            pass
        return Response({'member_id': member.id, 'capabilities': []})


class InterviewersView(APIView):
    """GET /api/career/interviewers/ — everyone who can be picked as an
    interviewer: every verified member with an email, org-wide.

    The Application Tracker used to build this list from the team-scoped
    member directory, so a lead saw only their own team and could not pick a
    colleague from another department. Names and addresses only — no scope
    rule applies to a name in a dropdown. Anyone allowed into the Career
    Portal (a Django permission or a Career capability) may read it.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        u = request.user
        if not (career_access.allowed(u, 'view_enrollment') or u.has_perm('career_app.view_onboardingsubmission')):
            return Response({'error': 'You do not have access to the Career Portal.'}, status=403)
        rank = {'admin': 0, 'hr': 1, 'team_lead': 2, 'advisory': 3}
        rows = []
        for m in OnboardingSubmission.objects.filter(status=OnboardingSubmission.STATUS_VERIFIED).exclude(candidate_email=''):
            rows.append({'id': m.id, 'name': m.candidate_name or m.candidate_email, 'email': m.candidate_email,
                         'role': m.portal_role or '', 'departments': list(m.assigned_departments or [])})
        rows.sort(key=lambda r: (rank.get(r['role'], 9), (r['name'] or '').lower()))
        return Response({'interviewers': rows})
