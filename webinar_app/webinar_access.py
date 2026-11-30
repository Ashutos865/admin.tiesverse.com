"""Granular Webinar-portal access control.

Capabilities are per-member and per-portal:
  * Superuser / Admin / Advisory        → everything, including grants
  * A department lead or co-lead        → full access for their portal
  * Webinar and Workshop teams          → their own portal and Events, read-only
  * Anyone else                         → explicit portal grants only

Granting requires an org-wide role or department leadership, and leads are
limited to their own team. A member with 'edit_event' cannot widen access.

The Webinar admin views were previously open to any authenticated user; these
gates tighten that without affecting the public registration endpoints.
"""
from functools import wraps

from rest_framework import status
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from career_app.models import HRDepartment, WebinarAccess, WorkshopAccess, EventAccess
from career_app import access

PORTAL_DEPARTMENTS = {
    'webinar': {'webinar', 'webinars'},
    'workshop': {'workshop', 'workshops'},
    # Events are shared work for both hosted-session teams. An Events team, if
    # present, retains its own access; actions still require an Event grant.
    'event': {'event', 'events', 'webinar', 'webinars', 'workshop', 'workshops'},
}

# (key, label) — labels are shown in the grant UI.
CAPABILITIES = [
    ('view', 'View webinars'),
    ('edit_event', 'Edit event details'),
    ('manage_questions', 'Manage form questions'),
    ('manage_registrations', 'Manage registrations'),
    ('send_emails', 'Send emails & certificates'),
    ('manage_meeting', 'Manage meeting link'),
    ('manage_speakers', 'Manage speakers'),
]
CAP_KEYS = [k for k, _ in CAPABILITIES]


def _is_org_admin(user):
    if not user or not getattr(user, 'is_authenticated', False) or not getattr(user, 'is_active', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    if user.groups.filter(name__in=['Admins', 'Advisory']).exists():
        return True
    m = access.get_member_for_user(user)
    return bool(m and (m.portal_role or '').lower() in ('admin', 'advisory'))


def _leads_webinar(member, portal_kind='webinar'):
    """Leads or co-leads either portal department.

    Resolved through access.led_department_names — the ONE place leadership
    is decided (links first, so renames don't strip it) — and compared
    case-insensitively, so a department row named "webinars" counts the same
    as "Webinars" (audit gaps R1 + R2; the old exact name__in query here
    missed both cases).
    """
    if not member:
        return False
    led = {str(d).strip().lower() for d in access.led_department_names(member)}
    return bool(led & PORTAL_DEPARTMENTS.get(portal_kind, set()))


def _in_portal_dept(member, portal_kind='webinar'):
    """Sits in the Webinar or Workshop department (read-only by default)."""
    if not member:
        return False
    assigned = {str(d).strip().lower() for d in (member.assigned_departments or [])}
    return bool(assigned & PORTAL_DEPARTMENTS.get(portal_kind, set()))


def grantable_departments(user, portal_kind='webinar'):
    """Departments whose grants this lead or co-lead may change.

    None means an org-wide Superuser/Admin/Advisory grant manager. The caller
    must still check can_grant before using this to select members.
    """
    if (portal_kind not in PORTAL_DEPARTMENTS or not user or
            not getattr(user, 'is_authenticated', False) or
            not getattr(user, 'is_active', False)):
        return set()
    if _is_org_admin(user):
        return None
    member = access.get_member_for_user(user)
    led = {str(name).strip().lower() for name in access.led_department_names(member)}
    return led & PORTAL_DEPARTMENTS[portal_kind]


def can_grant_member(user, member, portal_kind='webinar'):
    departments = grantable_departments(user, portal_kind)
    if departments is None:
        return True
    assigned = {str(name).strip().lower() for name in (member.assigned_departments or [])}
    return bool(departments & assigned)


def can_grant(user, portal_kind='webinar'):
    """Who may grant/revoke portal access to others.

    Org-wide Superuser/Admin/Advisory may manage any verified member. Leads and
    co-leads may manage only members of departments they actually lead.
    """
    if portal_kind not in ('webinar', 'workshop', 'event'):
        return False
    departments = grantable_departments(user, portal_kind)
    return departments is None or bool(departments)


def member_capabilities(user, portal_kind='webinar'):
    """The set of webinar capability keys this user has."""
    if (portal_kind not in PORTAL_DEPARTMENTS or not user or
            not getattr(user, 'is_authenticated', False) or
            not getattr(user, 'is_active', False)):
        return set()
    if _is_org_admin(user):
        return set(CAP_KEYS)
    member = access.get_member_for_user(user)
    if not member and portal_kind != 'event':
        return set()
    if member and _leads_webinar(member, portal_kind):
        return set(CAP_KEYS)
    caps = set()
    if member and _in_portal_dept(member, portal_kind):
        caps.add('view')   # read-only until a lead or superadmin grants more
    if portal_kind == 'event':
        # Existing Event model editors keep the page they could use before the
        # portal moved; Webinar and Workshop grants still give no Event access.
        if user.has_perm('tiesverse_app.view_event'):
            caps.add('view')
        if any(user.has_perm(f'tiesverse_app.{action}_event')
               for action in ('add', 'change', 'delete')):
            caps.update(('view', 'edit_event'))
    grant_model = {'webinar': WebinarAccess, 'workshop': WorkshopAccess, 'event': EventAccess}[portal_kind]
    wa = grant_model.objects.filter(member=member).first() if member else None
    if wa:
        granted = {c for c in (wa.capabilities or []) if c in CAP_KEYS}
        if granted:
            granted.add('view')   # any capability implies being able to view
        caps.update(granted)
    return caps


def webinar_can(user, cap, portal_kind='webinar'):
    return cap in member_capabilities(user, portal_kind)


def allowed_portal_kinds(user, cap='view'):
    """Kinds available through event-portal grants, with no cross-kind fallthrough."""
    return {kind for kind in ('webinar', 'workshop') if webinar_can(user, cap, kind)}


class WebinarEventPermission(BasePermission):
    """Reads need 'view'; writes need 'edit_event'. Used on the event viewsets."""
    message = 'You do not have permission to edit webinar events.'

    def has_permission(self, request, view):
        if request.method in ('GET', 'HEAD', 'OPTIONS'):
            return webinar_can(request.user, 'view')
        return webinar_can(request.user, 'edit_event')


class EventSpeakerPermission(BasePermission):
    """Speakers: either the webinar capability OR the Django model permission.

    Guest speakers are edited from the webinar screen's Guest Speaker tab, but
    the endpoint behind it belongs to tiesverse_app and was gated purely on
    Django model permissions. Granting somebody "Manage speakers" in the
    webinar access grid therefore changed nothing, and they were refused by a
    tab the grid said they could use.

    Both authorities are accepted rather than replacing one with the other, so
    existing model-permission holders (the landing-page editors, who add
    speakers with no webinar attached) keep working exactly as before.
    """
    message = 'You do not have permission to manage speakers.'

    _PERMS = {
        'GET': 'tiesverse_app.view_eventspeaker',
        'POST': 'tiesverse_app.add_eventspeaker',
        'PUT': 'tiesverse_app.change_eventspeaker',
        'PATCH': 'tiesverse_app.change_eventspeaker',
        'DELETE': 'tiesverse_app.delete_eventspeaker',
    }

    def has_permission(self, request, view):
        user = request.user
        if not getattr(user, 'is_authenticated', False):
            return False
        if request.method in ('OPTIONS', 'HEAD'):
            return True
        if request.method in ('GET',):
            if allowed_portal_kinds(user, 'view') or allowed_portal_kinds(user, 'manage_speakers'):
                return True
        elif allowed_portal_kinds(user, 'manage_speakers'):
            return True
        perm = self._PERMS.get(request.method)
        return bool(perm and user.has_perm(perm))


def require_webinar_cap(cap, public_read=False):
    """Decorator for @api_view functions — 403 unless the caller has `cap`.

    public_read=True leaves GET open to anyone. Some of these endpoints serve
    the public website as well as the admin: the form schema has to be
    readable by a visitor filling the registration form, while only an admin
    may change it. Without this the capability check ran on every method and
    silently 403'd the website, which then fell back to its built-in fields
    and never showed the custom questions.
    """
    def deco(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if public_read and request.method in ('GET', 'HEAD', 'OPTIONS'):
                return view(request, *args, **kwargs)
            data = request.query_params if request.method in ('GET', 'HEAD') else request.data
            if not hasattr(data, 'get'):
                return Response({'error': 'Expected an object.'}, status=400)
            event_key = data.get('event_key') or data.get('event_id')
            event_pk = data.get('event_pk')
            declared = data.get('portal_kind') or (
                'event' if data.get('event_type') == 'event' else None)
            registration_id = data.get('registration_id')
            registration_ids = data.get('ids') if request.path.rstrip('/').endswith('/mark-attended') else None
            if registration_ids:
                if not isinstance(registration_ids, list) or len(registration_ids) > 1000:
                    return Response({'error': 'Invalid registration ids.'}, status=400)
                from webinar_app import turso_client
                from webinar_app.views import _registrations_for_portal
                try:
                    parsed_ids = [int(value) for value in registration_ids]
                    id_params = {f'id{i}': value for i, value in enumerate(parsed_ids)}
                    placeholders = ', '.join(f':id{i}' for i in range(len(parsed_ids)))
                    selected_rows = turso_client.execute(
                        f'SELECT * FROM registrations WHERE id IN ({placeholders})', id_params,
                    ) or []
                except (TypeError, ValueError):
                    return Response({'error': 'Invalid registration ids.'}, status=400)
                except turso_client.TursoError:
                    return Response({'error': 'Could not verify registrations.'}, status=503)
                matching_kinds = [kind for kind in ('webinar', 'workshop', 'event')
                                  if len(_registrations_for_portal(selected_rows, kind)) == len(set(parsed_ids))]
                if len(matching_kinds) != 1:
                    return Response({'error': 'Registrations span portals or are missing.'}, status=403)
                if declared and declared != matching_kinds[0]:
                    return Response({'error': 'Registrations belong to another portal.'}, status=403)
                declared = matching_kinds[0]
            unscoped_read = (request.method == 'GET' and request.path.rstrip('/').endswith((
                '/registrations', '/registrations-full', '/certificates',
                '/master-sheet', '/source-analytics',
            )))
            unscoped_sync = (request.method == 'POST' and request.path.rstrip('/').endswith('/sync-payments'))
            workshop_coupon_list = (request.method == 'GET'
                                    and request.path.rstrip('/').endswith('/coupons'))
            if unscoped_sync or workshop_coupon_list or (
                    unscoped_read and (request.path.rstrip('/').endswith('/registrations')
                                       or not data.get('event_key'))):
                event_key = event_pk = None
            coupon_id = kwargs.get('coupon_id')
            if coupon_id:
                from webinar_app import turso_client
                try:
                    coupon_rows = turso_client.execute(
                        'SELECT event_type FROM coupons WHERE id=:id LIMIT 1',
                        {'id': coupon_id},
                    ) or []
                except turso_client.TursoError:
                    return Response({'error': 'Could not verify this coupon.'}, status=503)
                if not coupon_rows:
                    return Response({'error': 'Coupon not found.'}, status=404)
                resource_kind = coupon_rows[0].get('event_type')
                if resource_kind not in ('webinar', 'workshop', 'event'):
                    return Response({'error': 'Invalid coupon target.'}, status=400)
                if declared and declared != resource_kind:
                    return Response({'error': 'Coupon belongs to another portal.'}, status=403)
                declared = resource_kind
            if registration_id:
                from webinar_app import turso_client
                from webinar_app.views import _registrations_for_portal
                try:
                    registration_rows = turso_client.execute(
                        'SELECT * FROM registrations WHERE id=:id LIMIT 1',
                        {'id': registration_id},
                    ) or []
                except turso_client.TursoError:
                    return Response({'error': 'Could not verify this registration.'}, status=503)
                if not registration_rows:
                    return Response({'error': 'Registration not found.'}, status=404)
                matches = [kind for kind in ('webinar', 'workshop', 'event')
                           if _registrations_for_portal(registration_rows, kind)]
                if len(matches) != 1:
                    return Response({'error': 'Registration portal is ambiguous.'}, status=403)
                if declared and declared != matches[0]:
                    return Response({'error': 'Registration belongs to another portal.'}, status=403)
                declared = matches[0]
            if not event_key and not event_pk and kwargs.get('pk'):
                from webinar_app.models import EventFormQuestion, EventFormSection
                resource_model = (EventFormQuestion if '/form-questions/' in request.path else
                                  EventFormSection if '/form-sections/' in request.path else None)
                resource = resource_model.objects.filter(pk=kwargs['pk']).first() if resource_model else None
                if resource:
                    event_key = resource.event_key
                    if resource.event_type in ('webinar', 'workshop', 'event'):
                        declared = resource.event_type
            if '/reorder/' in request.path and not event_key:
                from webinar_app.models import EventFormQuestion, EventFormSection
                resource_model = EventFormQuestion if '/form-questions/' in request.path else EventFormSection
                try:
                    ids = [int(item.get('id')) for item in (data.get('items') or [])]
                except (AttributeError, TypeError, ValueError):
                    return Response({'error': 'Invalid items.'}, status=400)
                resources = list(resource_model.objects.filter(pk__in=ids))
                event_keys = {(item.event_key, item.event_type) for item in resources}
                if len(resources) != len(set(ids)) or len(event_keys) != 1:
                    return Response({'error': 'Items must belong to one event.'}, status=403)
                event_key, event_type = event_keys.pop()
                if event_type in ('webinar', 'workshop', 'event'):
                    declared = event_type
            event = None
            if event_key or event_pk:
                # The shared URL namespace is historical. The event record,
                # rather than an untrusted client-side portal label, decides
                # which capability must be held.
                from webinar_app.views import _find_event_registration
                try:
                    event = _find_event_registration(event_key, event_pk)
                except (TypeError, ValueError):
                    event = None
            if not event and event_key and declared is None:
                from tiesverse_app.models import Event, EventRegistration
                from django.utils.text import slugify
                ordinary = [item for item in Event.objects.all()
                            if str(item.pk) == str(event_key)
                            or str(item.title or '').casefold() == str(event_key).casefold()
                            or slugify(item.title or '') == str(event_key)]
                hosted = any(str(item.pk) == str(event_key)
                             or str(item.title or '').casefold() == str(event_key).casefold()
                             or slugify(item.title or '') == str(event_key)
                             for item in EventRegistration.objects.all())
                if len(ordinary) == 1 and not hosted:
                    declared = 'event'
            if declared and declared not in ('webinar', 'workshop', 'event'):
                return Response({'error': 'Invalid portal kind.'}, status=400)
            if not event and event_key and declared == 'event':
                from tiesverse_app.models import Event
                from django.utils.text import slugify
                candidates = Event.objects.filter(title__iexact=str(event_key))
                if not candidates.exists():
                    candidates = [item for item in Event.objects.all()
                                  if str(item.pk) == str(event_key) or slugify(item.title) == str(event_key)]
                if len(candidates) != 1:
                    return Response({'error': 'Event not found or ambiguous.'}, status=404)
            if not event and event_key and declared != 'event':
                from tiesverse_app.models import Event
                from django.utils.text import slugify
                if any(str(item.pk) == str(event_key) or slugify(item.title) == str(event_key)
                       for item in Event.objects.all()):
                    return Response({'error': 'Event belongs to another portal.'}, status=403)
            if declared == 'workshop' and not event and not registration_id and not registration_ids and not coupon_id and not workshop_coupon_list and not unscoped_read and not unscoped_sync:
                return Response({'error': 'Workshop not found.'}, status=404)
            if event and declared and declared != event.kind:
                return Response({'error': 'Event belongs to another portal.'}, status=403)
            portal_kind = event.kind if event else declared or 'webinar'
            if not webinar_can(request.user, cap, portal_kind):
                return Response(
                    {'error': f'You do not have permission to {cap.replace("_", " ")} for {portal_kind}s.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return view(request, *args, **kwargs)
        return wrapped
    return deco


class EventRegistrationPermission(BasePermission):
    """Webinar listings: the webinar capability OR the Django model permission.

    The Webinars & Workshops screen reads /api/landing/event_registrations,
    which lives in tiesverse_app and was gated purely on Django model
    permissions. A member granted portal capabilities therefore saw the menu
    appear and every listing 403 behind it — an empty "No webinars yet" screen
    that looked like there was no data rather than no access.

    Both authorities are accepted rather than one replacing the other, so the
    landing-page editors who manage these rows by model permission keep
    working exactly as before.

    Reads need 'view' (which every portal-department member has); writes need
    'edit_event', matching WebinarEventPermission so the two screens cannot
    disagree about who may change a listing.
    """
    message = 'You do not have permission to manage webinar listings.'

    # Overridden by subclasses for other models; the shape is identical.
    _MODEL = 'eventregistration'

    @property
    def _PERMS(self):
        m = self._MODEL
        return {
            'GET': f'tiesverse_app.view_{m}',
            'POST': f'tiesverse_app.add_{m}',
            'PUT': f'tiesverse_app.change_{m}',
            'PATCH': f'tiesverse_app.change_{m}',
            'DELETE': f'tiesverse_app.delete_{m}',
        }

    def has_permission(self, request, view):
        user = request.user
        if not getattr(user, 'is_authenticated', False):
            return False
        if request.method in ('OPTIONS', 'HEAD'):
            return True
        if request.method == 'GET':
            if allowed_portal_kinds(user, 'view'):
                return True
        elif allowed_portal_kinds(user, 'edit_event'):
            return True
        perm = self._PERMS.get(request.method)
        return bool(perm and user.has_perm(perm))


class EventPermission(EventRegistrationPermission):
    """Ordinary Event grants never inherit Webinar or Workshop grants."""
    _MODEL = 'event'

    def has_permission(self, request, view):
        user = request.user
        if not getattr(user, 'is_authenticated', False):
            return False
        if request.method in ('OPTIONS', 'HEAD'):
            return True
        cap = 'view' if request.method == 'GET' else 'edit_event'
        perm = self._PERMS.get(request.method)
        return webinar_can(user, cap, 'event') or bool(perm and user.has_perm(perm))
