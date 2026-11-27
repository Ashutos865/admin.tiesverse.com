"""HR Portal access — who may see and change what.

The twin of career_access.py and webinar_app/webinar_access.py. It exists
because the HR Portal was the one portal with no capability system: access came
only from `portal_role`, so somebody in the HR *department* saw nothing while a
colleague on the same team saw everything. Worse, the Career portal's own
department list included HR, so joining the HR team granted the CAREER portal
and not this one — exactly backwards.

Two authorisation systems meet here, on purpose:

  * Django model permissions (view_onboardingsubmission, view_attendancerecord,
    …) — what the sidebar gates on, granted through roles/groups.
  * HRAccess capabilities — what a superadmin or the HR lead grants person by
    person on the HR Portal Access page.

Every HR Portal endpoint accepts EITHER. The JWT bridge in
accounts_app/serializers.py turns capabilities into the codenames the sidebar
looks for, so a granted member sees the portal without a real Django permission
being assigned to them.

Deliberately conservative: being in the HR department grants READ only. Seeing
the directory is what an HR team member needs on day one; verifying people,
offboarding them and issuing their certificates are separate, deliberate grants.
"""
from rest_framework import permissions

from . import access
from .models import HRAccess

# Membership of any of these departments implies read access to the portal.
PORTAL_DEPTS = ('HR', 'Human Resources', 'People', 'People Ops')

CAPABILITIES = [
    ('view', 'View (team directory, attendance, leave, tasks — read-only)'),
    ('manage_onboarding', 'Onboarding — verify documents, assign roles and departments'),
    ('manage_members', 'Members — edit records, departments, identity'),
    ('manage_attendance', 'Attendance & Leave — record and approve'),
    ('manage_offboarding', 'Offboarding — review, release and remove members'),
    ('manage_certificates', 'Certificates — issue and send member documents'),
    ('manage_assets', 'Assets — assign and take back equipment'),
]
CAP_KEYS = [k for k, _ in CAPABILITIES]

# What each capability lets through, per Django codename the endpoints and the
# sidebar already use. 'view' covers every read.
CAP_FOR_CODENAME = {
    'view_onboardingsubmission': 'view',
    'add_onboardingsubmission': 'manage_onboarding',
    'change_onboardingsubmission': 'manage_members',
    'delete_onboardingsubmission': 'manage_members',
    'view_hrdepartment': 'view',
    'add_hrdepartment': 'manage_members',
    'change_hrdepartment': 'manage_members',
    'delete_hrdepartment': 'manage_members',
    'view_attendancerecord': 'view',
    'add_attendancerecord': 'manage_attendance',
    'change_attendancerecord': 'manage_attendance',
    'view_leaverequest': 'view',
    'add_leaverequest': 'manage_attendance',
    'change_leaverequest': 'manage_attendance',
    'view_offboardingrequest': 'view',
    'can_review_offboarding': 'manage_offboarding',
    'view_asset': 'view',
    'add_asset': 'manage_assets',
    'change_asset': 'manage_assets',
    'delete_asset': 'manage_assets',
    'view_task': 'view',
}

# Sidebar bridge: capability → codenames put in the token (never assigned).
# 'hr_portal' is a pseudo codename: it reveals the portal itself without
# implying any real model permission, the same trick the Career portal uses.
TOKEN_PERMS = {
    'view': ['view_onboardingsubmission', 'view_hrdepartment', 'view_attendancerecord',
             'view_leaverequest', 'view_offboardingrequest', 'view_asset', 'view_task',
             'hr_portal'],
    'manage_onboarding': ['add_onboardingsubmission'],
    'manage_members': ['change_onboardingsubmission', 'add_hrdepartment',
                       'change_hrdepartment'],
    'manage_attendance': ['add_attendancerecord', 'change_attendancerecord',
                          'add_leaverequest', 'change_leaverequest'],
    'manage_offboarding': ['can_review_offboarding'],
    'manage_certificates': ['hr_certificates'],
    'manage_assets': ['add_asset', 'change_asset', 'delete_asset'],
}


def _is_org_admin(user):
    if getattr(user, 'is_superuser', False):
        return True
    if user.groups.filter(name__in=['Admins', 'HR', 'Advisory']).exists():
        return True
    m = access.get_member_for_user(user)
    return bool(m and (m.portal_role or '') in ('admin', 'advisory', 'hr'))


def _leads_portal(member):
    """Leads the HR department — gets everything, without waiting for a grant."""
    if not member:
        return False
    led = {str(d).strip().lower() for d in access.led_department_names(member)}
    return bool(led & {d.lower() for d in PORTAL_DEPTS})


def _in_portal_dept(member):
    if not member:
        return False
    assigned = {str(d).strip().lower() for d in (member.assigned_departments or [])}
    return bool(assigned & {d.lower() for d in PORTAL_DEPTS})


def can_grant(user):
    """Superadmins, and the lead of the HR department."""
    if getattr(user, 'is_superuser', False):
        return True
    return _leads_portal(access.get_member_for_user(user))


def member_capabilities(user):
    """The HR capability keys this user holds (granted or implied)."""
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    if _is_org_admin(user):
        return set(CAP_KEYS)
    member = access.get_member_for_user(user)
    if not member:
        return set()
    if _leads_portal(member):
        return set(CAP_KEYS)
    caps = set()
    if _in_portal_dept(member):
        caps.add('view')          # being on the HR team = read the portal
    row = HRAccess.objects.filter(member=member).first()
    if row:
        granted = {c for c in (row.capabilities or []) if c in CAP_KEYS}
        if granted:
            granted.add('view')   # any grant implies being able to look
        caps.update(granted)
    return caps


def hr_can(user, cap):
    return cap in member_capabilities(user)


def allowed(user, codename):
    """Django permission OR the matching capability — the one check every HR
    endpoint runs."""
    if getattr(user, 'is_superuser', False):
        return True
    if user.has_perm(f'career_app.{codename}'):
        return True
    cap = CAP_FOR_CODENAME.get(codename)
    return bool(cap) and hr_can(user, cap)


class HRPortalPermission(permissions.BasePermission):
    """For model viewsets: reads need view_<model> or the 'view' capability,
    writes need the matching capability."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if getattr(user, 'is_superuser', False):
            return True
        model = getattr(getattr(view, 'queryset', None), 'model', None)
        name = (model.__name__.lower() if model else '')
        prefix = 'view' if request.method in permissions.SAFE_METHODS else (
            'add' if request.method == 'POST' else
            'delete' if request.method == 'DELETE' else 'change')
        return allowed(user, f'{prefix}_{name}')
