"""
Proxy to Cloudflare D1 for the career candidates table.
The admin panel has the same Cloudflare credentials as the career page backend.
"""
import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings

logger = logging.getLogger(__name__)


class D1Error(RuntimeError):
    pass


# The candidates table's extra columns only need to be created once. Adding them
# on every read fired 5 pointless ALTER TABLE round-trips to D1 per page load —
# the main reason the Application Tracker felt slow. Ensure them once per process.
_COLUMNS_ENSURED = False


def _query(sql, params=None):
    account_id = getattr(settings, 'CLOUDFLARE_ACCOUNT_ID', '')
    db_id = getattr(settings, 'CLOUDFLARE_D1_DATABASE_ID', '')
    token = getattr(settings, 'CLOUDFLARE_API_TOKEN', '')

    if not all([account_id, db_id, token]):
        logger.warning('Cloudflare D1 not configured in admin settings')
        return []

    endpoint = (
        f'https://api.cloudflare.com/client/v4/accounts/{account_id}'
        f'/d1/database/{db_id}/query'
    )
    req = Request(
        endpoint,
        data=json.dumps({'sql': sql, 'params': params or []}).encode(),
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
        },
        method='POST',
    )
    try:
        with urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode())
    except HTTPError as exc:
        detail = exc.read().decode(errors='replace')
        raise D1Error(f'Cloudflare D1 HTTP {exc.code}: {detail}') from exc
    except URLError as exc:
        raise D1Error(f'Cloudflare D1 unreachable: {exc.reason}') from exc

    if not payload.get('success'):
        raise D1Error(f'D1 query failed: {payload.get("errors")}')

    results = (payload.get('result') or [{}])
    first = results[0]
    if not first.get('success', True):
        raise D1Error(f'D1 statement failed: {first}')
    return first.get('results') or []


def _ensure_columns_once():
    """Create the candidates table's optional columns at most once per process."""
    global _COLUMNS_ENSURED
    if _COLUMNS_ENSURED:
        return
    _ensure_certificate_columns()
    _ensure_interview_columns()
    _ensure_remarks_table()
    _COLUMNS_ENSURED = True


def get_candidates():
    try:
        _ensure_columns_once()
        return _query(
            """SELECT id, timestamp, department, roles, first_name, last_name, email,
                      phone, city, linkedin, portfolio, why_join, answers, resume_name,
                      CASE WHEN COALESCE(resume_key, '') <> '' OR COALESCE(resume_data, '') <> ''
                           THEN '/api/career/resume/' || id || '/' ELSE '' END AS resume_link,
                      interview_status, interviewer, rating, final_decision,
                      offer_certificate_id,
                      interview_at, meeting_link, calendar_event_id, interviewer_email,
                      created_at
               FROM candidates ORDER BY id DESC"""
        )
    except D1Error as exc:
        logger.error('get_candidates failed: %s', exc)
        return None  # None signals DB error vs empty list


def get_candidate(row_id):
    """Fetch only the fields needed to guard an evaluation save."""
    try:
        value = str(row_id)
        if not value.isascii() or not value.isdecimal() or len(value) > 19:
            return {}
        candidate_id = int(value)
        if not 1 <= candidate_id <= 9223372036854775807:
            return {}
        _ensure_columns_once()
        rows = _query(
            """SELECT interviewer, interviewer_email, interview_at, calendar_event_id
               FROM candidates WHERE id=? LIMIT 1""", [candidate_id])
        return rows[0] if rows else {}
    except D1Error as exc:
        logger.error('get_candidate failed: %s', exc)
        return None


def _ensure_interview_columns():
    for col in ('interview_at TEXT', 'meeting_link TEXT',
                'calendar_event_id TEXT', 'interviewer_email TEXT'):
        try:
            _query(f"ALTER TABLE candidates ADD COLUMN {col}")
        except D1Error:
            pass


def set_interview(row_id, interview_at, meeting_link, calendar_event_id,
                  interviewer_email, interview_status, interviewer=''):
    """Persist interview scheduling details on a candidate row."""
    try:
        _ensure_interview_columns()
        _query(
            """UPDATE candidates
               SET interview_at=?, meeting_link=?, calendar_event_id=?, interviewer_email=?,
                   interview_status=?, interviewer=?, updated_at=?
               WHERE id=?""",
            [interview_at, meeting_link, calendar_event_id, interviewer_email,
             interview_status, interviewer,
             __import__('datetime').datetime.utcnow().isoformat(), int(row_id)],
        )
        return True
    except D1Error as exc:
        logger.error('set_interview %s failed: %s', row_id, exc)
        return False


def update_candidate(row_id, interview_status, interviewer, interviewer_email,
                     interview_at, rating, final_decision):
    try:
        _query(
            """UPDATE candidates
               SET interview_status=?,
                   interviewer=CASE WHEN COALESCE(calendar_event_id, '')='' THEN ? ELSE interviewer END,
                   interviewer_email=CASE WHEN COALESCE(calendar_event_id, '')='' THEN ? ELSE interviewer_email END,
                   interview_at=CASE WHEN COALESCE(calendar_event_id, '')='' THEN ? ELSE interview_at END,
                   rating=?, final_decision=?, updated_at=?
               WHERE id=?""",
            [interview_status, interviewer, interviewer_email, interview_at,
             int(rating), final_decision,
             __import__('datetime').datetime.utcnow().isoformat(), int(row_id)],
        )
        return True
    except D1Error as exc:
        logger.error('update_candidate %s failed: %s', row_id, exc)
        return False


def _ensure_certificate_columns():
    try:
        _query("ALTER TABLE candidates ADD COLUMN offer_certificate_id TEXT")
    except D1Error:
        pass


# ── Remarks ───────────────────────────────────────────────────────────────────
# What an interviewer or HR member has to say about a candidate, beyond the
# star rating: one row per remark, next to the candidates it belongs to (same
# D1 database, so the tracker's rows and their remarks can never disagree),
# with who wrote it and when. A remark is written once and kept; the author,
# or an admin, can edit or delete it.

REMARK_KINDS = ('interview', 'screening', 'general')
REMARK_MAX_LEN = 2000


def _ensure_remarks_table():
    try:
        _query(
            """CREATE TABLE IF NOT EXISTS candidate_remarks (
                 id INTEGER PRIMARY KEY AUTOINCREMENT,
                 candidate_id INTEGER NOT NULL,
                 author_email TEXT NOT NULL DEFAULT '',
                 author_name TEXT NOT NULL DEFAULT '',
                 kind TEXT NOT NULL DEFAULT 'interview',
                 text TEXT NOT NULL,
                 created_at TEXT NOT NULL,
                 updated_at TEXT
               )"""
        )
        _query("CREATE INDEX IF NOT EXISTS idx_candidate_remarks_candidate ON candidate_remarks(candidate_id, id)")
    except D1Error as exc:
        logger.error('candidate_remarks table could not be ensured: %s', exc)


def _now():
    return __import__('datetime').datetime.utcnow().isoformat()


def _remark_row(row):
    return {
        'id': int(row.get('id') or 0),
        'candidate_id': int(row.get('candidate_id') or 0),
        'author_email': row.get('author_email') or '',
        'author_name': row.get('author_name') or '',
        'kind': row.get('kind') or 'interview',
        'text': row.get('text') or '',
        'created_at': row.get('created_at') or '',
        'updated_at': row.get('updated_at') or '',
    }


def list_remarks(candidate_ids=None):
    """Every remark, newest first — ONE query for the whole tracker, never one
    per candidate. Returns {candidate_id: [remark, ...]}, or None on a DB error."""
    try:
        _ensure_columns_once()
        wanted = None
        if candidate_ids is not None:
            wanted = {int(i) for i in candidate_ids if str(i).strip().lstrip('-').isdigit()}
            if not wanted:
                return {}
        # D1 caps a statement at 100 bound variables, so the whole tracker
        # (hundreds of candidates) cannot use an IN (?, ?, ...) list. A few ids
        # use IN; more than that reads every remark in one query and keeps
        # the wanted ones here — still one round trip either way.
        if wanted is not None and len(wanted) <= 50:
            ids = sorted(wanted)
            rows = _query(f"SELECT * FROM candidate_remarks WHERE candidate_id IN ({','.join('?' * len(ids))}) ORDER BY id DESC", ids)
        else:
            rows = _query("SELECT * FROM candidate_remarks ORDER BY id DESC")
        out = {}
        for row in rows:
            remark = _remark_row(row)
            if wanted is not None and remark['candidate_id'] not in wanted:
                continue
            out.setdefault(remark['candidate_id'], []).append(remark)
        return out
    except D1Error as exc:
        logger.error('list_remarks failed: %s', exc)
        return None


def get_remark(remark_id):
    try:
        _ensure_columns_once()
        rows = _query("SELECT * FROM candidate_remarks WHERE id=? LIMIT 1", [int(remark_id)])
        return _remark_row(rows[0]) if rows else None
    except D1Error as exc:
        logger.error('get_remark %s failed: %s', remark_id, exc)
        return None


def add_remark(candidate_id, text, author_email='', author_name='', kind='interview'):
    """Insert and return the stored remark (with its id), or None on failure."""
    try:
        _ensure_columns_once()
        now = _now()
        rows = _query(
            """INSERT INTO candidate_remarks (candidate_id, author_email, author_name, kind, text, created_at)
               VALUES (?, ?, ?, ?, ?, ?) RETURNING *""",
            [int(candidate_id), author_email or '', author_name or '', kind, text, now],
        )
        if rows:
            return _remark_row(rows[0])
        # D1 without RETURNING support: read the newest row for this author.
        rows = _query(
            "SELECT * FROM candidate_remarks WHERE candidate_id=? AND created_at=? ORDER BY id DESC LIMIT 1",
            [int(candidate_id), now],
        )
        return _remark_row(rows[0]) if rows else None
    except D1Error as exc:
        logger.error('add_remark for candidate %s failed: %s', candidate_id, exc)
        return None


def update_remark(remark_id, text, kind=None):
    try:
        if kind:
            _query("UPDATE candidate_remarks SET text=?, kind=?, updated_at=? WHERE id=?",
                   [text, kind, _now(), int(remark_id)])
        else:
            _query("UPDATE candidate_remarks SET text=?, updated_at=? WHERE id=?", [text, _now(), int(remark_id)])
        return True
    except D1Error as exc:
        logger.error('update_remark %s failed: %s', remark_id, exc)
        return False


def delete_remark(remark_id):
    try:
        _query("DELETE FROM candidate_remarks WHERE id=?", [int(remark_id)])
        return True
    except D1Error as exc:
        logger.error('delete_remark %s failed: %s', remark_id, exc)
        return False


def set_offer_certificate_id(row_id, certificate_id):
    try:
        _ensure_certificate_columns()
        _query(
            "UPDATE candidates SET offer_certificate_id=?, updated_at=? WHERE id=?",
            [certificate_id, __import__('datetime').datetime.utcnow().isoformat(), int(row_id)],
        )
        return True
    except D1Error as exc:
        logger.error('set_offer_certificate_id %s failed: %s', row_id, exc)
        return False
