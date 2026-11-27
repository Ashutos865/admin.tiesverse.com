"""Content Calendar access — who may see and change what, mirroring the Career
portal's capability system (career_app/career_access.py).

Two authorisation systems meet here, on purpose:

  * Department membership — being in CONTENT lets you open the board and edit
    the items you are assigned to. This is the historical behaviour and is
    left exactly as it was.
  * ContentAccess capabilities — what a superadmin (or the Content lead) grants
    person by person on the Content Portal Access page, to widen that.

The problem this solves: a Content member could open the calendar but could
only edit items they were personally on. There was no way to let somebody edit
the whole board short of making them the department lead, which also handed
them publish rights on the live website. Capabilities separate the two.

Tiers (from career_app.access.get_content_calendar_access) stay the source of
truth for WHO MAY ENTER; capabilities only widen what an entrant may change.
"""
from career_app.models import ContentAccess

CAPABILITIES = [
    ('edit_all', 'Edit any item on the board — not just their own'),
    ('create', 'Create new items'),
    ('assign', 'Assign and reassign people'),
    ('delete', 'Delete and archive items'),
    ('manage_categories', 'Manage categories and the board settings'),
]
CAP_KEYS = [k for k, _ in CAPABILITIES]

# Sidebar bridge: capability -> pseudo codenames put in the JWT (never
# assigned as real Django permissions). Pseudo names are used so a Content
# Calendar grant can never reveal the Articles portal, whose links gate on the
# real accounts_app codenames.
TOKEN_PERMS = {
    'edit_all': ['content_edit_all'],
    'create': ['content_create'],
    'assign': ['content_assign'],
    'delete': ['content_delete'],
    'manage_categories': ['content_manage_categories'],
}


def _member_of(user):
    from career_app import access
    return access.get_member_for_user(user)


def can_grant(user):
    """Superadmins, and the lead of the Content department."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    from career_app import access
    return bool(access._leads_content(_member_of(user)))


def member_capabilities(user):
    """The Content capability keys this user holds (granted or implied).

    Anyone whose calendar tier is already 'full' — superuser, Content lead,
    HR/admin/advisory — implicitly holds everything, so the grant page never
    has to be used to restore what a role already gives.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    if getattr(user, 'is_superuser', False):
        return set(CAP_KEYS)
    from career_app import access
    tier, member = access.get_content_calendar_access(user)
    if tier == 'full':
        return set(CAP_KEYS)
    if member is None:
        return set()
    row = ContentAccess.objects.filter(member=member).first()
    if not row:
        return set()
    return {c for c in (row.capabilities or []) if c in CAP_KEYS}


def content_can(user, cap):
    return cap in member_capabilities(user)
