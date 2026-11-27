"""Standalone Data API (/api/data/v1/) + Advisory-only store & key management.

A Tiesverse frontend on any domain can write to / read from a DataStore using an
origin-locked API key — no backend or database of its own. Columns are typed and
defined in the admin; the API validates every write against them. The key is the
security boundary (scope + origin + expiry + single-use); CORS is opened for
these paths by DataApiCorsMiddleware.
"""
import datetime
import logging
import re

from django.core import signing
from django.db import connections, transaction
from django.core.cache import cache
from django.http import HttpResponse, HttpResponseNotFound
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser
from rest_framework.response import Response

from career_app import access
from .models import DataStore, DataApiKey, DataRecord, DataSequence

logger = logging.getLogger(__name__)

HONEYPOT_FIELD = '_hp'
WRITE_RATE_PER_MIN = 60
R2_PREFIX = 'data-uploads'
MAX_FILE_BYTES = 10 * 1024 * 1024      # 10 MB per uploaded file (global ceiling)
UPLOAD_URL_TTL = 15 * 60               # signed file links last 15 minutes
UPLOAD_SALT = 'data_api.upload'
MAX_FILES_PER_COLUMN = 10              # when a column allows multiple

# What a `file` column may accept. A column names one or more of these kinds;
# naming none means "anything", which is the old behaviour.
FILE_KINDS = {
    'image': {
        'label': 'Images',
        'mimes': ('image/png', 'image/jpeg', 'image/jpg', 'image/webp', 'image/gif'),
        'exts': ('png', 'jpg', 'jpeg', 'webp', 'gif'),
    },
    'pdf': {'label': 'PDF', 'mimes': ('application/pdf',), 'exts': ('pdf',)},
    'doc': {
        'label': 'Documents',
        'mimes': ('application/msword', 'application/vnd.oasis.opendocument.text', 'text/plain',
                  'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
        'exts': ('doc', 'docx', 'odt', 'txt', 'rtf'),
    },
    'sheet': {
        'label': 'Spreadsheets',
        'mimes': ('application/vnd.ms-excel', 'text/csv',
                  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
        'exts': ('xls', 'xlsx', 'csv'),
    },
}
MAX_VALUE_LEN = 20000                  # per string value
# A `longtext` column holds a whole serialised document — a full application
# form, say — where 20k is genuinely too small. Kept separate so an ordinary
# text field still can't be used to push megabytes into a record.
MAX_LONGTEXT_LEN = 1000000
MAX_KEYS = 100                         # per record
COLUMN_TYPES = ['text', 'longtext', 'number', 'boolean', 'email', 'url', 'date', 'datetime', 'file']
_EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


# ── helpers ──────────────────────────────────────────────────────────────
def _err(msg, status, **extra):
    return Response({'error': msg, **extra}, status=status)


def _origin(request):
    return (request.headers.get('Origin') or request.headers.get('Referer') or '').strip()


def _get_store(slug_or_pk):
    q = DataStore.objects.filter(slug=str(slug_or_pk))
    store = q.first()
    if store is None and str(slug_or_pk).isdigit():
        store = DataStore.objects.filter(pk=int(slug_or_pk)).first()
    return store


def _auth_key(request, store, scope):
    raw = (request.headers.get('X-Api-Key') or '').strip()
    key_id = raw.split('.', 1)[0]
    if not key_id:
        return None, _err('Missing API key (send it in the X-Api-Key header).', 401)
    key = DataApiKey.objects.filter(store=store, key_id=key_id).first()
    if not key or not key.matches(raw):
        return None, _err('Invalid API key.', 401)
    st = key.status
    if st != 'active':
        return None, _err(f'This API key is {st}.', 403)
    # An admin key is a superset of both: a server that owns the whole workflow
    # creates records, reads them back and updates them. Forcing it to juggle
    # three keys for one job would serve nothing — the trust boundary is that it
    # lives on a server, not in a browser.
    if key.scope != scope and key.scope != DataApiKey.SCOPE_ADMIN:
        return None, _err(f'This key is not permitted to {scope}.', 403)
    if not key.origin_allowed(_origin(request)):
        return None, _err('This key is not allowed from this domain.', 403)
    return key, None


def _client_ip(request):
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    return (xff.split(',')[0].strip() if xff else request.META.get('REMOTE_ADDR')) or None


# ── public API: schema / records ─────────────────────────────────────────
@api_view(['GET'])
@permission_classes([AllowAny])
def data_schema(request, slug):
    store = _get_store(slug)
    if store is None:
        return HttpResponseNotFound('{"error": "Data store not found."}')
    # schema is readable with either a submit or read key
    raw = (request.headers.get('X-Api-Key') or '').strip()
    k = DataApiKey.objects.filter(store=store, key_id=raw.split('.', 1)[0]).first()
    if not k or not k.matches(raw) or k.status != 'active' or not k.origin_allowed(_origin(request)):
        return _err('Invalid or unauthorized API key.', 401)
    return Response({'store': store.slug, 'name': store.name, 'columns': store.columns or []})


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def data_records(request, slug):
    """POST = write a record (write key) · GET = list records (read key)."""
    store = _get_store(slug)
    if store is None:
        return HttpResponseNotFound('{"error": "Data store not found."}')
    return _write(request, store) if request.method == 'POST' else _read(request, store)


def _write(request, store):
    if not store.is_active:
        return _err('This data store is not accepting data.', 400)
    key, err = _auth_key(request, store, DataApiKey.SCOPE_SUBMIT)
    if err:
        return err

    # Rate limit — per key AND per client IP, atomic increment (best-effort).
    ip = _client_ip(request) or 'noip'
    window = int(timezone.now().timestamp() // 60)
    for bucket in (f'dataapi:rl:k:{key.id}:{window}', f'dataapi:rl:i:{ip}:{window}'):
        cache.add(bucket, 0, 70)
        try:
            if cache.incr(bucket) > WRITE_RATE_PER_MIN:
                return _err('Too many writes, slow down.', 429)
        except ValueError:
            pass  # key expired between add and incr — treat as under limit

    if (request.data.get(HONEYPOT_FIELD) or '').strip():
        return Response({'ok': True, 'id': None}, status=201)

    # Single-use: atomically claim so two concurrent requests can't both write.
    if key.single_use:
        claimed = DataApiKey.objects.filter(pk=key.id, used_at__isnull=True).update(used_at=timezone.now())
        if not claimed:
            return _err('This API key has already been used.', 403)

    data, ferr = _collect(request, store)
    if ferr:
        return ferr
    errors = _validate(store.columns or [], data)
    if errors:
        return _err('Validation failed.', 422, fields=errors)

    cfg = store.notify or {}

    # One registration per person. Checked before the write, so a duplicate
    # never becomes a record that somebody has to find and delete later, and
    # never triggers a second confirmation mail.
    uniq = cfg.get('unique_column') or ''
    if uniq:
        val = str(data.get(uniq) or '').strip()
        if val and DataRecord.objects.filter(store=store, **{f'data__{uniq}__iexact': val}).exists():
            return _err('This email address has already been registered.', 409, field=uniq)

        # ...and the other direction: somebody already named as a guest must
        # not then register on their own. This was the open half of the rule -
        # the check above only looked at other people's OWN addresses - and it
        # is how three people ended up holding two seats each: added as a plus
        # one, then registering themselves minutes later.
        gcol_pre = cfg.get('guest_email_column') or ''
        if val and gcol_pre and DataRecord.objects.filter(
                store=store, **{f'data__{gcol_pre}__iexact': val}).exists():
            return _err(
                'You have already been registered as a guest by someone else, '
                'so your seat is confirmed. Please check your email for the '
                'entry pass — there is no need to register again.',
                409, field=uniq)

    # A plus one has to be a SECOND person. Without these checks the same
    # address could take two seats: register yourself, then name yourself
    # again as your own guest. The guest address is never OTP-verified (the
    # guest is not the one filling the form), so it is the only thing standing
    # between one person and two invitations.
    gcol = cfg.get('guest_email_column') or ''
    gname_col = cfg.get('guest_name_column') or ''
    if gcol:
        gval = str(data.get(gcol) or '').strip()
        gname = str(data.get(gname_col) or '').strip() if gname_col else ''

        if gval:
            # Same address as the person registering.
            own = str(data.get(uniq) or '').strip() if uniq else ''
            if own and gval.lower() == own.lower():
                return _err('Your guest must have a different email address from your own.',
                            409, field=gcol)

            # Already registered in their own right.
            if uniq and DataRecord.objects.filter(
                    store=store, **{f'data__{uniq}__iexact': gval}).exists():
                return _err('That guest has already registered separately.', 409, field=gcol)

            # Already named as somebody else's guest.
            if DataRecord.objects.filter(
                    store=store, **{f'data__{gcol}__iexact': gval}).exists():
                return _err('That guest has already been added by another attendee.',
                            409, field=gcol)

        # A named guest with no address cannot be sent a pass, and would arrive
        # at the door as a seat nobody can identify.
        elif gname:
            return _err('Please give your guest\'s email address.', 422, field=gcol)

    # The seat limit. Checked on the server because a limit enforced only in
    # the page is not a limit: the endpoint can be posted to directly. The
    # incoming submission is counted for the seats it would take, so the last
    # place cannot be taken by someone bringing a guest.
    # Past the cap the booking is still TAKEN, but as a waiting list entry:
    # the details are kept, no seat is held, and the record is marked so that
    # nothing downstream treats it as confirmed. Turning people away at the
    # form loses the one thing worth having from a full event - a list of the
    # people who wanted in.
    waitlisted = False
    cap = int(cfg.get('capacity') or 0)
    if cap:
        wants = 2 if (gname_col and str(data.get(gname_col) or '').strip()) else 1
        if _seats_taken(store, cfg) + wants > cap:
            if not cfg.get('waitlist'):
                return _err('Registrations are closed: the event is now full.', 409)
            waitlisted = True

    # An address the store insists on having verified. Checked here, before the
    # record exists, so an unverified submission is refused rather than stored
    # and cleaned up later.
    if cfg.get('require_otp'):
        col = cfg.get('email_column') or ''
        addr = str(data.get(col) or '').strip()
        from tiesverse_app.otp_views import verify_token
        if not verify_token(str(request.data.get('otp_token') or ''), 'email', addr, purpose='verify'):
            return _err('Please verify your email address first.', 403, field=col)
        data.pop('otp_token', None)

    if waitlisted:
        # Stamped on the record itself, so the door list, any export and every
        # later query can tell a held seat from a hopeful one without having
        # to recompute who was inside the cap at the time.
        data['waitlisted'] = True
        data['waitlist_note'] = 'Booked after the hall was full. No seat held, no pass issued.'

    rec = DataRecord.objects.create(store=store, data=data, ip=_client_ip(request))
    DataApiKey.objects.filter(pk=key.id).update(records_count=(key.records_count or 0) + 1, last_used_at=timezone.now())
    # A waiting list entry gets NO confirmation and NO entry pass: both say
    # "you are coming", and they are not. They are told on the page instead,
    # where the message can be honest about what has and has not happened.
    if waitlisted:
        # Not the confirmation and not a pass - a note saying the details are
        # held and no seat is. Silence here is what makes somebody travel to a
        # hall that cannot take them.
        from .rsvp_pass import send_waitlist_note
        mailed = send_waitlist_note(store, rec)
        guest_mailed = False
    else:
        mailed = _send_receipt(store, rec)
        guest_mailed = _send_guest_note(store, rec)
    return Response({'ok': True, 'id': rec.id, 'created_at': rec.created_at.isoformat(),
                     'receipt_sent': mailed, 'guest_notified': guest_mailed,
                     'waitlisted': waitlisted}, status=201)


def _read(request, store):
    key, err = _auth_key(request, store, DataApiKey.SCOPE_READ)
    if err:
        return err
    key.last_used_at = timezone.now()
    key.save(update_fields=['last_used_at'])
    return Response(_paginate(store, request))


# ── receipt mail ─────────────────────────────────────────────────────────────
NOTIFY_MAX_PARAGRAPHS = 8
NOTIFY_MAX_ROWS = 10


def _clean_notify(raw):
    """The store's receipt settings, reduced to what is understood.

    Anything unrecognised is dropped rather than stored, so the mail can only
    ever contain fields that are rendered on purpose.
    """
    if not isinstance(raw, dict) or not raw:
        return {}
    text = lambda v, cap: str(v or '').strip()[:cap]
    out = {
        'enabled': bool(raw.get('enabled')),
        'email_column': text(raw.get('email_column'), 60),
        'name_column': text(raw.get('name_column'), 60),
        'subject': text(raw.get('subject'), 200),
        'heading': text(raw.get('heading'), 200),
        'paragraphs': [text(x, 1200) for x in (raw.get('paragraphs') or [])
                       if text(x, 1200)][:NOTIFY_MAX_PARAGRAPHS],
        'info_rows': [[text(r[0], 60), text(r[1], 300)] for r in (raw.get('info_rows') or [])
                      if isinstance(r, (list, tuple)) and len(r) == 2 and text(r[0], 60)][:NOTIFY_MAX_ROWS],
        'footer_note': text(raw.get('footer_note'), 400),
        'reply_to': text(raw.get('reply_to'), 200),
        # Require a verified email before a record is accepted. The browser
        # sends the signed token the OTP endpoint issued; a "verified: true"
        # flag would be worth nothing, since the browser could invent it.
        'require_otp': bool(raw.get('require_otp')),
        # Attach an entry pass (a QR) to the receipt, so the guest arrives with
        # their invitation already in their inbox.
        'entry_pass': bool(raw.get('entry_pass')),
        # One record per person. Which column identifies them, so a second
        # submission is refused rather than quietly becoming a second seat.
        'unique_column': text(raw.get('unique_column'), 60),
        # A second person named on the record (a plus one) is told they are
        # registered. They are NOT asked to verify, so this address is
        # whatever the first person typed.
        'guest_email_column': text(raw.get('guest_email_column'), 60),
        'guest_name_column': text(raw.get('guest_name_column'), 60),
        # A hard seat limit. 0 (the default) means no limit, so every store
        # that does not ask for one behaves exactly as before. A plus one
        # takes a seat, so the count is records + named guests.
        'capacity': max(0, int(raw.get('capacity') or 0)),
        # The hall's advertised size, which can be larger than the seats we
        # actually sell: BRICS shows "out of 250" while booking stops at 210,
        # keeping a reserve for guests who arrive without registering. 0 means
        # "say nothing about a total", which is how every other store behaves.
        # It is a LABEL only - nothing is ever counted against it.
        'capacity_display': max(0, int(raw.get('capacity_display') or 0)),
        # The seat count at which the public count starts being published.
        # Below it the endpoint reports that the number is not being shown,
        # so the page cannot leak how quiet an event is.
        'capacity_notice': max(0, int(raw.get('capacity_notice') or 0)),
        # Keep taking bookings past the cap as a waiting list instead of
        # refusing them. Off by default, so every other store still closes
        # its form when it is full.
        'waitlist': bool(raw.get('waitlist')),
        'guest_heading': text(raw.get('guest_heading'), 200),
        'guest_paragraphs': [text(x, 1200) for x in (raw.get('guest_paragraphs') or [])
                             if text(x, 1200)][:NOTIFY_MAX_PARAGRAPHS],
    }
    if out['reply_to'] and not _EMAIL.match(out['reply_to']):
        out['reply_to'] = ''
    return out


def _seats_taken(store, cfg=None):
    """Seats used: one per record, plus one for each named plus one.

    The door counts a plus one as a seat because they occupy a chair, so the
    website has to count the same way or the two will disagree about a full
    room.
    """
    cfg = cfg if cfg is not None else (store.notify or {})
    gname = cfg.get('guest_name_column') or ''
    total = 0
    for d in store.records.values_list('data', flat=True):
        d = d or {}
        # A waiting list entry is a record but NOT a seat. Counting them would
        # push the total past the cap for ever, so the page would report
        # nothing left however many people cancelled, and every later booking
        # would be waitlisted even if the hall emptied.
        if d.get('waitlisted'):
            continue
        total += 1
        if gname and str(d.get(gname) or '').strip():
            total += 1
    return total


def _fill(template, record, name):
    """`{name}` and `{column_key}` in the store's wording, from this record.

    Every substituted value is HTML-escaped: the record came from a public
    form, and the mail is HTML. An unknown placeholder is left as written
    rather than raising, so a typo in the wording cannot lose a receipt.
    """
    from html import escape

    def sub(m):
        k = m.group(1)
        if k == 'name':
            return escape(name)
        v = record.get(k)
        if v is None or isinstance(v, (dict, list)):
            return m.group(0)
        return escape(str(v))
    return re.sub(r'\{([a-zA-Z][a-zA-Z0-9_]*)\}', sub, template)


def _send_receipt(store, rec):
    """Mail the person who submitted, in the house format. True if one went.

    Never raises: the record is already saved, and a mail problem must not turn
    a successful submission into an error on somebody's screen.

    One receipt per address per store. A public form that mails whatever
    address it is given is a way to make this server send mail to a stranger;
    sending once per address keeps a repeated submission from becoming that.
    """
    try:
        cfg = store.notify or {}
        if not cfg.get('enabled'):
            return False
        col = cfg.get('email_column') or ''
        to = str((rec.data or {}).get(col) or '').strip()
        if not to or not _EMAIL.match(to):
            return False
        earlier = (DataRecord.objects.filter(store=store, **{f'data__{col}__iexact': to})
                   .exclude(pk=rec.pk).exists())
        if earlier:
            return False

        from html import escape
        from config.email_utils import render_email, send_email
        name = str((rec.data or {}).get(cfg.get('name_column') or '') or '').strip()
        fill = lambda t: _fill(t, rec.data or {}, name)
        html, text = render_email(
            heading=fill(escape(cfg.get('heading') or 'We have received your submission')),
            paragraphs=[fill(escape(x)) for x in (cfg.get('paragraphs') or [])],
            info_rows=[(escape(a), fill(escape(b))) for a, b in (cfg.get('info_rows') or [])] or None,
            footer_note=fill(escape(cfg.get('footer_note') or '')) or None,
            preheader=fill(escape(cfg.get('heading') or '')) or None,
        )
        # A subject is a header: a line break in it, from a name typed into a
        # public form, would let somebody add headers of their own.
        subject = ' '.join(_fill_plain(cfg.get('subject') or store.name,
                                       rec.data or {}, name).split())[:200]

        # The entry pass travels with the confirmation: one mail to keep, and
        # nothing to fetch later from a link that may have expired.
        attach = None
        if cfg.get('entry_pass'):
            try:
                from .rsvp_pass import make_pass, pass_png
                attach = [('entry-pass.png', pass_png(make_pass(rec), box=8), 'png')]
            except Exception as exc:  # noqa: BLE001 - a receipt still beats nothing
                logger.warning('entry pass render failed for record %s: %s', rec.pk, exc)

        return bool(send_email(to, subject, html, text_body=text,
                               attachments=attach,
                               from_email=('"Tiesverse Events" <noreply-events@mail.tiesverse.com>'
                                           if cfg.get('entry_pass') else None),
                               reply_to=cfg.get('reply_to') or None))
    except Exception as exc:  # noqa: BLE001 - the write already succeeded
        logger.warning('data api receipt failed for store %s: %s', store.pk, exc)
        return False


def _send_guest_note(store, rec):
    """Tell a named plus one that they are registered. True if one went.

    This address was typed by somebody else and never verified, so it is held
    to the same one-mail-per-address rule as the receipt: a form that mails
    whoever it is given, repeatedly, is a way to aim this server at a stranger.
    """
    try:
        cfg = store.notify or {}
        col = cfg.get('guest_email_column') or ''
        if not col or not cfg.get('guest_heading'):
            return False
        to = str((rec.data or {}).get(col) or '').strip()
        if not to or not _EMAIL.match(to):
            return False
        if (DataRecord.objects.filter(store=store, **{f'data__{col}__iexact': to})
                .exclude(pk=rec.pk).exists()):
            return False

        from html import escape
        from config.email_utils import render_email, send_email
        name = str((rec.data or {}).get(cfg.get('guest_name_column') or '') or '').strip()
        fill = lambda t: _fill(t, rec.data or {}, name)
        html, text = render_email(
            heading=fill(escape(cfg['guest_heading'])),
            paragraphs=[fill(escape(x)) for x in (cfg.get('guest_paragraphs') or [])],
            info_rows=[(escape(a), fill(escape(b))) for a, b in (cfg.get('info_rows') or [])] or None,
            footer_note=fill(escape(cfg.get('footer_note') or '')) or None,
        )
        subject = ' '.join(_fill_plain(cfg['guest_heading'], rec.data or {}, name).split())[:200]
        return bool(send_email(to, subject, html, text_body=text,
                               reply_to=cfg.get('reply_to') or None))
    except Exception as exc:  # noqa: BLE001 - the write already succeeded
        logger.warning('data api guest note failed for store %s: %s', store.pk, exc)
        return False


def _fill_plain(template, record, name):
    """As _fill, but for a subject line: plain text, so nothing is escaped."""
    def sub(m):
        k = m.group(1)
        if k == 'name':
            return name
        v = record.get(k)
        return m.group(0) if v is None or isinstance(v, (dict, list)) else str(v)
    return re.sub(r'\{([a-zA-Z][a-zA-Z0-9_]*)\}', sub, template)


def sign_upload(store_id, name, ttl=UPLOAD_URL_TTL):
    """A short-lived token for one file. Carries its own expiry, so a link that
    leaks stops working on its own rather than living forever."""
    return signing.dumps({'s': int(store_id), 'n': str(name)}, salt=UPLOAD_SALT)


def _upload_token_ok(token, store_id, name):
    try:
        payload = signing.loads(token, salt=UPLOAD_SALT, max_age=UPLOAD_URL_TTL)
    except signing.SignatureExpired:
        return False, 'This file link has expired. Reload the page to get a fresh one.'
    except signing.BadSignature:
        return False, 'Invalid file link.'
    if int(payload.get('s', -1)) != int(store_id) or str(payload.get('n')) != str(name):
        return False, 'Invalid file link.'
    return True, None


_CTYPES = {
    'webp': 'image/webp', 'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
    'gif': 'image/gif', 'pdf': 'application/pdf', 'txt': 'text/plain', 'csv': 'text/csv',
}


@api_view(['GET'])
@permission_classes([AllowAny])
def data_capacity(request, slug):
    """How many seats are left. Public, and deliberately says very little.

    Below the notice threshold it reports show=False and no numbers at all, so
    a quiet event cannot be read off the website. At or above it, the page is
    told how many seats remain and nothing else: never who registered, never
    how many records exist.
    """
    store = _get_store(slug)
    if store is None:
        return _err('Data store not found.', 404)

    # A concluded event closes at the store boundary, not only in its page.
    # Report that state explicitly so cached or alternate clients cannot keep
    # presenting a registration form after writes have been disabled.
    if not store.is_active:
        res = Response({'show': False, 'full': True, 'closed': True})
        res['Cache-Control'] = 'public, max-age=30'
        return res

    cfg = store.notify or {}
    cap = int(cfg.get('capacity') or 0)
    if not cap:
        return Response({'show': False, 'full': False})

    taken = _seats_taken(store, cfg)
    # Seats left is always counted against the REAL cap, never the advertised
    # one: the number has to reach zero at the same moment the form closes, or
    # the page would still be offering seats nobody can book.
    left = max(0, cap - taken)
    notice = int(cfg.get('capacity_notice') or 0)
    show = bool(notice and taken >= notice)
    # 'full' alone cannot tell a page whether it may still take a booking: a
    # full hall that keeps a waiting list and one that has closed look
    # identical from here. 'closed' says which, so the page can stop offering
    # a form the server would only refuse.
    out = {'show': show, 'full': left <= 0,
           'closed': bool(left <= 0 and not cfg.get('waitlist'))}
    if show or left <= 0:
        out['left'] = left
        # The advertised total, for "N seats left out of 250". Omitted when
        # unset, so pages that never asked for one are unaffected.
        display = int(cfg.get('capacity_display') or 0)
        if display:
            out['of'] = display
    res = Response(out)
    # A short cache: the number moves slowly and the endpoint is public, so
    # this keeps a burst of page loads off the database.
    res['Cache-Control'] = 'public, max-age=30'
    return res


@api_view(['POST'])
@permission_classes([AllowAny])
@parser_classes([JSONParser, FormParser])
def data_sequence(request, slug):
    """Hand out the next number in a named sequence, atomically.

    A registration number must never be issued twice. Computing it as
    "count + 1" races: two submissions arriving together read the same count and
    both take the same number. This does the increment inside the database so
    each caller provably gets a distinct value.

    POST {"name": "DEL"}                -> {"name": "DEL", "value": 41}
    POST {"name": "DEL", "release": 41} -> hands 41 back if still the highest
    """
    store = _get_store(slug)
    if store is None:
        return HttpResponseNotFound('{"error": "Data store not found."}')
    key, err = _auth_key(request, store, DataApiKey.SCOPE_ADMIN)
    if err:
        return err

    name = str(request.data.get('name') or 'default').strip()[:40]
    if not re.match(r'^[a-zA-Z0-9_-]+$', name):
        return _err('Sequence name must be letters, digits, _ or -.', 400)

    # Handing a number back. A caller that drew one and then failed to write its
    # record would otherwise burn it, leaving the counter ahead of the real
    # count. Only the highest number can be returned: if anyone has drawn since,
    # that number is spent and rolling back would issue a duplicate.
    release = request.data.get('release')
    if release is not None:
        try:
            release = int(release)
        except (TypeError, ValueError):
            return _err('release must be a number.', 400)
        with transaction.atomic(using=DataSequence.objects.db):
            with connections[DataSequence.objects.db].cursor() as cur:
                cur.execute(
                    'UPDATE data_sequences SET value = value - 1 '
                    'WHERE store_id = %s AND name = %s AND value = %s RETURNING value',
                    [store.id, name, release],
                )
                row = cur.fetchone()
        # No row means someone drew after this caller did; nothing to undo.
        return Response({'name': name, 'released': bool(row),
                         'value': row[0] if row else None})

    # Increment and read back in ONE statement. Splitting them lets a concurrent
    # writer bump the value in between, handing two callers the same number —
    # which is the exact failure this endpoint exists to prevent. SQLite backs
    # this store and select_for_update is a no-op there, so the RETURNING clause
    # is what makes it safe.
    DataSequence.objects.get_or_create(store=store, name=name, defaults={'value': 0})
    conn = connections[DataSequence.objects.db]
    with transaction.atomic(using=DataSequence.objects.db):
        with conn.cursor() as cur:
            cur.execute(
                'UPDATE data_sequences SET value = value + 1 '
                'WHERE store_id = %s AND name = %s RETURNING value',
                [store.id, name],
            )
            row = cur.fetchone()
    if not row:
        return _err('Could not draw a number.', 500)
    value = row[0]

    DataApiKey.objects.filter(pk=key.id).update(last_used_at=timezone.now())
    return Response({'name': name, 'value': value})


@api_view(['GET', 'PATCH'])
@permission_classes([AllowAny])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def data_record_detail(request, slug, pk):
    """One record: GET with a read key, PATCH with an admin key.

    An approval workflow has to change a record after it was submitted — mark it
    approved, attach a decision, store an issued pass. Submit keys only create
    and read keys only read, so without this the whole review step has nowhere
    to write.
    """
    store = _get_store(slug)
    if store is None:
        return HttpResponseNotFound('{"error": "Data store not found."}')

    scope = DataApiKey.SCOPE_ADMIN if request.method == 'PATCH' else DataApiKey.SCOPE_READ
    key, err = _auth_key(request, store, scope)
    if err:
        return err

    rec = DataRecord.objects.filter(store=store, pk=pk).first()
    if rec is None:
        return HttpResponseNotFound('{"error": "Record not found."}')

    if request.method == 'GET':
        DataApiKey.objects.filter(pk=key.id).update(last_used_at=timezone.now())
        return Response({'id': rec.id, 'data': _sign_record_files(store, rec.data),
                         'created_at': rec.created_at.isoformat()})

    patch, ferr = _collect(request, store)
    if ferr:
        return ferr
    merged = {**(rec.data or {}), **patch}
    # Validate the merged record, not the patch: a partial update must not trip
    # "required" on fields it simply isn't touching.
    errors = _validate(store.columns or [], merged)
    if errors:
        return _err('Validation failed.', 422, fields=errors)

    rec.data = merged
    rec.save(update_fields=['data'])
    DataApiKey.objects.filter(pk=key.id).update(last_used_at=timezone.now())
    return Response({'ok': True, 'id': rec.id, 'data': _sign_record_files(store, rec.data)})


@api_view(['GET'])
@permission_classes([AllowAny])
def data_upload(request, store_id, name):
    """Serve an uploaded file.

    Uploads used to be served to anyone who had the URL. Submissions can be ID
    photos or documents, so a guessed or forwarded link exposed them for good.
    Three ways in now, each proving the caller is entitled to this store:
      - ?t=<signed token>, which the admin panel mints per view and which expires
      - a valid read key for the store (X-Api-Key), as the read API already needs
      - a signed-in advisory user, who can already read every record
    """
    store = DataStore.objects.filter(pk=store_id).first()
    if store is None:
        return HttpResponseNotFound('Not found')

    token = (request.GET.get('t') or '').strip()
    allowed, why = False, 'This file is not public.'
    if token:
        allowed, why = _upload_token_ok(token, store_id, name)
    elif (request.headers.get('X-Api-Key') or '').strip():
        _key, err = _auth_key(request, store, DataApiKey.SCOPE_READ)
        allowed = err is None
        if err is not None:
            why = 'A read key is required to fetch this file.'
    elif getattr(request, 'user', None) and request.user.is_authenticated and _is_advisory(request.user):
        allowed = True
    if not allowed:
        return _err(why, 403)

    from career_app.providers import R2Storage
    try:
        data = R2Storage().get_object(f'{R2_PREFIX}/{store_id}/{name}')
    except Exception:  # noqa: BLE001
        return HttpResponseNotFound('Not found')
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    resp = HttpResponse(data, content_type=_CTYPES.get(ext, 'application/octet-stream'))
    # private: a signed link is per-viewer, so a shared cache must not keep it.
    resp['Cache-Control'] = 'private, max-age=300'
    resp['X-Content-Type-Options'] = 'nosniff'
    if ext not in ('webp', 'png', 'jpg', 'jpeg', 'gif', 'pdf'):
        resp['Content-Disposition'] = f'attachment; filename="{name}"'
    return resp


# ── write internals ──────────────────────────────────────────────────────
def _collect(request, store):
    """Build the record dict; upload any files to R2. Returns (data, err)."""
    import json
    raw = request.data.get('data')
    if isinstance(raw, str):
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            return None, _err('data must be valid JSON.', 400)
    elif isinstance(raw, dict):
        data = dict(raw)
    else:
        # Fall back to top-level fields (minus reserved) for simple form posts.
        data = {k: v for k, v in request.data.items() if k not in ('data', HONEYPOT_FIELD)}
    if not isinstance(data, dict):
        return None, _err('data must be an object of column -> value.', 400)
    if len(data) > MAX_KEYS:
        return None, _err(f'Too many fields (max {MAX_KEYS}).', 400)

    # Only accept defined columns (drop unknown keys); cap string sizes.
    defined = {str(c.get('key')) for c in (store.columns or []) if c.get('key')}
    if defined:
        data = {k: v for k, v in data.items() if str(k) in defined}
    # Refuse an oversized value rather than trimming it. Silently truncating a
    # field that holds structured text (a JSON payload, a long answer) stores
    # something corrupt and unparseable, and the writer is never told.
    types = {str(c.get('key')): (c.get('type') or 'text') for c in (store.columns or []) if c.get('key')}
    for k, v in list(data.items()):
        if not isinstance(v, str):
            continue
        limit = MAX_LONGTEXT_LEN if types.get(str(k)) == 'longtext' else MAX_VALUE_LEN
        if len(v) > limit:
            return None, _err(
                f'{k}: value too long ({len(v)} characters, max {limit}).', 413)

    files = getattr(request, 'FILES', None)
    if files:
        from career_app.providers import R2Storage
        import secrets
        base = request.build_absolute_uri('/')[:-1]
        spec_by_key = {str(c.get('key')): c for c in (store.columns or []) if c.get('key')}
        for col in files.keys():
            if defined and str(col) not in defined:
                continue  # ignore files for undefined columns
            spec = spec_by_key.get(str(col), {})
            uploaded = files.getlist(col) if hasattr(files, 'getlist') else [files[col]]
            if not spec.get('multiple') and len(uploaded) > 1:
                return None, _err(f'{col}: only one file is allowed here.', 400)
            if len(uploaded) > MAX_FILES_PER_COLUMN:
                return None, _err(f'{col}: at most {MAX_FILES_PER_COLUMN} files.', 400)

            saved = []
            for f in uploaded:
                bad = _check_file(spec, f, col)
                if bad:
                    return None, bad
                payload, ctype, ext = _maybe_webp(f, spec)
                safe = f'{secrets.token_hex(16)}.{ext}'
                # Size is taken BEFORE the upload: `payload` may be the file
                # object itself (streamed straight to R2), which has no len(),
                # and after boto3 has read it the position is at the end.
                size = len(payload) if isinstance(payload, (bytes, bytearray))                     else (getattr(f, 'size', 0) or 0)
                try:
                    R2Storage().put_object(f'{R2_PREFIX}/{store.id}/{safe}', payload, ctype)
                except Exception as e:  # noqa: BLE001
                    return None, _err(f'File upload failed: {e}', 502)
                saved.append({
                    'name': getattr(f, 'name', safe), 'size': size,
                    'content_type': ctype, 'stored': safe,
                    # Unsigned; the reader mints a signed link when it serves this.
                    # trailing slash matters: the route has one, and a 301 can
                    # drop the ?t= signature on the way through.
                    'url': f'{base}/api/data/v1/uploads/{store.id}/{safe}/',
                })
            if saved:
                data[str(col)] = saved if spec.get('multiple') else saved[0]
    return data, None


def _col_max_bytes(spec):
    try:
        mb = float(spec.get('max_mb') or 0)
    except (TypeError, ValueError):
        mb = 0
    limit = int(mb * 1024 * 1024) if mb > 0 else MAX_FILE_BYTES
    return min(limit, MAX_FILE_BYTES)   # a column may tighten, never loosen


def _check_file(spec, f, col):
    """Enforce this column's kind and size rules. Returns an error Response or None."""
    limit = _col_max_bytes(spec)
    if getattr(f, 'size', 0) > limit:
        return _err(f'{col}: file too large (max {round(limit / (1024 * 1024), 1)} MB).', 413)

    kinds = [k for k in (spec.get('kinds') or []) if k in FILE_KINDS]
    if not kinds:
        return None                      # no restriction set = accept anything
    ctype = (getattr(f, 'content_type', '') or '').lower().split(';')[0]
    name = (getattr(f, 'name', '') or '').lower()
    ext = name.rsplit('.', 1)[-1] if '.' in name else ''
    for k in kinds:
        spec_k = FILE_KINDS[k]
        if ctype in spec_k['mimes'] or ext in spec_k['exts']:
            return None
    allowed = ', '.join(FILE_KINDS[k]['label'] for k in kinds)
    return _err(f'{col}: this file type is not allowed (accepted: {allowed}).', 415)


def _maybe_webp(f, spec=None):
    """Images become webp; oversized ones are downscaled first.

    A phone photo or print poster can be several thousand pixels wide, which
    costs storage and download time for a thumbnail nobody views at that size.
    `max_px` caps the long edge, preserving aspect ratio.
    """
    spec = spec or {}
    ctype = (getattr(f, 'content_type', '') or '').lower().split(';')[0]
    if ctype in ('image/png', 'image/jpeg', 'image/jpg', 'image/webp'):
        try:
            max_px = int(spec.get('max_px') or 0)
        except (TypeError, ValueError):
            max_px = 0
        if max_px > 0:
            try:
                from io import BytesIO
                from PIL import Image
                f.seek(0)
                img = Image.open(f)
                img.load()
                if max(img.size) > max_px:
                    img.thumbnail((max_px, max_px), Image.LANCZOS)
                buf = BytesIO()
                img.convert('RGB').save(buf, format='WEBP', quality=82, method=4)
                return buf.getvalue(), 'image/webp', 'webp'
            except Exception:  # noqa: BLE001 — fall through to the plain path
                f.seek(0)
        try:
            from tiesverse_app.media_views import to_webp
            f.seek(0)
            return to_webp(f).read(), 'image/webp', 'webp'
        except Exception:  # noqa: BLE001
            f.seek(0)
    ext = (getattr(f, 'name', 'file').rsplit('.', 1)[-1] or 'bin')[:8].lower()
    f.seek(0)
    # Non-images are stored byte-for-byte, so the file object is returned
    # rather than its contents: put_object streams it to R2. A form column can
    # accept several files, and reading each one whole would put all of them
    # on the heap at once.
    return f, ctype or 'application/octet-stream', ext


def _validate(columns, data):
    """Validate data against typed columns. Returns {column: message} of errors."""
    errors = {}
    for col in columns:
        key = str(col.get('key') or '').strip()
        if not key:
            continue
        val = data.get(key)
        empty = val in (None, '', []) or (isinstance(val, list) and not val)
        if col.get('required') and empty:
            errors[key] = 'This field is required.'
            continue
        if empty:
            continue
        t = col.get('type') or 'text'
        if t == 'number' and not _is_number(val):
            errors[key] = 'Must be a number.'
        elif t == 'boolean' and not isinstance(val, bool) and str(val).lower() not in ('true', 'false', '1', '0'):
            errors[key] = 'Must be true or false.'
        elif t == 'email' and not _EMAIL.match(str(val)):
            errors[key] = 'Must be a valid email.'
        elif t == 'url' and not str(val).startswith(('http://', 'https://')):
            errors[key] = 'Must be a URL.'
        elif t in ('date', 'datetime'):
            try:
                datetime.datetime.fromisoformat(str(val).replace('Z', '+00:00'))
            except ValueError:
                errors[key] = 'Must be an ISO date.'
    return errors


def _is_number(v):
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def _paginate(store, request):
    try:
        page = max(1, int(request.GET.get('page', 1)))
        page_size = min(200, max(1, int(request.GET.get('page_size', 50))))
    except (TypeError, ValueError):
        page, page_size = 1, 50
    qs = DataRecord.objects.filter(store=store).order_by('-created_at')

    # Filter on stored values: ?where.status=approved&where.email=a@b.com. Without
    # this a caller looking for one record has to page through the whole store.
    for param, raw in request.GET.items():
        if not param.startswith('where.'):
            continue
        field = param[6:].strip()
        if not field or not re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', field):
            continue
        qs = qs.filter(**{f'data__{field}': raw})

    # ?q= searches across the record as free text, for a name/email box.
    needle = (request.GET.get('q') or '').strip()
    if needle:
        qs = qs.filter(data__icontains=needle)

    total = qs.count()
    rows = qs[(page - 1) * page_size: page * page_size]
    return {'count': total, 'page': page, 'page_size': page_size,
            'results': [{'id': r.id, 'data': _sign_record_files(store, r.data),
                         'created_at': r.created_at.isoformat()} for r in rows]}


def _sign_record_files(store, data):
    """Attach a fresh signed link to every stored file in a record.

    Records hold the bare URL; the signature is added at read time so links are
    always short-lived and never sit in the database waiting to be leaked.
    """
    if not isinstance(data, dict):
        return data

    def sign_one(v):
        if isinstance(v, dict) and v.get('stored'):
            token = sign_upload(store.id, v['stored'])
            return {**v, 'url': f"{v.get('url', '')}?t={token}"}
        return v

    out = {}
    for k, v in data.items():
        if isinstance(v, list):
            out[k] = [sign_one(x) for x in v]
        else:
            out[k] = sign_one(v)
    return out


# ── Advisory-only management (staff, JWT) ────────────────────────────────
def _is_advisory(user):
    if getattr(user, 'is_superuser', False):
        return True
    m = access.get_member_for_user(user)
    if m and (m.portal_role or '') == 'advisory':
        return True
    return user.groups.filter(name='Advisory').exists()


def _store_dict(s, with_counts=True):
    d = {'id': s.id, 'name': s.name, 'slug': s.slug, 'description': s.description,
         'columns': s.columns or [], 'notify': s.notify or {},
         'is_active': s.is_active, 'created_at': s.created_at.isoformat()}
    if with_counts:
        d['records'] = s.records.count()
        d['keys'] = s.api_keys.count()
    return d


def _key_dict(k):
    return {'id': k.id, 'label': k.label, 'scope': k.scope, 'key_id': k.key_id,
            'allowed_origins': k.allowed_origins or [], 'single_use': k.single_use,
            'expires_at': k.expires_at.isoformat() if k.expires_at else None,
            'status': k.status, 'records_count': k.records_count,
            'last_used_at': k.last_used_at.isoformat() if k.last_used_at else None,
            'created_at': k.created_at.isoformat()}


def _clean_columns(raw):
    out = []
    for c in (raw or []):
        key = str(c.get('key') or '').strip()
        if not key or not re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', key):
            continue
        col = {'key': key, 'label': (c.get('label') or key)[:120],
               'type': c.get('type') if c.get('type') in COLUMN_TYPES else 'text',
               'required': bool(c.get('required'))}
        # File rules only mean anything on a file column, so they are not carried
        # on the others — a type change back to text leaves nothing stale behind.
        if col['type'] == 'file':
            kinds = [k for k in (c.get('kinds') or []) if k in FILE_KINDS]
            if kinds:
                col['kinds'] = kinds
            try:
                mb = float(c.get('max_mb') or 0)
            except (TypeError, ValueError):
                mb = 0
            if mb > 0:
                col['max_mb'] = round(min(mb, MAX_FILE_BYTES / (1024 * 1024)), 2)
            try:
                px = int(c.get('max_px') or 0)
            except (TypeError, ValueError):
                px = 0
            if px > 0:
                col['max_px'] = max(64, min(px, 8000))
            if c.get('multiple'):
                col['multiple'] = True
        out.append(col)
    return out


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def data_stores(request):
    if not _is_advisory(request.user):
        return _err('Only Advisory can manage data stores.', 403)
    if request.method == 'GET':
        return Response({'stores': [_store_dict(s) for s in DataStore.objects.all()]})
    d = request.data
    if not (d.get('name') or '').strip():
        return _err('A name is required.', 400)
    store = DataStore.objects.create(
        name=d['name'].strip()[:200], description=(d.get('description') or '')[:2000],
        columns=_clean_columns(d.get('columns')),
        notify=_clean_notify(d.get('notify')),
        created_by_user=request.user if request.user.is_authenticated else None,
    )
    return Response(_store_dict(store), status=201)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def data_store_detail(request, pk):
    if not _is_advisory(request.user):
        return _err('Only Advisory can manage data stores.', 403)
    store = _get_store(pk)
    if store is None:
        return HttpResponseNotFound('{"error": "Data store not found."}')
    if request.method == 'GET':
        return Response(_store_dict(store))
    if request.method == 'PATCH':
        d = request.data
        if 'name' in d and d['name'].strip():
            store.name = d['name'].strip()[:200]
        if 'description' in d:
            store.description = (d['description'] or '')[:2000]
        if 'columns' in d:
            store.columns = _clean_columns(d['columns'])
        if 'notify' in d:
            store.notify = _clean_notify(d['notify'])
        if 'is_active' in d:
            store.is_active = bool(d['is_active'])
        store.save()
        return Response(_store_dict(store))
    # DELETE requires the account password.
    if not request.user.check_password(request.data.get('password') or ''):
        return _err('Incorrect password.', 403)
    store.delete()
    return Response({'ok': True, 'deleted': True})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def data_store_records(request, pk):
    if not _is_advisory(request.user):
        return _err('Only Advisory can view records.', 403)
    store = _get_store(pk)
    if store is None:
        return HttpResponseNotFound('{"error": "Data store not found."}')
    return Response(_paginate(store, request))


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def data_keys(request, pk):
    if not _is_advisory(request.user):
        return _err('Only Advisory can manage keys.', 403)
    store = _get_store(pk)
    if store is None:
        return HttpResponseNotFound('{"error": "Data store not found."}')
    if request.method == 'GET':
        return Response({'keys': [_key_dict(k) for k in store.api_keys.all()]})
    d = request.data
    if d.get('scope') not in (DataApiKey.SCOPE_SUBMIT, DataApiKey.SCOPE_READ):
        return _err('scope must be "submit" or "read".', 400)
    origins = d.get('allowed_origins') or []
    if isinstance(origins, str):
        origins = [o.strip() for o in origins.split(',') if o.strip()]
    if not origins:
        return _err('Add at least one allowed domain.', 400)
    expires_at = None
    if d.get('expires_at'):
        try:
            expires_at = datetime.datetime.fromisoformat(str(d['expires_at']).replace('Z', '+00:00'))
            if timezone.is_naive(expires_at):
                expires_at = timezone.make_aware(expires_at)
        except (ValueError, TypeError):
            return _err('expires_at must be an ISO date/time.', 400)
    key, full = DataApiKey.issue(
        store, d['scope'], label=(d.get('label') or '')[:120], allowed_origins=origins,
        expires_at=expires_at, single_use=bool(d.get('single_use')),
        created_by_user=request.user if request.user.is_authenticated else None,
    )
    out = _key_dict(key)
    out['secret'] = full
    return Response(out, status=201)


@api_view(['POST', 'DELETE'])
@permission_classes([IsAuthenticated])
def data_key_detail(request, pk, key_pk):
    if not _is_advisory(request.user):
        return _err('Only Advisory can manage keys.', 403)
    store = _get_store(pk)
    if store is None:
        return HttpResponseNotFound('{"error": "Data store not found."}')
    key = store.api_keys.filter(pk=key_pk).first()
    if key is None:
        return HttpResponseNotFound('{"error": "Key not found."}')
    if not request.user.check_password(request.data.get('password') or ''):
        return _err('Incorrect password.', 403)
    if request.method == 'DELETE':
        key.delete()
        return Response({'ok': True, 'deleted': True})
    key.revoked_at = timezone.now()
    key.save(update_fields=['revoked_at'])
    return Response(_key_dict(key))
