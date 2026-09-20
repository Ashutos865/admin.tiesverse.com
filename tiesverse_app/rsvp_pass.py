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


def make_pass(record, who='main'):
    """The signed pass string for ONE PERSON on a record.

    `who` is 'main' for the registrant and 'guest' for their plus one. Two
    people on one record need two passes: with a single shared pass the door
    could only ever record that "the record arrived", never whether one person
    came or two, so the arrival count was wrong for every record with a guest.

    'main' is left out of the payload, so a pass made today for a registrant is
    byte-identical to one made before this field existed. Every pass already
    emailed, printed or saved to a phone keeps working.
    """
    payload = {'s': record.store_id, 'r': record.id}
    if who == 'guest':
        payload['w'] = 'g'
    return signing.dumps(payload, salt=PASS_SALT)


def read_pass(token):
    """(record, who) for a pass, or (None, '') if it is not a real one.

    An old pass carries no 'w' and reads as the registrant, which is exactly
    what it was issued for.
    """
    try:
        data = signing.loads(str(token or ''), salt=PASS_SALT, max_age=PASS_MAX_AGE)
    except Exception:  # noqa: BLE001 - a bad pass is a normal event at a door
        return None, ''
    rec = DataRecord.objects.filter(pk=data.get('r'), store_id=data.get('s')).first()
    if rec is None:
        return None, ''
    return rec, ('guest' if data.get('w') == 'g' else 'main')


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
    if read_pass(token)[0] is None:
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

    rec, who = read_pass(request.data.get('pass'))
    if rec is None:
        return Response({'ok': False, 'error': 'This pass is not valid.'}, status=404)

    d = dict(rec.data or {})
    has_guest = bool(str(d.get('guest_name') or '').strip())

    # WHICH person this call admits. The door may name one explicitly, because
    # a plus one usually arrives separately and has to be let in from whichever
    # pass is to hand; without that, the second person could only be admitted
    # by finding their own code. Defaults to whoever the pass belongs to.
    target = str(request.data.get('who') or '').strip().lower()
    if target not in ('main', 'guest'):
        target = who
    if target == 'guest' and not has_guest:
        target = 'main'

    # The registrant's arrival and their guest's are two separate facts, so
    # they are stored separately: one shared flag could never say whether one
    # person walked in or two.
    field = 'guest_arrived_at' if target == 'guest' else 'arrived_at'
    by_field = 'guest_arrived_by' if target == 'guest' else 'arrived_by'

    already = bool(d.get(field))
    if request.data.get('arrived') and not already:
        d[field] = timezone.now().isoformat()
        d[by_field] = (request.user.get_full_name() or request.user.username)[:120]
        rec.data = d
        rec.save(update_fields=['data'])

    # Whichever pass was scanned, the door is told about BOTH people on the
    # record and which one this pass admits, so one scan shows the whole party
    # and the other person's state is visible without a second search.
    return Response({
        'ok': True,
        'record_id': rec.id,
        'who': who,                       # 'main' or 'guest' - who this pass is for
        'admitted': target,               # ...and who this call actually admitted
        'scanned_name': (d.get('guest_name') if who == 'guest' else d.get('full_name')) or '',
        'admitted_name': (d.get('guest_name') if target == 'guest' else d.get('full_name')) or '',
        'already_arrived': already,
        'arrived_at': d.get(field),

        'name': d.get('full_name') or '',
        'designation': d.get('designation') or '',
        'organisation': d.get('organisation') or '',
        'email': d.get('email') or '',
        'main_arrived_at': d.get('arrived_at') or '',

        'has_plus_one': has_guest,
        'plus_one': d.get('guest_name') or '',
        'plus_one_email': d.get('guest_email') or '',
        'guest_arrived_at': d.get('guest_arrived_at') or '',

        # How many of this record's party are now inside, out of how many.
        'party_in': (1 if d.get('arrived_at') else 0) + (1 if d.get('guest_arrived_at') else 0),
        'party_size': 2 if has_guest else 1,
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
        has_plus = bool(str(d.get('guest_name') or '').strip())
        # Arrivals are counted in PEOPLE, not records: a record with a guest
        # can be half-arrived, and a head count that ignored that was wrong by
        # up to one person for every record with a plus one.
        if d.get('arrived_at'):
            arrived += 1
        if has_plus and d.get('guest_arrived_at'):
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
            'guest_arrived_at': d.get('guest_arrived_at') or '',
            'guest_arrived_by': d.get('guest_arrived_by') or '',
            'pass': make_pass(r),
            # The guest's own pass, so the door can show or print the second
            # person's QR instead of the party sharing one code.
            'guest_pass': make_pass(r, 'guest') if has_plus else '',
        })
    return Response({
        'store': store.slug, 'name': store.name,
        'total': len(rows), 'arrived': arrived, 'plus_ones': plus_ones,
        'expected': len(rows) + plus_ones,      # a plus one is a seat too
        'rows': rows,
    })
