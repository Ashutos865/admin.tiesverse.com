import datetime
import json
import logging
import re
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.utils.text import slugify
from rest_framework import viewsets, status
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, DjangoModelPermissions, IsAuthenticated
from rest_framework.throttling import AnonRateThrottle
from rest_framework.response import Response

from django.db import models
from .models import (WebinarEvent, RegistrationForm, CalendarEvent, ShareEvent,
                     WebinarReminderSchedule,
                     EventFormQuestion, EventFormSection, DEFAULT_SECTIONS)
from .serializers import (
    WebinarEventSerializer, RegistrationFormSerializer,
    CalendarEventSerializer, EventFormQuestionSerializer, EventFormSectionSerializer,
)
from . import turso_client
# Crew comp is an ADD-ON to registration, never a dependency of it. If this
# module is unavailable for any reason (a bad deploy, a missing career_app),
# registration must keep working and simply charge everyone — the fallback
# below guarantees that rather than 500-ing the whole payment flow.
try:
    from .crew_comp import crew_free_access
except Exception:  # noqa: BLE001
    logging.getLogger(__name__).exception('[crew-comp] unavailable; charging all registrants')
    def crew_free_access(_email):  # noqa: D103
        return None
from . import razorpay_client
from .ses_email import send_registration_confirmation
from .event_email import (
    CERTIFICATE_EMAIL_KEY, CERTIFICATE_EMAIL_SUBJECT, EVENT_FROM_EMAIL, sender_for_kind,
    render_certificate_email,
)
from .webinar_access import (
    require_webinar_cap, member_capabilities, can_grant, webinar_can, WebinarEventPermission,
    CAPABILITIES, CAP_KEYS,
)

logger = logging.getLogger(__name__)


class StaffModelPermissions(DjangoModelPermissions):
    perms_map = {
        'GET': ['%(app_label)s.view_%(model_name)s'],
        'OPTIONS': [], 'HEAD': [],
        'POST': ['%(app_label)s.add_%(model_name)s'],
        'PUT': ['%(app_label)s.change_%(model_name)s'],
        'PATCH': ['%(app_label)s.change_%(model_name)s'],
        'DELETE': ['%(app_label)s.delete_%(model_name)s'],
    }


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc)


def _parse_coupon_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=datetime.timezone.utc)
        return parsed.astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def _coupon_by_code(code):
    rows = turso_client.execute(
        'SELECT * FROM coupons WHERE UPPER(code)=UPPER(:code) LIMIT 1',
        {'code': str(code or '').strip()},
    )
    return rows[0] if rows else None


def _resolve_hosted_price(event_id, event_title, event_type):
    """Authoritative INR price from EventRegistration (turso_db) — the SAME source
    the public website lists from — never from the browser.

    Matches on the event title (case-insensitive) first, then falls back to a slug
    match, so underscores/case in the title never break verification.
    """
    from tiesverse_app.models import EventRegistration

    title = str(event_title or '').strip()
    eid = str(event_id or '').strip().lower()
    try:
        match = EventRegistration.objects.using('turso_db').filter(title__iexact=title).first()
        if not match and eid:
            for e in EventRegistration.objects.using('turso_db').all():
                if slugify(e.title or '').lower() == eid:
                    match = e
                    break
        if not match:
            return None
        if _hosted_registration_closed(match):
            return None
        return max(Decimal(str(match.price or 0)), Decimal('0'))
    except Exception as exc:
        logger.warning('Could not resolve hosted price: %s', exc)
        return None


def _hosted_registration_closed(event, now=None):
    """Close checkout before the first session starts, in the event's IST time."""
    if event.status == 'past' or not event.start_date:
        return True

    clock = re.search(r'\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b', event.time_tz or '', re.I)
    hour = int(clock.group(1)) % 12 + (12 if clock.group(3).lower() == 'pm' else 0) if clock else 0
    minute = int(clock.group(2) or 0) if clock else 0
    if hour > 23 or minute > 59:
        hour, minute = 0, 0
    start = datetime.datetime.combine(
        event.start_date, datetime.time(hour, minute), tzinfo=ZoneInfo('Asia/Kolkata'),
    )
    return (now or _utcnow()) >= start - datetime.timedelta(minutes=30)


# The hosted sessions table holds webinars and workshops side by side, and the
# public site calls them by different names. For a coupon they are one family:
# what actually pins a coupon to a session is its event_id.
_SESSION_TYPES = {'webinar', 'workshop'}


def _same_session_family(stored, requested):
    """True when a stored coupon type may serve a requested one."""
    a = str(stored or '').strip().lower()
    b = str(requested or '').strip().lower()
    if a == b:
        return True
    return a in _SESSION_TYPES and b in _SESSION_TYPES


def _evaluate_coupon(code, event_id, event_title, event_type, base_amount, email=''):
    coupon = _coupon_by_code(code)
    if not coupon:
        return None, 'Coupon code was not found.'

    normalized_type = str(event_type or 'event').strip().lower()
    request_keys = {
        str(event_id or '').strip().lower(),
        slugify(str(event_title or '')).lower(),
    }
    # A webinar and a workshop are the same kind of thing here — both live in
    # the hosted events table and are booked through the same checkout. The
    # website sends 'workshop' for one, so an exact comparison rejected every
    # coupon made for a workshop, whichever of the two words happened to be
    # stored. The event_id still has to match, so this does not let a coupon
    # cross to a different session.
    if not _same_session_family(coupon.get('event_type'), normalized_type) \
            or str(coupon.get('event_id') or '').lower() not in request_keys:
        return None, 'This coupon is not valid for the selected event or webinar.'

    if str(coupon.get('active') or '0') != '1':
        return None, 'This coupon has been paused.'
    bound_email = str(coupon.get('recipient_email') or '').strip().lower()
    if bound_email and bound_email != str(email or '').strip().lower():
        return None, 'This personal coupon is valid only for the email it was sent to.'

    now = _utcnow()
    starts_at = _parse_coupon_datetime(coupon.get('starts_at'))
    expires_at = _parse_coupon_datetime(coupon.get('expires_at'))
    if starts_at and now < starts_at:
        return None, 'This coupon is not active yet.'
    if expires_at and now >= expires_at:
        return None, 'This coupon has expired.'

    max_redemptions = int(coupon['max_redemptions']) if coupon.get('max_redemptions') not in (None, '') else None
    redeemed_count = int(coupon.get('redeemed_count') or 0)
    if max_redemptions is not None and redeemed_count >= max_redemptions:
        reserved_for_this_checkout = bool(email and turso_client.execute(
            "SELECT id FROM registrations WHERE lower(email)=lower(:email) "
            "AND event_id=:event_id AND upper(coupon_code)=upper(:code) "
            "AND coupon_redeemed=1 AND payment_status IN ('pending','failed') LIMIT 1",
            {'email': email, 'event_id': event_id, 'code': code}))
        if not reserved_for_this_checkout:
            return None, 'This coupon has reached its registration limit.'

    try:
        base = max(Decimal(str(base_amount)), Decimal('0'))
        value = max(Decimal(str(coupon.get('discount_value') or 0)), Decimal('0'))
    except InvalidOperation:
        return None, 'Coupon pricing is invalid.'

    if coupon.get('discount_type') == 'percent':
        discount = base * min(value, Decimal('100')) / Decimal('100')
    else:
        discount = min(value, base)
    final_amount = max(base - discount, Decimal('0'))

    return {
        **coupon,
        'discount_amount': discount.quantize(Decimal('0.01')),
        'final_amount': final_amount.quantize(Decimal('0.01')),
    }, None


def _reserve_coupon(coupon_id):
    rows = turso_client.execute(
        """UPDATE coupons
           SET redeemed_count=redeemed_count+1, updated_at=:updated_at
           WHERE id=:id AND active=1
             AND (max_redemptions IS NULL OR redeemed_count < max_redemptions)
           RETURNING id, redeemed_count""",
        {'id': coupon_id, 'updated_at': _utcnow().isoformat()},
    )
    return bool(rows)


def _release_coupon(code):
    if not code:
        return
    turso_client.execute(
        """UPDATE coupons
           SET redeemed_count=CASE WHEN redeemed_count > 0 THEN redeemed_count-1 ELSE 0 END,
               updated_at=:updated_at
           WHERE UPPER(code)=UPPER(:code)""",
        {'code': code, 'updated_at': _utcnow().isoformat()},
    )


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def coupons(request):
    """List or create event-specific coupons in hosted Turso."""
    from tiesverse_app.models import Event
    turso_client.setup_tables()
    if request.method == 'GET':
        rows = turso_client.execute('SELECT * FROM coupons ORDER BY created_at DESC')
        portal_kind = request.query_params.get('portal_kind') or 'webinar'
        rows = [row for row in rows if row.get('event_type') == portal_kind]
        return Response({'rows': rows, 'count': len(rows)})

    data = request.data
    code = str(data.get('code') or '').strip().upper()
    event_id = str(data.get('event_id') or '').strip()
    event_title = str(data.get('event_title') or '').strip()
    event_type = str(data.get('event_type') or '').strip().lower()
    discount_type = str(data.get('discount_type') or 'percent').strip().lower()
    try:
        discount_value = Decimal(str(data.get('discount_value')))
    except (InvalidOperation, TypeError):
        return Response({'error': 'Enter a valid discount value.'}, status=400)

    if not code or not event_id or not event_title \
            or event_type not in ('event', 'webinar', 'workshop'):
        return Response({'error': 'Code and a valid event, webinar or workshop '
                                  'target are required.'}, status=400)
    if event_type in ('webinar', 'workshop'):
        target = _find_event_registration(event_id)
        if target is None or target.kind != event_type:
            return Response({'error': 'Coupon target does not match this portal.'}, status=400)
    elif not any(slugify(item.title or '') == event_id for item in Event.objects.all()):
        return Response({'error': 'Event target does not exist.'}, status=400)
    if not webinar_can(request.user, 'manage_registrations', event_type):
        return Response({'error': 'No access to this coupon target.'}, status=403)
    if discount_type not in ('percent', 'fixed') or discount_value <= 0:
        return Response({'error': 'Discount must be a positive percentage or fixed amount.'}, status=400)
    if discount_type == 'percent' and discount_value > 100:
        return Response({'error': 'Percentage discounts cannot exceed 100%.'}, status=400)

    max_redemptions = str(data.get('max_redemptions') or '').strip()
    if max_redemptions and (not max_redemptions.isdigit() or int(max_redemptions) < 1):
        return Response({'error': 'Registration limit must be at least 1.'}, status=400)

    starts_at = str(data.get('starts_at') or '').strip()
    expires_at = str(data.get('expires_at') or '').strip()
    if starts_at and not _parse_coupon_datetime(starts_at):
        return Response({'error': 'Start date is invalid.'}, status=400)
    if expires_at and not _parse_coupon_datetime(expires_at):
        return Response({'error': 'Expiry date is invalid.'}, status=400)
    if starts_at and expires_at and _parse_coupon_datetime(starts_at) >= _parse_coupon_datetime(expires_at):
        return Response({'error': 'Expiry must be later than the start date.'}, status=400)

    now = _utcnow().isoformat()
    try:
        turso_client.execute(
            """INSERT INTO coupons
               (code,event_id,event_title,event_type,discount_type,discount_value,
                starts_at,expires_at,max_redemptions,redeemed_count,active,is_test,
                created_at,updated_at)
               VALUES (:code,:event_id,:event_title,:event_type,:discount_type,:discount_value,
                       NULLIF(:starts_at,''),NULLIF(:expires_at,''),NULLIF(:max_redemptions,''),
                       0,:active,:is_test,:created_at,:updated_at)""",
            {
                'code': code, 'event_id': event_id, 'event_title': event_title,
                'event_type': event_type, 'discount_type': discount_type,
                'discount_value': str(discount_value), 'starts_at': starts_at,
                'expires_at': expires_at, 'max_redemptions': max_redemptions,
                'active': 1 if data.get('active', True) else 0,
                # A rehearsal coupon: everything runs, nothing is recorded.
                'is_test': 1 if data.get('is_test') else 0,
                'created_at': now, 'updated_at': now,
            },
        )
    except turso_client.TursoError as exc:
        if 'UNIQUE' in str(exc).upper():
            return Response({'error': 'That coupon code already exists.'}, status=409)
        return Response({'error': str(exc)}, status=503)
    return Response(_coupon_by_code(code), status=201)


@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def coupon_detail(request, coupon_id):
    from tiesverse_app.models import Event
    turso_client.setup_tables()
    rows = turso_client.execute('SELECT * FROM coupons WHERE id=:id LIMIT 1', {'id': coupon_id})
    if not rows:
        return Response({'error': 'Coupon not found.'}, status=404)
    existing = rows[0]
    existing_kind = existing.get('event_type')
    if not webinar_can(request.user, 'manage_registrations', existing_kind):
        return Response({'error': 'No access to this coupon.'}, status=403)

    if request.method == 'DELETE':
        turso_client.execute('DELETE FROM coupons WHERE id=:id', {'id': coupon_id})
        return Response(status=204)

    data = request.data
    allowed = {
        'code', 'event_id', 'event_title', 'event_type', 'discount_type',
        'discount_value', 'starts_at', 'expires_at', 'max_redemptions', 'active',
        'is_test',
    }
    merged = {**existing, **{key: data[key] for key in allowed if key in data}}
    code = str(merged.get('code') or '').strip().upper()
    event_type = str(merged.get('event_type') or '').lower()
    discount_type = str(merged.get('discount_type') or '').lower()
    try:
        discount_value = Decimal(str(merged.get('discount_value')))
    except InvalidOperation:
        return Response({'error': 'Enter a valid discount value.'}, status=400)
    if not code or event_type not in ('event', 'webinar', 'workshop') or discount_type not in ('percent', 'fixed'):
        return Response({'error': 'Coupon settings are invalid.'}, status=400)
    target_kind = event_type
    if not webinar_can(request.user, 'manage_registrations', target_kind):
        return Response({'error': 'No access to this coupon target.'}, status=403)
    if event_type in ('webinar', 'workshop'):
        target = _find_event_registration(merged.get('event_id'))
        if target is None or target.kind != event_type:
            return Response({'error': 'Coupon target does not match this portal.'}, status=400)
    elif not any(slugify(item.title or '') == str(merged.get('event_id') or '')
                 for item in Event.objects.all()):
        return Response({'error': 'Event target does not exist.'}, status=400)
    if discount_value <= 0 or (discount_type == 'percent' and discount_value > 100):
        return Response({'error': 'Discount value is outside the allowed range.'}, status=400)

    starts_at = str(merged.get('starts_at') or '').strip()
    expires_at = str(merged.get('expires_at') or '').strip()
    max_redemptions = str(merged.get('max_redemptions') or '').strip()
    if max_redemptions and (not max_redemptions.isdigit() or int(max_redemptions) < 1):
        return Response({'error': 'Registration limit must be at least 1.'}, status=400)
    if starts_at and expires_at and (
        not _parse_coupon_datetime(starts_at)
        or not _parse_coupon_datetime(expires_at)
        or _parse_coupon_datetime(starts_at) >= _parse_coupon_datetime(expires_at)
    ):
        return Response({'error': 'Coupon schedule is invalid.'}, status=400)

    try:
        turso_client.execute(
            """UPDATE coupons SET
                 code=:code,event_id=:event_id,event_title=:event_title,event_type=:event_type,
                 discount_type=:discount_type,discount_value=:discount_value,
                 starts_at=NULLIF(:starts_at,''),expires_at=NULLIF(:expires_at,''),
                 max_redemptions=NULLIF(:max_redemptions,''),active=:active,
                 is_test=:is_test,updated_at=:updated_at
               WHERE id=:id""",
            {
                'id': coupon_id, 'code': code,
                'event_id': str(merged.get('event_id') or ''),
                'event_title': str(merged.get('event_title') or ''),
                'event_type': event_type, 'discount_type': discount_type,
                'discount_value': str(discount_value), 'starts_at': starts_at,
                'expires_at': expires_at, 'max_redemptions': max_redemptions,
                'active': 1 if str(merged.get('active')).lower() in ('1', 'true') else 0,
                'is_test': 1 if str(merged.get('is_test')).lower() in ('1', 'true') else 0,
                'updated_at': _utcnow().isoformat(),
            },
        )
    except turso_client.TursoError as exc:
        if 'UNIQUE' in str(exc).upper():
            return Response({'error': 'That coupon code already exists.'}, status=409)
        return Response({'error': str(exc)}, status=503)
    return Response(turso_client.execute('SELECT * FROM coupons WHERE id=:id', {'id': coupon_id})[0])


@api_view(['POST'])
@permission_classes([AllowAny])
def validate_coupon(request):
    turso_client.setup_tables()
    data = request.data
    base_amount = _resolve_hosted_price(
        data.get('event_id'), data.get('event_title'), data.get('event_type'),
    )
    if base_amount is None or base_amount <= 0:
        return Response({'valid': False, 'error': 'The paid event price could not be verified.'}, status=400)
    result, error = _evaluate_coupon(
        data.get('code'), data.get('event_id'), data.get('event_title'),
        data.get('event_type'), base_amount, data.get('email'),
    )
    if error:
        return Response({'valid': False, 'error': error}, status=400)
    return Response({
        'valid': True,
        'code': result['code'],
        'discount_type': result['discount_type'],
        'discount_value': result['discount_value'],
        'discount_amount': str(result['discount_amount']),
        'final_amount': str(result['final_amount']),
        'remaining_uses': (
            None if result.get('max_redemptions') in (None, '')
            else max(int(result['max_redemptions']) - int(result.get('redeemed_count') or 0), 0)
        ),
    })


# ── share nudge (post-registration "invite a friend") ──────────────────

class _ShareThrottle(AnonRateThrottle):
    scope = 'public_form'          # reuse the existing public rate, 20/min per IP


def _sharer_identity(email):
    """Who is sharing: crew, or a member of the public?

    Resolved SERVER-side from the email. The browser sends an address; it does
    not get to declare itself crew — the same rule the free-seat check follows.
    Returns a dict ready to stamp onto the ShareEvent row.
    """
    email = (email or '').strip().lower()
    out = {
        'sharer_kind': ShareEvent.KIND_PUBLIC,
        'sharer_crew_id': '', 'sharer_member_id': None,
        'sharer_name': '', 'sharer_organization': '',
    }
    if not email or '@' not in email:
        return out

    # 1) Crew? crew_free_access matches only CURRENT (ACTIVE) crew, which is
    #    deliberately the same definition used for free seats — one rule, not two.
    try:
        from .crew_comp import crew_free_access
        crew = crew_free_access(email)
    except Exception:  # noqa: BLE001 — a lookup failure must not lose the share
        crew = None
    if crew:
        out.update(sharer_kind=ShareEvent.KIND_CREW,
                   sharer_crew_id=crew.get('crew_id') or '',
                   sharer_member_id=crew.get('id'),
                   sharer_name=crew.get('name') or '')
        return out

    # 2) Not crew — name them from their own registration, which is the only
    #    place we know them from. Most recent row wins (their latest details).
    try:
        rows = turso_client.execute(
            'SELECT name, organization FROM registrations '
            'WHERE lower(trim(email))=:e ORDER BY id DESC LIMIT 1', {'e': email}) or []
        if rows:
            out['sharer_name'] = (rows[0].get('name') or '').strip()
            out['sharer_organization'] = (rows[0].get('organization') or '').strip()
    except Exception:  # noqa: BLE001 — unnamed is fine; the click still counts
        pass
    return out


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([_ShareThrottle])
def share_click(request):
    """Record one press of a share button, with the sharer resolved to crew or public.

    Fire-and-forget by design: the response never blocks the share itself, and a
    failure here must never cost the user their share action.
    """
    data = request.data or {}
    email = str(data.get('email') or '').strip().lower()
    source = str(data.get('source') or '')[:32]

    # A share from the EVENT PAGE has no email — the visitor may never have
    # registered, and may never. Those are recorded anonymously rather than
    # rejected, because a share is worth counting whoever made it. Only a
    # malformed address is refused: an address that is present must be usable,
    # or crew attribution would silently degrade to 'public'.
    if email and '@' not in email:
        return Response({'ok': False, 'error': 'That email is not valid.'}, status=400)

    channel = str(data.get('channel') or '')[:24]
    identity = _sharer_identity(email)
    try:
        ShareEvent.objects.create(
            sharer_email=email,
            event_id=str(data.get('event_id') or '')[:255],
            event_title=str(data.get('event_title') or '')[:255],
            channel=(f'{channel}:{source}' if source else channel)[:24],
            ip=(request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip()
                or request.META.get('REMOTE_ADDR', ''))[:64],
            **identity,
        )
    except Exception as exc:  # noqa: BLE001 — telemetry must never break the UI
        logger.warning('share_click write failed for %s: %s', email, exc)
        return Response({'ok': False}, status=200)

    return Response({'ok': True, 'kind': identity['sharer_kind']})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def share_analytics(request):
    """Who is sharing this event, split into crew and public.

    Two sections, deliberately not merged: a crew member sharing is team
    advocacy you can recognise; an outside attendee sharing is unpaid
    advocacy worth cultivating. One combined number would let either hide
    the other.

    GET /api/webinar/share-analytics/?event_id=<id>   (omit for all events)
    """
    event_id = (request.query_params.get('event_id') or '').strip()
    target = None
    if event_id:
        target = _find_event_registration(event_id)
        if not target:
            # Ordinary Events also use this endpoint. Keep their historical
            # analytics, while refusing an ambiguous hosted-session key that
            # could otherwise cross the Webinar/Workshop boundary.
            from tiesverse_app.models import EventRegistration
            hosted_match = any(
                event_id == str(event.pk)
                or event_id.casefold() == str(event.title or '').casefold()
                or event_id == slugify(event.title or '')
                for event in EventRegistration.objects.only('id', 'title')
            )
            if hosted_match:
                return Response({'error': 'Event is ambiguous.'}, status=404)
    qs = ShareEvent.objects.all()
    if event_id:
        qs = qs.filter(event_id=event_id)
    else:
        from tiesverse_app.models import Event, EventRegistration
        portal_kind = request.query_params.get('portal_kind') or 'webinar'
        hosted_keys = {slugify(event.title): event.kind for event in
                       EventRegistration.objects.only('title', 'kind')}
        ordinary_keys = [slugify(event.title) for event in Event.objects.all()]
        keys = (set(ordinary_keys) - set(hosted_keys)) if portal_kind == 'event' else {
            key for key, kind in hosted_keys.items() if kind == portal_kind
        }
        qs = qs.filter(event_id__in=keys)

    # Which registrations arrived through a share? The link carries
    # utm_content=<ref_code>, but until ref_codes exist we count the medium.
    referred_by_email = {}
    try:
        turso_client.setup_tables()
        sql = ("SELECT name, email, payment_status, utm_content FROM registrations "
               "WHERE lower(coalesce(utm_medium,''))='share'")
        params = {}
        if event_id:
            sql += ' AND event_id=:e'
            params['e'] = event_id
        referral_rows = turso_client.execute(sql, params) or []
        referral_rows = _registrations_for_portal(
            referral_rows, target.kind if target else
            ('event' if event_id else request.query_params.get('portal_kind') or 'webinar'))
        for r in referral_rows:
            code = (r.get('utm_content') or '').strip().lower()
            if not code:
                continue
            bucket = referred_by_email.setdefault(code, {'count': 0, 'paid': 0, 'people': []})
            bucket['count'] += 1
            if str(r.get('payment_status') or '').lower() in ('paid', 'refunded'):
                bucket['paid'] += 1
            # Who they brought. This list is what gets cleared once the event
            # is over (see purge_share_referrals); the count above survives.
            bucket['people'].append({
                'name': (r.get('name') or '').strip(),
                'email': (r.get('email') or '').strip(),
                'paid': str(r.get('payment_status') or '').lower() in ('paid', 'refunded'),
            })
    except Exception as exc:  # noqa: BLE001 — referral counts are a bonus, not the point
        logger.warning('share_analytics referral read failed: %s', exc)

    people = {}
    for ev in qs:
        key = ev.sharer_email
        p = people.get(key)
        if p is None:
            p = people[key] = {
                'email': ev.sharer_email,
                'name': ev.sharer_name or '',
                'kind': ev.sharer_kind,
                'crew_id': ev.sharer_crew_id or '',
                'member_id': ev.sharer_member_id,
                'organization': ev.sharer_organization or '',
                'shares': 0, 'channels': {}, 'last_shared': None,
                # Credit banked when the event ended and its referral list was
                # cleared. Added to whatever is still live.
                'referred_kept': ev.referred_archived or 0,
                'referred_paid_kept': ev.referred_paid_archived or 0,
            }
        p['shares'] += 1
        p['channels'][ev.channel or 'other'] = p['channels'].get(ev.channel or 'other', 0) + 1
        if p['last_shared'] is None or ev.created_at > p['last_shared']:
            p['last_shared'] = ev.created_at
        # A person who was crew at any click is shown as crew: status is
        # stamped per click, and the most recent identity wins for display.
        if ev.sharer_kind == ShareEvent.KIND_CREW:
            p['kind'] = ShareEvent.KIND_CREW
            p['crew_id'] = ev.sharer_crew_id or p['crew_id']
            p['member_id'] = ev.sharer_member_id or p['member_id']

    rows = []
    for p in people.values():
        ref = referred_by_email.get((p['email'] or '').lower(),
                                    {'count': 0, 'paid': 0, 'people': []})
        # The count is permanent credit. The list of who they brought is
        # cleared after the event, so it may legitimately be empty while
        # `referred` is not — that is the retention rule working, not data loss.
        p['referred'] = p['referred_kept'] + ref['count']
        p['referred_paid'] = p['referred_paid_kept'] + ref['paid']
        p['referred_people'] = ref['people']
        p['last_shared'] = p['last_shared'].isoformat() if p['last_shared'] else ''
        rows.append(p)

    crew = sorted([r for r in rows if r['kind'] == ShareEvent.KIND_CREW],
                  key=lambda r: (-r['referred'], -r['shares']))
    public = sorted([r for r in rows if r['kind'] != ShareEvent.KIND_CREW],
                    key=lambda r: (-r['referred'], -r['shares']))

    def totals(group):
        return {
            'people': len(group),
            'shares': sum(r['shares'] for r in group),
            'referred': sum(r['referred'] for r in group),
            'referred_paid': sum(r['referred_paid'] for r in group),
        }

    return Response({
        'event_id': event_id,
        'crew': {'rows': crew, 'totals': totals(crew)},
        'public': {'rows': public, 'totals': totals(public)},
        # Shares and referred registrations are the whole story here. What
        # happens at the event afterwards is a separate, human-run workflow.
    })


# ── public registration endpoint ─────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([AllowAny])
def register_for_event(request):
    """
    Public endpoint — no JWT required.
    Accepts: { event_id, event_title, event_type, name, email, phone, city, event_date }
    Saves to Turso, sends SES confirmation email.
    """
    data = request.data
    name = str(data.get('name') or '').strip()
    email = str(data.get('email') or '').strip().lower()
    event_title = str(data.get('event_title') or '').strip()
    event_type = str(data.get('event_type') or 'event').strip()

    if not name or not email or not event_title:
        return Response({'error': 'name, email and event_title are required'}, status=400)

    now = datetime.datetime.utcnow().isoformat()
    event_date = str(data.get('event_date') or '')

    # Bound here rather than inside the branch below: without a database there
    # is no prior row to have found, and the response reads it either way.
    existing_id = None

    if turso_client.is_configured():
        # Registering twice for the same free event is the same person, not two
        # attendees — someone re-submitting the form should update what we hold,
        # not add another row to count and mail separately.
        free_event_id = str(data.get('event_id') or '')
        reg_params = {
            'event_id':        free_event_id,
            'event_title':     event_title,
            'event_type':      event_type,
            'event_date':      event_date,
            'name':            name,
            'email':           email,
            'phone':           str(data.get('phone') or ''),
            'role':            str(data.get('role') or ''),
            'organization':    str(data.get('organization') or ''),
            'country':         str(data.get('country') or ''),
            'city':            str(data.get('city') or ''),
            'source':          str(data.get('source') or ''),
            'expectations':    str(data.get('expectations') or ''),
            'speaker_question':str(data.get('speaker_question') or ''),
            'custom_answers':  _custom_answers_json(data),
            # Trimmed: these arrive from a query string anyone can edit.
            'utm_source':      str(data.get('utm_source') or '')[:80],
            'utm_medium':      str(data.get('utm_medium') or '')[:80],
            'utm_campaign':    str(data.get('utm_campaign') or '')[:120],
            'utm_content':     str(data.get('utm_content') or '')[:120],
            'referrer':        str(data.get('referrer') or '')[:300],
            'registered_at':   now,
        }


        # Which row are we writing? An existing free row for this person and
        # event means they are re-submitting, so update it in place; anything
        # paid is left alone, since that is a financial record.
        existing_id = None
        try:
            turso_client.setup_tables()
            if free_event_id:
                prior = turso_client.execute(
                    "SELECT id FROM registrations "
                    "WHERE lower(email)=:email AND event_id=:event_id "
                    "AND (payment_required IS NULL OR payment_required=0) "
                    "ORDER BY id DESC LIMIT 1",
                    {'email': email, 'event_id': free_event_id})
                if prior:
                    existing_id = prior[0].get('id')
        except turso_client.TursoError as exc:
            # A duplicate row is untidy; a failed registration is worse.
            logger.warning('Could not check for an existing free registration: %s', exc)

        try:
            if existing_id:
                turso_client.execute(
                    """UPDATE registrations SET
                         event_title=:event_title, event_type=:event_type,
                         event_date=:event_date, name=:name, phone=:phone,
                         role=:role, organization=:organization, country=:country,
                         city=:city, source=:source, expectations=:expectations,
                         speaker_question=:speaker_question, custom_answers=:custom_answers,
                         utm_source=:utm_source, utm_medium=:utm_medium,
                         utm_campaign=:utm_campaign, utm_content=:utm_content,
                         referrer=:referrer, registered_at=:registered_at
                       WHERE id=:id""",
                    {**reg_params, 'id': existing_id},
                )
                logger.info('Updated existing free registration %s for %s',
                            existing_id, email)
            else:
                turso_client.execute(
                    """INSERT INTO registrations
                       (event_id, event_title, event_type, event_date, name, email, phone,
                        role, organization, country, city, source, expectations, speaker_question,
                        custom_answers,
                        utm_source, utm_medium, utm_campaign, utm_content, referrer, registered_at)
                       VALUES (:event_id, :event_title, :event_type, :event_date, :name, :email, :phone,
                               :role, :organization, :country, :city, :source, :expectations, :speaker_question,
                               :custom_answers,
                               :utm_source, :utm_medium, :utm_campaign, :utm_content, :referrer, :registered_at)""",
                    reg_params,
                )
        except turso_client.TursoError as exc:
            logger.error('Turso registration write failed: %s', exc)
            return Response({'error': 'Registration could not be saved. Please try again.'}, status=500)

        # FREE webinars: every registrant gets the Meet link now. PAID webinars:
        # the link is only sent after payment (see verify_payment), so skip here.
        meeting_link = _deliver_meeting_link(data.get('event_id'), event_title, email, free_only=True)
        email_sent = send_registration_confirmation(email, name, event_title, event_type, event_date, meeting_link=meeting_link)

        if email_sent:
            try:
                # On the update path last_insert_rowid() would point at whatever
                # row was inserted last, which is not this one — so use the id we
                # already know and only fall back to the rowid after an insert.
                target_id = existing_id
                if not target_id:
                    row_id = turso_client.execute('SELECT last_insert_rowid() AS id')
                    target_id = row_id[0]['id'] if row_id else None
                if target_id:
                    turso_client.execute(
                        'UPDATE registrations SET email_sent = 1 WHERE id = :id',
                        {'id': target_id},
                    )
            except turso_client.TursoError:
                pass
    else:
        logger.warning('Turso not configured — registration from %s not persisted', email)
        meeting_link = _deliver_meeting_link(data.get('event_id'), event_title, email, free_only=True)
        email_sent = send_registration_confirmation(email, name, event_title, event_type, event_date, meeting_link=meeting_link)

    # The row is updated rather than duplicated when someone registers twice,
    # which keeps the sheet clean but used to leave them with no idea it had
    # happened before. Say so; their details and the joining link are refreshed
    # either way, so this is information, not a refusal.
    return Response({
        'status': 'registered',
        'already_registered': bool(existing_id),
        'email_sent': email_sent,
    })


# ── admin-only registrations list (reads from Turso) ─────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def list_registrations(request):
    """Returns all registrations from Turso. Admin only (JWT required)."""
    if not turso_client.is_configured():
        return Response({'error': 'Turso not configured', 'rows': []}, status=503)
    try:
        turso_client.setup_tables()
        rows = turso_client.execute(
            'SELECT * FROM registrations ORDER BY registered_at DESC LIMIT 500'
        )
        portal_kind = request.query_params.get('portal_kind') or 'webinar'
        rows = _registrations_for_portal(rows, portal_kind)
        return Response({'rows': rows, 'count': len(rows)})
    except turso_client.TursoError as exc:
        logger.error('list_registrations failed: %s', exc)
        return Response({'error': str(exc), 'rows': []}, status=503)


# ── Django ORM–backed viewsets (webinar events, calendar) ────────────────────

class WebinarEventViewSet(viewsets.ModelViewSet):
    queryset = WebinarEvent.objects.all()
    serializer_class = WebinarEventSerializer
    permission_classes = [IsAuthenticated, WebinarEventPermission]

    @action(detail=True, methods=['post'], url_path='calendar-sync')
    def calendar_sync(self, request, pk=None):
        webinar = self.get_object()
        CalendarEvent.objects.update_or_create(
            webinar=webinar,
            defaults={'calendar_id': f'cal_{webinar.id}', 'sync_status': True},
        )
        return Response({'status': 'Synced with calendar'})


class CalendarEventViewSet(viewsets.ModelViewSet):
    queryset = CalendarEvent.objects.all()
    serializer_class = CalendarEventSerializer
    permission_classes = [IsAuthenticated, StaffModelPermissions]


# ── Crew free access ──────────────────────────────────────────────────────────
@api_view(['POST'])
@permission_classes([AllowAny])
def check_crew_access(request):
    """Does this email belong to a current crew member?

    Used by the registration form to show the price as free before submitting.
    Purely for display — create_payment_order re-checks server-side, so a
    forged 'yes' here buys nothing.

    Returns only a boolean and the crew ID. Deliberately no name, employment
    type or any other personnel detail: this endpoint is unauthenticated, so
    anything it returns is readable by anyone who can guess an email address.
    """
    email = str(request.data.get('email') or '').strip().lower()
    crew = crew_free_access(email)
    if not crew:
        return Response({'crew': False})
    return Response({'crew': True, 'crew_id': crew['crew_id']})


# ── Razorpay: create order ─────────────────────────────────────────────────────
@api_view(['POST'])
@permission_classes([AllowAny])
def create_payment_order(request):
    """
    Step 1 of paid registration.
    Called when the event has a price > 0.
    Returns a Razorpay order_id the frontend uses to open the checkout modal.
    """
    data = request.data
    event_id    = str(data.get('event_id') or '')
    event_title = str(data.get('event_title') or '').strip()
    event_type  = str(data.get('event_type') or 'event').strip().lower()
    name        = str(data.get('name') or '').strip()
    email       = str(data.get('email') or '').strip()
    coupon_code = str(data.get('coupon_code') or '').strip().upper()

    amount_inr = _resolve_hosted_price(event_id, event_title, event_type)

    if not event_title or not email:
        return Response({'error': 'event_title and email are required.'}, status=400)
    if amount_inr is None or amount_inr <= 0:
        return Response({'error': 'The paid event price could not be verified.'}, status=400)

    # Current TIES crew attend free.
    #
    # Resolved HERE, before any Razorpay order exists, so a crew member is never
    # sent to a payment screen. The frontend also asks (via check_crew_access)
    # so it can show the price as free, but that call is only for display —
    # this is the check that decides, because the browser is not trusted to
    # report who it is.
    #
    # Note this does NOT return early. Setting final_amount to zero lets the
    # existing `final_amount <= 0` branch below do the work: it inserts the
    # registration, delivers the meeting link and sends the confirmation.
    # Returning here instead would have marked them "free" without ever
    # registering them or sending the joining link.
    # Belt and braces: crew_free_access already swallows its own failures, but a
    # bug inside it must not become a failed registration for a paying customer.
    try:
        crew = crew_free_access(email)
    except Exception:  # noqa: BLE001
        logger.exception('[crew-comp] check failed for %s; charging normally', email)
        crew = None

    turso_client.setup_tables()
    try:
        prior_rows = turso_client.execute(
            "SELECT id,coupon_code,coupon_redeemed,razorpay_order_id FROM registrations "
            "WHERE lower(email)=lower(:email) AND event_id=:event_id "
            "AND payment_status IN ('pending','failed') ORDER BY id DESC LIMIT 1",
            {'email': email, 'event_id': event_id}) or []
    except turso_client.TursoError as exc:
        logger.warning('Existing checkout lookup failed: %s', exc)
        return Response({'error': 'Could not check an existing checkout. Please retry.'}, status=503)
    prior_row = prior_rows[0] if prior_rows else None
    same_reserved_coupon = bool(prior_row and coupon_code and
                                str(prior_row.get('coupon_code') or '').upper() == coupon_code and
                                str(prior_row.get('coupon_redeemed') or '0') == '1')
    coupon = None
    if coupon_code:
        coupon, coupon_error = _evaluate_coupon(
            coupon_code, event_id, event_title, event_type, amount_inr, email,
        )
        if coupon_error:
            return Response({'error': coupon_error}, status=400)
        if not same_reserved_coupon and not _reserve_coupon(coupon['id']):
            return Response({'error': 'This coupon is no longer available.'}, status=409)

    discount_amount = coupon['discount_amount'] if coupon else Decimal('0')
    final_amount = coupon['final_amount'] if coupon else amount_inr

    # Crew comp overrides whatever the coupon arithmetic produced: the seat is
    # free regardless. The full list price is recorded as the discount so the
    # books show what was given away rather than a silent zero.
    if crew:
        discount_amount = amount_inr
        final_amount = Decimal('0')

    now = _utcnow().isoformat()
    registration_params = {
        'event_id': event_id,
        'event_title': event_title,
        'event_type': event_type,
        'event_date': str(data.get('event_date') or ''),
        'name': name,
        'email': email,
        'phone': str(data.get('phone') or ''),
        'city': str(data.get('city') or ''),
        'registered_at': now,
        'amount': int(round(amount_inr * 100)),
        'coupon_code': coupon_code,
        'discount_amount': int(round(discount_amount * 100)),
        'final_amount': int(round(final_amount * 100)),
        'coupon_redeemed': 1 if coupon else 0,
        # Same attribution the free path records, so a paid registration is
        # just as traceable back to the link that produced it.
        'utm_source':   str(data.get('utm_source') or '')[:80],
        'utm_medium':   str(data.get('utm_medium') or '')[:80],
        'utm_campaign': str(data.get('utm_campaign') or '')[:120],
        'utm_content':  str(data.get('utm_content') or '')[:120],
        'referrer':     str(data.get('referrer') or '')[:300],
        'role':         str(data.get('role') or ''),
        'organization': str(data.get('organization') or ''),
        'country':      str(data.get('country') or ''),
        'source':       str(data.get('source') or ''),
        'expectations': str(data.get('expectations') or ''),
        'speaker_question': str(data.get('speaker_question') or ''),
        'custom_answers': _custom_answers_json(data),
    }

    # Distinguish a staff comp from a public free seat. `source` is used because
    # it needs no schema change and already answers "where did this come from" —
    # without it a comped seat is indistinguishable from an ordinary free signup
    # and the revenue report cannot show how many went to the team.
    if crew:
        registration_params['source'] = (
            f"TIES crew ({crew['crew_id']})" if crew['crew_id'] else 'TIES crew'
        )
        registration_params['coupon_code'] = 'TIES-CREW'

    # A rehearsal. Everything a real registration does still happens - the
    # confirmation is sent, the meeting link is delivered, the ticket prints -
    # but no row is written, so a test never reaches the attendee count, the
    # exports or the master sheet. Only reachable for a coupon somebody
    # deliberately marked as a test in the admin.
    is_test_coupon = bool(coupon) and str(coupon.get('is_test') or '0') not in ('0', '', 'None', 'False')

    # Somebody who has already settled this event must not register again.
    #
    # This sits BEFORE the zero-amount branches, not after them. It used to run
    # only on the way to Razorpay, so the three paths that complete a
    # registration without payment — a 100% coupon, a test coupon, and a TIES
    # crew comp — skipped it entirely and wrote a fresh row on every repeat
    # submission. A crew member re-opening the form silently produced duplicate
    # rows in the sheet and duplicate confirmation emails.
    #
    # Running it here also means no order is created and no coupon is left
    # reserved against a seat the person already holds. Only settled rows
    # count: a pending or failed attempt is an unfinished checkout and has to
    # stay retryable.
    if turso_client.is_configured():
        try:
            settled = turso_client.execute(
                "SELECT payment_status FROM registrations "
                "WHERE lower(email)=lower(:email) AND event_id=:event_id "
                "AND payment_status IN ('paid','free') "
                "ORDER BY id DESC LIMIT 1",
                {'email': email, 'event_id': event_id})
            if settled:
                if coupon and not same_reserved_coupon:
                    _release_coupon(coupon_code)
                return Response({
                    'status': 'already_registered',
                    'payment_status': settled[0].get('payment_status'),
                    'message': 'This email is already registered for this event. '
                               'Check your inbox for the confirmation — we have not charged you again.',
                }, status=409)
        except turso_client.TursoError as exc:
            # Never block a registration because the lookup failed; a duplicate
            # is recoverable, a lost sale is not.
            logger.warning('Duplicate-registration check failed: %s', exc)

    if is_test_coupon and final_amount <= 0:
        # The redemption is handed straight back: a test must not consume a
        # real use of the code, or a five-use coupon dies after five dry runs.
        if not same_reserved_coupon:
            _release_coupon(coupon_code)
        meeting_link = _deliver_meeting_link(data.get('event_id'), event_title, email)
        email_sent = send_registration_confirmation(
            email, name, event_title, event_type, str(data.get('event_date') or ''),
            meeting_link=meeting_link,
        )
        logger.info('TEST registration for %s on "%s" - mail sent, nothing stored',
                    email, event_title)
        return Response({
            'status': 'registered',
            'free': True,
            'test': True,
            'coupon_code': coupon_code,
            'discount_amount': str(discount_amount),
            'final_amount': '0.00',
            'email_sent': email_sent,
        })

    if is_test_coupon and final_amount > 0:
        # A test coupon that still leaves a balance would charge real money
        # against a registration we are not going to store, leaving the payment
        # with no record. Refuse it instead, and hand the redemption back.
        if not same_reserved_coupon:
            _release_coupon(coupon_code)
        return Response({
            'error': 'This is a test coupon, so it cannot be used for a payment. '
                     'Set it to 100% off to run a test registration.',
        }, status=400)

    # A 100% coupon completes registration without opening Razorpay.
    if final_amount <= 0:
        try:
            turso_client.execute(
                """INSERT INTO registrations
                   (event_id,event_title,event_type,event_date,name,email,phone,city,registered_at,
                    payment_required,amount,payment_status,coupon_code,discount_amount,
                    final_amount,coupon_redeemed,
                    role,organization,country,source,expectations,speaker_question,custom_answers,
                    utm_source,utm_medium,utm_campaign,utm_content,referrer)
                   VALUES (:event_id,:event_title,:event_type,:event_date,:name,:email,:phone,:city,
                           :registered_at,0,:amount,'free',:coupon_code,:discount_amount,
                           :final_amount,:coupon_redeemed,
                           :role,:organization,:country,:source,:expectations,:speaker_question,:custom_answers,
                           :utm_source,:utm_medium,:utm_campaign,:utm_content,:referrer)""",
                registration_params,
            )
        except turso_client.TursoError as exc:
            if coupon and not same_reserved_coupon:
                _release_coupon(coupon_code)
            logger.error('Turso coupon registration insert failed: %s', exc)
            return Response({'error': 'Registration could not be saved.'}, status=503)

        # 100%-off coupon on a paid webinar → confirmed attendee, so send the link.
        meeting_link = _deliver_meeting_link(data.get('event_id'), event_title, email)
        email_sent = send_registration_confirmation(
            email, name, event_title, event_type, str(data.get('event_date') or ''),
            meeting_link=meeting_link,
        )
        return Response({
            'status': 'registered',
            'free': True,
            'coupon_code': coupon_code,
            'discount_amount': str(discount_amount),
            'final_amount': '0.00',
            'email_sent': email_sent,
        })

    if not razorpay_client.is_configured():
        if coupon and not same_reserved_coupon:
            _release_coupon(coupon_code)
        return Response({'error': 'Payment system not configured.'}, status=503)

    try:
        order = razorpay_client.create_order(
            amount_inr=float(final_amount),
            receipt=f'tvev-{event_id[:20]}-{email[:15]}',
            notes={
                'event': event_title,
                'email': email,
                'name': name,
                'coupon': coupon_code,
            },
        )
    except Exception as exc:
        if coupon and not same_reserved_coupon:
            _release_coupon(coupon_code)
        logger.error('Razorpay create_order failed: %s', exc)
        return Response({'error': 'Could not create payment order.'}, status=500)

    # Save a pending row to Turso so we can match it on verification
    if turso_client.is_configured():
        # A failed or abandoned checkout used to leave its pending row behind,
        # so someone who retried twice ended up as three rows for one webinar —
        # and the payment landed on whichever row they happened to succeed on
        # while the others sat around as decoys. Reuse their unsettled row
        # instead: one person, one row, and the payment has nowhere else to go.
        #
        # Deliberately narrow. Only 'pending'/'failed' rows are reused; a row
        # that is paid, free or refunded is a settled financial record and must
        # never be overwritten by someone reopening the registration page.
        reused_id = prior_row.get('id') if prior_row else None

        if reused_id:
            try:
                from .payment_recovery_jobs import record_order, schedule
                if prior_row.get('razorpay_order_id'):
                    record_order(reused_id, event_id, email, prior_row['razorpay_order_id'])
                updated = turso_client.execute(
                    """UPDATE registrations SET
                         event_title=:event_title, event_type=:event_type,
                         event_date=:event_date, name=:name, phone=:phone, city=:city,
                         registered_at=:registered_at, payment_required=1,
                         amount=:amount, razorpay_order_id=:razorpay_order_id,
                         payment_status='pending', coupon_code=:coupon_code,
                         discount_amount=:discount_amount, final_amount=:final_amount,
                         coupon_redeemed=:coupon_redeemed, role=:role,
                         organization=:organization, country=:country, source=:source,
                         expectations=:expectations, speaker_question=:speaker_question,
                         custom_answers=:custom_answers, utm_source=:utm_source,
                         utm_medium=:utm_medium, utm_campaign=:utm_campaign,
                         utm_content=:utm_content, referrer=:referrer
                        WHERE id=:id AND payment_status IN ('pending','failed') RETURNING id""",
                    {**registration_params,
                     'razorpay_order_id': order['order_id'],
                     'id': reused_id},
                )
                if not updated:
                    return Response({'error': 'Payment state changed. Please refresh before trying again.'}, status=409)
                record_order(reused_id, event_id, email, order['order_id'])
                schedule(reused_id, event_id, email, order['order_id'])
                old_coupon = str(prior_row.get('coupon_code') or '').strip()
                if old_coupon and old_coupon != coupon_code and str(prior_row.get('coupon_redeemed') or '0') == '1':
                    _release_coupon(old_coupon)
                logger.info('Reused pending registration %s for %s (order %s)',
                            reused_id, email, order['order_id'])
                # Identical to the response below — the frontend must not be
                # able to tell whether its row was reused or freshly inserted.
                return Response({
                    **order,
                    'coupon_code': coupon_code,
                    'discount_amount': str(discount_amount),
                    'final_amount': str(final_amount),
                })
            except turso_client.TursoError as exc:
                # A failed update must not create a duplicate registration.
                logger.warning('Reuse of registration %s failed: %s',
                               reused_id, exc)
                return Response({'error': 'Could not update your payment attempt. Please retry.'}, status=503)

        try:
            inserted = turso_client.execute(
                """INSERT INTO registrations
                   (event_id, event_title, event_type, event_date, name, email,
                    phone, city, registered_at,
                    payment_required, amount, razorpay_order_id, payment_status,
                    coupon_code,discount_amount,final_amount,coupon_redeemed,
                    role,organization,country,source,expectations,speaker_question,custom_answers,
                    utm_source,utm_medium,utm_campaign,utm_content,referrer)
                   VALUES (:event_id,:event_title,:event_type,:event_date,:name,:email,
                           :phone,:city,:registered_at,
                           1,:amount,:razorpay_order_id,'pending',
                           :coupon_code,:discount_amount,:final_amount,:coupon_redeemed,
                           :role,:organization,:country,:source,:expectations,:speaker_question,:custom_answers,
                            :utm_source,:utm_medium,:utm_campaign,:utm_content,:referrer) RETURNING id""",
                {
                    **registration_params,
                    'razorpay_order_id': order['order_id'],
                },
            )
            from .payment_recovery_jobs import record_order, schedule
            registration_id = inserted[0]['id'] if inserted else None
            if not registration_id:
                raise turso_client.TursoError('Pending registration insert returned no id')
            record_order(registration_id, event_id, email, order['order_id'])
            schedule(registration_id, event_id, email, order['order_id'])
        except turso_client.TursoError as exc:
            if coupon and not same_reserved_coupon:
                _release_coupon(coupon_code)
            logger.warning('Turso pending row insert failed: %s', exc)
            return Response({'error': 'Payment order was created but registration could not be reserved.'}, status=503)

    return Response({
        **order,
        'coupon_code': coupon_code,
        'discount_amount': str(discount_amount),
        'final_amount': str(final_amount),
    })


def _add_paid_registrant_to_meeting(row):
    """Put a paid registrant on the webinar's Meet and return its link.

    Every path that marks a payment as paid calls this, because a registrant
    who paid through one route is no less entitled to the meeting than one who
    paid through another: the browser's verify step and Razorpay's webhook can
    each be the one that lands first, and the webhook used to mark the row paid
    without ever inviting anybody.

    Returns '' when there is nothing to join yet — the meeting may not have
    been generated at the time of payment, which is what
    `backfill_meeting_guests` exists to repair afterwards.
    """
    email = (row or {}).get('email') or ''
    try:
        from config import google_calendar
        # Try the slug, then fall back to the title. A title containing an
        # apostrophe slugifies to 'pakistan-s-...', which does not match back to
        # 'Pakistan's ...', so the slug lookup alone silently finds nothing and
        # the registrant gets a confirmation with no link in it.
        ev = _find_event_registration(event_key=(row or {}).get('event_id'))
        if not ev:
            ev = _find_event_registration(event_key=(row or {}).get('event_title'))
        if not ev:
            return ''
        if ev.calendar_event_id and email:
            google_calendar.add_guest(ev.calendar_event_id, email)
        return ev.meeting_link or ''
    except Exception:  # noqa: BLE001
        logger.exception('Could not add %s to the meeting', email)
        return ''


def _custom_answers_json(data):
    """The answers to any admin-added questions, as JSON text.

    Stored in one column because the set of questions differs per webinar and
    changes whenever the form is edited; a column per question would mean a
    migration every time somebody adds one.
    """
    raw = data.get('custom_answers')
    if not isinstance(raw, dict) or not raw:
        return ''
    clean = {}
    for key, value in list(raw.items())[:40]:          # a form, not a payload
        label = str(key).strip()[:200]
        text = ', '.join(str(v) for v in value) if isinstance(value, list) else str(value)
        text = text.strip()[:2000]
        if label and text:
            clean[label] = text
    return json.dumps(clean, ensure_ascii=False) if clean else ''


# ── Razorpay: verify payment ───────────────────────────────────────────────────
@api_view(['POST'])
@permission_classes([AllowAny])
def verify_payment(request):
    """
    Step 2 of paid registration.
    Called by the frontend after the Razorpay checkout modal succeeds.
    Verifies HMAC signature, marks the registration paid, sends confirmation email.
    """
    data               = request.data
    razorpay_order_id  = str(data.get('razorpay_order_id') or '')
    razorpay_payment_id = str(data.get('razorpay_payment_id') or '')
    razorpay_signature = str(data.get('razorpay_signature') or '')

    if not all([razorpay_order_id, razorpay_payment_id, razorpay_signature]):
        return Response({'error': 'Missing payment verification fields.'}, status=400)

    if not razorpay_client.verify_payment_signature(
        razorpay_order_id, razorpay_payment_id, razorpay_signature
    ):
        logger.warning('Razorpay signature mismatch for order %s', razorpay_order_id)
        return Response({'error': 'Payment verification failed.'}, status=400)

    # Resolve older orders too: a retry may have replaced the latest order ID.
    row = None
    if turso_client.is_configured():
        try:
            from .payment_recovery_jobs import registration_for_order, cancel
            matched = registration_for_order(razorpay_order_id)
            if matched:
                turso_client.execute(
                """UPDATE registrations
                   SET payment_status='paid', razorpay_payment_id=:pid
                   WHERE id=:id AND payment_status IN ('pending','failed') RETURNING id""",
                    {'pid': razorpay_payment_id, 'id': matched['id']},
                )
                rows = turso_client.execute('SELECT * FROM registrations WHERE id=:id LIMIT 1',
                                            {'id': matched['id']}) or []
                row = rows[0] if rows else None
                if row and row.get('payment_status') == 'paid':
                    cancel(row.get('event_id'), row.get('email'))
        except turso_client.TursoError as exc:
            logger.warning('Turso payment update failed: %s', exc)

    email_sent = False
    if row and row.get('payment_status') == 'paid' and not row.get('email_sent'):
        # Paid registrant → add them as a guest on the webinar's Meet + send the link.
        meeting_link = _add_paid_registrant_to_meeting(row)
        email_sent = send_registration_confirmation(
            to_email=row.get('email', ''),
            name=row.get('name', 'Guest'),
            event_title=row.get('event_title', ''),
            event_type=row.get('event_type', 'event'),
            meeting_link=meeting_link,
        )
        if email_sent and turso_client.is_configured():
            try:
                turso_client.execute(
                    'UPDATE registrations SET email_sent=1 WHERE id=:id',
                    {'id': row['id']},
                )
            except turso_client.TursoError:
                pass

    if not row or row.get('payment_status') != 'paid':
        return Response({'error': 'Payment was accepted, but registration confirmation is pending. Please retry verification.'}, status=503)
    return Response({'status': 'paid', 'email_sent': email_sent})


# ── Razorpay: webhook ──────────────────────────────────────────────────────────
@csrf_exempt
def razorpay_webhook(request):
    """
    Receives Razorpay server-side webhooks (payment.captured, payment.failed, etc.).
    Configure the webhook URL in the Razorpay dashboard:
      https://yourdomain/api/webinar/razorpay-webhook/
    """
    from django.http import HttpResponse, HttpResponseForbidden

    if request.method != 'POST':
        return HttpResponse(status=405)

    sig = request.META.get('HTTP_X_RAZORPAY_SIGNATURE', '')
    if not razorpay_client.verify_webhook_signature(request.body, sig):
        return HttpResponseForbidden('Invalid signature')

    try:
        payload = json.loads(request.body.decode())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return HttpResponse('Bad JSON', status=400)

    event   = payload.get('event', '')
    entity  = payload.get('payload', {}).get('payment', {}).get('entity', {})
    order_id   = entity.get('order_id', '')
    payment_id = entity.get('id', '')

    if event == 'payment.captured' and order_id and turso_client.is_configured():
        try:
            from .payment_recovery_jobs import registration_for_order, cancel
            matched = registration_for_order(order_id)
            changed = turso_client.execute(
                """UPDATE registrations
                   SET payment_status='paid', razorpay_payment_id=:pid
                   WHERE id=:id AND payment_status IN ('pending','failed') RETURNING id""",
                {'pid': payment_id, 'id': matched['id'] if matched else -1},
            )
            logger.info('Webhook: marked order %s as paid', order_id)
            # Marking the row paid is not the whole job: the registrant still
            # has to be invited to the meeting. This path used to stop at the
            # UPDATE, so anyone whose payment was confirmed by the webhook
            # rather than by the browser never reached the guest list.
            if matched:
                cancel(matched.get('event_id'), matched.get('email'))
                if changed:
                    _add_paid_registrant_to_meeting(matched)
        except turso_client.TursoError as exc:
            logger.warning('Webhook Turso update failed: %s', exc)

    elif event == 'payment.failed' and order_id and turso_client.is_configured():
        try:
            from .payment_recovery_jobs import registration_for_order
            row = registration_for_order(order_id)
            already_paid = str(row.get('payment_status') or '').lower() in ('paid', 'refunded') \
                if row else False

            # A paid registration is never downgraded by a failure event.
            # Razorpay sends one webhook per ATTEMPT, so someone whose first
            # try is declined and whose second succeeds generates both a
            # payment.failed and a payment.captured for the same order. The
            # two can arrive out of order, or minutes apart, and without this
            # guard the late failure overwrote a completed payment and the
            # registrant showed as FAILED while Razorpay showed the money
            # captured. The captured handler has always guarded itself the
            # same way; this one did not.
            if already_paid:
                logger.info(
                    'Webhook: ignoring payment.failed for order %s, already %s',
                    order_id, row.get('payment_status'),
                )
            elif row and str(row.get('razorpay_order_id') or '') == str(order_id):
                if row and str(row.get('coupon_redeemed') or '0') == '1' \
                        and row.get('payment_status') != 'failed':
                    _release_coupon(row.get('coupon_code'))
                turso_client.execute(
                    """UPDATE registrations
                       SET payment_status='failed', coupon_redeemed=0
                       WHERE id=:id AND razorpay_order_id=:oid
                         AND payment_status NOT IN ('paid', 'refunded')""",
                    {'id': row['id'], 'oid': order_id},
                )
        except turso_client.TursoError:
            pass

    # Refunds issued anywhere — our own admin, the Razorpay dashboard, or an
    # automatic one — land here, so the registration reflects reality without
    # anybody re-keying it.
    elif event.startswith('refund.') and turso_client.is_configured():
        refund = payload.get('payload', {}).get('refund', {}).get('entity', {}) or {}
        r_payment_id = refund.get('payment_id') or payment_id
        if r_payment_id:
            _apply_refund_to_registration(
                payment_id=r_payment_id,
                refund_id=refund.get('id', ''),
                refund_amount=int(refund.get('amount') or 0),
                refund_status=str(refund.get('status') or ''),
                notes='Razorpay webhook: ' + event,
            )

    # Razorpay retries anything that is not a 2xx, so always acknowledge.
    return HttpResponse(status=200)


def _apply_refund_to_registration(*, payment_id, refund_id, refund_amount,
                                  refund_status, notes=''):
    """Write a refund onto the matching registration row.

    Marks 'refunded' only when the whole captured amount came back; a partial
    refund stays distinguishable so the till still balances. Returns the new
    payment_status, or '' when no row matched.
    """
    from django.utils import timezone as dj_tz
    try:
        rows = turso_client.execute(
            """SELECT id, amount, final_amount, refund_amount, payment_status
               FROM registrations WHERE razorpay_payment_id=:pid LIMIT 1""",
            {'pid': payment_id},
        ) or []
    except turso_client.TursoError as exc:
        logger.warning('Refund lookup failed for %s: %s', payment_id, exc)
        return ''
    if not rows:
        logger.info('Refund %s has no matching registration (payment %s)', refund_id, payment_id)
        return ''

    row = rows[0]
    # Both sides are already in paise: the row stores what Razorpay charged
    # (a 99-rupee ticket is amount=9900), and refunds come back in paise too.
    # This used to multiply the row by 100 before comparing, so a full refund
    # was measured against a hundred times the real price and every completed
    # refund was recorded as "partially_refunded".
    charged_paise = int(row.get('final_amount') or row.get('amount') or 0)
    already = int(row.get('refund_amount') or 0)
    total_refunded = already + int(refund_amount or 0) if refund_status != 'failed' else already

    if refund_status == 'failed':
        new_status = row.get('payment_status') or 'paid'
    elif charged_paise and total_refunded >= charged_paise:
        new_status = 'refunded'
    else:
        new_status = 'partially_refunded'

    try:
        turso_client.execute(
            """UPDATE registrations
               SET payment_status=:st, refund_id=:rid, refund_amount=:ramt,
                   refund_status=:rst, refunded_at=:rat, refund_notes=:notes
               WHERE id=:id""",
            {'st': new_status, 'rid': refund_id or '', 'ramt': total_refunded,
             'rst': refund_status or '', 'rat': dj_tz.now().isoformat(),
             'notes': (notes or '')[:400], 'id': row.get('id')},
        )
        logger.info('Registration %s -> %s (refund %s, %s paise)',
                    row.get('id'), new_status, refund_id, total_refunded)
    except turso_client.TursoError as exc:
        logger.warning('Refund write failed for registration %s: %s', row.get('id'), exc)
        return ''
    return new_status


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def refund_registration(request):
    """Refund one registration's payment, fully or partly.

    Body: { registration_id, amount (rupees, optional = full), reason }
    Money leaves the account here, so this is deliberately explicit: the
    amount is re-read from Razorpay rather than trusted from the browser, and
    a registration that is already fully refunded is refused rather than
    double-refunded.
    """
    reg_id = request.data.get('registration_id')
    if not reg_id:
        return Response({'error': 'registration_id is required.'}, status=400)
    if not razorpay_client.is_configured():
        return Response({'error': 'Razorpay is not configured on the server.'}, status=400)

    try:
        rows = turso_client.execute(
            """SELECT id, name, email, amount, final_amount, payment_status,
                      razorpay_payment_id, refund_amount
               FROM registrations WHERE id=:id LIMIT 1""",
            {'id': reg_id},
        ) or []
    except turso_client.TursoError as exc:
        return Response({'error': f'Could not read the registration: {exc}'}, status=502)
    if not rows:
        return Response({'error': 'Registration not found.'}, status=404)

    row = rows[0]
    payment_id = str(row.get('razorpay_payment_id') or '').strip()
    if not payment_id:
        return Response({'error': 'This registration has no captured payment to refund.'}, status=400)
    if str(row.get('payment_status') or '') == 'refunded':
        return Response({'error': 'This payment has already been refunded in full.'}, status=400)

    # Ask Razorpay what is actually left; our row can be stale if somebody
    # refunded from their dashboard.
    live = razorpay_client.fetch_payment(payment_id) or {}
    captured_paise = int(live.get('amount') or 0) or int(row.get('final_amount') or row.get('amount') or 0) * 100
    already_paise = int(live.get('amount_refunded') or row.get('refund_amount') or 0)
    remaining = max(0, captured_paise - already_paise)
    if remaining <= 0:
        # Nothing left at Razorpay: record that and stop.
        _apply_refund_to_registration(
            payment_id=payment_id, refund_id=str(live.get('id') or ''),
            refund_amount=0, refund_status='processed',
            notes='Reconciled: already refunded at Razorpay.',
        )
        return Response({'error': 'Razorpay reports this payment is already fully refunded.'}, status=400)

    amount_rupees = request.data.get('amount')
    if amount_rupees in (None, '', 0, '0'):
        amount_paise = remaining
    else:
        try:
            amount_paise = int(round(float(amount_rupees) * 100))
        except (TypeError, ValueError):
            return Response({'error': 'Amount must be a number of rupees.'}, status=400)
        if amount_paise <= 0:
            return Response({'error': 'Amount must be more than zero.'}, status=400)
        if amount_paise > remaining:
            return Response(
                {'error': f'Only ₹{remaining / 100:.2f} is still refundable on this payment.'},
                status=400,
            )

    reason = str(request.data.get('reason') or '').strip()[:200]
    try:
        refund = razorpay_client.refund_payment(
            payment_id, amount_paise=amount_paise,
            notes={'reason': reason or 'Refunded from the Tiesverse admin',
                   'registration_id': str(reg_id),
                   'by': getattr(request.user, 'username', '')[:60]},
        )
    except RuntimeError as exc:
        return Response({'error': f'Razorpay refused the refund: {exc}'}, status=502)

    who = getattr(request.user, 'username', '') or 'admin'
    new_status = _apply_refund_to_registration(
        payment_id=payment_id,
        refund_id=str(refund.get('id') or ''),
        refund_amount=int(refund.get('amount') or amount_paise),
        refund_status=str(refund.get('status') or 'processed'),
        notes=f'Refunded by {who}' + (f': {reason}' if reason else ''),
    )
    return Response({
        'success': True,
        'registration_id': reg_id,
        'refund_id': refund.get('id', ''),
        'refund_amount': int(refund.get('amount') or amount_paise),
        'refund_status': refund.get('status', ''),
        'payment_status': new_status or 'partially_refunded',
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def sync_registration_payment(request):
    """Re-read one registration's payment from Razorpay and store what it says.

    For rows that drifted — a refund issued from the Razorpay dashboard before
    webhooks were configured, say — so the table can be corrected without
    touching the database by hand.
    """
    reg_id = request.data.get('registration_id')
    if not reg_id:
        return Response({'error': 'registration_id is required.'}, status=400)
    if not razorpay_client.is_configured():
        return Response({'error': 'Razorpay is not configured on the server.'}, status=400)
    try:
        rows = turso_client.execute(
            'SELECT id, razorpay_payment_id FROM registrations WHERE id=:id LIMIT 1',
            {'id': reg_id},
        ) or []
    except turso_client.TursoError as exc:
        return Response({'error': str(exc)}, status=502)
    if not rows or not str(rows[0].get('razorpay_payment_id') or '').strip():
        return Response({'error': 'This registration has no Razorpay payment to check.'}, status=400)

    payment_id = str(rows[0]['razorpay_payment_id']).strip()
    live = razorpay_client.fetch_payment(payment_id)
    if not live:
        return Response({'error': 'Could not reach Razorpay for this payment.'}, status=502)

    refunded = int(live.get('amount_refunded') or 0)
    if refunded > 0:
        # Overwrite rather than add: this is the authoritative total.
        try:
            turso_client.execute(
                'UPDATE registrations SET refund_amount=0 WHERE id=:id', {'id': reg_id})
        except turso_client.TursoError:
            pass
        status_txt = _apply_refund_to_registration(
            payment_id=payment_id, refund_id='', refund_amount=refunded,
            refund_status='processed', notes='Synced from Razorpay',
        )
    else:
        status_txt = str(live.get('status') or '')
    return Response({
        'success': True, 'payment_status': status_txt,
        'amount': int(live.get('amount') or 0),
        'amount_refunded': refunded,
        'razorpay_status': live.get('status', ''),
    })


# ─── Form Questions ───────────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
@require_webinar_cap('manage_questions', public_read=True)
def form_questions(request):
    """List or create form questions for an event/webinar.
    GET is public (website reads form schema). POST requires a logged-in admin.
    """
    event_key  = request.query_params.get('event_key', '').strip()
    event_type = request.query_params.get('event_type', '').strip()

    if request.method == 'GET':
        # The website derives this key from two places that slugify an
        # apostrophe differently: the URL gives `pakistan-s`, the event title
        # via Django gives `pakistans`. Asking for one spelling when the
        # questions were stored under the other returned an empty list, and
        # the form silently showed no custom questions — which is exactly how
        # a real registrant's answer went uncollected.
        qs = EventFormQuestion.objects.filter(
            event_key__in=_slug_variants(event_key), event_type=event_type,
        ).order_by('order')
        return Response(EventFormQuestionSerializer(qs, many=True).data)

    # POST — admin only
    if not request.user or not request.user.is_authenticated:
        return Response({'error': 'Authentication required.'}, status=status.HTTP_403_FORBIDDEN)

    # POST — create; prefer body values, fall back to query params
    body_key  = str(request.data.get('event_key') or '').strip()
    body_type = str(request.data.get('event_type') or '').strip()
    data = {
        **request.data,
        'event_key':  body_key  or event_key,
        'event_type': body_type or event_type,
    }
    listed_event = _find_event_registration(data['event_key'])
    if listed_event and data['event_type'] != listed_event.kind:
        return Response({'error': 'Question type must match its hosted session.'}, status=400)
    serializer = EventFormQuestionSerializer(data=data)
    if serializer.is_valid():
        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_questions')
def form_question_detail(request, pk):
    """Retrieve, update or delete a single form question."""
    try:
        question = EventFormQuestion.objects.get(pk=pk)
    except EventFormQuestion.DoesNotExist:
        return Response({'error': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'GET':
        return Response(EventFormQuestionSerializer(question).data)

    if request.method == 'PATCH':
        data = dict(request.data)
        # A field may be edited within its own registration form, never moved
        # to another portal by changing its stored key or type.
        data.pop('event_key', None)
        data.pop('event_type', None)
        if question.maps_to in EventFormQuestion.LOCKED_FIELDS:
            # The wording, placement and options are the admin's to change. The
            # binding is not: every confirmation, reminder and certificate is
            # addressed from the name and email columns, so a question that
            # fills one of them must keep filling it.
            data.pop('maps_to', None)
            data['required'] = True
        serializer = EventFormQuestionSerializer(question, data=data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    # DELETE
    if question.maps_to in EventFormQuestion.LOCKED_FIELDS:
        return Response(
            {'error': f'“{question.label}” cannot be removed — the confirmation '
                      'emails, reminders and certificates are all addressed '
                      'using it. You can reword it or move it to another '
                      'section instead.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    question.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
@require_webinar_cap('manage_questions', public_read=True)
def form_sections(request):
    """The steps of one event's registration form.

    GET is public — the website needs to know how to lay the form out.
    POST adds a section; the number is assigned here rather than by the caller
    so two sections can never collide.
    """
    event_key  = str(request.query_params.get('event_key') or
                     request.data.get('event_key') or '').strip()
    event_type = str(request.query_params.get('event_type') or
                     request.data.get('event_type') or '').strip()

    if request.method == 'GET':
        qs = EventFormSection.objects.filter(
            event_key__in=_slug_variants(event_key), event_type=event_type)
        if not qs.exists():
            # An event that has never been edited still has the three steps the
            # form has always shown, so describe them rather than returning
            # nothing and leaving the website to guess.
            return Response([
                {'id': None, 'number': n, 'title': t, 'subtitle': st, 'order': n - 1}
                for n, t, st in DEFAULT_SECTIONS
            ])
        return Response(EventFormSectionSerializer(qs, many=True).data)

    title = str(request.data.get('title') or '').strip()
    if not title:
        return Response({'error': 'A section needs a title.'}, status=400)
    if not event_key:
        return Response({'error': 'event_key is required.'}, status=400)
    listed_event = _find_event_registration(event_key)
    if listed_event and event_type != listed_event.kind:
        return Response({'error': 'Section type must match its hosted session.'}, status=400)

    existing = EventFormSection.objects.filter(event_key=event_key, event_type=event_type)
    if not existing.exists():
        # Materialise the implicit three before adding a fourth, so the new one
        # joins a real list rather than replacing an assumed one.
        for n, t, st in DEFAULT_SECTIONS:
            EventFormSection.objects.get_or_create(
                event_key=event_key, event_type=event_type, number=n,
                defaults={'title': t, 'subtitle': st, 'order': n - 1})
        existing = EventFormSection.objects.filter(event_key=event_key, event_type=event_type)

    number = (existing.aggregate(models.Max('number')).get('number__max') or 0) + 1
    order = (existing.aggregate(models.Max('order')).get('order__max') or 0) + 1
    section = EventFormSection.objects.create(
        event_key=event_key, event_type=event_type, number=number,
        title=title[:120], subtitle=str(request.data.get('subtitle') or '')[:255],
        order=order)
    return Response(EventFormSectionSerializer(section).data, status=201)


@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_questions')
def form_section_detail(request, pk):
    """Rename a section, or remove it.

    Removing a section never removes its questions: they move to the first
    remaining section instead. Losing a step of the form should not silently
    lose what that step asked.
    """
    try:
        section = EventFormSection.objects.get(pk=pk)
    except EventFormSection.DoesNotExist:
        return Response({'error': 'Not found.'}, status=404)

    if request.method == 'PATCH':
        for field in ('title', 'subtitle'):
            if field in request.data:
                setattr(section, field, str(request.data.get(field) or '').strip()[:255])
        if 'order' in request.data:
            try:
                section.order = int(request.data.get('order') or 0)
            except (TypeError, ValueError):
                pass
        if not section.title.strip():
            return Response({'error': 'A section needs a title.'}, status=400)
        section.save()
        return Response(EventFormSectionSerializer(section).data)

    siblings = EventFormSection.objects.filter(
        event_key=section.event_key, event_type=section.event_type,
    ).exclude(pk=section.pk).order_by('order', 'number')
    if not siblings.exists():
        return Response(
            {'error': 'This is the only section left — a form needs at least one.'},
            status=400)

    moved = EventFormQuestion.objects.filter(
        event_key=section.event_key, event_type=section.event_type,
        section=section.number,
    ).update(section=siblings.first().number)
    section.delete()
    return Response({'status': 'deleted', 'questions_moved': moved})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_questions')
def reorder_form_sections(request):
    """Bulk-set section order. Body: { items: [{id, order}, …] }"""
    updated = 0
    for item in request.data.get('items', []) or []:
        try:
            sec = EventFormSection.objects.get(pk=int(item.get('id')))
        except (EventFormSection.DoesNotExist, TypeError, ValueError):
            continue
        try:
            sec.order = int(item.get('order') or 0)
        except (TypeError, ValueError):
            continue
        sec.save(update_fields=['order'])
        updated += 1
    return Response({'updated': updated})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_questions')
def reorder_form_questions(request):
    """Bulk-update `order` field. Body: { items: [{id, order}, …] }"""
    items = request.data.get('items', [])
    updated = []
    for item in items:
        try:
            q = EventFormQuestion.objects.get(pk=item['id'])
            q.order = item['order']
            q.save(update_fields=['order'])
            updated.append(q.id)
        except (EventFormQuestion.DoesNotExist, KeyError):
            pass
    return Response({'updated': updated})


# ─── Public events listing (website) ─────────────────────────────────────────

@api_view(['GET'])
@permission_classes([AllowAny])
def list_public_events(request):
    """
    Public endpoint — no JWT required.
    Returns all EventRegistration rows so the website can list them dynamically.
    """
    from tiesverse_app.models import EventRegistration
    from django.core.cache import cache
    status_filter = request.query_params.get('status', '')
    cache_key = f'public_events:{status_filter or "all"}'
    cached = cache.get(cache_key)
    if cached is not None:
        return Response(cached)
    try:
        from tiesverse_app.models import EventSpeaker
        qs = EventRegistration.objects.using('turso_db').all()
        if status_filter in ('upcoming', 'past'):
            qs = qs.filter(status=status_filter)
        events = list(qs)

        # Speakers live in their own table, one row per person, so a session can
        # have several. They ship regardless of `published` — that flag governs
        # the standalone Past Guests page, not the event's own billing, and a
        # speaker nobody can see is the whole reason to register.
        by_event = {}
        for s in EventSpeaker.objects.using('turso_db').filter(
            event_id__in=[e.id for e in events]
        ).order_by('id'):
            by_event.setdefault(s.event_id, []).append({
                'name': s.name or '',
                'role': s.role or '',
                'org': s.org or '',
                'photo_url': s.photo_url or '',
            })

        data = []
        for e in events:
            speakers = by_event.get(e.id, [])
            lead = speakers[0] if speakers else None
            data.append({
                'kind':           e.kind or 'webinar',
                'title':          e.title or '',
                'description':    e.description or '',
                'public_faqs':    e.public_faqs or [],
                'interesting_facts': e.interesting_facts or [],
                'date':           e.date or '',
                # The real days, for sorting and for a session that runs on
                # more than one. `date` above is still what a visitor reads —
                # these say what it means. Blank on a listing nobody has given
                # real dates yet, which the website handles by falling back to
                # parsing the free text exactly as it always did.
                'start_date':     e.start_date.isoformat() if e.start_date else '',
                'end_date':       e.end_date.isoformat() if e.end_date else '',
                'time_tz':        e.time_tz or '',
                # Fall back to the lead speaker so listings that only understand
                # a single host still name somebody.
                'host':           e.host or (lead['name'] if lead else ''),
                'host_image_url': e.host_image_url or (lead['photo_url'] if lead else ''),
                'host_role':      lead['role'] if lead else '',
                'host_org':       lead['org'] if lead else '',
                'speakers':       speakers,
                'price':          int(e.price or 0),
                'cover_url':      e.cover_url or '',
                'status':         e.status or 'upcoming',
                'slug':           slugify(e.title or ''),
            })
        cache.set(cache_key, data, 60)   # 60s — new events appear within a minute
        return Response(data)
    except Exception as exc:
        logger.warning('list_public_events failed: %s', exc)
        return Response([])


# ─── Attendee Tracking (Turso) ────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def mark_attended(request):
    """
    Toggle the `attended` flag on Turso registration rows.
    Body: { ids: [int, …], attended: true|false }
    """
    ids      = request.data.get('ids', [])
    attended = bool(request.data.get('attended', True))

    if not ids:
        return Response({'error': 'No ids provided.'}, status=status.HTTP_400_BAD_REQUEST)
    if not turso_client.is_configured():
        return Response({'error': 'Turso not configured.'}, status=503)

    try:
        turso_client.setup_tables()
    except turso_client.TursoError:
        pass

    placeholders = ', '.join([':id' + str(i) for i in range(len(ids))])
    params = {f'id{i}': id_val for i, id_val in enumerate(ids)}
    params['attended'] = 1 if attended else 0

    try:
        existing = turso_client.execute(
            f"SELECT id, event_id, event_type FROM registrations WHERE id IN ({placeholders})",
            {f'id{i}': id_val for i, id_val in enumerate(ids)},
        ) or []
        event = _find_event_registration(request.data.get('event_key'), request.data.get('event_pk'))
        kind = event.kind if event else request.data.get('portal_kind') or 'webinar'
        allowed = _registrations_for_portal(existing, kind)
        if event:
            variants = set(_slug_variants(event.title))
            allowed = [r for r in allowed if str(r.get('event_id') or '').strip().lower() in variants]
        if len(allowed) != len(set(ids)):
            return Response({'error': 'Some registrations belong to another portal or event.'}, status=403)
        turso_client.execute(
            f"UPDATE registrations SET attended=:attended WHERE id IN ({placeholders})",
            params,
        )
    except turso_client.TursoError as exc:
        logger.error('mark_attended update failed: %s', exc)
        return Response({'error': str(exc)}, status=503)
    return Response({'updated': len(ids), 'attended': attended})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def master_sheet_audience_count(request):
    """How many people a master-sheet broadcast would actually reach.

    Shown on the audience card before sending, because "everyone" is a
    frightening thing to click without a number attached — and the number is
    not the size of the contact list: unsubscribed people and anyone already
    registered for this webinar are removed first.

    GET /api/webinar/master-sheet-audience/?event_key=...
    """
    from accounts_app.models import MailContact

    from accounts_app.models import EmailSendLog

    event_key = request.query_params.get('event_key', '').strip()
    template_key = request.query_params.get('template_key', '').strip()
    try:
        fresh = _load_master_sheet_audience(event_key, exclude_registered=True)
        everyone = _load_master_sheet_audience(event_key, exclude_registered=False)
    except Exception as exc:  # noqa: BLE001
        return Response({'error': str(exc)}, status=503)

    # If a send was interrupted, the useful question is not "how many people
    # are there" but "who still has not had it". Split the audience into
    # already-sent and remaining for THIS template on THIS event, so a re-run
    # can be understood before it is clicked.
    already_sent = remaining = None
    if template_key and event_key:
        done = {
            (e or '').strip().lower()
            for e in EmailSendLog.objects
            .filter(template_key=template_key, status='sent',
                    event_key__in=_slug_variants(event_key))
            .values_list('recipient_email', flat=True)
        }
        if done:
            pool = {r['email'] for r in fresh}
            already_sent = len(pool & done)
            remaining = len(pool - done)
        else:
            already_sent, remaining = 0, len(fresh)

    return Response({
        'not_registered': len(fresh),
        'all_active': len(everyone),
        'already_registered': len(everyone) - len(fresh),
        'suppressed': MailContact.objects.exclude(
            status=MailContact.ACTIVE).count(),
        'total_contacts': MailContact.objects.count(),
        # None when no template was named — the screen then shows the plain count.
        'already_sent': already_sent,
        'remaining': remaining,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def source_analytics(request):
    """Which links bring registrations, and which bring paying customers.

    Two different questions, and the second is the one that decides where the
    effort goes: a channel can produce plenty of sign-ups and no revenue.
    On the real data X/Twitter has produced three registrations and zero
    payments, while LinkedIn converts three of four — invisible until the two
    numbers sit side by side.

    Credited to the link the payment came through, not the first one seen: a
    person who retries can arrive from several links, and only one earned it.

    GET /api/webinar/source-analytics/?event_key=...
    """
    if not turso_client.is_configured():
        return Response({'sources': [], 'totals': {}})
    try:
        turso_client.setup_tables()
        rows = turso_client.execute(
            'SELECT * FROM registrations ORDER BY id') or []
    except turso_client.TursoError as exc:
        logger.error('source_analytics read failed: %s', exc)
        return Response({'sources': [], 'totals': {}, 'error': str(exc)}, status=503)

    event_key = request.query_params.get('event_key', '').strip()
    if event_key:
        allowed = set(_slug_variants(event_key))
        rows = [r for r in rows if (r.get('event_id') or '') in allowed]
        target = _find_event_registration(event_key, request.query_params.get('event_pk'))
        rows = _registrations_for_portal(rows, target.kind if target else
                                         request.query_params.get('portal_kind') or 'event')
    else:
        rows = _registrations_for_portal(rows, request.query_params.get('portal_kind') or 'webinar')

    def channel_of(row):
        # The UTM is what the link said; `source` is what the person typed. UTM
        # wins when present because it cannot be mistyped, but plenty of rows
        # have only the typed answer and would otherwise vanish into 'direct'.
        return (str(row.get('utm_source') or '').strip().lower()
                or str(row.get('source') or '').strip().lower()
                or 'direct')

    stats = {}
    for r in rows:
        key = channel_of(r)
        entry = stats.setdefault(key, {
            'source': key, 'registrations': 0, 'paid': 0, 'refunded': 0,
            'pending': 0, 'revenue_paise': 0, 'people': set(),
        })
        entry['registrations'] += 1
        email = (r.get('email') or '').strip().lower()
        if email:
            entry['people'].add(email)

        status = str(r.get('payment_status') or '').lower()
        if status == 'paid':
            entry['paid'] += 1
            entry['revenue_paise'] += int(r.get('final_amount') or r.get('amount') or 0)
        elif status == 'refunded':
            entry['refunded'] += 1
        elif status in ('pending', 'failed'):
            entry['pending'] += 1

    sources = []
    for entry in stats.values():
        people = len(entry.pop('people'))
        entry['people'] = people
        # Per person, not per row: retries would otherwise depress a channel
        # that is converting perfectly well.
        entry['conversion'] = round(entry['paid'] / people * 100, 1) if people else 0.0
        entry['revenue'] = entry['revenue_paise'] / 100.0
        sources.append(entry)

    sources.sort(key=lambda s: (-s['revenue_paise'], -s['registrations']))

    return Response({
        'sources': sources,
        'totals': {
            'registrations': sum(s['registrations'] for s in sources),
            'people': sum(s['people'] for s in sources),
            'paid': sum(s['paid'] for s in sources),
            'revenue': sum(s['revenue'] for s in sources),
        },
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def sync_payments(request):
    """Ask Razorpay about every unsettled order and record what was really paid.

    Exists because the webhook has proved unreliable: three payments were
    captured and left showing as pending in a single day. Rather than needing
    someone with server access to run a command, this puts the recovery one
    click away in the admin.

    POST /api/webinar/sync-payments/   { "dry_run": true }
    """
    dry_run = bool(request.data.get('dry_run'))

    if not turso_client.is_configured():
        return Response({'error': 'Registration storage is not configured.'}, status=503)

    try:
        rows = turso_client.execute(
            "SELECT * FROM registrations "
            "WHERE razorpay_order_id IS NOT NULL AND razorpay_order_id <> '' "
            "AND payment_status IN ('pending','failed','created') ORDER BY id") or []
        rows = _registrations_for_portal(rows, request.data.get('portal_kind') or 'webinar')
    except turso_client.TursoError as exc:
        return Response({'error': str(exc)}, status=503)

    recovered, checked, errors = [], 0, 0

    for row in rows:
        oid = (row.get('razorpay_order_id') or '').strip()
        if not oid:
            continue
        checked += 1
        try:
            payments = razorpay_client.order_payments(oid)
        except Exception as exc:  # noqa: BLE001 — one bad order must not stop the sweep
            errors += 1
            logger.warning('sync_payments: Razorpay unreachable for %s: %s', oid, exc)
            continue

        captured = next(
            (p for p in payments if p.get('status') in ('captured', 'authorized')), None)
        if not captured:
            continue

        item = {
            'id': row.get('id'),
            'name': row.get('name') or '',
            'email': row.get('email') or '',
            'payment_id': captured.get('id') or '',
            'amount': int(captured.get('amount') or 0) / 100.0,
            'notified': False,
        }

        if dry_run:
            recovered.append(item)
            continue

        try:
            turso_client.execute(
                "UPDATE registrations SET payment_status='paid', razorpay_payment_id=:pid "
                "WHERE id=:id AND payment_status != 'paid' AND payment_status != 'refunded'",
                {'pid': item['payment_id'], 'id': row.get('id')})
        except turso_client.TursoError as exc:
            errors += 1
            logger.error('sync_payments: write failed for %s: %s', row.get('id'), exc)
            continue

        logger.warning('sync_payments: RECOVERED %s for registration %s (%s)',
                       item['payment_id'], row.get('id'), item['email'])

        try:
            fresh = turso_client.execute(
                'SELECT * FROM registrations WHERE id=:id LIMIT 1',
                {'id': row.get('id')}) or []
            if fresh:
                reg = fresh[0]
                link = _add_paid_registrant_to_meeting(reg)
                item['notified'] = bool(send_registration_confirmation(
                    to_email=reg.get('email', ''),
                    name=reg.get('name', 'Guest'),
                    event_title=reg.get('event_title', ''),
                    event_type=reg.get('event_type', 'event'),
                    meeting_link=link,
                ))
                if item['notified']:
                    turso_client.execute(
                        'UPDATE registrations SET email_sent=1 WHERE id=:id',
                        {'id': reg.get('id')})
        except Exception as exc:  # noqa: BLE001 — the money is already recorded
            logger.exception('sync_payments: notify failed for %s: %s', row.get('id'), exc)

        recovered.append(item)

    return Response({
        'checked': checked,
        'recovered': recovered,
        'recovered_count': len(recovered),
        'errors': errors,
        'dry_run': dry_run,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def master_sheet(request):
    """One row per person, with the webinars they registered for attached.

    The registration table is a ledger: one row per registration, so somebody
    who retried a failed payment twice appears three times and gets counted,
    mailed and chased as three people. This groups it by email — the same data,
    read as people rather than as events.

    Nothing is written and no row is merged in storage. The ledger stays the
    financial record; this is a view over it, so the money trail is untouched
    and the answer changes the moment the ledger does.

    GET /api/webinar/master-sheet/
      ?q=          search name / email / phone
      ?event_key=  only people who registered for this event
      ?status=     paid | pending | refunded | free
    """
    if not turso_client.is_configured():
        return Response({'rows': [], 'count': 0})
    try:
        turso_client.setup_tables()
        rows = turso_client.execute(
            'SELECT * FROM registrations ORDER BY registered_at DESC LIMIT 5000') or []
        scoped_key = request.query_params.get('event_key', '').strip()
        scoped_event = _find_event_registration(scoped_key) if scoped_key else None
        portal_kind = scoped_event.kind if scoped_event else request.query_params.get('portal_kind') or 'webinar'
        rows = _registrations_for_portal(rows, portal_kind)
    except turso_client.TursoError as exc:
        logger.error('master_sheet read failed: %s', exc)
        return Response({'rows': [], 'count': 0, 'error': str(exc)}, status=503)

    def took_money(status):
        return str(status or '').lower() in ('paid', 'refunded')

    people = {}
    for r in rows:
        email = (r.get('email') or '').strip().lower()
        if not email:
            continue

        person = people.get(email)
        if person is None:
            person = people[email] = {
                'email': email,
                'name': '', 'phone': '', 'city': '', 'country': '',
                'utm_source': '', 'utm_medium': '', 'utm_campaign': '',
                # What they typed in "how did you hear about this?", kept beside
                # the UTM because the two disagree often enough to matter.
                'source': '',
                'first_seen': r.get('registered_at') or '',
                'last_seen': r.get('registered_at') or '',
                'events': [],
                'registration_count': 0,
                'attempts': 0,
                'paid_count': 0,
                'refunded_count': 0,
                'total_paid_paise': 0,
                'attended_count': 0,
                'certificate_ids': [],
                'row_ids': [],
            }

        # Keep the best value seen, not the newest: a later row with a blank
        # phone should not erase a number an earlier one supplied.
        for field in ('name', 'phone', 'city', 'country',
                      'utm_source', 'utm_medium', 'utm_campaign'):
            value = str(r.get(field) or '').strip()
            if value and not person[field]:
                person[field] = value

        # Credit goes to the link they actually paid through. Someone who tries
        # three times can arrive from three different links — Diya registered
        # via google.com, then email, then linkedin, and paid on the last — so
        # first-touch would credit a link that earned nothing. The paying row
        # overrides whatever was recorded before it.
        if str(r.get('payment_status') or '').lower() == 'paid':
            for field in ('utm_source', 'utm_medium', 'utm_campaign'):
                value = str(r.get(field) or '').strip()
                if value:
                    person[field] = value
            typed = str(r.get('source') or '').strip()
            if typed:
                person['source'] = typed
        elif not person.get('source'):
            person['source'] = str(r.get('source') or '').strip()

        when = r.get('registered_at') or ''
        if when:
            if not person['first_seen'] or when < person['first_seen']:
                person['first_seen'] = when
            if when > person['last_seen']:
                person['last_seen'] = when

        person['row_ids'].append(r.get('id'))
        status = str(r.get('payment_status') or '').lower()

        # One entry per event, not per row: the retries collapse here.
        key = (r.get('event_id') or r.get('event_title') or '').strip()
        entry = next((e for e in person['events'] if e['event_key'] == key), None)
        if entry is None:
            entry = {
                'event_key': key,
                'event_title': r.get('event_title') or '',
                'event_date': r.get('event_date') or '',
                'registered_at': when,
                'status': status,
                'attempts': 0,
                'attended': False,
                'certificate_id': '',
                'amount_paise': 0,
            }
            person['events'].append(entry)
            person['registration_count'] += 1

        entry['attempts'] += 1
        person['attempts'] += 1

        # A settled status outranks an abandoned attempt, so the event shows how
        # it actually ended rather than whichever row happened to be read last.
        if took_money(status) or status == 'free':
            entry['status'] = status
        if str(r.get('attended') or '') in ('1', 'True', 'true'):
            entry['attended'] = True
            person['attended_count'] += 1
        cert = str(r.get('webinar_certificate_id') or '').strip()
        if cert:
            entry['certificate_id'] = cert
            person['certificate_ids'].append(cert)

        if status == 'paid':
            person['paid_count'] += 1
            paid = int(r.get('final_amount') or r.get('amount') or 0)
            person['total_paid_paise'] += paid
            entry['amount_paise'] = paid
        elif status == 'refunded':
            person['refunded_count'] += 1
            entry['amount_paise'] = int(r.get('final_amount') or r.get('amount') or 0)

    # Mail status lives in MailContact on the default database, which the router
    # will not let us join to the Turso ledger — so it is attached here instead.
    # Contacts who never registered are folded in too: most of the list arrived
    # from the CSV import, and somebody who unsubscribes must be findable
    # whether or not they ever signed up for a webinar.
    try:
        from accounts_app.models import MailContact
        for contact in MailContact.objects.all().iterator():
            email = (contact.email or '').strip().lower()
            if not email:
                continue
            person = people.get(email)
            if person is None and portal_kind == 'event':
                continue  # The Event sheet contains event registrants, not the global mail list.
            if person is None:
                person = people[email] = {
                    'email': email,
                    'name': contact.name or '', 'phone': contact.phone or '',
                    'city': contact.city or '', 'country': contact.country or '',
                    'utm_source': contact.utm_source or '',
                    'utm_medium': contact.utm_medium or '',
                    'utm_campaign': contact.utm_campaign or '',
                    'source': '',
                    'first_seen': '', 'last_seen': '',
                    'events': [], 'registration_count': 0, 'attempts': 0,
                    'paid_count': 0, 'refunded_count': 0, 'total_paid_paise': 0,
                    'attended_count': 0, 'certificate_ids': [], 'row_ids': [],
                    # Never registered, only ever mailed — worth showing plainly
                    # rather than as a row that looks like an empty registration.
                    'contact_only': True,
                }
            else:
                person['contact_only'] = False
                for field in ('name', 'phone', 'city', 'country'):
                    value = str(getattr(contact, field, '') or '').strip()
                    if value and not person.get(field):
                        person[field] = value

            person['mail_status'] = contact.status
            person['mail_status_reason'] = contact.status_reason or ''
            person['can_email'] = (contact.status == MailContact.ACTIVE)
    except Exception as exc:  # noqa: BLE001 — the sheet is still useful without it
        logger.warning('Could not attach mail status to the master sheet: %s', exc)

    # Anyone with no contact record at all is mailable until told otherwise.
    for person in people.values():
        person.setdefault('mail_status', 'active')
        person.setdefault('mail_status_reason', '')
        person.setdefault('can_email', True)
        person.setdefault('contact_only', False)

    result = list(people.values())

    # Filter by mail status — the screen for "who has unsubscribed?", which is
    # unanswerable by scrolling a thousand rows.
    mail_status = request.query_params.get('mail_status', '').strip().lower()
    if mail_status and mail_status != 'all':
        result = [p for p in result if p.get('mail_status') == mail_status]

    event_key = request.query_params.get('event_key', '').strip()
    if event_key:
        allowed = set(_slug_variants(event_key))
        result = [p for p in result
                  if any(e['event_key'] in allowed for e in p['events'])]

    status_filter = request.query_params.get('status', '').strip().lower()
    if status_filter:
        result = [p for p in result
                  if any(e['status'] == status_filter for e in p['events'])]

    q = request.query_params.get('q', '').strip().lower()
    if q:
        result = [p for p in result
                  if q in p['email'] or q in p['name'].lower()
                  or q in (p['phone'] or '')]

    # Registrants first, then everyone we only hold an address for: the people
    # with a history are the ones anybody is looking for, and sorting purely by
    # last_seen buried them under a thousand imported contacts with no date.
    result.sort(key=lambda p: (not p.get('contact_only'), p.get('last_seen') or ''),
                reverse=True)

    # Counted across everyone, not the filtered view, so the tabs still show
    # their totals while one of them is selected.
    status_counts = {}
    for person in people.values():
        key = person.get('mail_status') or 'active'
        status_counts[key] = status_counts.get(key, 0) + 1

    # Paginated because the browser, not the server, is the bottleneck: this
    # query runs in well under a tenth of a second, but handing a thousand rows
    # to the table froze the tab outright — every row carries buttons and
    # handlers, and the whole lot was being rendered at once.
    total = len(result)
    try:
        page = max(1, int(request.query_params.get('page') or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = int(request.query_params.get('per_page') or 100)
    except (TypeError, ValueError):
        per_page = 100
    per_page = max(10, min(per_page, 500))

    start = (page - 1) * per_page
    page_rows = result[start:start + per_page]

    return Response({
        'rows': page_rows,
        'count': total,
        'page': page,
        'per_page': per_page,
        'pages': max(1, (total + per_page - 1) // per_page),
        'has_more': start + per_page < total,
        # The gap between these two is the duplication the ledger carries.
        'ledger_rows': len(rows),
        'people': len(people),
        'status_counts': status_counts,
        'mailable': sum(1 for p in people.values() if p.get('can_email')),
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def list_registrations_extended(request):
    """
    Same as list_registrations but includes the `attended` column.
    GET /api/webinar/registrations-full/
    Optional query: ?event_key=... to filter by event
    """
    if not turso_client.is_configured():
        return Response({'rows': [], 'count': 0})
    try:
        turso_client.setup_tables()
    except turso_client.TursoError as exc:
        logger.error('setup_tables failed in list_registrations_extended: %s', exc)
        return Response({'rows': [], 'count': 0, 'error': str(exc)}, status=503)

    event_key = request.query_params.get('event_key', '').strip()
    event_pk = request.query_params.get('event_pk', '').strip()
    try:
        if event_key:
            # Accept every slug spelling this title has been stored under; see
            # _slug_variants for why more than one exists.
            _vars = _slug_variants(event_key)
            _ph = ', '.join(f':k{i}' for i in range(len(_vars)))
            rows = turso_client.execute(
                f"SELECT * FROM registrations WHERE event_id IN ({_ph}) "
                "ORDER BY registered_at DESC LIMIT 1000",
                {f'k{i}': v for i, v in enumerate(_vars)},
            )
            # Registrations are keyed by title slug, so two events that ever
            # shared a title share registrations. A registration cannot predate
            # its own event — drop anything older than this event's creation.
            ev = _find_event_registration(event_key, event_pk)
            rows = _registrations_for_portal(rows, ev.kind if ev else
                                             request.query_params.get('portal_kind') or 'event')
            if ev is not None and getattr(ev, 'created_at', None):
                cutoff = ev.created_at
                if cutoff.tzinfo is None:
                    cutoff = cutoff.replace(tzinfo=datetime.timezone.utc)

                def _belongs(r):
                    try:
                        ts = str(r.get('registered_at') or '').replace(' ', 'T')
                        dt = datetime.datetime.fromisoformat(ts)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=datetime.timezone.utc)
                        return dt >= cutoff
                    except Exception:  # noqa: BLE001
                        return True    # unparseable → keep; never hide silently
                rows = [r for r in rows if _belongs(r)]
        else:
            rows = turso_client.execute(
                "SELECT * FROM registrations ORDER BY registered_at DESC LIMIT 1000"
            )
            portal_kind = request.query_params.get('portal_kind') or 'webinar'
            rows = _registrations_for_portal(rows, portal_kind)
        return Response({'rows': rows, 'count': len(rows)})
    except turso_client.TursoError as exc:
        logger.error('list_registrations_extended query failed: %s', exc)
        return Response({'rows': [], 'count': 0, 'error': str(exc)}, status=503)


def _active_crew_for_registration(max_id=None):
    from career_app.models import OnboardingSubmission

    members = OnboardingSubmission.objects.order_by('-id').values(
        'id', 'candidate_name', 'candidate_email', 'crew_id', 'role_offered',
        'status', 'account_status',
    )
    seen = set()
    eligible = []
    for member in members:
        email = str(member['candidate_email'] or '').strip().lower()
        try:
            validate_email(email)
        except ValidationError:
            continue
        if email in seen:
            continue
        seen.add(email)
        if (member['status'] == OnboardingSubmission.STATUS_VERIFIED
                and member['account_status'] == 'ACTIVE'
                and (max_id is None or member['id'] <= max_id)):
            eligible.append({**member, 'email': email})
    return sorted(eligible, key=lambda member: member['id'])


def _crew_registration_context(event):
    keys = _slug_variants(event.title)
    placeholders = ', '.join(f':key{i}' for i in range(len(keys)))
    params = {f'key{i}': key for i, key in enumerate(keys)}
    cutoff = event.created_at.isoformat() if event.created_at else '1970-01-01T00:00:00+00:00'
    params['cutoff'] = cutoff
    settled = (
        "(payment_status NOT IN ('pending','failed','cancelled') "
        "OR (payment_status IS NULL AND COALESCE(payment_required,0)=0))"
    )
    matching = (
        f"event_id IN ({placeholders}) AND {settled} "
        "AND (registered_at IS NULL OR datetime(registered_at) IS NULL "
        "OR datetime(registered_at)>=datetime(:cutoff))"
    )
    rows = turso_client.execute(
        f'SELECT id,email,source,email_sent FROM registrations WHERE {matching} ORDER BY id DESC',
        params,
    )
    existing = {}
    for row in rows:
        existing.setdefault(str(row.get('email') or '').strip().lower(), row)
    return matching, params, existing


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def register_active_crew(request):
    """Preview or register current crew in bounded, retryable batches."""
    try:
        event_id = int(request.query_params.get('event_id') or request.data.get('event_id'))
    except (TypeError, ValueError):
        return Response({'error': 'A valid event_id is required.'}, status=400)

    from tiesverse_app.models import EventRegistration
    event = EventRegistration.objects.using('turso_db').filter(pk=event_id).first()
    if not event or event.kind not in ('webinar', 'workshop') or event.status != 'upcoming':
        return Response({'error': 'This event is unavailable for crew registration.'}, status=404)
    if request.method == 'POST' and not webinar_can(request.user, 'send_emails', event.kind):
        return Response({'error': 'You do not have permission to send event emails.'}, status=403)
    if not turso_client.is_configured():
        return Response({'error': 'Registration store unavailable.'}, status=503)

    try:
        turso_client.setup_tables()
        matching, params, existing = _crew_registration_context(event)
    except turso_client.TursoError:
        logger.exception('Could not inspect crew registrations for event %s', event_id)
        return Response({'error': 'Registrations could not be checked.'}, status=503)

    if request.method == 'GET':
        members = _active_crew_for_registration()
        waiting = [m for m in members if m['email'] not in existing]
        retry = [m for m in members if m['email'] in existing
                 and str(existing[m['email']].get('source') or '').startswith('TIES crew batch ')
                 and str(existing[m['email']].get('email_sent') or '0') == '0']
        review = [m for m in members if m['email'] in existing
                  and str(existing[m['email']].get('source') or '').startswith('TIES crew batch ')
                  and str(existing[m['email']].get('email_sent')) == '2']
        return Response({
            'eligible': len(members),
            'already_registered': len(members) - len(waiting) - len(retry) - len(review),
            'to_register': len(waiting), 'email_retry': len(retry), 'email_review': len(review),
            'max_member_id': max((m['id'] for m in members), default=0),
        })

    try:
        after_id = int(request.data.get('after_id', 0))
        max_id = int(request.data.get('max_member_id'))
        if after_id < 0 or max_id < 1:
            raise ValueError
    except (TypeError, ValueError):
        return Response({'error': 'A valid preview is required.'}, status=400)

    pending = [m for m in _active_crew_for_registration(max_id) if m['id'] > after_id]
    batch = pending[:5]
    result = {'processed': 0, 'registered': 0, 'skipped': 0, 'emailed': 0,
              'email_failed': 0, 'next_after_id': after_id, 'done': len(pending) <= len(batch)}
    event_key = re.sub(r'^-|-$', '', re.sub(r'[^a-z0-9]+', '-', event.title.lower().strip()))
    for member in batch:
        email = member['email']
        row = existing.get(email)
        is_retry = (row is not None
                    and str(row.get('source') or '').startswith('TIES crew batch ')
                    and str(row.get('email_sent') or '0') == '0')
        if row and not is_retry:
            result['skipped'] += 1
        else:
            if not is_retry:
                insert_params = {
                    **params, 'event_id': event_key, 'event_title': event.title,
                    'event_type': event.kind, 'event_date': event.date or '',
                    'name': member['candidate_name'], 'email': email,
                    'role': member['role_offered'] or '', 'organization': 'TIESVERSE',
                    'source': f"TIES crew batch ({member['crew_id'] or member['id']})",
                    'registered_at': _utcnow().isoformat(),
                    'amount': int(event.price or 0) * 100,
                }
                try:
                    inserted = turso_client.execute(
                        'INSERT INTO registrations '
                        '(event_id,event_title,event_type,event_date,name,email,role,organization,source,'
                        'registered_at,payment_required,amount,payment_status,coupon_code,discount_amount,final_amount) '
                        'SELECT :event_id,:event_title,:event_type,:event_date,:name,:email,:role,:organization,'
                        ":source,:registered_at,0,:amount,'free','TIES-CREW',:amount,0 "
                        f'WHERE NOT EXISTS (SELECT 1 FROM registrations WHERE lower(email)=:email AND {matching}) '
                        'RETURNING id',
                        insert_params,
                    )
                except turso_client.TursoError:
                    logger.exception('Could not register crew member for event %s', event_id)
                    return Response({'error': 'Crew registration stopped. Reopen the preview to resume.'}, status=503)
                if not inserted:
                    result['skipped'] += 1
                    result['processed'] += 1
                    result['next_after_id'] = member['id']
                    continue
                row = {'id': inserted[0]['id'], 'email': email,
                       'source': insert_params['source'], 'email_sent': 0}
                existing[email] = row
                result['registered'] += 1

            try:
                # Claim before SES. If a worker stops after sending but before
                # recording success, status 2 needs review instead of a blind resend.
                claim = turso_client.execute(
                    'UPDATE registrations SET email_sent=2 '
                    'WHERE id=:id AND COALESCE(email_sent,0)=0 RETURNING id',
                    {'id': row['id']},
                )
                if not claim:
                    result['skipped'] += 1
                else:
                    link = _deliver_meeting_link(event_key, event.title, email)
                    try:
                        sent = send_registration_confirmation(
                            email, member['candidate_name'], event.title, event.kind,
                            event.date or '', meeting_link=link,
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception('Crew confirmation failed for event %s', event_id)
                        sent = False
                    turso_client.execute(
                        'UPDATE registrations SET email_sent=:sent WHERE id=:id AND email_sent=2',
                        {'id': row['id'], 'sent': 1 if sent else 0},
                    )
                    result['emailed' if sent else 'email_failed'] += 1
            except turso_client.TursoError:
                logger.exception('Crew email state could not be recorded for event %s', event_id)
                result['email_failed'] += 1
        result['processed'] += 1
        result['next_after_id'] = member['id']
    return Response(result)


# ─── Event Certificate Link ───────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('send_emails')
def event_certificate_link(request):
    """
    GET  ?event_key=...&event_type=event|webinar  → current cert assignment
    POST { event_key, event_type, template_id, template_name }  → save assignment
    """
    from tiesverse_app.models import EventRegistration, Event

    event_key  = request.query_params.get('event_key') or request.data.get('event_key', '')
    event_type = request.query_params.get('event_type') or request.data.get('event_type', 'webinar')
    event_key  = str(event_key).strip()
    event_type = str(event_type).strip().lower()
    if event_type not in ('event', 'webinar', 'workshop'):
        return Response({'error': 'Invalid event type.'}, status=400)

    def _get_obj():
        # The frontend keys events by their slugified title (e.g. "test"), not the
        # numeric PK — so only try an id lookup when the key is actually numeric,
        # then fall back to an exact title match, then a slug match.
        Model = Event if event_type == 'event' else EventRegistration
        queryset = Model.objects.all()
        if event_type in ('webinar', 'workshop'):
            queryset = queryset.filter(kind=event_type)
        ek = str(event_key).strip()
        if ek.isdigit():
            obj = queryset.filter(id=int(ek)).first()
            if obj:
                return obj
        obj = queryset.filter(title__iexact=ek).first()
        if obj:
            return obj
        for e in queryset:
            if slugify(e.title) == ek:
                return e
        return None

    if request.method == 'GET':
        obj = _get_obj()
        if not obj:
            return Response({'template_id': '', 'template_name': ''})
        return Response({
            'template_id':   getattr(obj, 'certificate_template_id', ''),
            'template_name': getattr(obj, 'certificate_template_name', ''),
        })

    # POST — save assignment
    template_id   = str(request.data.get('template_id', '')).strip()
    template_name = str(request.data.get('template_name', '')).strip()
    obj = _get_obj()
    if not obj:
        return Response({'error': 'Event/webinar not found.'}, status=404)

    obj.certificate_template_id   = template_id
    obj.certificate_template_name = template_name
    obj.save(update_fields=['certificate_template_id', 'certificate_template_name'])
    return Response({'saved': True, 'template_id': template_id, 'template_name': template_name})


# ─── Per-webinar mail automation (broadcast) + send analytics ─────────────────

def _has_paid(row):
    """True when this registrant has actually paid.

    A free webinar has no payment step, so `payment_required` being falsy is
    itself a completed registration — treating those as unpaid would exclude
    every registrant of every free session.
    """
    if not int(row.get('payment_required') or 0):
        return True
    return str(row.get('payment_status') or '').lower() == 'paid'


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_registrations')
def answers_summary(request):
    """Google-Forms-style summary of what registrants ANSWERED, per question.

    GET /api/webinar/answers-summary/?event_key=...

    One pass over the rows, aggregated server-side, cached 60 s — the raw
    registrations never ship to the browser for this view (Tier 0 spec).
    Covers three layers:
      * the event's custom form questions (custom_answers, keyed by LABEL);
      * the built-in asked-at-registration fields (role, organization,
        country, source, expectations, speaker question);
      * orphan answers whose question was since renamed or deleted — shown,
        never silently lost.
    """
    event_key = request.query_params.get('event_key', '').strip()
    if not event_key:
        return Response({'error': 'event_key is required.'}, status=400)
    from django.core.cache import cache
    ck = f'ans-sum:v1:{event_key}'
    cached = cache.get(ck)
    if cached is not None:
        return Response(cached)

    variants = _slug_variants(event_key)
    questions = list(EventFormQuestion.objects.filter(
        event_key__in=variants).order_by('order', 'id'))

    _ph = ', '.join(f':k{i}' for i in range(len(variants)))
    try:
        rows = turso_client.execute(
            f"SELECT custom_answers, role, organization, country, source, "
            f"expectations, speaker_question FROM registrations "
            f"WHERE event_id IN ({_ph}) ORDER BY id DESC",
            {f'k{i}': v for i, v in enumerate(variants)})
    except turso_client.TursoError as exc:
        logger.error('answers_summary turso error: %s', exc)
        return Response({'error': str(exc)}, status=503)

    import json as _json
    total = len(rows)
    TEXT_SAMPLE = 50

    def _values_of(ans, qtype):
        """One answer -> list of option-values (checkbox may hold several)."""
        if ans is None:
            return []
        if isinstance(ans, list):
            return [str(a).strip() for a in ans if str(a).strip()]
        text = str(ans).strip()
        if not text:
            return []
        if qtype == 'checkbox':
            return [part.strip() for part in text.split(',') if part.strip()]
        return [text]

    # parse every row once
    parsed = []
    for r in rows:                       # turso rows are dicts keyed by column
        ca = r.get('custom_answers')
        try:
            d = _json.loads(ca) if ca else {}
            if not isinstance(d, dict):
                d = {}
        except Exception:  # noqa: BLE001 — a corrupt blob is one skipped row
            d = {}
        parsed.append((d, r))

    known_labels = set()
    out_questions = []
    for q in questions:
        known_labels.add(q.label)
        opts = [o.strip() for o in (q.options or '').split(',') if o.strip()]
        counts = {o: 0 for o in opts}
        other = {}
        samples = []
        answered = 0
        for d, _std in parsed:
            vals = _values_of(d.get(q.label), q.field_type)
            if not vals:
                continue
            answered += 1
            if q.field_type in ('select', 'radio', 'checkbox'):
                for v in vals:
                    if v in counts:
                        counts[v] += 1
                    else:
                        # an option edited/removed after people answered:
                        # bucketed visibly, never dropped
                        other[v] = other.get(v, 0) + 1
            else:
                if len(samples) < TEXT_SAMPLE:
                    samples.append(vals[0])
        out_questions.append({
            'label': q.label, 'type': q.field_type, 'required': q.required,
            'answered': answered, 'skipped': total - answered,
            'options': [{'label': o, 'count': counts[o]} for o in opts],
            'other_options': [{'label': k, 'count': v}
                              for k, v in sorted(other.items(), key=lambda kv: -kv[1])],
            'samples': samples,
        })

    # orphan answers: keys with no live question (renamed/deleted questions)
    orphan_counts = {}
    for d, _std in parsed:
        for k, v in d.items():
            if k in known_labels:
                continue
            vals = _values_of(v, 'text')
            if vals:
                bucket = orphan_counts.setdefault(k, {'answered': 0, 'samples': []})
                bucket['answered'] += 1
                if len(bucket['samples']) < 10:
                    bucket['samples'].append(vals[0])
    orphans = [{'label': k, **v} for k, v in orphan_counts.items()]

    # the built-in registration fields, summarized the same way
    STD = [('role', 'choice'), ('organization', 'choice'), ('country', 'choice'),
           ('source', 'choice'), ('expectations', 'text'), ('speaker_question', 'text')]
    standard = []
    for name, kind in STD:
        answered = 0
        counts = {}
        samples = []
        for _d, std in parsed:
            raw = (std.get(name) or '').strip()
            if not raw:
                continue
            answered += 1
            if kind == 'choice':
                key = raw if name in ('role', 'organization') else raw.title()
                counts[key] = counts.get(key, 0) + 1
            elif len(samples) < TEXT_SAMPLE:
                samples.append(raw)
        top = sorted(counts.items(), key=lambda kv: -kv[1])
        standard.append({
            'label': name.replace('_', ' ').title(), 'type': kind,
            'answered': answered, 'skipped': total - answered,
            'options': [{'label': k, 'count': v} for k, v in top[:20]],
            'other_count': sum(v for _k, v in top[20:]),
            'samples': samples,
        })

    payload = {'event_key': event_key, 'total': total,
               'questions': out_questions, 'standard': standard,
               'orphans': orphans}
    cache.set(ck, payload, 60)
    return Response(payload)


def _slug_variants(text):
    """Every event_id spelling a registration might have been stored under.

    The browser slugifies "Pakistan’s" to `pakistan-s` (punctuation becomes a
    hyphen) while Django's slugify drops the apostrophe entirely, giving
    `pakistans`. Registrations are keyed by whichever ran, so a lookup that
    assumes one spelling silently finds nobody.
    """
    raw = str(text or '')
    out = []
    js_style = re.sub(r'^-|-$', '', re.sub(r'[^a-z0-9]+', '-', raw.lower().strip()))
    candidates = [raw, slugify(raw), js_style]

    # Slugs cannot be un-slugified, so a key that arrives already slugified
    # cannot be translated by pattern-matching without mangling the rest of
    # it. Instead, find the event this key refers to and add every spelling of
    # its real title. That is exact rather than a guess.
    try:
        from tiesverse_app.models import EventRegistration
        for ev in EventRegistration.objects.all().only('title'):
            title = ev.title or ''
            forms = {
                slugify(title),
                re.sub(r'^-|-$', '', re.sub(r'[^a-z0-9]+', '-', title.lower().strip())),
            }
            if raw in forms or slugify(raw) in forms:
                candidates.extend(forms)
                break
    except Exception:  # noqa: BLE001
        pass

    for candidate in candidates:
        c = str(candidate or '').strip()
        if c and c not in out:
            out.append(c)
    return out


def _load_master_sheet_audience(event_key, exclude_registered=True):
    """Everyone in the master sheet, for inviting beyond one webinar's list.

    The other audiences are drawn from a single event's registrations, which is
    the wrong pool for an invitation: the people worth inviting are precisely
    those who have *not* registered yet. This reads the contact list instead —
    deduplicated, so somebody who registered three times is mailed once — and
    by default removes anyone already signed up for this event, because an
    invitation to someone holding a seat reads as carelessness.

    Suppressed contacts never appear: unsubscribed, bounced and junk are all
    excluded here as well as in the worker, so the count shown before sending
    is the count that will actually be mailed.
    """
    from accounts_app.models import MailContact

    contacts = MailContact.objects.filter(status=MailContact.ACTIVE)

    already = set()
    if exclude_registered and event_key:
        for row in _load_event_registrants(event_key, 'all') or []:
            email = (row.get('email') or '').strip().lower()
            if email:
                already.add(email)

    out = []
    for contact in contacts.iterator():
        email = (contact.email or '').strip().lower()
        if not email or email in already:
            continue
        out.append({
            'email': email,
            'name': contact.name or '',
            'phone': contact.phone or '',
            'city': contact.city or '',
            'country': contact.country or '',
        })
    return out


def _load_event_registrants(event_key, audience='all'):
    """Return this webinar's registrants from Turso, filtered by audience.
    audience: 'all' | 'attended' | 'not_attended' | 'paid' | 'unpaid'."""
    if not turso_client.is_configured():
        return []
    try:
        turso_client.setup_tables()
    except turso_client.TursoError:
        pass
    variants = _slug_variants(event_key)
    placeholders = ', '.join(f':k{i}' for i in range(len(variants)))
    rows = turso_client.execute(
        f"SELECT * FROM registrations WHERE event_id IN ({placeholders}) "
        "ORDER BY registered_at DESC LIMIT 2000",
        {f'k{i}': v for i, v in enumerate(variants)},
    )
    if audience == 'attended':
        rows = [r for r in rows if int(r.get('attended') or 0) == 1]
    elif audience == 'not_attended':
        rows = [r for r in rows if int(r.get('attended') or 0) != 1]
    elif audience == 'paid':
        rows = [r for r in rows if _has_paid(r)]
    elif audience == 'unpaid':
        rows = [r for r in rows if not _has_paid(r)]
    return rows


def _fetch_url_attachments(metas):
    from config.attachments import fetch_url_attachments
    return fetch_url_attachments(metas)


def _fetch_url_attachments_legacy(metas):
    """Download admin-uploaded files ({url, filename}) into email attachment
    tuples. The same files go to every recipient, so this runs once per send.
    Skips anything that fails; caps combined size to keep emails deliverable."""
    from urllib.request import urlopen
    import os
    out, total = [], 0
    for m in (metas or []):
        url = str((m or {}).get('url') or '').strip()
        if not url:
            continue
        fname = str((m or {}).get('filename') or '').strip() or os.path.basename(url.split('?')[0]) or 'attachment'
        try:
            with urlopen(url, timeout=25) as resp:
                blob = resp.read()
        except Exception:  # noqa: BLE001
            continue
        if not blob:
            continue
        total += len(blob)
        if total > 20 * 1024 * 1024:   # ~20 MB combined cap
            break
        ext = (fname.rsplit('.', 1)[-1] if '.' in fname else '').lower()
        subtype = 'pdf' if ext == 'pdf' else 'octet-stream'
        out.append((fname, blob, subtype))
    return out


_MANUAL_EVENT_EMAILS = {
    'custom_webinar_inviteprom', 'webinar_confirmation', 'webinar_reminder',
    'webinar_updated', 'webinar_followup',
}
_JOINING_EVENT_EMAILS = {'webinar_confirmation', 'webinar_reminder', 'webinar_updated'}
_EVENT_TIMING_KEYS = ('date', 'time', 'event_date', 'event_time', 'webinar_date', 'webinar_time', 'webinar_datetime')


def _event_email_facts(event_key, event_title='', event_pk=None, template_key=''):
    """Current event facts shared by manual preview, test, and real send."""
    from config.webinar_vars import webinar_context

    event = _find_event_registration(event_key or event_title, event_pk)
    facts = webinar_context(str(event.pk) if event else (event_key or event_title))
    if event is not None and template_key in _JOINING_EVENT_EMAILS and event.meeting_link:
        from webinar_app.join import join_page_url
        facts['join_link'] = join_page_url(event)
    return facts, event


def _event_email_readiness(template_key, context):
    """Block a send that would omit essential timing or its only CTA."""
    if template_key not in _MANUAL_EVENT_EMAILS:
        return []
    missing = []
    if not str(context.get('date') or '').strip():
        missing.append('event date')
    if not str(context.get('time') or '').strip():
        missing.append('event time')
    if template_key == 'custom_webinar_inviteprom' and not str(context.get('webinar_link') or '').strip():
        missing.append('registration page')
    if template_key in _JOINING_EVENT_EMAILS and not str(context.get('join_link') or '').strip():
        missing.append('joining page (generate the meeting first)')
    if template_key == 'webinar_followup' and not str(context.get('recording_link') or '').strip():
        missing.append('recording link')
    return missing


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('send_emails')
def webinar_email_preview(request):
    """Render a template exactly as the broadcast would, without sending.

    The screen used to substitute tokens in JavaScript with its own sample
    values, so any token it did not know about — every {{webinar_*}} one —
    survived into the preview and showed as a blank line. Rendering here means
    the preview is built by the same code that builds the real mail, so the two
    cannot drift apart again.

    Body: { event_key, event_title, template_key, extra_context? }
    The five built-in event actions always use their configured subject.
    """
    from config.email_templates import get_template, render_tokens, variable_defaults
    data = request.data or {}
    template_key = str(data.get('template_key') or '').strip()
    tpl = get_template(template_key) if template_key else None
    if tpl is None:
        return Response({'error': 'Unknown template.'}, status=400)

    event_key = str(data.get('event_key') or '').strip()
    event_title = str(data.get('event_title') or '').strip()
    extra = dict(data.get('extra_context') or {})
    facts, event = _event_email_facts(
        event_key, event_title, data.get('event_pk'), template_key)

    # Template defaults are fallbacks. Current event facts must replace stale
    # defaults, and only explicitly typed values may replace event facts.
    ctx = {
        **variable_defaults(getattr(tpl, 'variables', None)),
        **facts,
        'name': str(data.get('sample_name') or 'Aarav Sharma'),
        'topic': event_title, 'event_title': event_title,
    }
    for k, v in extra.items():
        if str(v or '').strip():
            ctx[str(k)] = v
    if template_key in _MANUAL_EVENT_EMAILS:
        # A typed or old template default must never replace the live event
        # schedule in an event-specific mail.
        ctx.update({k: facts.get(k, '') for k in _EVENT_TIMING_KEYS})

    # An invitation must never show the joining link, matching the send rule.
    _INVITE_LIKE = ('invite', 'invitation', 'promo', 'announce', 'broadcast')
    if any(w in template_key.lower() for w in _INVITE_LIKE):
        ctx['join_link'] = ''
    if template_key in _JOINING_EVENT_EMAILS:
        # Do not preview a raw Meet URL typed into the old advanced field.
        # Everyone gets the event's verified joining page.
        ctx['join_link'] = facts.get('join_link', '') if event else ''

    missing = _event_email_readiness(template_key, ctx)

    if template_key == CERTIFICATE_EMAIL_KEY:
        from django.conf import settings
        sample_id = 'TEST-PREVIEW'
        base = getattr(settings, 'VERIFY_URL', '') or 'https://tiesverse.com/verify'
        ctx.update(certificate_id=sample_id, verify_url=f'{base.rstrip("/")}?id={sample_id}')
        body_src = render_certificate_email(
            event_title=event_title or str(ctx.get('event_title') or ''),
            date=str(ctx.get('event_date') or ctx.get('date') or ''),
            time=str(ctx.get('event_time') or ctx.get('time') or ''),
        )
        subject_src = CERTIFICATE_EMAIL_SUBJECT
    else:
        from webinar_app.event_email import manual_event_email_body
        body_src = manual_event_email_body(template_key, event_title, tpl)
        subject_src = (tpl.subject if template_key in _MANUAL_EVENT_EMAILS
                       else (str(data.get('subject') or '').strip() or tpl.subject))
    from config.attachments import AttachmentError, clean_metas
    from webinar_app.event_email import with_document_labels
    try:
        body_src = with_document_labels(body_src, clean_metas(data.get('attachments')),
                                        certificate=template_key == CERTIFICATE_EMAIL_KEY)
    except AttachmentError as exc:
        return Response({'error': str(exc)}, status=400)
    return Response({
        'subject': render_tokens(subject_src, ctx),
        'html': render_tokens(body_src, ctx),
        'ready': not missing,
        'missing': missing,
        'event_date': ctx.get('date') or '',
        'event_time': ctx.get('time') or '',
        # So the screen can show what was resolved and what stayed empty.
        'resolved': {k: v for k, v in ctx.items() if k.startswith('webinar_')},
    })


def _marketing_suppression_reason(email):
    from accounts_app.models import MailContact

    try:
        suppressed = MailContact.objects.filter(email__iexact=email).exclude(
            status=MailContact.ACTIVE).exists()
    except Exception:  # noqa: BLE001 - do not mail when suppression cannot be checked
        logger.exception('Could not check marketing suppression')
        return 'Suppression check unavailable.'
    return 'Unsubscribed or suppressed.' if suppressed else ''


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('send_emails')
def webinar_email_preview(request):
    """Render a template exactly as the broadcast would, without sending.

    The screen used to substitute tokens in JavaScript with its own sample
    values, so any token it did not know about — every {{webinar_*}} one —
    survived into the preview and showed as a blank line. Rendering here means
    the preview is built by the same code that builds the real mail, so the two
    cannot drift apart again.

    Body: { event_key, event_title, template_key, subject?, extra_context? }
    """
    from config.email_templates import get_template, render_tokens, variable_defaults
    from config.webinar_vars import webinar_context

    data = request.data or {}
    template_key = str(data.get('template_key') or '').strip()
    tpl = get_template(template_key) if template_key else None
    if tpl is None:
        return Response({'error': 'Unknown template.'}, status=400)

    event_key = str(data.get('event_key') or '').strip()
    event_title = str(data.get('event_title') or '').strip()
    extra = data.get('extra_context') or {}

    # Same precedence as the send: webinar auto -> declared defaults -> typed.
    ctx = {
        **webinar_context(event_key or event_title),
        **variable_defaults(getattr(tpl, 'variables', None)),
        'name': str(data.get('sample_name') or 'Aarav Sharma'),
        'topic': event_title, 'event_title': event_title,
    }
    for k, v in extra.items():
        if str(v or '').strip():
            ctx[str(k)] = v

    # An invitation must never show the joining link, matching the send rule.
    _INVITE_LIKE = ('invite', 'invitation', 'promo', 'announce', 'broadcast')
    if any(w in template_key.lower() for w in _INVITE_LIKE):
        ctx['join_link'] = ''

    subject_src = str(data.get('subject') or '').strip() or tpl.subject
    return Response({
        'subject': render_tokens(subject_src, ctx),
        'html': render_tokens(tpl.body_html, ctx),
        # So the screen can show what was resolved and what stayed empty.
        'resolved': {k: v for k, v in ctx.items() if k.startswith('webinar_')},
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('send_emails')
def webinar_broadcast(request):
    """
    Bulk-email a webinar's registrants using an admin email template.
    Body: {
      event_key, event_type, event_title,
      template_key,                 # e.g. webinar_reminder | webinar_followup | any key
      subject (optional override for non-event templates),
      audience: 'all' | 'attended' | 'not_attended',
      extra_context: { join_link, recording_link, time, ... },   # merged into tokens
      test_email (optional)         # if set, send ONE test to this address only
    }
    Records one EmailSendLog per recipient + one aggregate EmailCampaign.
    """
    from accounts_app.models import EmailSendLog, EmailCampaign
    from config.email_templates import get_template, render_tokens, variable_defaults
    from config.email_utils import send_email
    from webinar_app import certificates as _wc

    data = request.data or {}
    event_key   = str(data.get('event_key') or '').strip()
    event_type  = str(data.get('event_type') or 'webinar').strip()
    event_title = str(data.get('event_title') or '').strip()
    # Callers sometimes pass only event_key (which for webinars IS the title
    # or its slug). Everything downstream keys on the title — the id prefix,
    # the registrant-name enrichment, the certificate-number write-back to
    # the registration row — so resolve it rather than run with ''.
    if not event_title and event_key:
        try:
            _ev = _find_event_registration(event_key, None)
            event_title = (getattr(_ev, 'title', '') or '').strip() or event_key
        except Exception:  # noqa: BLE001
            event_title = event_key
    template_key = str(data.get('template_key') or '').strip()
    audience    = str(data.get('audience') or 'all').strip()
    subject_override = str(data.get('subject') or '').strip()
    extra = dict(data.get('extra_context') or {})
    test_email  = str(data.get('test_email') or '').strip().lower()
    test_name   = str(data.get('test_name') or '').strip() or 'Preview Name'

    # An invitation goes to people who have not registered and, on a paid
    # webinar, have not paid — so it must never carry the joining link. Only
    # templates sent to confirmed attendees get it auto-filled; anything else
    # would hand the Meet to the whole mailing list.
    _INVITE_LIKE = ('invite', 'invitation', 'promo', 'announce', 'broadcast')
    _key_l = template_key.lower()
    link_allowed = not any(word in _key_l for word in _INVITE_LIKE)

    # Preview and real send resolve the same current event. The join URL is
    # always our verified join page for these transactional actions.
    try:
        _event_facts, _ev = _event_email_facts(
            event_key, event_title, data.get('event_pk'), template_key)
    except Exception:  # noqa: BLE001
        _event_facts, _ev = {}, None
    if template_key in _MANUAL_EVENT_EMAILS:
        for key in _EVENT_TIMING_KEYS:
            extra.pop(key, None)
            _event_facts.setdefault(key, '')
    if template_key in _JOINING_EVENT_EMAILS:
        extra['join_link'] = _event_facts.get('join_link', '')
    elif link_allowed and _ev is not None and _ev.meeting_link and not str(extra.get('join_link') or '').strip():
        from webinar_app.join import join_page_url
        extra['join_link'] = join_page_url(_ev)

    # Belt and braces: even if the link was passed in by hand or sits in the
    # template body, strip it from an invitation rather than trust the caller.
    if not link_allowed:
        extra.pop('join_link', None)
        extra['join_link'] = ''

    # Certificate attachment options
    cert_template_id = str(data.get('certificate_template_id') or '').strip()
    include_certificate = bool(data.get('include_certificate'))
    if include_certificate:
        template_key = CERTIFICATE_EMAIL_KEY
        if not cert_template_id:
            event = _find_event_registration(event_key, data.get('event_pk'))
            if event is not None:
                cert_template_id = _wc.effective_template(event)['template_id']
        if not cert_template_id:
            return Response({'error': 'Assign a certificate design to this event or set a default in Certificate Automation.'}, status=422)
        cert_event = _find_event_registration(event_key, data.get('event_pk'))
        if cert_event is None:
            return Response({'error': 'The event must be saved before certificates can be issued.'}, status=422)
        from webinar_app.certificate_review import load_review
        try:
            _cert_template, cert_approved, _stamp, _cert_ctx, cert_wording = load_review(
                cert_event, cert_template_id)
        except (ValueError, OSError) as exc:
            return Response({'error': str(exc)}, status=422)
        if not data.get('test_email') and not cert_approved:
            return Response({'error': 'Review and approve the certificate wording and PDF before sending.'}, status=422)
    include_id = bool(data.get('include_id'))
    cert_fields = data.get('certificate_fields') or {}    # {var: {source, value}} explicit mapping
    cert_name_var = cert_id_var = None
    cert_all_vars = []
    cert_elements = []
    cert_template_name = ''
    if include_certificate:
        try:
            cert_name_var, cert_id_var, cert_all_vars, cert_elements, cert_template_name = _cert_template_vars(cert_template_id)
        except Exception:  # noqa: BLE001
            return Response({'error': 'Could not read the certificate template — check it still exists.'}, status=422)

    if not template_key:
        return Response({'error': 'template_key is required.'}, status=400)
    tpl = get_template(template_key)
    if tpl is None:
        return Response({'error': f'Unknown template: {template_key}'}, status=400)
    from webinar_app.event_email import manual_event_email_body
    manual_body_src = manual_event_email_body(template_key, event_title, tpl)
    subject_source = (CERTIFICATE_EMAIL_SUBJECT if include_certificate else
                      tpl.subject if template_key in _MANUAL_EVENT_EMAILS else
                      (subject_override or tpl.subject))

    actor = (request.user.get_full_name() or request.user.get_username() or '')[:200]

    # Resolved once per send, not per recipient.
    _webinar_ctx = _event_facts
    send_facts = {
        **variable_defaults(getattr(tpl, 'variables', None)),
        **_webinar_ctx, **extra,
        'topic': event_title, 'event_title': event_title,
    }
    missing = _event_email_readiness(template_key, send_facts)
    if missing:
        return Response({
            'error': 'Complete the event details before sending: ' + ', '.join(missing) + '.',
            'missing': missing,
        }, status=422)
    # The event's own facts — title, date, speakers, type — as columns on
    # every recipient row, so a certificate field mapped to event_title /
    # event_date / event_speakers / event_type prints the real event on both
    # the inline and the queued path. Never typed by hand again.
    _event_ctx = _wc.event_context(event_key, event_title)
    cert_body_src = ''
    if include_certificate:
        cert_body_src = render_certificate_email(
            event_title=event_title,
            date=_event_ctx.get('event_date') or '',
            time=_event_ctx.get('event_time') or '',
        )

    def _context_for(name, row=None):
        from config.email_templates import variable_defaults
        ctx = {
            # This webinar's own title/date/time/speakers/link, so an invite
            # template carries the real event instead of whatever was hardcoded
            # in its HTML. Overridden by anything typed on the send screen.
            # declared-variable defaults next, so any {{token}} the admin defined
            # a default for is filled even when not supplied here (no leaks).
            **variable_defaults(getattr(tpl, 'variables', None)),
            **_webinar_ctx,
            'name': name or 'there',
            'topic': event_title,
            'event_title': event_title,
            'event_type': event_type,
        }
        for k, v in (extra or {}).items():
            ctx[str(k)] = v
        # per-recipient columns (from an uploaded/typed list) become tokens too
        for k, v in (row or {}).items():
            if k not in ('email', 'name') and v not in (None, ''):
                ctx[str(k)] = v
        return ctx

    def _send_one(to_email, name, row=None, attachments=None, certificate_id=''):
        ctx = _context_for(name, row)
        if certificate_id:
            from django.conf import settings
            ctx['certificate_id'] = certificate_id
            base = getattr(settings, 'VERIFY_URL', '') or 'https://tiesverse.com/verify'
            ctx['verify_url'] = f'{base.rstrip("/")}?id={certificate_id}'
        subject = render_tokens(subject_source, ctx)
        body = render_tokens(cert_body_src if include_certificate else manual_body_src, ctx)

        # Marketing mail has to carry a one-click unsubscribe, and this function
        # is every send that does not go through the background worker — the
        # test preview and any broadcast small enough to run inline. Without
        # this the test looked nothing like the real thing and small sends went
        # out non-compliant.
        #
        # Certificates are transactional: someone who opted out of marketing has
        # still earned the certificate, so those carry no unsubscribe link.
        headers = None
        if not include_certificate:
            try:
                from accounts_app.unsubscribe import (
                    get_or_create_contact, unsubscribe_headers, unsubscribe_link)
                contact = get_or_create_contact(to_email, name=name)
                headers = unsubscribe_headers(contact) or None
                url = unsubscribe_link(contact)
                if url:
                    if '{{unsubscribe_url}}' in (manual_body_src or ''):
                        body = body.replace('{{unsubscribe_url}}', url)
                    else:
                        body += (
                            '<div style="margin-top:28px;padding-top:16px;'
                            'border-top:1px solid #e5e7eb;font-family:Arial,sans-serif;'
                            'font-size:12px;line-height:1.5;color:#6b7280;text-align:center">'
                            'You are receiving this because you registered with TIESVERSE '
                            'or signed up for our updates.<br>'
                            f'<a href="{url}" style="color:#6b7280;text-decoration:underline">'
                            'Unsubscribe from these emails</a>'
                            '</div>'
                        )
            except Exception:  # noqa: BLE001 — a missing footer must not stop the send
                headers = None

        ok = send_email(to_email, subject, body, from_email=sender_for_kind(event_type),
                        enabled=True, attachments=attachments, headers=headers)
        return ok, subject

    def _cert_attachment(name, row=None, email='', is_test=False):
        """This recipient's certificate PDF.

        Returns (attachments, cert_id, error). The error matters: a failure used
        to be swallowed, so the covering email went out with no certificate
        attached and was still reported as sent. The caller now refuses to send
        rather than deliver an empty promise.
        """
        if not include_certificate:
            return None, '', ''
        cert_id, reused = '', False
        if include_id and is_test:
            # A test send must not mint or reuse a real number for whoever
            # typed their own address, and records nothing.
            import secrets as _secrets
            cert_id = 'TEST-' + ''.join(_secrets.choice('0123456789ABCDEF') for _ in range(6))
        elif include_id:
            # One person, one number. A re-send re-issues under the number
            # they already hold for this template — minting fresh every time
            # gave one attendee three different ids in an afternoon, and the
            # verify store (unique per person+template) then refused to record
            # numbers two and three, so their QRs answered "not valid".
            # The number follows the PERSON + EVENT — the same rule the queued
            # worker applies (webinar_app.certificates), so either path
            # re-issues the number they already hold and never mints a second.
            cert_id, reused = _wc.certificate_number(email, event_title, event_key, cert_template_id)
        try:
            from webinar_app.certificate_review import reviewed_elements
            cert_text, protected = reviewed_elements(cert_elements, _event_ctx, cert_wording)
            gen_data = _build_cert_data(cert_fields, row, name, cert_id, cert_name_var, cert_id_var, cert_all_vars)
            gen_data.update(protected)
            pdf = _generate_certificate_pdf(cert_template_id, gen_data, text_elements=cert_text)
            if not pdf:
                return None, '', 'The certificate generator returned an empty file.'
            # A scannable proof of authenticity, and the record that makes it
            # mean something. Webinar certificates carried an ID that was
            # printed and logged but never written to certificate_records, so
            # anyone checking it on tiesverse.com/verify was told — wrongly —
            # that the certificate was not valid. HR certificates have done
            # both since campaign_jobs; these now do the same.
            # The artwork does not fill its page: the studio lays a landscape
            # certificate on an A4 portrait sheet, leaving a wide white margin
            # above and below. Trim the page to the artwork before anything is
            # drawn on it, so the certificate IS the page — and so the QR's
            # bottom-right lands on the certificate rather than out on the
            # blank paper below it.
            # Stamp BEFORE cropping. Cropping only narrows the mediabox; the
            # page keeps its original coordinate space, so the {{qr}} anchor's
            # stored position stays valid and needs no rebasing. Doing it in
            # this order also means the stamper measures the full page, which
            # is the space those coordinates were authored in.
            if cert_id:
                stamped = _stamp_verify_qr(pdf, cert_id, cert_elements)
                if not stamped or stamped == pdf:
                    return None, '', 'The verification QR could not be rendered; no certificate was sent.'
                pdf = stamped
                if is_test:
                    pass   # a test leaves no record behind
                elif not reused:
                    _wc.record_certificate(cert_id, name, email, _event_ctx,
                                           template_id=cert_template_id, template_name=cert_template_name,
                                           position=str((row or {}).get('role') or ''))
                else:
                    # The number lands on the registration row either way, so
                    # the Registrations tab shows who holds what.
                    try:
                        from webinar_app.turso_client import store_registration_certificate
                        store_registration_certificate(event_title, email, cert_id)
                    except Exception:  # noqa: BLE001
                        pass
            # Now trim the page to the artwork, so the certificate IS the page
            # instead of a landscape design adrift on an A4 portrait sheet.
            pdf = _crop_to_artwork(pdf) or pdf
            fname = f"certificate-{(name or 'participant').replace(' ', '_')[:40]}.pdf"
            return [(fname, pdf, 'pdf')], cert_id, ''
        except Exception as exc:  # noqa: BLE001
            logger.warning('certificate generation failed for %s: %s', name or '?', exc)
            return None, '', f'Certificate could not be generated: {exc}'

    # Admin-uploaded documents/PDFs — same set attached to every recipient.
    from config.attachments import AttachmentError, clean_metas
    from webinar_app.event_email import with_document_labels
    try:
        doc_metas = clean_metas(data.get('attachments'))
        doc_attachments = _fetch_url_attachments(doc_metas)
    except AttachmentError as exc:
        return Response({'error': str(exc)}, status=400)
    try:
        if doc_metas:
            manual_body_src = with_document_labels(manual_body_src, doc_metas)
            cert_body_src = with_document_labels(cert_body_src, doc_metas, certificate=include_certificate)
    except AttachmentError as exc:
        return Response({'error': str(exc)}, status=400)

    # ---- test send: one email, not logged as a campaign ----
    if test_email:
        reason = _marketing_suppression_reason(test_email) if not include_certificate else ''
        if reason:
            return Response({'test': True, 'sent': False, 'skipped': True,
                             'to': test_email, 'error': reason})
        cert_att, _cid, cert_err = _cert_attachment(test_name, {**_event_ctx, 'name': test_name}, test_email, is_test=True)
        if cert_err:
            # Better to fail the preview than to show a working email that will
            # arrive empty for every real recipient.
            #
            # 502 was the wrong status for OUR refusal: nginx and the browser
            # read it as "the app is down", and the screen printed the upstream
            # HTML error page instead of this message. 422 says the request
            # could not be fulfilled and lets the message through.
            return Response({'error': cert_err}, status=422)
        att = (cert_att or []) + doc_attachments
        ok, subject = _send_one(test_email, test_name, attachments=(att or None), certificate_id=_cid)
        return Response({'test': True, 'sent': bool(ok), 'stubbed': not ok, 'to': test_email, 'subject': subject})

    if not event_key:
        return Response({'error': 'event_key is required.'}, status=400)

    # Recipient source: an explicit list (CSV upload / manual entry) OR the
    # webinar's own registrants filtered by audience.
    custom = data.get('recipients')
    if isinstance(custom, list) and custom:
        send_list = []
        for r in custom:
            if not isinstance(r, dict):
                continue
            em = str(r.get('email') or '').strip().lower()
            if not em:
                continue
            send_list.append({'email': em, 'name': str(r.get('name') or '').strip(), 'row': {**r, **_event_ctx}})
        list_source = 'list'
        # A typed or uploaded address that already belongs to this webinar's
        # registrations takes the registrant's own name — the sheet knows who
        # they are better than whoever typed the list, and a certificate must
        # carry the name the person registered under.
        if event_key:
            try:
                from webinar_app import turso_client as _tc
                regs = _tc.execute(
                    'SELECT name, email FROM registrations WHERE event_title = :t',
                    {'t': event_title}) or []
                regs = regs.get('results', regs) if isinstance(regs, dict) else regs
                by_email = {str(x.get('email') or '').strip().lower(): str(x.get('name') or '').strip()
                            for x in regs if x.get('email')}
                for item in send_list:
                    known = by_email.get(item['email'])
                    if known:
                        item['name'] = known
                        item['row'] = {**item['row'], 'name': known}
            except Exception:  # noqa: BLE001 — enrichment must never block a send
                pass
    elif audience in ('master_sheet', 'master_sheet_all'):
        # The whole contact list rather than one event's sign-ups — the pool an
        # invitation should go to. Deduplicated by the master sheet itself, so
        # somebody who registered three times is mailed once.
        try:
            registrants = _load_master_sheet_audience(
                event_key, exclude_registered=(audience == 'master_sheet'))
        except Exception as exc:  # noqa: BLE001
            return Response({'error': f'Could not load the master sheet: {exc}'},
                            status=503)
        send_list = [
            {'email': r['email'], 'name': r.get('name') or '', 'row': {**r, **_event_ctx}}
            for r in registrants
        ]
        list_source = 'master_sheet'
    else:
        try:
            registrants = _load_event_registrants(event_key, audience)
        except turso_client.TursoError as exc:
            return Response({'error': f'Could not load registrants: {exc}'}, status=503)
        send_list = [
            {'email': str(r.get('email') or '').strip().lower(),
             'name': str(r.get('name') or '').strip(), 'row': {**r, **_event_ctx}}   # keep full data for tokens + certs
            for r in registrants
        ]
        list_source = 'registrants'

    # ── Large sends go to the background worker ───────────────────────────
    # Sending inside the request means the whole run has to finish inside
    # nginx's 120s window. A 1,035-recipient send does not: it was cut off
    # part-way, leaving some people mailed, some not, and no way for the
    # browser to say which. The durable worker has no such limit, checkpoints
    # after every recipient, and refuses to re-send anyone already logged for
    # the campaign — so an interrupted run resumes without duplicates.
    QUEUE_ABOVE = int(data.get('queue_above') or 25)
    wants_queue = bool(data.get('queue')) or (not test_email and len(send_list) > QUEUE_ABOVE)

    # An invitation is a one-time message for this event even when the
    # audience is small enough to send inline. The queued path applies this
    # filter below; without it a second click could resend every small invite.
    inline_already_sent = 0
    if (not wants_queue and not test_email and event_key and template_key == 'custom_webinar_inviteprom'
            and str(data.get('skip_already_sent', 'true')).lower() not in ('false', '0', 'no')):
        done = {
            (email or '').strip().lower()
            for email in EmailSendLog.objects.filter(
                template_key=template_key, status='sent',
                event_key__in=_slug_variants(event_key),
            ).values_list('recipient_email', flat=True)
        }
        if done:
            inline_already_sent = sum(item['email'] in done for item in send_list)
            send_list = [item for item in send_list if item['email'] not in done]
            if not send_list:
                return Response({
                    'sent': 0, 'already_sent': inline_already_sent,
                    'message': 'Everyone on this list already received this invitation. Nothing was sent.',
                })

    if wants_queue and send_list:
        from accounts_app.campaign_jobs import enqueue_campaign, CampaignRefused
        # Recipients travel on the job itself, in the shape the worker expects.
        job_recipients = [
            {**(item.get('row') or {}), 'email': item['email'], 'name': item['name']}
            for item in send_list if item.get('email')
        ]

        # A certificate field the sender typed a fixed value into has no column
        # to come from. The worker only reads columns off the recipient row, so
        # the constant is written onto every row under a private name that the
        # mapping points at.
        _cert_cfg = (_worker_cert_config(cert_template_id, cert_fields, cert_all_vars,
                                         cert_id_var, event_title, event_key, _event_ctx,
                                         cert_wording if include_certificate else None,
                                         cert_event.certificate_review_fingerprint if include_certificate else '')
                     if include_certificate else None)
        for _col, _val in ((_cert_cfg or {}).get('constants') or {}).items():
            for _r in job_recipients:
                _r[_col] = _val

        # Anyone who already had THIS email FOR THIS EVENT is dropped before
        # queueing, so a re-run after an interruption sends only the rest.
        #
        # This used to match on template_key alone, with no event: an invite
        # template is reused for every webinar, so once someone received one
        # invitation they were skipped for every future webinar forever. On the
        # real data that silently cut an audience of 3,703 down to 11. Scoping
        # to the event is what makes "send the remaining people" work while
        # still letting the next webinar reach everybody.
        skipped_already = 0
        if str(data.get('skip_already_sent', 'true')).lower() not in ('false', '0', 'no'):
            done_q = EmailSendLog.objects.filter(template_key=template_key, status='sent')
            if event_key:
                done_q = done_q.filter(event_key__in=_slug_variants(event_key))
            else:
                # No event to scope by: fall back to this campaign's own history
                # rather than every send this template has ever made.
                done_q = done_q.none()
            done = {
                (e or '').strip().lower()
                for e in done_q.values_list('recipient_email', flat=True)
            }
            if done:
                before_n = len(job_recipients)
                job_recipients = [r for r in job_recipients
                                  if (r.get('email') or '').strip().lower() not in done]
                skipped_already = before_n - len(job_recipients)
                logger.info('Broadcast: %d recipients already had %s, skipping them',
                            skipped_already, template_key)

        if not job_recipients:
            return Response({
                'queued': False, 'total': 0, 'already_sent': skipped_already,
                'message': (f'Everyone on this list ({skipped_already}) has already '
                            'received this email. Nothing was sent.'),
            })
        # The SAME tokens the inline send gives a template — the template's
        # declared defaults, the event's title/type, then anything typed on
        # the send screen. The worker only ever saw `extra`, so a queued
        # send rendered {{topic}} / declared variables as blanks while the
        # inline test of the same template looked perfect.
        job_defaults = {
            **variable_defaults(getattr(tpl, 'variables', None)),
            **_webinar_ctx,
            'topic': event_title, 'event_title': event_title, 'event_type': event_type,
            **dict(extra or {}),
        }
        # Pre-flight on the worker's own context and mapping: a token or a
        # printed certificate variable that would go out blank stops the
        # send here, with the reason, before a single mail is queued.
        problem = _preflight_queued_send(
            subject_src=subject_source,
            body_src=cert_body_src if include_certificate else manual_body_src,
            webinar_ctx=_webinar_ctx, defaults=job_defaults, sample_row=job_recipients[0],
            cert_cfg=_cert_cfg, cert_vars=cert_all_vars, cert_elements=cert_elements)
        if problem:
            logger.warning('Broadcast refused for %s: %s', event_title[:60], problem)
            return Response({'error': problem}, status=400)
        campaign = EmailCampaign.objects.create(
            name=f'{event_title} — {tpl.name}'[:200],
            template_key=template_key, template_name=tpl.name,
            subject=subject_source[:300],
            from_name=getattr(tpl, 'from_name', '') or '',
            from_email=sender_for_kind(event_type),
            body_html=cert_body_src if include_certificate else manual_body_src,
            recipient_count=len(job_recipients),
            status='queued',
            had_attachment=bool(include_certificate or doc_attachments),
            created_by=actor,
        )
        try:
          enqueue_campaign(campaign.id, {
            'recipients': job_recipients,
            'defaults': job_defaults,
            'subject_src': subject_source,
            'body_src': cert_body_src if include_certificate else manual_body_src,
            # This is the From header the worker sends with, not a label:
            # the worker passes job_config['source'] straight to send_email.
            # A description here reaches SES as the sender and every message
            # is rejected with "Missing final '@domain'".
            'source': sender_for_kind(event_type),
            'email_field': 'email',
            'actor': actor,
            'tpl_key': template_key,
            'tpl_name': tpl.name,
            # Certificates for a QUEUED send. This was None, so every send over
            # QUEUE_ABOVE recipients — the normal case for a webinar — mailed
            # the covering note with NO certificate attached, no id minted and
            # nothing written to the verify store, while the campaign still
            # reported success with had_attachment set. Only sends of 25 or
            # fewer, which run inline, ever produced a certificate.
            #
            # The worker's own certificate support is complete (unique ids, the
            # verification QR at the {{qr}} anchor, a verify row per recipient);
            # it only ever lacked the config. Its mapping is {variable: column}
            # against the recipient row, so the screen's {source, value} shape
            # is translated here.
            'certificate': _cert_cfg,
            'event_key': event_key,
            'event_type': event_type,
            # The admin's uploaded files. A queued send used to lose them:
            # only the inline (≤25) path attached them.
            'attachments': data.get('attachments') or [],
          })
        except CampaignRefused as exc:
            return Response({'error': str(exc)}, status=400)
        logger.info('Webinar broadcast queued: campaign %s, %d recipients',
                    campaign.id, len(job_recipients))
        return Response({
            'queued': True,
            'campaign_id': campaign.id,
            'total': len(job_recipients),
            'already_sent': skipped_already,
            'message': (f'Sending to {len(job_recipients)} people in the background'
                        + (f'; {skipped_already} already had this email and were skipped'
                           if skipped_already else '')
                        + '. You can close this page — progress is saved as it goes.'),
        })

    sent = stubbed = skipped = failed = 0
    seen = set()
    results = []
    for item in send_list:
        email = item['email']
        name = item['name']
        if not email or email in seen:
            skipped += 1
            continue
        seen.add(email)
        reason = _marketing_suppression_reason(email) if not include_certificate else ''
        if reason:
            status_str = 'failed' if reason == 'Suppression check unavailable.' else 'skipped'
            if status_str == 'failed':
                failed += 1
            else:
                skipped += 1
            EmailSendLog.objects.create(
                recipient_email=email, recipient_name=name,
                template_key=template_key, template_name=tpl.name,
                subject=subject_source[:300],
                context='webinar_broadcast', event_key=event_key, event_type=event_type,
                status=status_str, error=reason, sent_by=actor,
            )
            results.append({'email': email, 'name': name, 'status': status_str,
                            'error': reason, 'certificate_id': ''})
            continue
        cert_att, cert_id, cert_err = _cert_attachment(name, item.get('row'), email)
        if cert_err:
            # No certificate, no email. Sending the covering note without the
            # attachment is worse than not sending: the recipient believes they
            # have been served, and the failure is invisible to the sender.
            failed += 1
            results.append({'email': email, 'name': name, 'status': 'failed',
                            'error': cert_err, 'certificate_id': ''})
            EmailSendLog.objects.create(
                recipient_email=email, recipient_name=name,
                template_key=template_key, template_name=tpl.name,
                subject=subject_source[:300],
                context='webinar_broadcast', event_key=event_key, event_type=event_type,
                status='failed', certificate_id='', sent_by=actor,
            )
            continue
        attachments = (cert_att or []) + doc_attachments
        ok, subject = _send_one(email, name, item.get('row'), attachments=(attachments or None), certificate_id=cert_id)
        status_str = 'sent' if ok else 'stubbed'
        if ok:
            sent += 1
        else:
            stubbed += 1
        EmailSendLog.objects.create(
            recipient_email=email, recipient_name=name,
            template_key=template_key, template_name=tpl.name, subject=subject[:300],
            context='webinar_broadcast', event_key=event_key, event_type=event_type,
            status=status_str, certificate_id=(cert_id if cert_att else ''), sent_by=actor,
        )
        results.append({'email': email, 'name': name, 'status': status_str, 'certificate_id': cert_id if cert_att else ''})

    EmailCampaign.objects.create(
        name=f'{tpl.name} · {event_title} ({list_source})'[:200],
        template_key=template_key, template_name=tpl.name,
        subject=subject_source[:300],
        recipient_count=len(seen), sent_count=sent, failed_count=failed, skipped_count=skipped,
        created_by=actor,
    )
    return Response({
        'total': len(seen), 'sent': sent, 'stubbed': stubbed, 'skipped': skipped,
        'failed': failed, 'source': list_source, 'results': results,
        'already_sent': inline_already_sent,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('send_emails')
def webinar_send_history(request):
    """
    GET ?event_key=...  -> per-recipient send counts + recent log for a webinar.
    Returns { summary, recipients:[...], log:[...] }.
    """
    from accounts_app.models import EmailSendLog

    event_key = str(request.query_params.get('event_key') or '').strip()
    if not event_key:
        return Response({'summary': {}, 'recipients': [], 'log': []})

    event = _find_event_registration(event_key, request.query_params.get('event_pk'))
    portal_kind = event.kind if event else 'webinar'

    logs = list(
        EmailSendLog.objects.filter(event_key=event_key, event_type=portal_kind)
        .values('recipient_email', 'recipient_name', 'template_name', 'template_key',
                'subject', 'status', 'certificate_id', 'sent_by', 'sent_at')
    )

    # Certificates issued for this event (one row per cert PDF actually attached).
    certificates = [
        {
            'email': r['recipient_email'], 'name': r['recipient_name'],
            'certificate_id': r['certificate_id'],
            'sent_at': r['sent_at'].isoformat() if r['sent_at'] else None,
        }
        for r in sorted(logs, key=lambda x: x['sent_at'] or '', reverse=True)
        if r.get('certificate_id')
    ]

    by_email = {}
    by_template = {}
    for row in logs:
        em = row['recipient_email']
        rec = by_email.setdefault(em, {
            'email': em, 'name': row['recipient_name'], 'count': 0,
            'last_sent': None, 'templates': set(),
        })
        rec['count'] += 1
        rec['templates'].add(row['template_name'] or row['template_key'])
        ts = row['sent_at']
        if rec['last_sent'] is None or (ts and ts > rec['last_sent']):
            rec['last_sent'] = ts
            if row['recipient_name']:
                rec['name'] = row['recipient_name']
        tname = row['template_name'] or row['template_key'] or '—'
        by_template[tname] = by_template.get(tname, 0) + 1

    recipients = sorted(
        (
            {
                'email': r['email'], 'name': r['name'], 'count': r['count'],
                'last_sent': r['last_sent'].isoformat() if r['last_sent'] else None,
                'templates': sorted(r['templates']),
            }
            for r in by_email.values()
        ),
        key=lambda x: x['count'], reverse=True,
    )
    # The big webinar has ~3,900 recipient rows — ~700 KB of JSON the screen
    # then painted in one go, which is the "Emails tab is laggy" report. The
    # summary still counts everything; only the listing is capped. ?limit=0
    # asks for all of it (the tab's "load all" button).
    try:
        limit = int(request.query_params.get('limit', 300))
    except (TypeError, ValueError):
        limit = 300
    if limit > 0:
        recipients = recipients[:limit]
        certificates = certificates[:limit]
    log = [
        {
            'email': row['recipient_email'], 'name': row['recipient_name'],
            'template': row['template_name'] or row['template_key'],
            'subject': row['subject'], 'status': row['status'],
            'sent_by': row['sent_by'],
            'sent_at': row['sent_at'].isoformat() if row['sent_at'] else None,
        }
        for row in sorted(logs, key=lambda x: x['sent_at'] or '', reverse=True)[:200]
    ]
    return Response({
        'summary': {
            'total_sends': len(logs),
            'unique_recipients': len(by_email),
            'by_template': by_template,
            'certificates_sent': len(certificates),
        },
        'recipients': recipients,
        'certificates': certificates,
        'log': log,
    })


# ─── Webinar meeting (one Google Meet per event) ─────────────────────────────

def _find_event_registration(event_key=None, event_pk=None):
    from tiesverse_app.models import EventRegistration
    if event_pk:
        return EventRegistration.objects.filter(id=event_pk).first()
    ek = str(event_key or '').strip()
    if not ek:
        return None
    if ek.isdigit():
        obj = EventRegistration.objects.filter(id=int(ek)).first()
        if obj:
            return obj
    candidates = list(EventRegistration.objects.filter(title__iexact=ek))
    if not candidates:
        candidates = [e for e in EventRegistration.objects.all()
                      if slugify(e.title) == ek]
    # A title reused by two portals is not enough to authorize either one.
    return candidates[0] if len(candidates) == 1 else None


def _registrations_for_portal(rows, portal_kind):
    """Filter the shared registration ledger before it reaches a portal user."""
    from tiesverse_app.models import EventRegistration
    by_key = {}
    for event in EventRegistration.objects.only('id', 'title', 'kind'):
        for key in (str(event.pk), slugify(event.title or '')):
            by_key.setdefault(key, set()).add(event.kind)
    filtered = []
    for row in rows or []:
        explicit = str(row.get('event_type') or '').strip().lower()
        if explicit in ('webinar', 'workshop'):
            if explicit == portal_kind:
                filtered.append(row)
            continue
        if explicit == 'event':
            if portal_kind == 'event':
                filtered.append(row)
            continue
        key = str(row.get('event_id') or '').strip().lower()
        kinds = by_key.get(key, set())
        if kinds == {portal_kind}:
            filtered.append(row)
    return filtered


def _deliver_meeting_link(event_id, event_title, email, free_only=False):
    """Return the event's Meet link and add the person as a guest. When
    free_only=True, only do so for FREE events (price 0) — used on the public
    registration path so paid webinars withhold the link until payment."""
    try:
        from config import google_calendar
        ev = _find_event_registration(event_key=str(event_id or '') or event_title)
        if not ev or not ev.meeting_link:
            return ''
        if free_only and int(ev.price or 0) != 0:
            return ''
        if ev.calendar_event_id and email:
            google_calendar.add_guest(ev.calendar_event_id, email)
        return ev.meeting_link
    except Exception:  # noqa: BLE001
        return ''


# ─── Certificate PDF generation (server-side, via the hosted generator) ───────

def _cert_template_vars(template_id):
    """Fetch the certificate template's variables and pick the name + id fields.
    Returns (name_var, id_var, variables, elements, template_name). Raises on failure."""
    import json
    import urllib.request
    from django.conf import settings as _s
    base = _s.CERTIFICATE_GENERATOR_API_URL.rstrip('/')
    req = urllib.request.Request(f"{base}/api/templates/{template_id}", headers={'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode())
    variables = data.get('variables') or []
    names = [str(v.get('name', '')) for v in variables]
    name_var = next((n for n in names if 'name' in n.lower()), 'name')
    id_var = next((n for n in names if 'id' in n.lower() and 'email' not in n.lower()), None)
    # The placed elements come back too. They are what carries the {{qr}}
    # anchor's position — add_verify_qr matches on an element's `content`, and
    # the variables list has no content, so passing variables there silently
    # lost the anchor and dropped the QR in the page's corner.
    elements = data.get('text_elements') or []
    return name_var, id_var, variables, elements, str(data.get('name') or '')


def _generate_certificate_pdf(template_id, data, text_elements=None):
    """Generate one certificate PDF from a {variable: value} dict. Returns bytes.

    The body MUST be wrapped as {"data": {...}}. Posting the variables bare —
    which this did — makes the API answer 422 "Field required: body.data" for
    every single call, so certificate sends from the webinar screen could never
    have worked. accounts_app.campaign_jobs.generator_generate had the shape
    right all along; this is the same contract.

    urllib raises HTTPError with the explanation in the response BODY, which
    nothing read: the log only ever said "422 Unprocessable Entity" and never
    which field was wrong. The body is now folded into the message, so the next
    failure of this kind names itself.
    """
    # One renderer, shared with campaigns and the career portal: the template's
    # blank original with every element drawn by accounts_app.campaign_jobs
    # (overlay_values), compressed under the same 500 KB ceiling. The external
    # generator's text engine — which wrapped a long name onto two lines at
    # half the size, and drew nothing at all in a box shorter than its line —
    # no longer draws webinar certificates. The verification QR is stamped by
    # the caller (_stamp_verify_qr) as before.
    from accounts_app.campaign_jobs import render_certificate
    try:
        pdf = render_certificate(template_id, data or {}, cert_id='', compress=True,
                                 text_elements=text_elements)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f'certificate could not be rendered: {exc}') from None
    return pdf


def _cert_api_detail(exc):
    """Readable text out of the generator's error body.

    FastAPI answers either {"detail": "msg"}, {"detail": ["a", "b"]} or the
    validation form {"detail": [{"msg": ..., "loc": [...]}, ...]}.
    """
    import json
    try:
        raw = exc.read().decode('utf-8', 'replace')
    except Exception:  # noqa: BLE001
        return exc.reason or ''
    try:
        detail = (json.loads(raw) or {}).get('detail')
    except Exception:  # noqa: BLE001
        return raw[:300]
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        parts = []
        for d in detail:
            if isinstance(d, dict):
                loc = '.'.join(str(x) for x in (d.get('loc') or [])[1:])
                msg = d.get('msg') or ''
                parts.append(f'{loc}: {msg}' if loc else msg)
            else:
                parts.append(str(d))
        return '; '.join(p for p in parts if p)
    return raw[:300]


def _worker_cert_config(template_id, fields, template_vars, id_var, event_title, event_key='', event_ctx=None,
                        wording=None, approval_fingerprint=''):
    """Translate this screen's certificate settings into the background
    worker's job config.

    The two sides describe a mapping differently. This screen sends
    {variable: {source, value}} where source is a registrant column, 'id',
    'custom' or 'blank'. The worker's build_cert_data wants
    {variable: column} and reads the column off the recipient row. So a
    'custom' value has nowhere to live in the mapping — it is folded into
    every recipient row instead, under a private column name.

    Returns the config dict, or None when there is nothing to attach.
    """
    if not template_id:
        return None
    mapping = {}
    constants = {}
    declared = [str(v.get('name') or '') for v in (template_vars or [])]
    for var in declared:
        spec = (fields or {}).get(var) or {}
        src = spec.get('source')
        if src == 'id' or (not fields and var == id_var):
            # The worker mints the id itself into the generator-enabled
            # variable; leaving this unmapped is what lets it do that.
            continue
        if src == 'custom':
            val = str(spec.get('value') or '')
            if val:
                col = f'_const_{var}'
                constants[col] = val
                mapping[var] = col
            continue
        if src in ('blank', None, ''):
            if not fields:
                # No mapping from the screen (an automated send, e.g. the
                # certificate automation): fill by variable name from the
                # recipient row, which carries the event facts — the SAME
                # guesses the inline path makes in _build_cert_data. Only the
                # name variable was mapped before, so every queued automatic
                # certificate printed a blank title, type and date while the
                # inline test of the same template came out complete.
                guess = _auto_cert_source(var)
                if guess not in ('id', 'custom', 'blank'):
                    mapping[var] = guess
            continue
        mapping[var] = src
    return {
        'template_id': template_id,
        'mapping': mapping,
        'constants': constants,
        # A real certificate: unique id, verification QR, and a verify record
        # per recipient — the same guarantees the inline path gives.
        'verify_qr': True,
        'doc_type': 'webinar_participation',
        'filename_pattern': 'certificate-{name}.pdf',
        'event_title': event_title,
        # A WEBINAR certificate: the worker numbers and records it through
        # webinar_app.certificates — the same rules as the inline path.
        'webinar': True,
        'event_key': event_key,
        'event_context': dict(event_ctx or {}),
        'wording': dict(wording or {}),
        'approval_fingerprint': approval_fingerprint,
    }


# Tokens the worker fills per recipient AFTER queueing (ids, links) — never
# blanks, so the pre-flight must not flag them as missing.
_WORKER_FILLED_TOKENS = {
    'name', 'email', 'certificate_id', 'cert_id', 'verify_url', 'portal_url',
    'unsubscribe_url', 'join_link', 'recording_link',
}


def _preflight_queued_send(*, subject_src, body_src, webinar_ctx, defaults, sample_row,
                           cert_cfg=None, cert_vars=None, cert_elements=None):
    """What the worker WILL render for the first recipient, checked before
    anything is queued. Returns '' when the send is safe, else a plain
    sentence saying what would go out blank.

    Two things the worker cannot recover from once it is running:
      • a {{token}} in the subject/body that no source provides (the
        summary mail went out with a blank title, speakers and date);
      • a certificate variable that is printed on the design but maps to
        nothing (28 certificates read "For participating in the  on “”").
    Both happened after an inline test looked perfect, because the test and
    the worker built their context separately. This check uses the worker's
    own merge order and mapping, so a green here means a green in the mail.
    """
    from config.email_templates import find_tokens
    merged = {**(webinar_ctx or {}), **(defaults or {}), **(sample_row or {})}
    unknown = [t for t in find_tokens(subject_src, body_src)
               if t not in merged and t not in _WORKER_FILLED_TOKENS]
    if unknown:
        return ('This mail would go out with blank ' + ', '.join('{{' + t + '}}' for t in unknown) +
                ' — nothing provides ' + ('that token' if len(unknown) == 1 else 'those tokens') +
                '. Declare a default on the template or type the value on the send screen.')
    if cert_cfg and cert_vars:
        from accounts_app.campaign_jobs import build_cert_data, ZW
        row = {**(sample_row or {}), **((cert_cfg.get('constants') or {}))}
        data = build_cert_data(cert_vars, cert_cfg.get('mapping') or {}, row)
        placed = ' '.join(str(e.get('content') or '') for e in (cert_elements or [])).lower()
        blank = []
        for v in cert_vars:
            vn = str(v.get('name') or '').strip()
            low = vn.lower()
            if not vn or 'qr' in low or _auto_cert_source(vn) == 'id':
                continue     # minted / drawn by the worker itself
            if ('{{' + low + '}}') in placed and str(data.get(low, '')).strip() in ('', ZW):
                blank.append(vn)
        if blank:
            return ('The certificate would print blank ' + ', '.join('{{' + b + '}}' for b in blank) +
                    ' for ' + str((sample_row or {}).get('name') or 'the first recipient') +
                    '. Map ' + ('it' if len(blank) == 1 else 'them') + ' on the send screen (Certificate fields).')
    return ''


def _crop_to_artwork(pdf_bytes, margin=0.0):
    """Trim page 1 down to the certificate artwork itself.

    The certificate studio places a landscape design on an A4 portrait page,
    so the delivered PDF was mostly white space with the certificate floating
    in the middle. Cropping to the drawn image makes the page the certificate:
    it prints and previews at the right proportions, and anything positioned
    relative to the page (the QR's fallback corner) stays on the design.

    Only crops when there is a single dominant image to crop TO, and never
    when that image already fills the page. Returns the original bytes on any
    doubt — a certificate with a wide margin is still a valid certificate.
    """
    try:
        from io import BytesIO
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(BytesIO(pdf_bytes))
        page = reader.pages[0]
        pw, ph = float(page.mediabox.width), float(page.mediabox.height)

        # Find the artwork's drawn rectangle. pypdf does not expose placement,
        # so read it from the content stream's image transform (cm ... Do).
        box = _artwork_box(pdf_bytes)
        if not box:
            return pdf_bytes
        x0, y0, x1, y1 = box
        if (x1 - x0) < pw * 0.5 or (y1 - y0) < ph * 0.2:
            return pdf_bytes                      # not the main artwork
        if (y1 - y0) > ph * 0.97 and (x1 - x0) > pw * 0.97:
            return pdf_bytes                      # already full-bleed

        writer = PdfWriter()
        writer.add_page(page)
        p0 = writer.pages[0]
        left = max(0.0, x0 - margin)
        bottom = max(0.0, y0 - margin)
        right = min(pw, x1 + margin)
        top = min(ph, y1 + margin)
        for b in (p0.mediabox, p0.cropbox, p0.trimbox):
            b.lower_left = (left, bottom)
            b.upper_right = (right, top)
        out = BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception as exc:  # noqa: BLE001 — never fail a send over a crop
        logger.warning('crop to artwork failed: %s', exc)
        return pdf_bytes


def _artwork_box(pdf_bytes):
    """(x0, y0, x1, y1) of the largest image drawn on page 1, in PDF points
    measured from the bottom-left. None when it cannot be determined."""
    try:
        from io import BytesIO
        import fitz  # PyMuPDF
        doc = fitz.open(stream=BytesIO(pdf_bytes).getvalue(), filetype='pdf')
        page = doc[0]
        ph = float(page.rect.height)
        best = None
        for img in page.get_images(full=True):
            for r in page.get_image_rects(img[0]):
                area = r.width * r.height
                if best is None or area > best[0]:
                    # fitz measures y from the TOP; PDF boxes from the bottom.
                    best = (area, (float(r.x0), ph - float(r.y1),
                                   float(r.x1), ph - float(r.y0)))
        return best[1] if best else None
    except Exception:  # noqa: BLE001
        return None


def _stamp_verify_qr(pdf_bytes, cert_id, template_vars=None):
    """Draw the verification QR on the certificate.

    Reuses campaign_jobs.add_verify_qr, which already handles placement: a
    {{qr}} field positioned in the certificate studio wins, otherwise the
    bottom-right corner. The page size is read from the PDF itself rather than
    assumed — the studio's canvas is 595x842 (A4 at 72dpi), but a template
    built at another size would put the code in the wrong place.

    Never raises: a certificate without its QR is still a valid certificate,
    and refusing to send one over a missing optional stamp would be worse.
    """
    try:
        from accounts_app.campaign_jobs import add_verify_qr
        w, h = 595.0, 842.0
        try:
            from io import BytesIO
            from pypdf import PdfReader
            box = PdfReader(BytesIO(pdf_bytes)).pages[0].mediabox
            w, h = float(box.width), float(box.height)
        except Exception:  # noqa: BLE001 — fall back to A4
            pass
        return add_verify_qr(pdf_bytes, cert_id, w, h, template_vars or [])
    except Exception as exc:  # noqa: BLE001
        logger.warning('verify QR stamp failed for %s: %s', cert_id, exc)
        return pdf_bytes


def _auto_cert_source(var_name):
    """Which recipient/event column a certificate variable most likely wants —
    mirrors autoCertSource in WebinarsWorkshops.jsx. 'title' is the EVENT
    title (a job title is position/designation/role)."""
    n = str(var_name or '').lower()
    if 'speaker' in n or 'guest' in n:
        return 'event_speakers'
    if n in ('event_type', 'type', 'kind') or 'event_type' in n:
        return 'event_type'
    if any(w in n for w in ('event', 'webinar', 'workshop', 'topic', 'course', 'title')):
        return 'event_title'
    if 'email' in n:
        return 'email'
    if re.search(r'(^|[^a-z])id([^a-z]|$)|cert', n):
        return 'id'
    if 'name' in n:
        return 'name'
    if any(w in n for w in ('position', 'designation', 'role')):
        return 'role'
    if any(w in n for w in ('org', 'company', 'institut', 'college', 'university')):
        return 'organization'
    if 'city' in n:
        return 'city'
    if 'country' in n:
        return 'country'
    if 'date' in n:
        return 'event_date'
    if 'phone' in n or 'mobile' in n:
        return 'phone'
    return 'custom'


def _build_cert_data(fields, row, name, cert_id, auto_name_var=None, auto_id_var=None, template_vars=None):
    """Build the {variable: value} dict for a recipient. `fields` is an explicit
    mapping {var: {source, value}} where source is a registrant column key
    ('name', 'organization', 'role', …), 'id' (verification id), 'custom', or
    'blank'. Falls back to the auto-detected name/id vars when no mapping."""
    lookup = dict(row or {})
    lookup['name'] = name or lookup.get('name') or 'Participant'
    if fields:
        out = {}
        for var, spec in (fields or {}).items():
            src = (spec or {}).get('source')
            if src == 'id':
                out[var] = cert_id
            elif src == 'custom':
                out[var] = str((spec or {}).get('value') or '')
            elif src in ('blank', None, ''):
                continue
            else:  # a registrant column
                out[var] = str(lookup.get(src, '') or '')
    else:
        out = {(auto_name_var or 'name'): lookup['name']}
        if auto_id_var and cert_id:
            out[auto_id_var] = cert_id
        # No mapping from the screen (an automated send): fill by variable
        # name — the same guesses the send screen makes — from the row,
        # which carries the event facts (event_title, event_date, ...).
        for v in (template_vars or []):
            vn = str(v.get('name') or '').strip()
            src = _auto_cert_source(vn)
            if vn and vn not in out and src not in ('id', 'custom', 'blank') and lookup.get(src):
                out[vn] = str(lookup.get(src) or '')
    # No-conflict guarantee: make sure EVERY declared template variable is present
    # so the generator never prints a missing token as its humanized name. Anything
    # not otherwise set falls back to the variable's default_value (or blank).
    #
    # Except that the API REJECTS a required variable sent empty ("date is
    # required"), so a template with required fields the admin left unmapped
    # failed every time. Required ones get a sensible value instead of "":
    # today's date for a date field, the verification id for an id/qr field,
    # the recipient's name for a name field, and a ZERO-WIDTH space otherwise.
    # It must be zero-width, not a plain space: the API strips whitespace
    # before checking, so ' ' still failed with "position is required". This
    # satisfies the check and prints as nothing on the certificate.
    for v in (template_vars or []):
        vn = str(v.get('name') or '').strip()
        # Note the `not out.get(vn)` rather than `vn not in out`: a variable the
        # admin mapped explicitly to an EMPTY value (source 'custom' with no
        # text, which is what the send screen sends for a {{qr}} anchor) is
        # already a key here, with ''. Skipping it on presence alone sent the
        # empty string to the API, which refused the whole certificate with
        # "422 qr is required" — the send screen's own mapping defeated the
        # fallback below. An empty value needs filling exactly like a missing
        # one.
        if not vn or out.get(vn):
            continue
        val = str(v.get('default_value') or '')
        if not val and v.get('required'):
            low = vn.lower()
            if 'date' in low:
                val = _utcnow().astimezone().strftime('%d %B %Y')
            elif 'name' in low:
                val = lookup['name']
            elif 'qr' in low:
                # A {{qr}} box is an ANCHOR: add_verify_qr paints the code
                # over it, so whatever text goes here ends up printed
                # underneath the image. Give it the invisible placeholder —
                # it satisfies the API's required check and shows nothing.
                val = '​'
            elif 'id' in low:
                val = cert_id or '​'
            else:
                val = '​'
        out[vn] = val
    return out


def _make_cert_id(event_title, attempts=25):
    """A verification ID for one webinar certificate — see webinar_app.certificates."""
    from webinar_app.certificates import mint_certificate_id
    return mint_certificate_id(event_title, attempts)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_meeting')
def webinar_meeting_guests(request):
    """List the meeting's current guests (from Google Calendar) + guest-visibility.
    GET ?event_key=|event_pk="""
    from config import google_calendar
    obj = _find_event_registration(request.query_params.get('event_key'), request.query_params.get('event_pk'))
    if obj is None:
        return Response({'error': 'Webinar not found.'}, status=404)
    if not obj.calendar_event_id:
        return Response({'attendees': [], 'guests_can_see_other_guests': obj.meeting_guests_see_each_other,
                         'configured': google_calendar.is_configured(), 'has_meeting': False})
    live = google_calendar.get_event_guests(obj.calendar_event_id)
    if live is None:
        return Response({'attendees': [], 'guests_can_see_other_guests': obj.meeting_guests_see_each_other,
                         'configured': google_calendar.is_configured(), 'has_meeting': True})
    live['configured'] = True
    live['has_meeting'] = True
    return Response(live)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_meeting')
def webinar_meeting_guest_manage(request):
    """Add or remove one guest on a webinar's meeting, or sync every paid one.

    Body: { event_key|event_pk, action: 'add'|'remove'|'sync', email?,
            notify?: bool }

    'sync' invites every confirmed registrant who is missing — paid seats and
    free seats (crew, 100% coupons, free webinars) alike — the repair for
    anyone who registered before the meeting existed. 'notify' decides whether
    Google emails the person about the change; it defaults to off so a
    correction does not spam somebody who is already expecting to attend.
    """
    from config import google_calendar
    data = request.data
    obj = _find_event_registration(data.get('event_key'), data.get('event_pk'))
    if obj is None:
        return Response({'error': 'Webinar not found.'}, status=404)
    if not obj.calendar_event_id:
        return Response({'error': 'Generate the Meet link first — there is no '
                                  'meeting to manage guests on yet.'}, status=400)

    action = str(data.get('action') or '').strip().lower()
    notify = bool(data.get('notify'))

    if action == 'sync':
        added = _backfill_meeting_guests(obj, send_update=notify)
        return Response({'status': 'ok', 'action': 'sync', 'added': added})

    email = str(data.get('email') or '').strip()
    if not email:
        return Response({'error': 'An email address is required.'}, status=400)
    if action == 'add':
        ok = google_calendar.add_guest(obj.calendar_event_id, email, send_update=notify)
    elif action == 'remove':
        ok = google_calendar.remove_guest(obj.calendar_event_id, email, send_update=notify)
    else:
        return Response({'error': "action must be 'add', 'remove' or 'sync'."}, status=400)

    if not ok:
        return Response({'error': 'Google rejected the change. The meeting may '
                                  'have been deleted, or the address refused.'}, status=502)
    return Response({'status': 'ok', 'action': action, 'email': email})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('manage_meeting')
def generate_webinar_meeting(request):
    """Create/refresh the single Google Meet for a webinar and store it on the event.
    Body: { event_key|event_pk, start (ISO 'YYYY-MM-DDTHH:MM'), duration_min,
            hosts:[email], join_access, guests_see_each_other, moderation, auto_record }."""
    from config import google_calendar

    obj = _find_event_registration(request.data.get('event_key'), request.data.get('event_pk'))
    if obj is None:
        return Response({'error': 'Webinar not found.'}, status=404)

    start = str(request.data.get('start') or '').strip()
    if not start:
        # Fall back to the webinar's own listed date/time, so the Meet always
        # matches the listing instead of depending on it being retyped right.
        from django.utils import timezone as dj_tz

        from tiesverse_app.event_time import event_start
        auto = event_start(obj)
        if auto:
            start = dj_tz.localtime(auto).strftime('%Y-%m-%dT%H:%M')
    if not start:
        return Response({'error': "Pick a meeting date and time — the webinar's listed date couldn't be read."}, status=400)
    if not google_calendar.is_configured():
        return Response({'error': 'Google Calendar is not configured on the server yet.'}, status=400)

    duration = int(request.data.get('duration_min') or obj.meeting_duration_min or 60)
    hosts = request.data.get('hosts') or obj.meeting_hosts or []
    guests_see = bool(request.data.get('guests_see_each_other', obj.meeting_guests_see_each_other))
    join_access = request.data.get('join_access', obj.meeting_join_access)
    moderation = bool(request.data.get('moderation', obj.meeting_moderation))
    auto_record = bool(request.data.get('auto_record', obj.meeting_auto_record))

    # This webinar already has a meeting: move it rather than making a second
    # one. The docstring always said "the single Google Meet", but nothing
    # enforced it - every press of Generate created another calendar event with
    # its own Meet link, so a webinar could end up with five rooms and
    # registrants holding links to different ones. Pressing it again now
    # reschedules what exists and keeps the link already sent out valid.
    existing_id = str(getattr(obj, 'calendar_event_id', '') or '').strip()
    if existing_id and not str(request.data.get('force_new') or '').strip():
        try:
            google_calendar.reschedule_event(
                event_id=existing_id, start_iso=start, duration_min=duration,
                send_updates='none',
            )
        except Exception as exc:  # noqa: BLE001
            return Response({'error': f'Could not update the meeting: {exc}'}, status=502)
        obj.meeting_duration_min = duration
        if hosts:
            obj.meeting_hosts = hosts
        obj.meeting_guests_see_each_other = guests_see
        obj.meeting_join_access = join_access
        obj.meeting_moderation = moderation
        obj.meeting_auto_record = auto_record
        obj.save(using='turso_db')
        return Response({
            'status': 'ok',
            'updated': True,
            'meet_link': obj.meeting_link,
            'calendar_event_id': existing_id,
            'message': 'The existing meeting was updated, so the link already sent stays valid.',
        })

    # Phase C: try a configured Meet space (host controls). Falls back to a plain
    # Calendar Meet link if the Meet API isn't enabled / the scope isn't granted.
    meet_uri = None
    controls_applied = False
    space = google_calendar.create_meet_space(
        access_type=google_calendar._join_access_to_meet(join_access),
        moderation=moderation, auto_record=auto_record,
    )
    if space and space.get('uri'):
        meet_uri = space['uri']
        controls_applied = True

    try:
        res = google_calendar.create_event(
            summary=f"{obj.title} — Tiesverse {obj.kind.title()}",
            description=obj.description or '',
            start_iso=start, duration_min=duration,
            attendees=hosts,  # only hosts invited now; paid registrants added on payment
            guests_can_see_other_guests=guests_see,
            request_id_prefix='ties-web', meet_uri=meet_uri,
        )
    except Exception as exc:  # noqa: BLE001
        return Response({'error': f'Could not create the meeting: {exc}'}, status=502)

    obj.meeting_link = res['meet_link']
    obj.calendar_event_id = res['event_id']
    obj.meeting_duration_min = duration
    obj.meeting_hosts = hosts
    obj.meeting_join_access = join_access
    obj.meeting_guests_see_each_other = guests_see
    obj.meeting_moderation = moderation
    obj.meeting_auto_record = auto_record
    from django.utils import timezone as dj_timezone
    from django.utils.dateparse import parse_datetime
    dt = parse_datetime(start)
    if dt is not None:
        if dj_timezone.is_naive(dt):
            dt = dj_timezone.make_aware(dt, dj_timezone.get_current_timezone())
        obj.meeting_start = dt
    obj.save()
    # Anyone who paid before the meeting existed was never invited: there was
    # no calendar event to add them to at the time. Generating the meeting is
    # the first moment they can be, so sweep them in now rather than leaving
    # paid registrants off the guest list forever.
    backfilled = _backfill_meeting_guests(obj)
    return Response({
        'meeting_link': obj.meeting_link, 'event_id': obj.calendar_event_id,
        'start': start, 'host_controls_applied': controls_applied,
        'guests_backfilled': backfilled,
    })


def _confirmed_registrant_emails(ev):
    """Everyone who holds a confirmed seat for this webinar.

    That is anyone who paid (and was not fully refunded), anyone whose seat
    was free — a crew member on the TIES-CREW coupon, a 100%-off coupon, or a
    registration on a webinar with no price at all — matching what the
    Analytics tab counts as "Paid / confirmed". Free seats are stored as
    payment_required 0 with status 'free' (coupons) or no status at all (free
    webinars). A pending, failed or refunded row holds no seat and is left out.

    The guest list used to be built from paid rows only, so every crew member
    was missing from every meeting.
    """
    if not turso_client.is_configured():
        return []
    keys = [k for k in {slugify(ev.title or ''), (ev.title or '').strip()} if k]
    found, seen = [], set()
    for key in keys:
        try:
            rows = turso_client.execute(
                """SELECT email, payment_status FROM registrations
                   WHERE (event_id=:k OR event_title=:k)
                     AND (payment_status IN ('paid','partially_refunded','free')
                          OR (COALESCE(payment_required,0)=0
                              AND COALESCE(payment_status,'') IN ('','free')))""",
                {'k': key},
            ) or []
        except turso_client.TursoError:
            continue
        for r in rows:
            email = (r.get('email') or '').strip()
            if email and email.lower() not in seen:
                seen.add(email.lower())
                found.append(email)
    return found


def _backfill_meeting_guests(ev, send_update=False):
    """Invite every confirmed registrant (paid or free seat) who is not already
    on the meeting.

    add_guest is a no-op for anyone already invited, so this is safe to run
    repeatedly. Returns how many were added.
    """
    if not ev.calendar_event_id:
        return 0
    from config import google_calendar
    # One read of the live list up front: add_guest answers True for someone
    # already invited, so counting its answers reported every confirmed seat
    # as "added" (40 on a sync that actually added 14).
    live = google_calendar.get_event_guests(ev.calendar_event_id) or {}
    present = {(a.get('email') or '').strip().lower() for a in live.get('attendees') or []}
    added = 0
    for email in _confirmed_registrant_emails(ev):
        if email.strip().lower() in present:
            continue
        try:
            if google_calendar.add_guest(ev.calendar_event_id, email,
                                         send_update=send_update):
                added += 1
                present.add(email.strip().lower())
        except Exception:  # noqa: BLE001
            logger.exception('Backfill could not add %s', email)
    return added


@api_view(['POST'])
@permission_classes([AllowAny])
def payment_reminder(request):
    """Legacy checkout-dismiss callback. The order creation schedules follow-up."""

    data = request.data
    email = str(data.get('email') or '').strip()
    event_title = str(data.get('event_title') or '').strip()
    if not email or not event_title:
        return Response({'error': 'email and event_title required.'}, status=400)

    try:
        rows = turso_client.execute(
            "SELECT id FROM registrations WHERE lower(email)=lower(:email) AND event_title=:title "
            "AND payment_status IN ('pending','failed') ORDER BY registered_at DESC LIMIT 1",
            {'email': email, 'title': event_title},
        ) or []
    except Exception:
        rows = []
    if not rows:
        return Response({'status': 'no_pending_registration', 'sent': False})
    return Response({'status': 'scheduled_on_checkout', 'sent': False})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def webinar_revenue(request):
    """Paid-webinar revenue summary. Advisory / Admin / superuser ONLY — the
    figure is hidden from every other role (role-based dashboard data-hiding)."""
    from career_app.views import _is_advisory
    if not _is_advisory(request.user):
        return Response({'detail': 'Advisory access only.'}, status=403)
    try:
        rows = turso_client.execute(
            "SELECT event_title, final_amount, amount FROM registrations WHERE payment_status='paid'"
        ) or []
    except Exception as exc:
        logger.warning('revenue query failed: %s', exc)
        rows = []
    total, count, by_event = 0, 0, {}
    for r in rows:
        try:
            paise = int(r.get('final_amount') or r.get('amount') or 0)
        except Exception:
            paise = 0
        total += paise
        count += 1
        title = r.get('event_title') or 'Unknown'
        e = by_event.setdefault(title, {'event': title, 'revenue': 0, 'count': 0})
        e['revenue'] += paise
        e['count'] += 1
    events = sorted(by_event.values(), key=lambda x: -x['revenue'])
    for e in events:
        e['revenue'] = round(e['revenue'] / 100, 2)
    return Response({
        'total_revenue': round(total / 100, 2),
        'paid_count': count,
        'currency': 'INR',
        'by_event': events,
    })


# ── Webinar access control (granular per-member capabilities) ──────────────────
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def webinar_my_access(request):
    """The caller's own webinar capabilities + whether they may grant to others.
    Drives which tabs/buttons the Webinar portal shows."""
    portal_kind = request.query_params.get('portal_kind', 'webinar')
    if portal_kind not in ('webinar', 'workshop', 'event'):
        return Response({'error': 'Invalid portal kind.'}, status=400)
    return Response({
        'capabilities': sorted(member_capabilities(request.user, portal_kind)),
        'can_grant': can_grant(request.user, portal_kind),
        'all_capabilities': [{'key': k, 'label': label} for k, label in CAPABILITIES],
    })


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def webinar_access_admin(request):
    """GET: current grants (granters only). POST {member_id, capabilities:[...]}:
    set a member's webinar capabilities (empty list = revoke all)."""
    from career_app.models import OnboardingSubmission, WebinarAccess, WorkshopAccess, EventAccess
    portal_kind = (request.query_params.get('portal_kind') if request.method == 'GET'
                   else request.data.get('portal_kind')) or 'webinar'
    if portal_kind not in ('webinar', 'workshop', 'event'):
        return Response({'error': 'Invalid portal kind.'}, status=400)
    grant_model = {'webinar': WebinarAccess, 'workshop': WorkshopAccess, 'event': EventAccess}[portal_kind]
    if not can_grant(request.user, portal_kind):
        return Response({'error': 'Only a superadmin or the portal lead can manage access.'},
                        status=status.HTTP_403_FORBIDDEN)
    from .webinar_access import _in_portal_dept
    is_superadmin = bool(request.user.is_superuser)
    eligible = OnboardingSubmission.objects.filter(status='verified')
    if not is_superadmin:
        eligible = [member for member in eligible if _in_portal_dept(member, portal_kind)]
    eligible_ids = {member.id for member in eligible}
    if request.method == 'GET':
        from .webinar_access import _in_portal_dept
        rows = [{
            'member_id': wa.member_id,
            'member_name': (wa.member.candidate_name if wa.member_id else ''),
            'capabilities': wa.capabilities or [],
            'updated_at': wa.updated_at,
        } for wa in grant_model.objects.select_related('member').filter(member_id__in=eligible_ids)]
        granted = {r['member_id'] for r in rows}
        # Everyone who could be granted, not just those already holding a grant:
        # without this the UI can only edit existing rows and there is no way to
        # give a new person access at all.
        members = [{
            'id': m.id,
            'name': m.candidate_name or m.candidate_email or f'Member {m.id}',
            'email': m.candidate_email or '',
            'departments': m.assigned_departments or [],
            'in_portal_dept': _in_portal_dept(m, portal_kind),
            'capabilities': [],
        } for m in sorted(eligible, key=lambda member: member.candidate_name or '')]
        by_id = {r['member_id']: r['capabilities'] for r in rows}
        for m in members:
            m['capabilities'] = by_id.get(m['id'], [])
        return Response({'grants': rows, 'members': members, 'granted_ids': sorted(granted),
                         'all_capabilities': [{'key': k, 'label': label} for k, label in CAPABILITIES]})

    mid = request.data.get('member_id') or request.data.get('member')
    caps = [c for c in (request.data.get('capabilities') or []) if c in CAP_KEYS]
    member = OnboardingSubmission.objects.filter(pk=mid, status='verified').first()
    if not member:
        return Response({'error': 'Member not found.'}, status=status.HTTP_404_NOT_FOUND)
    if member.id not in eligible_ids:
        return Response({'error': 'You may grant access only to your portal team.'},
                        status=status.HTTP_403_FORBIDDEN)
    if caps:
        wa, _ = grant_model.objects.update_or_create(
            member=member,
            defaults={'capabilities': caps,
                      'granted_by_user': request.user if request.user.is_authenticated else None},
        )
        return Response({'member_id': member.id, 'capabilities': wa.capabilities})
    grant_model.objects.filter(member=member).delete()
    return Response({'member_id': member.id, 'capabilities': []})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('view')
def webinar_registration_qr(request):
    """PNG QR code for an event's registration link.

    Generated server-side so the download is print-resolution: a QR scaled up
    from a small on-screen canvas blurs on a poster. `?size=` sets the box
    scale, so the same endpoint serves both the panel preview and a print file.
    """
    import io

    import qrcode
    from django.http import HttpResponse
    obj = _find_event_registration(
        request.query_params.get('event_key'), request.query_params.get('event_pk'))
    if obj is None:
        return Response({'error': 'Webinar not found.'}, status=404)

    url = (obj.register_url or '').strip()
    if not url:
        return Response({'error': 'This listing has no registration URL yet. Save it first.'}, status=400)

    try:
        box = max(4, min(int(request.query_params.get('size') or 10), 40))
    except (TypeError, ValueError):
        box = 10

    img = qrcode.QRCode(
        # High correction: posters get creased and printed small, and this
        # still scans with a chunk of the code damaged.
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=box, border=2,
    )
    img.add_data(url)
    img.make(fit=True)

    buf = io.BytesIO()
    img.make_image(fill_color='#1d160d', back_color='white').save(buf, format='PNG')
    buf.seek(0)

    res = HttpResponse(buf.getvalue(), content_type='image/png')
    if request.query_params.get('download'):
        name = slugify(obj.title or 'registration') or 'registration'
        res['Content-Disposition'] = f'attachment; filename="qr-{name}.png"'
    return res


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('view')
def webinar_certificates(request):
    """GET ?event_key=&q=&limit=  ->  the certificate warehouse.

    Every webinar certificate on record with the mails that carried it, per
    event or searched by name / email / certificate id (with a per-person
    count). Reads the tables that already exist — nothing new is stored.
    """
    from webinar_app import certificates as _wc
    event_key = str(request.query_params.get('event_key') or '').strip()
    event = _find_event_registration(event_key) if event_key else None
    portal_kind = event.kind if event else request.query_params.get('portal_kind') or 'webinar'
    try:
        limit = int(request.query_params.get('limit', 1000))
    except (TypeError, ValueError):
        limit = 1000
    try:
        return Response(_wc.warehouse(
            event_key=event_key,
            q=str(request.query_params.get('q') or '').strip(), limit=limit,
            portal_kind=portal_kind))
    except Exception as exc:  # noqa: BLE001
        logger.exception('certificate warehouse failed')
        return Response({'error': f'Could not load certificates: {exc}'[:300]}, status=503)


CERT_MAIL_KEY = 'custom_webinar_certificate'
IST = __import__('zoneinfo').ZoneInfo('Asia/Kolkata')


def _event_log_keys(ev):
    """Every form under which this webinar's certificate mails were logged.
    The log holds the title (the Emails tab and the worker, which cuts it at
    120), a slug (older inline sends), and straight-vs-curly apostrophe
    variants of the same title — so the match is by folded text, the same
    rule the certificate module uses to tell events apart."""
    from accounts_app.models import EmailSendLog
    from webinar_app.certificates import same_event
    seen = EmailSendLog.objects.filter(template_key=CERT_MAIL_KEY).values_list('event_key', flat=True).distinct()
    return [k for k in set(seen) if k and same_event(k, ev.title)]


def _certificate_delivery(ev, with_rows=True):
    """Where this webinar's certificate mails stand, from the mail log: one
    row per person (their latest attempt), counted as sent / skipped / bounced
    / failed, plus the latest queued campaign's progress while it runs. Test
    sends (TEST- numbers) are not counted."""
    from accounts_app.models import EmailSendLog, EmailCampaign
    from webinar_app.certificates import same_event
    keys = _event_log_keys(ev)
    qs = (EmailSendLog.objects.filter(template_key=CERT_MAIL_KEY, event_key__in=keys)
          .exclude(certificate_id__startswith='TEST-')
          .order_by('-sent_at', '-id')
          .values('recipient_email', 'recipient_name', 'status', 'certificate_id', 'sent_at', 'error'))
    latest = {}
    for r in qs[:5000]:
        em = (r['recipient_email'] or '').strip().lower()
        if em and em not in latest:
            latest[em] = r

    def bucket(st):
        st = (st or '').lower()
        if st in ('sent', 'delivered'):
            return 'sent'
        if st in ('bounced', 'complained'):
            return 'bounced'
        if st == 'skipped':
            return 'skipped'
        return 'failed'

    counts = {'sent': 0, 'bounced': 0, 'failed': 0, 'skipped': 0}
    rows = []
    for em, r in latest.items():
        b = bucket(r['status'])
        counts[b] += 1
        rows.append({'email': em, 'name': r['recipient_name'] or '', 'status': b,
                     'certificate_id': r['certificate_id'] or '',
                     'sent_at': r['sent_at'].isoformat() if r['sent_at'] else '',
                     'reason': (r['error'] or '')[:200]})
    order = {'failed': 0, 'bounced': 1, 'skipped': 2, 'sent': 3}
    rows.sort(key=lambda x: (order[x['status']], x['name'].lower(), x['email']))

    # The latest certificate campaign for THIS webinar — matched by folded
    # title too, so a send queued seconds ago (nothing logged yet) still shows
    # its progress. An event with no campaign gets None, never someone else's.
    camp = None
    for c in EmailCampaign.objects.filter(job_config__tpl_key=CERT_MAIL_KEY).order_by('-id')[:300]:
        if same_event((c.job_config or {}).get('event_key'), ev.title):
            camp = c
            break
    campaign = None
    if camp is not None:
        campaign = {
            'id': camp.id, 'status': camp.status,
            'active': camp.status in ('queued', 'running'),
            'recipient_count': camp.recipient_count, 'processed_count': camp.processed_count,
            'sent_count': camp.sent_count, 'failed_count': camp.failed_count, 'skipped_count': camp.skipped_count,
            'created_at': camp.created_at.isoformat() if camp.created_at else '',
            'updated_at': camp.updated_at.isoformat() if camp.updated_at else '',
        }
    last = max((r['sent_at'] for r in latest.values() if r['sent_at']), default=None)
    return {'total': len(latest), **counts,
            'last_sent_at': last.isoformat() if last else '',
            'campaign': campaign, 'rows': rows if with_rows else []}


def _custom_reminder_payload(ev):
    """Serializable custom reminder history for one hosted session."""
    from webinar_app.joining_email import event_start

    start = event_start(ev)
    rows = (WebinarReminderSchedule.objects.using('turso_db')
            .filter(event_id=ev.id).order_by('scheduled_for', 'id'))
    return [
        {
            'id': row.id,
            'scheduled_for': row.scheduled_for.isoformat(),
            'status': row.status,
            'sent_at': row.sent_at.isoformat() if row.sent_at else '',
            'sent_count': row.sent_count,
            'failed_count': row.failed_count,
            'note': row.note or '',
            'created_by': row.created_by or '',
            'lead_minutes': max(0, round((start - row.scheduled_for).total_seconds() / 60)) if start else None,
        }
        for row in rows
    ]


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('send_emails')
def webinar_custom_reminders(request):
    """Schedule or cancel one persisted, per-webinar reminder."""
    from django.utils import timezone as _tz
    from django.utils.dateparse import parse_datetime
    from webinar_app.joining_email import event_start

    data = request.data or {}
    ev = _find_event_registration(str(data.get('event_key') or '').strip(), data.get('event_pk'))
    if ev is None:
        return Response({'error': 'Webinar not found.'}, status=404)
    action_name = str(data.get('action') or 'schedule').strip().lower()

    if action_name == 'cancel':
        try:
            reminder_id = int(data.get('reminder_id'))
        except (TypeError, ValueError):
            return Response({'error': 'Choose a reminder to cancel.'}, status=400)
        rows = WebinarReminderSchedule.objects.using('turso_db').filter(
            id=reminder_id, event_id=ev.id,
        )
        if not rows.exists():
            return Response({'error': 'Reminder not found.'}, status=404)
        cancelled = rows.filter(status__in=[
            WebinarReminderSchedule.STATUS_SCHEDULED,
            WebinarReminderSchedule.STATUS_PARTIAL,
        ]).update(
            status=WebinarReminderSchedule.STATUS_CANCELLED,
            note='Cancelled by an administrator.',
            claimed_at=None,
            updated_at=_tz.now(),
        )
        if not cancelled:
            return Response({'error': 'This reminder has already started or finished.'}, status=409)
        return Response({'custom_reminders': _custom_reminder_payload(ev)})

    if action_name != 'schedule':
        return Response({'error': 'Unknown reminder action.'}, status=400)
    start = event_start(ev)
    if start is None:
        return Response({'error': 'Add a valid event date and time first.'}, status=400)
    raw = str(data.get('scheduled_for') or '').strip()
    scheduled_for = parse_datetime(raw)
    if scheduled_for is None:
        return Response({'error': 'Choose a valid send date and time.'}, status=400)
    if _tz.is_naive(scheduled_for):
        scheduled_for = _tz.make_aware(scheduled_for, IST)
    scheduled_for = scheduled_for.astimezone(datetime.timezone.utc)
    now = _tz.now()
    if scheduled_for <= now:
        return Response({'error': 'The send time must be in the future.'}, status=400)
    if scheduled_for >= start - datetime.timedelta(minutes=5):
        return Response({'error': 'Schedule the reminder at least 5 minutes before the event starts.'}, status=400)

    active = WebinarReminderSchedule.objects.using('turso_db').filter(
        event_id=ev.id,
        status__in=[WebinarReminderSchedule.STATUS_SCHEDULED,
                    WebinarReminderSchedule.STATUS_SENDING,
                    WebinarReminderSchedule.STATUS_PARTIAL],
    )
    if active.count() >= 10:
        return Response({'error': 'This webinar already has 10 active custom reminders.'}, status=400)
    minute_start = scheduled_for.replace(second=0, microsecond=0)
    if active.filter(scheduled_for__gte=minute_start,
                     scheduled_for__lt=minute_start + datetime.timedelta(minutes=1)).exists():
        return Response({'error': 'A reminder is already scheduled for that minute.'}, status=409)

    user_label = ''
    try:
        user_label = request.user.get_full_name().strip() or request.user.get_username()
    except Exception:  # noqa: BLE001
        user_label = str(request.user)
    WebinarReminderSchedule.objects.using('turso_db').create(
        event_id=ev.id,
        event_title=ev.title,
        scheduled_for=scheduled_for,
        created_by=user_label[:200],
    )
    return Response({'custom_reminders': _custom_reminder_payload(ev)}, status=201)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('send_emails')
def webinar_certificate_preview(request):
    """Render the real event design with a sample name and a non-issuable QR."""
    from django.http import HttpResponse
    from django.core import signing
    from webinar_app.certificate_review import reviewed_elements, wording_for, fingerprint
    from webinar_app.certificates import effective_template, event_context
    from accounts_app.campaign_jobs import generator_get_template

    data = request.data or {}
    ev = _find_event_registration(str(data.get('event_key') or '').strip(), data.get('event_pk'))
    if ev is None:
        return Response({'error': 'Event not found.'}, status=404)
    template_id = effective_template(ev)['template_id']
    if not template_id:
        return Response({'error': 'Choose a certificate design first.'}, status=422)
    try:
        template = generator_get_template(template_id)
        if not isinstance(template, dict):
            raise ValueError('The certificate design could not be read. Try again shortly.')
        ctx = event_context(str(ev.pk), ev.title)
        wording = wording_for(ev, data.get('wording'))
        elements, protected = reviewed_elements(template.get('text_elements') or [], ctx, wording)
        preview_stamp = fingerprint(ev, ctx, template_id, template, wording)
        name = str(data.get('test_name') or '').strip()[:120] or 'Sample Participant Name'
        cert_id = 'TEST-PREVIEW'
        name_var, id_var, variables, _els, _template_name = _cert_template_vars(template_id)
        values = _build_cert_data({}, {**ctx, 'name': name}, name, cert_id,
                                  name_var, id_var, variables)
        values.update(protected)
        pdf = _generate_certificate_pdf(template_id, values, text_elements=elements)
        stamped = _stamp_verify_qr(pdf, cert_id, elements)
        if not stamped or stamped == pdf:
            raise RuntimeError('The verification QR could not be rendered.')
        pdf = stamped
        pdf = _crop_to_artwork(pdf) or pdf
    except (ValueError, RuntimeError, OSError) as exc:
        return Response({'error': str(exc)}, status=422)
    return HttpResponse(pdf, content_type='application/pdf', headers={
        'Content-Disposition': 'inline; filename="certificate-preview.pdf"',
        'Cache-Control': 'no-store',
        'X-Certificate-Preview-Token': signing.dumps(
            {'event_id': ev.pk, 'stamp': preview_stamp}, salt='webinar-certificate-preview'),
        'Access-Control-Expose-Headers': 'X-Certificate-Preview-Token',
    })


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@require_webinar_cap('send_emails')
def webinar_auto_certificates(request):
    """GET ?event_key=  /  POST {event_key, enabled, audience, delay_hours, reset}

    The webinar's automatic-certificate setting and where it stands: when the
    send is due, whether it went, what it is waiting for.
    """
    from webinar_app.management.commands.send_webinar_certificates import due_at
    data = request.data if request.method == 'POST' else request.query_params
    ev = _find_event_registration(str(data.get('event_key') or '').strip(), data.get('event_pk'))
    if ev is None:
        return Response({'error': 'Webinar not found.'}, status=404)
    from webinar_app.certificates import effective_template
    from webinar_app.certificate_review import load_review, wording_for, fingerprint
    from webinar_app.certificates import event_context
    from accounts_app.campaign_jobs import generator_get_template
    from django.core import signing
    from django.utils import timezone
    design = effective_template(ev)
    if request.method == 'POST':
        approval_fields = []
        if data.get('approve_certificate'):
            if not design['template_id']:
                return Response({'error': design['template_error'] or 'Choose a certificate design first.'}, status=422)
            try:
                proposed = wording_for(ev, data.get('wording'))
                template = generator_get_template(design['template_id'])
                if not isinstance(template, dict):
                    raise ValueError('The certificate design could not be read. Try again shortly.')
                ctx = event_context(str(ev.pk), ev.title)
                proposed_stamp = fingerprint(ev, ctx, design['template_id'], template, proposed)
                preview = signing.loads(str(data.get('preview_token') or ''),
                                        salt='webinar-certificate-preview', max_age=3600)
                if preview.get('event_id') != ev.pk or preview.get('stamp') != proposed_stamp:
                    raise ValueError('The event or certificate changed since the PDF preview. Render it again.')
                ev.certificate_review_fingerprint = proposed_stamp
            except (ValueError, OSError, signing.BadSignature, signing.SignatureExpired) as exc:
                return Response({'error': str(exc)}, status=422)
            ev.certificate_wording = proposed
            ev.certificate_reviewed_at = timezone.now()
            ev.certificate_reviewed_by = (request.user.get_full_name() or request.user.get_username())[:200]
            approval_fields = ['certificate_wording', 'certificate_review_fingerprint',
                               'certificate_reviewed_at', 'certificate_reviewed_by']
        elif 'wording' in data:
            return Response({'error': 'Review the PDF before saving certificate wording.'}, status=422)
        if data.get('send_now') and not data.get('approve_certificate'):
            return Response({'error': 'Confirm the certificate preview before sending.'}, status=422)
        if data.get('enabled') is True and not data.get('approve_certificate'):
            return Response({'error': 'Review the certificate PDF before enabling automatic sending.'}, status=422)
        if (data.get('send_now') or data.get('enabled') is True) and not ev.certificate_review_fingerprint:
            return Response({'error': 'Review and approve the certificate before enabling or sending it.'}, status=422)
        if 'enabled' in data:
            ev.auto_certificates = bool(data.get('enabled'))
        if data.get('audience') in ('attended', 'confirmed'):
            ev.auto_certificates_audience = data['audience']
        if 'delay_hours' in data:
            try:
                ev.auto_certificates_delay_hours = max(0, min(168, int(data.get('delay_hours') or 0)))
            except (TypeError, ValueError):
                pass
        if data.get('reset'):
            # Arm it again (e.g. more people marked attended later): the queued
            # send skips anyone who already received this certificate mail.
            ev.auto_certificates_sent_at = None
            ev.auto_certificates_note = ''
        if 'attachments' in data:
            from config.attachments import AttachmentError, clean_metas
            try:
                ev.auto_certificates_attachments = clean_metas(data.get('attachments'))
            except AttachmentError as exc:
                return Response({'error': str(exc)}, status=400)
        if 'reminders_paused' in data:
            ev.reminders_paused = bool(data.get('reminders_paused'))
        ev.save(update_fields=approval_fields + ['auto_certificates', 'auto_certificates_audience', 'auto_certificates_delay_hours',
                               'auto_certificates_sent_at', 'auto_certificates_note',
                               'auto_certificates_attachments', 'reminders_paused'])
        if data.get('test_email'):
            # A test of the automatic mail: that person's name on the certificate,
            # the extra PDF(s), a TEST number, nothing recorded.
            from webinar_app.management.commands.send_webinar_certificates import run_broadcast
            if not design['template_id']:
                return Response({'error': design['template_error'] or 'Assign a certificate template first.'}, status=400)
            result = run_broadcast(ev, 'attended', test_email=str(data.get('test_email')).strip().lower(),
                                   test_name=str(data.get('test_name') or '').strip() or 'Test Name',
                                   template_id=design['template_id'])
            if result.get('error'):
                return Response({'error': result['error']}, status=422)
            request._test_result = {'test_sent': bool(result.get('sent')), 'test_to': result.get('to', '')}
        if data.get('send_now'):
            # The admin's own decision to send the certificates right away,
            # due or not — the same queued send the job would run.
            from webinar_app.management.commands.send_webinar_certificates import run_broadcast
            from django.utils import timezone as _tz
            aud = 'attended' if ev.auto_certificates_audience != 'confirmed' else ('paid' if int(ev.price or 0) > 0 else 'all')
            if not design['template_id']:
                return Response({'error': design['template_error'] or 'Assign a certificate template first.'}, status=400)
            result = run_broadcast(ev, aud, template_id=design['template_id'])
            if result.get('error'):
                return Response({'error': result['error']}, status=502)
            total = result.get('total', 0)
            note = (f'Sent now on {_tz.now().astimezone(IST):%d %b %Y %H:%M} to {total} '
                    f'{"attendee" if aud == "attended" else "registrant"}{"" if total == 1 else "s"}')
            if result.get('already_sent'):
                note += f' ({result["already_sent"]} already had it)'
            if not total and not result.get('already_sent'):
                note = 'Send now: nobody to send to (' + ('nobody marked attended' if aud == 'attended' else 'nobody confirmed') + ')'
            else:
                ev.auto_certificates_sent_at = _tz.now()
            ev.auto_certificates_note = note[:300]
            ev.save(update_fields=['auto_certificates_sent_at', 'auto_certificates_note'])
    attended = confirmed = 0
    try:
        attended = len(_load_event_registrants(ev.title, 'attended'))
        confirmed = len(_load_event_registrants(ev.title, 'paid' if int(ev.price or 0) > 0 else 'all'))
    except Exception:  # noqa: BLE001
        pass
    due = due_at(ev)
    approved = False
    review_error = ''
    if design['template_id'] and ev.certificate_review_fingerprint:
        try:
            _template, approved, _stamp, _ctx, _wording = load_review(ev, design['template_id'])
        except (ValueError, OSError) as exc:
            review_error = str(exc)
    # The reminders, as rows the Automation panel can show: when each goes
    # out and how many it already reached.
    reminders = []
    try:
        from webinar_app.management.commands.send_webinar_reminders import WINDOWS
        from webinar_app.joining_email import event_start
        from accounts_app.models import EmailSendLog
        start = event_start(ev)
        labels = {'24h': 'Reminder - about 24 hours before', '1h': 'Reminder - about 1 hour before'}
        for key, (lead, _tail) in WINDOWS.items():
            sent = EmailSendLog.objects.filter(context=f'reminder_{key}', event_key=slugify(ev.title)[:200], status__in=['sent', 'delivered']).count()
            reminders.append({'key': key, 'label': labels.get(key, key), 'at': (start - lead).isoformat() if start else '', 'sent_count': sent})
    except Exception:  # noqa: BLE001
        reminders = []
    try:
        from webinar_app.joining_email import event_start as _event_start
        event_start_value = _event_start(ev)
    except Exception:  # noqa: BLE001
        event_start_value = None
    return Response({
        'enabled': bool(ev.auto_certificates),
        'certificate_wording': wording_for(ev),
        'certificate_approved': approved,
        'certificate_review_error': review_error,
        'certificate_reviewed_by': ev.certificate_reviewed_by,
        'certificate_reviewed_at': ev.certificate_reviewed_at.isoformat() if ev.certificate_reviewed_at else '',
        'audience': ev.auto_certificates_audience,
        'delay_hours': ev.auto_certificates_delay_hours,
        'sent_at': ev.auto_certificates_sent_at.isoformat() if ev.auto_certificates_sent_at else '',
        'note': ev.auto_certificates_note or '',
        'due_at': due.isoformat() if due else '',
        'event_start': event_start_value.isoformat() if event_start_value else '',
        'meeting_start': ev.meeting_start.isoformat() if ev.meeting_start else '',
        'meeting_duration_min': ev.meeting_duration_min,
        **design,
        'attended': attended, 'confirmed': confirmed,
        'attachments': list(ev.auto_certificates_attachments or []),
        'reminders_paused': bool(ev.reminders_paused),
        'reminders': reminders,
        'custom_reminders': _custom_reminder_payload(ev),
        'delivery': _certificate_delivery(ev),
        **(getattr(request, '_test_result', None) or {}),
    })


# ── the Join Page (public): tiesverse.com/join/<slug> ─────────────────────────

@api_view(['GET'])
@permission_classes([AllowAny])
@throttle_classes([__import__('webinar_app.join', fromlist=['JoinThrottle']).JoinThrottle])
def join_info(request, slug):
    """What the page shows: title, when, description, whether the button can
    appear yet. No Meet link here — ever."""
    from webinar_app import join as J
    ev = J.find_by_slug(slug)
    if ev is None:
        return Response({'error': 'No such webinar.'}, status=404)
    return Response(J.event_info(ev))


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([__import__('webinar_app.join', fromlist=['JoinThrottle']).JoinThrottle])
def join_check(request, slug):
    """{email} → the person's confirmed seat on THIS webinar (name, attended,
    certificate) or one plain refusal. Registrations of other webinars do not
    count, nor pending / failed / refunded rows."""
    from webinar_app import join as J
    ev = J.find_by_slug(slug)
    if ev is None:
        return Response({'error': 'No such webinar.'}, status=404)
    email = str((request.data or {}).get('email') or '').strip().lower()
    if not email or '@' not in email:
        return Response({'ok': False, 'error': 'Enter the email you registered with.'}, status=400)
    try:
        seat = J.seat_for(ev, email)
    except Exception as exc:  # noqa: BLE001
        logger.warning('join_check failed for %s: %s', slug, exc)
        return Response({'ok': False, 'error': 'Could not check right now. Please try again in a moment.'}, status=503)
    if seat is None:
        return Response({'ok': False, 'error': 'We could not find a confirmed seat for this email for this webinar.',
                         'register_url': ev.register_url or ''})
    return Response({'ok': True, **seat, **{'event': J.event_info(ev)}})


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([__import__('webinar_app.join', fromlist=['JoinThrottle']).JoinThrottle])
def join_click(request, slug):
    """Join Now: a confirmed seat, inside the window (5 minutes before the
    start until an hour after the scheduled end), a meeting that exists →
    mark attended and hand back the meeting address to open."""
    from django.utils import timezone as _tz
    from webinar_app import join as J
    ev = J.find_by_slug(slug)
    if ev is None:
        return Response({'error': 'No such webinar.'}, status=404)
    email = str((request.data or {}).get('email') or '').strip().lower()
    try:
        seat = J.seat_for(ev, email) if email else None
    except Exception as exc:  # noqa: BLE001
        logger.warning('join_click check failed for %s: %s', slug, exc)
        return Response({'ok': False, 'error': 'Could not check right now. Please try again.'}, status=503)
    if seat is None:
        return Response({'ok': False, 'error': 'We could not find a confirmed seat for this email for this webinar.'}, status=403)
    start, end, open_from, open_until = J.window_of(ev)
    now = _tz.now()
    if start is None:
        return Response({'ok': False, 'error': 'This webinar has no start time yet.'}, status=409)
    if now < open_from:
        return Response({'ok': False, 'error': 'The session opens five minutes before the start.', 'open_from': open_from.isoformat()}, status=409)
    if now > open_until:
        return Response({'ok': False, 'error': 'This session has ended.'}, status=409)
    link = (ev.meeting_link or '').strip()
    if not link:
        return Response({'ok': False, 'error': 'The meeting is not ready yet. Please try again in a minute.'}, status=409)
    try:
        joined_at = J.mark_joined(ev, email)
    except Exception as exc:  # noqa: BLE001
        logger.error('join_click could not record attendance for %s / %s: %s', slug, email, exc)
        joined_at = ''
    return Response({'ok': True, 'meeting_link': link, 'attended_at': seat.get('attended_at') or joined_at,
                     'name': seat.get('name') or ''})
