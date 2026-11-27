import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings

logger = logging.getLogger(__name__)
_schema_ready = False


class TursoError(RuntimeError):
    pass


def _get_config():
    url = getattr(settings, 'TURSO_DATABASE_URL', '').rstrip('/')
    token = getattr(settings, 'TURSO_AUTH_TOKEN', '')
    return url, token


def is_configured():
    url, token = _get_config()
    return bool(url and token)


def execute(sql, params=None):
    """Run a single SQL statement. Returns rows as list of dicts."""
    url, token = _get_config()
    if not url or not token:
        logger.warning('Turso not configured — TURSO_DATABASE_URL / TURSO_AUTH_TOKEN missing')
        return []

    stmt = {'sql': sql}
    if params:
        stmt['named_args'] = [{'name': k, 'value': {'type': 'text', 'value': str(v)}} for k, v in params.items()]

    payload = json.dumps({
        'requests': [
            {'type': 'execute', 'stmt': stmt},
            {'type': 'close'},
        ]
    }).encode()

    req = Request(
        f'{url}/v2/pipeline',
        data=payload,
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
        },
        method='POST',
    )
    try:
        with urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode())
    except HTTPError as exc:
        detail = exc.read().decode(errors='replace')
        raise TursoError(f'Turso HTTP {exc.code}: {detail}') from exc
    except URLError as exc:
        raise TursoError(f'Turso unreachable: {exc.reason}') from exc

    result = body.get('results', [{}])[0]
    if result.get('type') == 'error':
        raise TursoError(f"Turso query error: {result.get('error')}")

    rows = result.get('response', {}).get('result', {}).get('rows', [])
    cols = [c['name'] for c in result.get('response', {}).get('result', {}).get('cols', [])]
    return [dict(zip(cols, [cell.get('value') for cell in row])) for row in rows]


def setup_tables():
    """Create/migrate registrations table."""
    global _schema_ready
    if _schema_ready:
        return

    execute("""
        CREATE TABLE IF NOT EXISTS registrations (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id            TEXT,
            event_title         TEXT NOT NULL,
            event_type          TEXT DEFAULT 'event',
            event_date          TEXT,
            name                TEXT NOT NULL,
            email               TEXT NOT NULL,
            phone               TEXT,
            city                TEXT,
            registered_at       TEXT NOT NULL,
            email_sent          INTEGER DEFAULT 0,
            payment_required    INTEGER DEFAULT 0,
            amount              INTEGER DEFAULT 0,
            razorpay_order_id   TEXT,
            razorpay_payment_id TEXT,
            payment_status      TEXT DEFAULT 'free',
            coupon_code         TEXT,
            discount_amount     INTEGER DEFAULT 0,
            final_amount        INTEGER DEFAULT 0,
            coupon_redeemed     INTEGER DEFAULT 0
        )
    """)
    existing_columns = {
        row.get('name')
        for row in execute('PRAGMA table_info(registrations)')
    }

    # Add columns only when absent; this avoids one hosted request per existing
    # column every time a worker starts.
    for col, definition in [
        ('event_date',          'TEXT'),
        ('payment_required',    'INTEGER DEFAULT 0'),
        ('amount',              'INTEGER DEFAULT 0'),
        ('razorpay_order_id',   'TEXT'),
        ('razorpay_payment_id', 'TEXT'),
        ('payment_status',      "TEXT DEFAULT 'free'"),
        ('coupon_code',         'TEXT'),
        ('discount_amount',     'INTEGER DEFAULT 0'),
        ('final_amount',        'INTEGER DEFAULT 0'),
        ('coupon_redeemed',     'INTEGER DEFAULT 0'),
        ('attended',            'INTEGER DEFAULT 0'),
        ('role',                'TEXT'),
        ('organization',        'TEXT'),
        ('country',             'TEXT'),
        ('source',              'TEXT'),
        ('expectations',        'TEXT'),
        ('speaker_question',    'TEXT'),
        # Answers to questions the admin added beyond the built-in fields,
        # as a JSON object of {question label: answer}. Kept in one column
        # because the set of questions differs per webinar and changes
        # whenever somebody edits the form.
        ('custom_answers',      'TEXT'),
        # Refunds. Kept separate from payment_status so the original payment is
        # still legible after a refund: status becomes 'refunded' (or
        # 'partially_refunded') while amount/final_amount keep what was charged.
        ('refund_id',           'TEXT'),
        ('refund_amount',       'INTEGER DEFAULT 0'),   # paise, matching Razorpay
        ('refund_status',       'TEXT'),                # processed | pending | failed
        ('refunded_at',         'TEXT'),
        ('refund_notes',        'TEXT'),
        # Where the registration actually came from. `source` is what the
        # visitor says; these are what the link they clicked says, which is the
        # half you can act on when deciding where to post next time.
        ('utm_source',          'TEXT'),
        ('utm_medium',          'TEXT'),
        ('utm_campaign',        'TEXT'),
        ('utm_content',         'TEXT'),
        ('referrer',            'TEXT'),
    ]:
        if col in existing_columns:
            continue
        try:
            execute(f'ALTER TABLE registrations ADD COLUMN {col} {definition}')
        except TursoError:
            pass  # column already exists

    execute(
        'CREATE INDEX IF NOT EXISTS idx_registrations_event '
        'ON registrations(event_type, event_id)'
    )
    execute(
        'CREATE INDEX IF NOT EXISTS idx_registrations_registered_at '
        'ON registrations(registered_at DESC)'
    )
    execute("""
        CREATE TABLE IF NOT EXISTS coupons (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            code                TEXT NOT NULL UNIQUE COLLATE NOCASE,
            event_id            TEXT NOT NULL,
            event_title         TEXT NOT NULL,
            event_type          TEXT NOT NULL,
            discount_type       TEXT NOT NULL DEFAULT 'percent',
            discount_value      REAL NOT NULL,
            starts_at           TEXT,
            expires_at          TEXT,
            max_redemptions     INTEGER,
            redeemed_count      INTEGER NOT NULL DEFAULT 0,
            active              INTEGER NOT NULL DEFAULT 1,
            created_at          TEXT NOT NULL,
            updated_at          TEXT NOT NULL
        )
    """)
    # A coupon marked is_test runs a registration end to end — the mail goes,
    # the meeting link is delivered, the ticket prints — but the row is never
    # written, so a rehearsal never lands in the attendee numbers.
    try:
        coupon_columns = {
            str(row.get('name'))
            for row in (execute('PRAGMA table_info(coupons)') or [])
        }
    except TursoError:
        coupon_columns = set()
    if 'is_test' not in coupon_columns:
        try:
            execute('ALTER TABLE coupons ADD COLUMN is_test INTEGER NOT NULL DEFAULT 0')
        except TursoError:
            pass  # already added by another worker
    if 'recipient_email' not in coupon_columns:
        try:
            execute('ALTER TABLE coupons ADD COLUMN recipient_email TEXT')
        except TursoError:
            pass

    execute(
        'CREATE INDEX IF NOT EXISTS idx_coupons_target '
        'ON coupons(event_type, event_id, active)'
    )
    execute("""
        CREATE TABLE IF NOT EXISTS payment_recovery (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL,
            recipient_email TEXT NOT NULL COLLATE NOCASE,
            registration_id INTEGER NOT NULL,
            coupon_code TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'claimed',
            claimed_at TEXT NOT NULL,
            sent_at TEXT,
            error TEXT,
            UNIQUE(event_id, recipient_email)
        )
    """)
    recovery_columns = {str(row.get('name')) for row in (execute('PRAGMA table_info(payment_recovery)') or [])}
    for column, definition in (
        ('due_at', 'TEXT'), ('razorpay_order_id', 'TEXT'),
        ('attempts', 'INTEGER NOT NULL DEFAULT 0'),
        ('retry_count', 'INTEGER NOT NULL DEFAULT 0'),
    ):
        if column not in recovery_columns:
            try:
                execute(f'ALTER TABLE payment_recovery ADD COLUMN {column} {definition}')
            except TursoError:
                pass
    execute('CREATE INDEX IF NOT EXISTS idx_payment_recovery_due ON payment_recovery(status,due_at)')
    execute("""
        CREATE TABLE IF NOT EXISTS registration_payment_orders (
            order_id TEXT PRIMARY KEY,
            registration_id INTEGER NOT NULL,
            event_id TEXT NOT NULL,
            recipient_email TEXT NOT NULL COLLATE NOCASE,
            created_at TEXT NOT NULL
        )
    """)
    execute('CREATE INDEX IF NOT EXISTS idx_registration_payment_orders_registration '
            'ON registration_payment_orders(registration_id)')
    execute("""
        CREATE TABLE IF NOT EXISTS certificate_records (
            id                  TEXT PRIMARY KEY,
            certificate_id      TEXT NOT NULL UNIQUE,
            source_type         TEXT NOT NULL,
            source_ref          TEXT NOT NULL,
            person_name         TEXT NOT NULL,
            person_email        TEXT NOT NULL DEFAULT '',
            subject_title       TEXT NOT NULL,
            template_id         TEXT NOT NULL,
            template_name       TEXT NOT NULL,
            data_json           TEXT NOT NULL DEFAULT '{}',
            email_status        TEXT NOT NULL DEFAULT 'not_sent',
            created_at          TEXT NOT NULL,
            updated_at          TEXT NOT NULL,
            UNIQUE(source_type, source_ref, template_id)
        )
    """)
    execute(
        'CREATE INDEX IF NOT EXISTS idx_certificate_records_created '
        'ON certificate_records(created_at DESC)'
    )
    execute(
        'CREATE INDEX IF NOT EXISTS idx_certificate_records_template '
        'ON certificate_records(template_id, source_type)'
    )
    _schema_ready = True


def store_registration_certificate(event_title, email, cert_id):
    """Write an issued certificate number onto the person's registration row.

    The registrations table has carried a webinar_certificate_id column all
    along — the tracker reads it into the Registrations tab — but nothing ever
    wrote it, so the tab could never show who holds which number. Best-effort:
    a ledger write must never fail a send that already happened.
    """
    if not (is_configured() and event_title and email and cert_id):
        return False

    def _fold(t):
        import re as _re
        return _re.sub(r'[^a-z0-9]+', '', str(t or '').lower())

    try:
        # Exact title first; the caller may only hold the event KEY (a slug),
        # which never equals the stored title — fold both to letters+digits
        # and match that way, the same trick webinar_context uses.
        titles = [event_title]
        rows = execute('SELECT DISTINCT event_title FROM registrations', {}) or []
        want = _fold(event_title)
        for r in rows:
            t = r.get('event_title') or ''
            if t not in titles and (_fold(t) == want or _fold(t).startswith(want[:24])):
                titles.append(t)
        for t in titles:
            execute(
                """UPDATE registrations SET webinar_certificate_id = :c
                   WHERE LOWER(email) = :e AND event_title = :t
                     AND (webinar_certificate_id IS NULL OR webinar_certificate_id = '')""",
                {'c': cert_id, 'e': email.strip().lower(), 't': t},
            )
        return True
    except Exception:  # noqa: BLE001
        return False
