"""Career Portal access — who may see and change what, mirroring the Webinar
portal's capability system (webinar_app/webinar_access.py).

Two authorisation systems meet here, on purpose:

  * Django model permissions (view_position, add_offerletter, …) — what the
    sidebar gates on, granted through roles/groups by HR.
  * CareerAccess capabilities — what a superadmin (or the Career/Recruitment
    lead) grants person by person on the Portal Access page.

Every Career Portal endpoint accepts EITHER. The JWT bridge in
accounts_app/serializers.py translates capabilities into the codenames the
sidebar looks for, so a granted member sees the portal without any real Django
permission being assigned.
"""
from rest_framework import permissions

from . import access
from .models import CareerAccess

PORTAL_DEPTS = ('Career', 'Careers', 'Recruitment', 'HR', 'Human Resources', 'Talent')

CAPABILITIES = [
    ('view', 'View (dashboard, trackers, offers, form gates — read-only)'),
    ('manage_positions', 'Position Tracker — add, edit, close positions'),
    ('manage_applications', 'Application Tracker — stages, interviews, remarks'),
    ('manage_offers', 'Offer Letters — generate and send'),
    ('manage_form_gates', 'Form Gates — open / close forms'),
    ('manage_onboarding', 'Onboarding — initiate and follow up (all members)'),
]
CAP_KEYS = [k for k, _ in CAPABILITIES]

# What each capability lets through, per Django codename the endpoints and
# the sidebar already use. 'view' covers every read.
CAP_FOR_CODENAME = {
    'view_position': 'view', 'add_position': 'manage_positions',
    'change_position': 'manage_positions', 'delete_position': 'manage_positions',
    'view_enrollment': 'view', 'add_enrollment': 'manage_applications',
    'change_enrollment': 'manage_applications', 'delete_enrollment': 'manage_applications',
    'view_offerletter': 'view', 'add_offerletter': 'manage_offers',
    'change_offerletter': 'manage_offers', 'delete_offerletter': 'manage_offers',
}

# Sidebar bridge: capability → codenames put in the token (never assigned).
# Form Gates and Onboarding use pseudo codenames so a Career grant never
# reveals the HR Portal, whose links share the real onboarding codenames.
TOKEN_PERMS = {
    'view': ['view_position', 'view_enrollment', 'view_offerletter', 'career_portal'],
    'manage_positions': ['add_position', 'change_position', 'delete_position'],
    'manage_applications': ['add_enrollment', 'change_enrollment'],
    'manage_offers': ['add_offerletter', 'change_offerletter', 'delete_offerletter'],
    'manage_form_gates': ['career_form_gates'],
    'manage_onboarding': ['career_onboarding'],
}


def _is_org_admin(user):
    if getattr(user, 'is_superuser', False):
        return True
    if user.groups.filter(name__in=['Admins', 'HR', 'Advisory']).exists():
        return True
    m = access.get_member_for_user(user)
    return bool(m and (m.portal_role or '') in ('admin', 'advisory', 'hr'))


def _is_org_admin_member(member):
    return bool(member and (member.portal_role or '') in ('admin', 'advisory', 'hr', 'superuser'))


def _leads_portal(member):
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
    """Superadmins, and the lead of the Career / Recruitment department."""
    if getattr(user, 'is_superuser', False):
        return True
    return _leads_portal(access.get_member_for_user(user))


def member_capabilities(user):
    """The Career capability keys this user holds (granted or implied)."""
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
        caps.add('view')
    row = CareerAccess.objects.filter(member=member).first()
    if row:
        granted = {c for c in (row.capabilities or []) if c in CAP_KEYS}
        if granted:
            granted.add('view')
        caps.update(granted)
    return caps


def career_can(user, cap):
    return cap in member_capabilities(user)


def allowed(user, codename):
    """Django permission OR the matching capability — the one check every
    Career endpoint runs."""
    if getattr(user, 'is_superuser', False):
        return True
    if user.has_perm(f'career_app.{codename}'):
        return True
    cap = CAP_FOR_CODENAME.get(codename)
    return bool(cap) and career_can(user, cap)


class CareerPortalPermission(permissions.BasePermission):
    """For model viewsets: reads need view_<model> or the 'view' capability,
    writes need the matching change/add/delete codename or its capability."""
    message = 'You do not have access to this part of the Career Portal.'

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        model = getattr(view, 'career_model', None) or getattr(getattr(view, 'queryset', None), 'model', None)
        name = (model._meta.model_name if model is not None else getattr(view, 'career_model_name', '')) or ''
        if not name:
            return True
        verb = {'GET': 'view', 'HEAD': 'view', 'OPTIONS': 'view', 'POST': 'add',
                'PUT': 'change', 'PATCH': 'change', 'DELETE': 'delete'}.get(request.method, 'view')
        return allowed(request.user, f'{verb}_{name}')


def cap_required(request, cap):
    """Guard for APIView methods: 403 Response unless the caller holds `cap`
    (superusers and org admins always do)."""
    from rest_framework.response import Response
    if career_can(request.user, cap):
        return None
    return Response({'error': 'You do not have access to this part of the Career Portal.'}, status=403)
