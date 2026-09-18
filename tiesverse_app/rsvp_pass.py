"""Entry passes for a Data API store: a signed code, a QR image, and check-in.

A pass is a signed string, not a database row of its own. It carries the store
and the record it belongs to, so the door can verify it without trusting the
phone screen it is shown on: a photographed or forwarded pass still resolves to
the one guest it was issued for, and a made-up one does not resolve at all.

Arrival is written back onto the record, which keeps the guest list and the
door list the same list.
"""
import io
import re

from django.core import signing
from django.http import HttpResponse, HttpResponseNotFound
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from career_app import access
from .models import DataStore, DataRecord

PASS_SALT = 'tiesverse.rsvp.pass'
# A pass is shown at a door months after it was issued, so it does not expire
# on its own; the event date is what makes it stale. Revoking one means
# marking the record, not ageing the signature out.
PASS_MAX_AGE = 60 * 60 * 24 * 400


def make_pass(record):
    """The signed pass string for a record."""
    return signing.dumps({'s': record.store_id, 'r': record.id}, salt=PASS_SALT)


def read_pass(token):
    """The record a pass belongs to, or None if it is not a real pass."""
    try:
        data = signing.loads(str(token or ''), salt=PASS_SALT, max_age=PASS_MAX_AGE)
    except Exception:  # noqa: BLE001 - a bad pass is a normal event at a door
        return None
    rec = DataRecord.objects.filter(pk=data.get('r'), store_id=data.get('s')).first()
    return rec


def pass_png(token, box=10, border=2):
    """The QR image for a pass, as PNG bytes.

    Drawn server-side at print resolution: a code scaled up from a small canvas
    blurs, and a blurred code is one a scanner cannot read at a door.
    """
    import qrcode
    qr = qrcode.QRCode(
        # High correction: a pass is read off a cracked phone screen in bad
        # light, and this still scans with part of the code unreadable.
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=max(4, min(int(box), 40)), border=border,
    )
    qr.add_data(token)
    qr.make(fit=True)
    buf = io.BytesIO()
    qr.make_image(fill_color='#1d160d', back_color='white').save(buf, format='PNG')
    return buf.getvalue()


def _is_staff(user):
    """Who may work the door: Advisory, or anyone with webinar access."""
    if getattr(user, 'is_superuser', False):
        return True
    m = access.get_member_for_user(user)
    if m and (m.portal_role or '') in ('advisory', 'admin', 'hr'):
        return True
    return user.groups.filter(name__in=['Advisory', 'Admins', 'HR']).exists()


# ── the guest's own QR, from the link in their mail ──────────────────────
@api_view(['GET'])
@permission_classes([AllowAny])
def rsvp_pass_qr(request):
    """PNG for a pass. Public by design: the pass string IS the credential.

    Knowing it means holding the invitation, so no session is required — the
    same reasoning as a boarding pass link.
    """
    token = request.query_params.get('p') or ''
    if read_pass(token) is None:
        return HttpResponseNotFound('{"error": "Unknown pass."}')
    try:
        box = int(request.query_params.get('size') or 10)
    except (TypeError, ValueError):
        box = 10
    res = HttpResponse(pass_png(token, box), content_type='image/png')
    res['Cache-Control'] = 'private, max-age=600'
    return res


# ── the door ─────────────────────────────────────────────────────────────
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def rsvp_check_in(request):
    """Scan a pass. POST {pass, arrived?}.

    Returns who it belongs to and whether they have already been admitted, so
    the door sees a repeat scan rather than silently admitting twice.
    """
    if not _is_staff(request.user):
        return Response({'error': 'Not permitted.'}, status=403)

    rec = read_pass(request.data.get('pass'))
    if rec is None:
        return Response({'ok': False, 'error': 'This pass is not valid.'}, status=404)

    d = dict(rec.data or {})
    already = bool(d.get('arrived_at'))
    if request.data.get('arrived') and not already:
        d['arrived_at'] = timezone.now().isoformat()
        d['arrived_by'] = (request.user.get_full_name() or request.user.username)[:120]
        rec.data = d
        rec.save(update_fields=['data'])

    return Response({
        'ok': True,
        'record_id': rec.id,
        'already_arrived': already,
        'arrived_at': d.get('arrived_at'),
        'name': d.get('full_name') or '',
        'designation': d.get('designation') or '',
        'organisation': d.get('organisation') or '',
        'email': d.get('email') or '',
        'plus_one': d.get('guest_name') or '',
        'plus_one_email': d.get('guest_email') or '',
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def rsvp_guest_list(request):
    """The guest list for one store, with arrival state. ?store=<slug>"""
    if not _is_staff(request.user):
        return Response({'error': 'Not permitted.'}, status=403)

    store = DataStore.objects.filter(slug=str(request.query_params.get('store') or '')).first()
    if store is None:
        return HttpResponseNotFound('{"error": "Data store not found."}')

    q = (request.query_params.get('q') or '').strip().lower()
    rows, arrived, plus_ones = [], 0, 0
    for r in store.records.all().order_by('-created_at'):
        d = r.data or {}
        hay = ' '.join(str(d.get(k) or '') for k in
                       ('full_name', 'email', 'organisation', 'guest_name', 'guest_email')).lower()
        if q and q not in hay:
            continue
        has_plus = bool(d.get('guest_name'))
        if d.get('arrived_at'):
            arrived += 1
        if has_plus:
            plus_ones += 1
        rows.append({
            'id': r.id,
            'created_at': r.created_at.isoformat(),
            'full_name': d.get('full_name') or '',
            'designation': d.get('designation') or '',
            'organisation': d.get('organisation') or '',
            'email': d.get('email') or '',
            'mobile': d.get('mobile') or '',
            'linkedin': d.get('linkedin') or '',
            'plus_one': d.get('guest_name') or '',
            'plus_one_email': d.get('guest_email') or '',
            'arrived_at': d.get('arrived_at') or '',
            'arrived_by': d.get('arrived_by') or '',
            'pass': make_pass(r),
        })
    return Response({
        'store': store.slug, 'name': store.name,
        'total': len(rows), 'arrived': arrived, 'plus_ones': plus_ones,
        'expected': len(rows) + plus_ones,      # a plus one is a seat too
        'rows': rows,
    })
