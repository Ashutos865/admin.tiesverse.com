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
    """The signed pass string for a record.

    ONE pass per record, covering everybody on it: the registrant holds it and
    their plus one arrives on the same code. The door decides WHICH of them to
    admit when it scans (see rsvp_check_in), so a party of two still produces
    two separate arrivals from this single pass - a guest never needs a code of
    their own, and there is nothing extra to email or lose.
    """
    return signing.dumps({'s': record.store_id, 'r': record.id}, salt=PASS_SALT)


def read_pass(token):
    """The record a pass belongs to, or None if it is not a real pass."""
    try:
        data = signing.loads(str(token or ''), salt=PASS_SALT, max_age=PASS_MAX_AGE)
    except Exception:  # noqa: BLE001 - a bad pass is a normal event at a door
        return None
    return DataRecord.objects.filter(pk=data.get('r'), store_id=data.get('s')).first()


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


def _linked_rows(rec, data, target):
    """Other records where the SAME PERSON also holds a seat.

    A duplicate is not deleted at the door - it is connected. Somebody added as
    a guest who then registered themselves exists on two rows, and admitting
    them on one has to settle the other, or the guest list keeps showing them
    as missing and the count never balances.

    Yields (record, field_to_mark) pairs, where the field is the one holding
    THAT row's arrival for this person.
    """
    cfg = rec.store.notify or {}
    uniq = cfg.get('unique_column') or 'email'
    gcol = cfg.get('guest_email_column') or ''
    email = str(data.get(gcol if target == 'guest' else uniq) or '').strip().lower()
    if not email:
        return
    qs = DataRecord.objects.filter(store_id=rec.store_id).exclude(pk=rec.pk)
    for other in qs:
        od = other.data or {}
        if str(od.get(uniq) or '').strip().lower() == email:
            yield other, 'arrived_at'
        elif gcol and str(od.get(gcol) or '').strip().lower() == email:
            yield other, 'guest_arrived_at'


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
    # A waiting list booking holds no seat, so it cannot be admitted by a
    # scan. The door is told plainly rather than shown a normal pass, and may
    # still let them in by hand if there is room.
    if d.get('waitlist_rejected'):
        return Response({
            'ok': False, 'rejected': True, 'record_id': rec.id,
            'name': d.get('full_name') or '',
            'error': 'This booking was declined. Not admitted.',
        }, status=200)
    if d.get('waitlisted'):
        return Response({
            'ok': False, 'waitlisted': True,
            'record_id': rec.id,
            'name': d.get('full_name') or '',
            'email': d.get('email') or '',
            'organisation': d.get('organisation') or '',
            'error': 'On the waiting list, not a confirmed seat. '
                     'Admit by hand only if there is room.',
        }, status=200)

    has_guest = bool(str(d.get('guest_name') or '').strip())

    # WHICH person on this record the call admits. One pass covers the whole
    # party, so the door names the person: the plus one usually arrives
    # separately and is let in from the same code the registrant holds.
    target = str(request.data.get('who') or '').strip().lower()
    if target not in ('main', 'guest'):
        target = 'main'
    if target == 'guest' and not has_guest:
        target = 'main'

    # The registrant's arrival and their guest's are two separate facts, so
    # they are stored separately: one shared flag could never say whether one
    # person walked in or two.
    field = 'guest_arrived_at' if target == 'guest' else 'arrived_at'
    by_field = 'guest_arrived_by' if target == 'guest' else 'arrived_by'

    # Every other row this person sits on - reported always, marked only when
    # we actually admit. A duplicate is connected, never silently ignored.
    linked = list(_linked_rows(rec, d, target))
    linked_ids = [o.id for o, _ in linked]

    already = bool(d.get(field))
    if request.data.get('arrived') and not already:
        d[field] = timezone.now().isoformat()
        d[by_field] = (request.user.get_full_name() or request.user.username)[:120]
        rec.data = d
        rec.save(update_fields=['data'])
        # If this person is ALSO on another record (they were added as a guest
        # and later registered themselves, or the other way round), mark them
        # arrived there too. Without this the door admits them once and the
        # other row still shows them missing, so the head count never settles.
        for other, other_field in linked:
            od = dict(other.data or {})
            if not od.get(other_field):
                od[other_field] = d[field]
                od['guest_arrived_by' if other_field.startswith('guest')
                   else 'arrived_by'] = d[by_field]
                od['linked_arrival_from'] = rec.id
                other.data = od
                other.save(update_fields=['data'])

    # One scan shows the WHOLE party: both people, both arrival states, and
    # any other row the same person also sits on.
    return Response({
        'ok': True,
        'record_id': rec.id,
        'admitted': target,               # who this call actually admitted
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

        # Other records this person also sits on. Normally empty; non-empty
        # means a duplicate booking, and admitting here settled it there too.
        'linked_records': linked_ids,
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
    rows, arrived, plus_ones, waiting = [], 0, 0, 0
    for r in store.records.all().order_by('-created_at'):
        d = r.data or {}
        hay = ' '.join(str(d.get(k) or '') for k in
                       ('full_name', 'email', 'organisation', 'guest_name', 'guest_email')).lower()
        if q and q not in hay:
            continue
        # A waiting list booking is shown but never counted as a seat, an
        # arrival or a plus one - it is a person who asked, not a person
        # expected.
        if d.get('waitlisted'):
            waiting += 1
            rows.append({
                'id': r.id, 'created_at': r.created_at.isoformat(),
                'full_name': d.get('full_name') or '',
                'designation': d.get('designation') or '',
                'organisation': d.get('organisation') or '',
                'email': d.get('email') or '', 'mobile': d.get('mobile') or '',
                'linkedin': d.get('linkedin') or '',
                'plus_one': d.get('guest_name') or '',
                'plus_one_email': d.get('guest_email') or '',
                'arrived_at': '', 'arrived_by': '',
                'guest_arrived_at': '', 'guest_arrived_by': '',
                'waitlisted': True, 'pass': '',
            })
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
            'waitlisted': False,
            # ONE pass for the record; it admits either person on it.
            'pass': make_pass(r),
        })
    return Response({
        'store': store.slug, 'name': store.name,
        'total': len(rows) - waiting, 'arrived': arrived, 'plus_ones': plus_ones,
        'expected': len(rows) - waiting + plus_ones,   # a plus one is a seat too
        'waiting': waiting,                            # asked after the hall filled
        'rows': rows,
    })


# -- the waiting list -----------------------------------------------------
# Short on purpose. The seat count and a warning not to travel read as a
# refusal; this says only where they stand and what happens next.
WAITLIST_NOTE = 'Your name is on the queue for this dialogue.'
WAITLIST_NEXT = ('On approval we will send you the confirmation email with '
                 'your entry QR code.')


def _event_facts(store):
    """Title, date and venue as the mails and the page state them."""
    first = store.records.order_by('id').first()
    d = (first.data if first else {}) or {}
    return (str(d.get('event') or store.name),
            'Tuesday, 22 September 2026, 4:00 PM',
            'Constitution Club of India, New Delhi')


def send_waitlist_note(store, rec, to=None, name=None, host=None):
    """Tell somebody their details are held but no seat is.

    Deliberately NOT the confirmation and NOT a pass: those say "you are
    coming". Silence would be worse still, because a person who fills in a
    form and hears nothing assumes they have a seat, and travels to the venue.
    """
    from html import escape
    from config.email_utils import render_email, send_email
    d = rec.data or {}
    to = str(to or d.get('email') or '').strip()
    if not to:
        return False
    cfg = store.notify or {}
    event, date, venue = _event_facts(store)
    who = str(name or d.get('full_name') or 'there').strip()
    first = (who.split(' ') or ['there'])[0]
    # A plus one never filled in a form, so a mail arriving out of nowhere
    # needs to say who put their name down.
    lead = ('<strong>%s</strong> added you as their guest for <strong>%s</strong>.'
            % (escape(host), escape(event))) if host else (
           'Thank you for your interest in <strong>%s</strong>.' % escape(event))
    html, text = render_email(
        heading='You are on the queue, %s' % escape(first),
        paragraphs=[
            lead,
            WAITLIST_NOTE,
            WAITLIST_NEXT,
        ],
        info_rows=[('Event', escape(event)), ('Date', escape(date)),
                   ('Venue', escape(venue)), ('Status', 'On the queue')],
        footer_note='Thank you for your interest in this dialogue.',
        preheader='You are on the queue for this dialogue',
    )
    return bool(send_email(to, 'You are on the queue for the BRICS Policy Dialogue',
                           html, text_body=text,
                           from_email='"Tiesverse Events" <noreply-events@mail.tiesverse.com>',
                           reply_to=cfg.get('reply_to') or None))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def rsvp_waitlist_decide(request):
    """Approve or reject one waiting list booking.

    POST {record_id, decision: approve|reject, note?}

    Approving clears the waitlist mark, which turns the row into an ordinary
    booking: it takes a seat, it scans at the door, and the usual confirmation
    with the entry pass goes out. Rejecting keeps the record, because the
    person asked and that is worth knowing, but marks it declined so it never
    counts and never scans.
    """
    if not _is_staff(request.user):
        return Response({'error': 'Not permitted.'}, status=403)

    rec = DataRecord.objects.filter(pk=request.data.get('record_id')).first()
    if rec is None:
        return Response({'error': 'Booking not found.'}, status=404)
    d = dict(rec.data or {})
    if not d.get('waitlisted'):
        return Response({'error': 'That booking is not on the waiting list.'}, status=409)

    decision = str(request.data.get('decision') or '').strip().lower()
    who = (request.user.get_full_name() or request.user.username)[:120]
    note = str(request.data.get('note') or '').strip()[:300]

    if decision == 'approve':
        # Approving IS the decision to seat somebody, so it is never refused
        # for want of room: the cap follows the approval rather than blocking
        # it. If the room is already full, the limit is raised by exactly the
        # seats this booking takes, which keeps the public count honest (it
        # would otherwise report seats left that do not exist) and leaves the
        # form closed to everybody else.
        from .data_api import _seats_taken
        store = rec.store
        cfg = dict(store.notify or {})
        cap = int(cfg.get('capacity') or 0)
        wants = 2 if str(d.get('guest_name') or '').strip() else 1
        raised = 0
        if cap:
            short = _seats_taken(store, cfg) + wants - cap
            if short > 0:
                raised = short
                cfg['capacity'] = cap + short
                # The advertised total moves with it, or the page would say
                # "252 of 250" once the room is over its original size.
                if int(cfg.get('capacity_display') or 0):
                    cfg['capacity_display'] = max(int(cfg['capacity_display']),
                                                  cfg['capacity'])
                store.notify = cfg
                store.save(update_fields=['notify'])
        d.pop('waitlisted', None)
        d.pop('waitlist_note', None)
        d.pop('waitlist_rejected', None)
        d['approved_at'] = timezone.now().isoformat()
        d['approved_by'] = who
        if note:
            d['approval_note'] = note
        rec.data = d
        rec.save(update_fields=['data'])
        # An ordinary booking now, so it gets what one gets: the confirmation
        # and the pass it went without while it waited.
        from .data_api import _send_receipt, _send_guest_note
        mailed = _send_receipt(rec.store, rec)
        _send_guest_note(rec.store, rec)
        return Response({'ok': True, 'decision': 'approve', 'record_id': rec.id,
                         'mailed': bool(mailed),
                         # So the door can say the room just got bigger rather
                         # than the number changing with no explanation.
                         'capacity_raised_by': raised,
                         'capacity': int((rec.store.notify or {}).get('capacity') or 0)})

    if decision == 'reject':
        d['waitlist_rejected'] = True
        d['rejected_at'] = timezone.now().isoformat()
        d['rejected_by'] = who
        if note:
            d['rejection_note'] = note
        rec.data = d
        rec.save(update_fields=['data'])
        return Response({'ok': True, 'decision': 'reject', 'record_id': rec.id})

    return Response({'error': 'decision must be approve or reject.'}, status=400)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def rsvp_record(request, pk):
    """Everything one person actually filled in, for the detail view.

    The guest list carries the handful of columns a door needs; this is the
    whole submission, so a lead can answer "what did they say?" without
    opening the database.
    """
    if not _is_staff(request.user):
        return Response({'error': 'Not permitted.'}, status=403)
    rec = DataRecord.objects.filter(pk=pk).first()
    if rec is None:
        return Response({'error': 'Booking not found.'}, status=404)
    d = dict(rec.data or {})
    # What the person typed is kept apart from our own bookkeeping, so the
    # two are never read as the same thing.
    INTERNAL = {'waitlisted', 'waitlist_note', 'waitlist_rejected', 'arrived_at',
                'arrived_by', 'guest_arrived_at', 'guest_arrived_by',
                'approved_at', 'approved_by', 'approval_note', 'rejected_at',
                'rejected_by', 'rejection_note', 'linked_arrival_from',
                'promoted_from', 'promoted_note', 'dedupe_note', 'zz_test_row'}
    fields = [{'key': k, 'label': k.replace('_', ' ').strip().title(), 'value': str(v)}
              for k, v in d.items() if k not in INTERNAL and str(v).strip()]
    status = ('rejected' if d.get('waitlist_rejected')
              else 'waiting' if d.get('waitlisted') else 'confirmed')
    return Response({
        'id': rec.id,
        'created_at': rec.created_at.isoformat(),
        'status': status,
        'fields': fields,
        'internal': {k: d[k] for k in INTERNAL if k in d},
        'pass': make_pass(rec) if status == 'confirmed' else '',
    })
