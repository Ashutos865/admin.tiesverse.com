"""Central identity + team-scope resolution for the HR portal.

Every "who am I / what am I allowed to see" decision goes through here so the
rule lives in ONE place instead of being re-derived (and forgotten) per view.

Model (department-match, no schema change):
  - A logged-in User maps to a member (OnboardingSubmission) via MemberAccount.
  - A member "leads" the departments where they are named lead/co-lead on an
    HRDepartment (falling back to their own assigned_departments if they hold the
    team_lead role but aren't named anywhere yet).
  - A lead's team = every verified member who shares one of those departments.

Scope returned by get_access_scope():
  'all'  -> superusers, back-office staff with no member profile, and HR /
            admin / advisory members: no row restriction (still permission-gated).
  'team' -> team leads: their own team + themselves.
  'self' -> ordinary members / interns: only their own rows.
  'none' -> authenticated but resolves to nothing (defensive default).
"""

from __future__ import annotations

from .models import OnboardingSubmission, MemberAccount, HRDepartment

ORG_WIDE_ROLES = {'hr', 'admin', 'advisory'}
ORG_WIDE_GROUPS = {'HR', 'Admins', 'Advisory'}


def get_member_for_user(user):
    """Resolve a Django User to their member record, or None.

    Prefers the explicit MemberAccount link; falls back to an email match for
    accounts created before the link existed.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return None
    acct = (
        MemberAccount.objects.filter(user=user)
        .select_related('submission')
        .first()
    )
    if acct:
        return acct.submission
    if user.email:
        return OnboardingSubmission.objects.filter(candidate_email__iexact=user.email).first()
    return None


def led_department_names(member):
    """Set of department names this member leads.

    The LINK decides first (survives renames — audit gap R1); the historical
    name-string match stays as a fallback for departments whose links were
    never resolved, so nothing that worked before stops working.
    """
    if not member:
        return set()
    name = (member.candidate_name or '').strip().lower()
    led = set()
    for dep in HRDepartment.objects.all():
        if member.id in (dep.lead_id, dep.co_lead_id):
            led.add(dep.name)
        elif name and name in {
            (dep.lead_name or '').strip().lower(),
            (dep.co_lead_name or '').strip().lower(),
        }:
            led.add(dep.name)
    # Fallback: a team_lead leads the departments they're assigned to, even if
    # HR hasn't set lead_name to their exact name yet.
    if not led and (member.portal_role or '') == 'team_lead':
        led = set(member.assigned_departments or [])
    return led


def is_lead(member):
    return bool(led_department_names(member))


def team_member_ids(member):
    """Member ids on this lead's team, including the lead. SQLite-safe (the
    department overlap is computed in Python, not with a JSON __overlap query)."""
    ids = {member.id} if member else set()
    # Compared case-insensitively: "Content" the department and "content" in a
    # member's assigned list are the same thing (audit gap R2 — the exact-string
    # compare silently shrank leads' teams).
    led = {str(d).strip().lower() for d in led_department_names(member)}
    if led:
        for m in OnboardingSubmission.objects.filter(status='verified'):
            if any(str(d).strip().lower() in led for d in (m.assigned_departments or [])):
                ids.add(m.id)
    return ids


CONTENT_DEPARTMENT = 'content'   # matched case-insensitively against assigned_departments


def _in_content_department(member):
    """True if this member belongs to the Content department (case-insensitive)."""
    if not member:
        return False
    return any(str(d).strip().lower() == CONTENT_DEPARTMENT
               for d in (member.assigned_departments or []))


def _leads_content(member):
    """True if this member leads the Content department."""
    return any(str(d).strip().lower() == CONTENT_DEPARTMENT
               for d in led_department_names(member))


def get_article_access(user):
    """Classify a user's access to the Articles/Reports (WordPress) portal.

    Returns one of:
      'full'  -> superuser, the Content lead, or a member granted
                 `can_publish_articles`: read + create + publish + edit + delete.
      'draft' -> a Content-department member (or one granted `can_edit_articles`):
                 read + create/save DRAFTS under their own name only. No publish,
                 no delete, no editing others' published posts.
      'none'  -> everyone else.

    Also returns the member (or None) so the caller can stamp the author name.
    """
    if getattr(user, 'is_superuser', False):
        return ('full', None)
    # Explicit Django permission grants win (delegated by a lead/admin).
    if user and user.has_perm('accounts_app.can_publish_articles'):
        member = get_member_for_user(user)
        return ('full', member)

    member = get_member_for_user(user)
    if member is None:
        # Back-office staff with no member profile: treat like the old superuser
        # gate only if they are staff; otherwise no article access.
        return ('none', None)

    if _leads_content(member):
        return ('full', member)
    if user and user.has_perm('accounts_app.can_edit_articles'):
        return ('draft', member)
    if _in_content_department(member):
        return ('draft', member)
    return ('none', member)


def get_content_calendar_access(user):
    """Access to the Content Calendar (planning board), returning (tier, member).

    Built on `get_article_access` so the Content department is defined in exactly
    one place, with one deliberate difference: the article gate is about who may
    PUBLISH to the live website, so it excludes org-wide staff. The calendar is
    an internal planning tool, so HR/admin/advisory can see it like they see
    every other department's work.

      'full'   -> create/edit/delete anything, reassign, delete items
      'member' -> Content-department member: create, and edit items they are on
      'none'   -> no access
    """
    if getattr(user, 'is_superuser', False):
        return ('full', None)

    tier, member = get_article_access(user)
    if tier == 'full':
        return ('full', member)
    if tier == 'draft':
        return ('member', member)

    # Org-wide staff (HR / admin / advisory) get read-write oversight.
    if member is not None and (
        (member.portal_role or '') in ORG_WIDE_ROLES
        or (user and user.groups.filter(name__in=ORG_WIDE_GROUPS).exists())
    ):
        return ('full', member)
    # Assignment IS access - but only to the assigned work. A Social Media or
    # Graphic member put on an item could not open the calendar at all (403)
    # and worked blind from a bare task title; per the user's ruling (29 Aug),
    # they see and update ONLY their own items - never the rest of the board,
    # never other teams' work. The item views scope the queryset accordingly.
    if member is not None:
        try:
            from django.db.models import Q as _Q

            from content_app.models import ContentItem
            on_something = ContentItem.objects.filter(
                _Q(content_assignees=member) | _Q(editor_assignees=member)
                | _Q(graphics_assignees=member),
                archived_at__isnull=True).exists()
            if on_something:
                return ('assignee', member)
        except Exception:  # noqa: BLE001 - content app trouble must not break /me
            pass
    return ('none', member)


FINANCE_DEPARTMENT = 'finance'


def _in_finance_department(member):
    if not member:
        return False
    return any(str(d).strip().lower() == FINANCE_DEPARTMENT
               for d in (member.assigned_departments or []))


def get_finance_access(user):
    """Access to Assets & Finance — returns (tier, member).

    Money is confidential, so this gate is deliberately narrow. Unlike every
    other access function here, being HR grants nothing: HR administers people,
    not spending, and must not see amounts or even that the Finance department
    exists.

      'admin'    superuser — everything, and the only role that can see or
                 assign the (restricted) Finance department
      'finance'  Finance-department member — approves requests, sees reporting
      'advisory' advisory — raises requests and sees all assets and money
      'none'     everyone else, including HR, team leads and ordinary members

    Team leads are excluded on purpose: they share the Advisory portal, so the
    money links must gate on this rather than on `advisoryOrLead`.
    """
    if getattr(user, 'is_superuser', False):
        return ('admin', None)

    member = get_member_for_user(user)
    if member is None:
        return ('none', None)

    if _in_finance_department(member):
        return ('finance', member)
    if (member.portal_role or '') == 'advisory':
        return ('advisory', member)
    return ('none', member)


def can_see_money(user):
    tier, _ = get_finance_access(user)
    return tier in ('admin', 'finance', 'advisory')


NIMBLE_DEPARTMENT = 'nimble'   # matched case-insensitively against assigned_departments


def _in_nimble_department(member):
    """True if this member belongs to the Nimble department (case-insensitive)."""
    if not member:
        return False
    return any(str(d).strip().lower() == NIMBLE_DEPARTMENT
               for d in (member.assigned_departments or []))


def _leads_nimble(member):
    """True if this member leads the Nimble department."""
    return any(str(d).strip().lower() == NIMBLE_DEPARTMENT
               for d in led_department_names(member))


def get_nimble_access(user):
    """Classify a user's access to the Nimble Monitor portal.

    Returns (tier, member) where tier is:
      'full' -> superuser, org-wide staff (HR/admin/advisory), the Nimble lead,
                or a Nimble-department member: full read + write on the monitor.
      'none' -> everyone else.

    Interim policy (roles TBD): any Nimble member gets full access. Tighten to
    finer in-tool roles later without touching the gate's callers.
    """
    if getattr(user, 'is_superuser', False):
        return ('full', None)

    member = get_member_for_user(user)
    if member is None:
        # Back-office staff with no member profile: no Nimble access unless superuser.
        return ('none', None)

    # Org-wide roles/groups (HR/admin/advisory) can see everything.
    if (member.portal_role or '') in ORG_WIDE_ROLES or user.groups.filter(
        name__in=ORG_WIDE_GROUPS
    ).exists():
        return ('full', member)

    if _leads_nimble(member) or _in_nimble_department(member):
        return ('full', member)
    return ('none', member)


def get_mail_access(user):
    """Classify a user's access to TIES Mail (mail.tiesverse.com).

    Returns (tier, mailboxes) where tier is:
      'admin' -> superuser: administers AND can oversee every mailbox (audited).
      'user'  -> holds an active PERSONAL mailbox and/or grants to SHARED ones.
      'none'  -> no mailbox; the Mail portal/button stays hidden.

    Unlike the department gates, this is driven purely by mailbox assignment: a
    superadmin hands someone a mailbox and they get access — no department, role
    or permission needed. `is_superuser` is a ROLE check, so promoting a colleague
    to superadmin immediately gives them mail administration.
    """
    if not (user and getattr(user, 'is_authenticated', False)):
        return ('none', [])
    # Every mail-portal request re-classified the user from scratch. The
    # answer changes only when a mailbox is granted or revoked, so two
    # minutes of memory is safe: a fresh grant appears within that window,
    # which is already faster than the person can open the portal.
    from django.core.cache import cache as _cache
    _ck = f'gate:mail:v1:{user.id}'
    _hit = _cache.get(_ck)
    if _hit is not None:
        return _hit
    try:
        from mail_app.services import mailboxes_for_user
        boxes = list(mailboxes_for_user(user))
    except Exception:  # noqa: BLE001 — mail must never break /me for everyone else
        boxes = []
    # Superusers administer mail implicitly; a MailAdmin row grants the same
    # administration WITHOUT the rest of the portal. Both must report 'admin'
    # here or the Mail entry point would be hidden from someone who can in fact
    # administer it.
    if getattr(user, 'is_superuser', False):
        result = ('admin', boxes)
    else:
        result = ('user', boxes) if boxes else ('none', [])
        try:
            from mail_app.models import MailAdmin
            if MailAdmin.objects.filter(user_id=user.id).exists():
                result = ('admin', boxes)
        except Exception:  # noqa: BLE001 — never break /me over this lookup
            pass
    _cache.set(_ck, result, 120)
    return result


def get_access_scope(user):
    """Return (scope, member) — scope in {'all', 'team', 'self', 'none'}."""
    if getattr(user, 'is_superuser', False):
        return ('all', None)

    member = get_member_for_user(user)

    # Back-office staff (admin portal users with no member profile) keep org-wide
    # access — their views are still gated by Django model permissions.
    if member is None:
        return ('all', None)

    if (member.portal_role or '') in ORG_WIDE_ROLES or user.groups.filter(
        name__in=ORG_WIDE_GROUPS
    ).exists():
        return ('all', member)

    if is_lead(member):
        return ('team', member)

    return ('self', member)


def can_manage_project(user, project):
    """True if `user` may manage (edit/close/extend/assign-teams on) `project`:
    a superuser/advisory (org-wide), the creator, or a team lead over one of the
    project's departments. Requires the change_project permission."""
    if getattr(user, 'is_superuser', False):
        return True
    if not user.has_perm('career_app.change_project'):
        return False
    scope, member = get_access_scope(user)
    if scope == 'all':
        return True
    if member and getattr(project, 'created_by_id', None) == member.id:
        return True
    if scope == 'team' and member and (set(getattr(project, 'departments', None) or []) & led_department_names(member)):
        return True
    return False


def scope_member_queryset(qs, user, field='member'):
    """Restrict a queryset that has a FK to OnboardingSubmission (`field`) to the
    rows the user is allowed to see."""
    scope, member = get_access_scope(user)
    if scope == 'all':
        return qs
    if scope == 'team' and member:
        return qs.filter(**{f'{field}_id__in': team_member_ids(member)})
    if scope == 'self' and member:
        return qs.filter(**{f'{field}_id': member.id})
    return qs.none()


def get_blog_access(user):
    """Who may write and publish blogs on tiesverse.com.

      'admin'     superuser — everything, and the only role that grants access
      'advisory'  Advisory member — writes and publishes, sees every post
      'granted'   a member a superuser has added (tiesverse_app.BlogAccess) —
                  writes and publishes their own posts
      'none'      everyone else; the section is hidden
    """
    if getattr(user, 'is_superuser', False):
        return ('admin', None)
    member = get_member_for_user(user)
    if member is None:
        return ('none', None)
    if (member.portal_role or '') == 'advisory':
        return ('advisory', member)
    from tiesverse_app.models import BlogAccess
    if BlogAccess.objects.using('turso_db').filter(member=member).exists():
        return ('granted', member)
    return ('none', member)
