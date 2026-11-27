"""Certificate workflow APIs owned by the admin portal.

These endpoints intentionally store certificate metadata only. PDF files remain
on-demand: a record keeps the template, person, source, and certificate ID, and
the frontend asks the generator service to render a PDF only when Download is
clicked.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from datetime import datetime, timezone
from uuid import uuid4

logger = logging.getLogger(__name__)

from django.http import HttpResponse, JsonResponse, Http404
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.throttling import SimpleRateThrottle

from career_app import cloudflare_proxy
from webinar_app import turso_client


class VerifyRateThrottle(SimpleRateThrottle):
    """Rate-limit the public certificate verification by client IP (see the
    'verify' scope in settings), so the endpoint can't be hammered/enumerated."""
    scope = 'verify'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


def _slug(value: str, fallback: str = 'cert') -> str:
    cleaned = re.sub(r'[^a-z0-9]+', '-', str(value or '').lower()).strip('-')
    return (cleaned or fallback)[:28]


def _now_suffix() -> str:
    return datetime.now(timezone.utc).strftime('%y%m%d%H%M%S%f')[:16]


def _certificate_id(source_type: str, subject: str, source_ref: str) -> str:
    prefix = 'TV-WEB' if source_type == 'webinar' else 'TV-OFFER' if source_type == 'offer' else 'TV-CERT'
    return f'{prefix}-{_slug(subject)}-{_slug(source_ref, "row")}-{_now_suffix()}'.upper()


def record_certificate(cert_id, person_name, subject_title, *, source_type='hr',
                       source_ref='', person_email='', template_id='', template_name='',
                       position='', extra=None, email_status='sent'):
    """Insert one certificate into `certificate_records` so the public verify page
    can confirm it. Idempotent on certificate_id (skips duplicates). Safe no-op if
    Turso isn't configured. `position` and any `extra` go into data_json so the
    verify page can show the person's role. `email_status` defaults to 'sent';
    pass 'not_sent' when the number is minted without delivering anything.
    Returns True if written."""
    cert_id = (cert_id or '').strip()
    if not cert_id or not turso_client.is_configured():
        return False
    try:
        turso_client.setup_tables()
        data = {'certificate_id': cert_id, 'cert_id': cert_id, 'position': position or ''}
        if extra:
            data.update(extra)
        now = datetime.now(timezone.utc).isoformat()
        turso_client.execute(
            """INSERT INTO certificate_records
               (id,certificate_id,source_type,source_ref,person_name,person_email,
                subject_title,template_id,template_name,data_json,email_status,
                created_at,updated_at)
               VALUES (:id,:certificate_id,:source_type,:source_ref,:person_name,:person_email,
                       :subject_title,:template_id,:template_name,:data_json,:email_status,
                       :created_at,:updated_at)""",
            {
                'id': str(uuid4()), 'certificate_id': cert_id, 'source_type': source_type,
                'source_ref': str(source_ref or ''), 'person_name': person_name or '',
                'person_email': person_email or '', 'subject_title': subject_title or '',
                'template_id': str(template_id or ''), 'template_name': template_name or '',
                'data_json': json.dumps(data, ensure_ascii=False),
                'email_status': email_status or 'sent',
                'created_at': now, 'updated_at': now,
            },
        )
        return True
    except turso_client.TursoError as exc:
        if 'UNIQUE' in str(exc).upper():
            return False   # already recorded
        logger.warning('record_certificate failed for %s: %s', cert_id, exc)
        return False
    except Exception as exc:  # noqa: BLE001
        logger.warning('record_certificate error for %s: %s', cert_id, exc)
        return False


def update_resent_certificate(cert_id, email, template_id, person_name, position,
                              certificate_date, issued_on_date=''):
    """Refresh a delivered correction without changing its ID or audit timestamp."""
    if not cert_id or not email or not template_id or not turso_client.is_configured():
        return False
    try:
        turso_client.setup_tables()
        identity = {
            'cert_id': str(cert_id).strip(),
            'email': str(email).strip().lower(),
            'template_id': str(template_id),
        }
        rows = turso_client.execute(
            """SELECT data_json FROM certificate_records
               WHERE certificate_id=:cert_id AND LOWER(person_email)=:email
                 AND template_id=:template_id AND source_type='campaign' LIMIT 1""",
            identity,
        )
        if not rows:
            logger.warning('No matching campaign certificate to correct: %s', cert_id)
            return False
        data = _safe_json(rows[0].get('data_json'))
        if not isinstance(data, dict):
            data = {}
        data['position'] = position or ''
        data['certificate_date'] = certificate_date or ''
        if issued_on_date:
            data['issued_on_override'] = issued_on_date
        updated = turso_client.execute(
            """UPDATE certificate_records
               SET person_name=:person_name, data_json=:data_json, updated_at=:updated_at
               WHERE certificate_id=:cert_id AND LOWER(person_email)=:email
                 AND template_id=:template_id AND source_type='campaign'
               RETURNING certificate_id""",
            {**identity, 'person_name': person_name or '',
             'data_json': json.dumps(data, ensure_ascii=False),
             'updated_at': datetime.now(timezone.utc).isoformat()},
        )
        return bool(updated)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Could not update resent certificate %s: %s', cert_id, exc)
        return False


def _record_key_set(template_id: str, source_type: str) -> set[str]:
    if not turso_client.is_configured():
        return set()
    turso_client.setup_tables()
    rows = turso_client.execute(
        """SELECT source_ref FROM certificate_records
           WHERE template_id=:template_id AND source_type=:source_type""",
        {'template_id': template_id, 'source_type': source_type},
    )
    return {str(row.get('source_ref') or '') for row in rows}


def _safe_json(value):
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value or '{}')
    except (TypeError, ValueError):
        return {}


def _webinar_rows():
    if not turso_client.is_configured():
        return []
    try:
        turso_client.setup_tables()
        _ensure_turso_certificate_columns()
        return turso_client.execute('SELECT * FROM registrations ORDER BY registered_at DESC LIMIT 1000')
    except turso_client.TursoError:
        return []


def _confirmed_registration(row: dict) -> bool:
    payment_required = str(row.get('payment_required') or '0') in {'1', 'true', 'True'}
    payment_status = str(row.get('payment_status') or 'free').lower()
    return (not payment_required) or payment_status in {'paid', 'success', 'free'}


def _webinar_import_rows(template_id: str, event_key: str = '', pending_only: bool = True) -> list[dict]:
    existing = _record_key_set(template_id, 'webinar')
    rows = []
    for row in _webinar_rows():
        source_ref = str(row.get('id') or row.get('email') or '')
        row_event_key = str(row.get('event_id') or row.get('event_title') or '')
        if event_key and row_event_key != event_key and str(row.get('event_title') or '') != event_key:
            continue
        if pending_only and source_ref in existing:
            continue
        if not _confirmed_registration(row):
            continue
        name = str(row.get('name') or '').strip()
        email = str(row.get('email') or '').strip()
        event_title = str(row.get('event_title') or 'Webinar').strip()
        certificate_id = str(row.get('webinar_certificate_id') or '').strip()
        # Certificate date = when the webinar/workshop actually happened
        # (event_date), NOT when the person registered. Fall back to
        # registered_at only if an older record has no event_date, so the date
        # field is never blank on the certificate.
        event_date = str(row.get('event_date') or '').strip()
        registered_at = str(row.get('registered_at') or '').strip()
        cert_date = event_date or registered_at
        rows.append({
            'source_type': 'webinar',
            'source_ref': source_ref,
            'person_name': name,
            'person_email': email,
            'subject_title': event_title,
            'certificate_id': certificate_id,
            'data': {
                'name': name,
                'participant_name': name,
                'email': email,
                'participant_email': email,
                'event_title': event_title,
                'webinar': event_title,
                'phone': row.get('phone') or '',
                'city': row.get('city') or '',
                'date': cert_date,                 # date the webinar happened
                'event_date': event_date,          # explicit {{event_date}} placeholder
                'webinar_date': event_date,        # explicit {{webinar_date}} placeholder
                'registered_at': registered_at,    # kept for reference
                'certificate_id': certificate_id,
                'cert_id': certificate_id,
            },
            'raw': row,
        })
    return rows


def _offer_import_rows(template_id: str, pending_only: bool = True) -> list[dict]:
    existing = _record_key_set(template_id, 'offer')
    candidates = cloudflare_proxy.get_candidates() or []
    rows = []
    for candidate in candidates:
        source_ref = str(candidate.get('id') or candidate.get('row_index') or candidate.get('email') or '')
        if pending_only and source_ref in existing:
            continue
        final_decision = str(candidate.get('final_decision') or '').lower()
        interview_status = str(candidate.get('interview_status') or '').lower()
        if final_decision and final_decision not in {'accepted', 'selected', 'hired', 'offer', 'offered'}:
            if not any(word in interview_status for word in ['accepted', 'selected', 'hired', 'offer']):
                continue
        name = ' '.join(part for part in [candidate.get('first_name'), candidate.get('last_name')] if part).strip()
        if not name:
            name = str(candidate.get('name') or candidate.get('applicant_name') or 'Candidate')
        role = str(candidate.get('roles') or candidate.get('role') or candidate.get('department') or 'Offer Letter')
        certificate_id = str(candidate.get('offer_certificate_id') or '').strip()
        rows.append({
            'source_type': 'offer',
            'source_ref': source_ref,
            'person_name': name,
            'person_email': str(candidate.get('email') or ''),
            'subject_title': role,
            'certificate_id': certificate_id,
            'data': {
                'name': name,
                'candidate_name': name,
                'participant_name': name,
                'email': candidate.get('email') or '',
                'candidate_email': candidate.get('email') or '',
                'position': role,
                'role': role,
                'department': candidate.get('department') or '',
                'phone': candidate.get('phone') or '',
                'city': candidate.get('city') or '',
                'date': datetime.now(timezone.utc).date().isoformat(),
                'certificate_id': certificate_id,
                'cert_id': certificate_id,
            },
            'raw': candidate,
        })
    return rows


def _ensure_turso_certificate_columns():
    for col in ['webinar_certificate_id']:
        try:
            turso_client.execute(f'ALTER TABLE registrations ADD COLUMN {col} TEXT')
        except turso_client.TursoError:
            pass


def _mark_turso_certificate(source_ref: str, certificate_id: str):
    if not turso_client.is_configured():
        return
    try:
        _ensure_turso_certificate_columns()
        turso_client.execute(
            'UPDATE registrations SET webinar_certificate_id=:certificate_id WHERE id=:id',
            {'certificate_id': certificate_id, 'id': source_ref},
        )
    except turso_client.TursoError:
        pass


def _mark_offer_certificate(source_ref: str, certificate_id: str):
    try:
        cloudflare_proxy.set_offer_certificate_id(source_ref, certificate_id)
    except Exception:
        pass


def _serialize_record(record: dict) -> dict:
    return {
        'id': str(record.get('id') or ''),
        'certificate_id': record.get('certificate_id') or '',
        'source_type': record.get('source_type') or '',
        'source_ref': record.get('source_ref') or '',
        'person_name': record.get('person_name') or '',
        'person_email': record.get('person_email') or '',
        'subject_title': record.get('subject_title') or '',
        'template_id': record.get('template_id') or '',
        'template_name': record.get('template_name') or '',
        'data': _safe_json(record.get('data_json')),
        'email_status': record.get('email_status') or 'not_sent',
        'created_at': record.get('created_at') or '',
    }


_VERIFY_TYPE_LABEL = {
    'webinar': 'Webinar / workshop certificate',
    'offer': 'Offer letter',
    'manual': 'Certificate',
}


def _verify_date(iso_value) -> str:
    try:
        return datetime.fromisoformat(str(iso_value).replace('Z', '+00:00')).strftime('%d %b %Y')
    except (TypeError, ValueError):
        return ''


@api_view(['GET'])
# Public: read no credential at all. DRF authenticates before it checks
# permissions, so with the default JWTAuthentication an expired token in
# somebody's browser made this answer 401 even though AllowAny was set.
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([VerifyRateThrottle])
def verify_certificate(request):
    """Public fraud-detection lookup. Given an exact certificate ID, confirm it
    is genuine and return ONLY minimal info (name, title, type, issue date).
    No email/template/internal fields, and no listing — you must know the exact
    ID, so nothing can be enumerated or scraped."""
    cert_id = (request.query_params.get('id') or '').strip().upper()
    if not cert_id:
        return JsonResponse({'valid': False, 'error': 'No certificate ID provided.'}, status=400)
    if not turso_client.is_configured():
        return JsonResponse({'valid': False})
    try:
        turso_client.setup_tables()
        rows = turso_client.execute(
            """SELECT certificate_id, source_type, source_ref, person_name, subject_title,
                      template_name, created_at, data_json
               FROM certificate_records WHERE UPPER(certificate_id)=:cid LIMIT 1""",
            {'cid': cert_id},
        )
    except turso_client.TursoError:
        return JsonResponse({'valid': False})
    if not rows:
        return JsonResponse({'valid': False, 'certificate_id': cert_id})
    r = rows[0]
    source_type = r.get('source_type') or ''
    data = {}
    try:
        data = json.loads(r.get('data_json') or '{}') or {}
    except Exception:  # noqa: BLE001
        data = {}
    position = data.get('position') or ''
    # The document type: for HR certs the exact doc name (Offer Letter / Internship
    # Certificate / …) is the subject_title; other sources use their category label.
    doc_type = data.get('doc_type') or r.get('subject_title') or ''
    type_label = doc_type or _VERIFY_TYPE_LABEL.get(source_type, 'Certificate')
    # The holder's profile picture — a public Cloudinary URL stored at record time.
    photo_url = data.get('avatar_url') or ''
    # A webinar certificate says WHICH webinar: title, date, speakers and the
    # event poster, resolved from the event record. Rows the worker filed as
    # a generic 'Certificate' before the paths were unified get the same.
    event = None
    if source_type in ('webinar', 'campaign'):
        try:
            from webinar_app import certificates as _wc
            title = _wc.record_event_title(r)
            ev = _wc.find_event('', title) if title else None
            if ev is None and not title and source_type == 'campaign':
                ev = _wc.find_event_by_template_name(r.get('template_name'))
                title = ev.title if ev is not None else ''
            if ev is not None or (title and source_type == 'webinar'):
                ctx = _wc.event_context('', ev.title if ev is not None else title)
                event = {'title': ctx['event_title'] or title, 'date': data.get('event_date') or ctx['event_date'] or '',
                         'type': ctx['event_type'], 'speakers': ctx['event_speaker_names'],
                         'poster_url': ctx['event_cover_url']}
                if type_label in ('', 'Certificate', 'Webinar / workshop certificate'):
                    type_label = _wc.DOC_TYPE
        except Exception:  # noqa: BLE001 — the certificate is still genuine without it
            event = None
    return JsonResponse({
        'valid': True,
        'certificate_id': r.get('certificate_id') or cert_id,
        'name': r.get('person_name') or '',
        'position': position,
        'type_label': type_label,
        'photo_url': photo_url,
        'issued_on': _verify_date(data.get('issued_on_override') or r.get('created_at')),
        'certificate_date': data.get('certificate_date') or '',
        'issuer': 'TIESVERSE',
        'event': event,
    })


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([VerifyRateThrottle])
def verify_certificate_photo(request):
    """Public: the certificate holder's profile photo, reachable ONLY with a valid
    certificate ID (via the record's source_ref → member). No listing/enumeration."""
    cert_id = (request.query_params.get('id') or '').strip().upper()
    if not cert_id or not turso_client.is_configured():
        raise Http404
    try:
        turso_client.setup_tables()
        rows = turso_client.execute(
            """SELECT source_ref, source_type FROM certificate_records
               WHERE UPPER(certificate_id)=:cid LIMIT 1""",
            {'cid': cert_id},
        )
    except turso_client.TursoError:
        raise Http404
    if not rows or (rows[0].get('source_type') or '') != 'hr':
        raise Http404
    try:
        from career_app.models import OnboardingSubmission
        from career_app.providers import R2Storage
        sub = OnboardingSubmission.objects.filter(pk=int(rows[0].get('source_ref') or 0)).first()
        if not sub or not sub.photo_key:
            raise Http404
        content = R2Storage().get_object(sub.photo_key)
        ext = sub.photo_key.rsplit('.', 1)[-1].lower() if '.' in sub.photo_key else 'jpg'
        ctype = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png',
                 'gif': 'image/gif', 'webp': 'image/webp'}.get(ext, 'image/jpeg')
        resp = HttpResponse(content, content_type=ctype)
        resp['Cache-Control'] = 'public, max-age=3600'
        return resp
    except Http404:
        raise
    except Exception:  # noqa: BLE001
        raise Http404


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def certificate_sources(request):
    template_id = request.query_params.get('template_id') or ''
    existing_webinar = _record_key_set(template_id, 'webinar') if template_id else set()
    events = {}
    for row in _webinar_rows():
        if not _confirmed_registration(row):
            continue
        event_key = str(row.get('event_id') or row.get('event_title') or '')
        source_ref = str(row.get('id') or row.get('email') or '')
        entry = events.setdefault(event_key, {
            'event_key': event_key,
            'event_id': row.get('event_id') or '',
            'event_title': row.get('event_title') or 'Webinar',
            'event_type': row.get('event_type') or 'event',
            'total': 0,
            'pending': 0,
        })
        entry['total'] += 1
        if source_ref not in existing_webinar:
            entry['pending'] += 1

    offer_rows = _offer_import_rows(template_id, pending_only=False) if template_id else []
    pending_offers = _offer_import_rows(template_id, pending_only=True) if template_id else []
    return JsonResponse({
        'webinar_events': sorted(events.values(), key=lambda item: item['event_title'].lower()),
        'offer_letters': {'total': len(offer_rows), 'pending': len(pending_offers)},
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def certificate_import_rows(request):
    template_id = request.query_params.get('template_id') or ''
    source_type = request.query_params.get('source_type') or 'webinar'
    event_key = request.query_params.get('event_key') or ''
    pending_only = request.query_params.get('pending_only', 'true').lower() != 'false'
    if source_type == 'offer':
        rows = _offer_import_rows(template_id, pending_only=pending_only)
    else:
        rows = _webinar_import_rows(template_id, event_key=event_key, pending_only=pending_only)
    return JsonResponse({'rows': rows, 'count': len(rows)})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def certificate_import_records(request):
    template_id = request.data.get('template_id') or ''
    template_name = request.data.get('template_name') or 'Certificate template'
    source_type = request.data.get('source_type') or 'webinar'
    event_key = request.data.get('event_key') or ''
    selected_refs = {str(item) for item in (request.data.get('source_refs') or [])}
    if source_type == 'offer':
        rows = _offer_import_rows(template_id, pending_only=True)
    else:
        rows = _webinar_import_rows(template_id, event_key=event_key, pending_only=True)
    if selected_refs:
        rows = [row for row in rows if str(row['source_ref']) in selected_refs]

    created = []
    skipped = 0
    turso_client.setup_tables()
    for row in rows:
        cert_id = row.get('certificate_id') or _certificate_id(source_type, row['subject_title'], row['source_ref'])
        data = dict(row.get('data') or {})
        data['certificate_id'] = cert_id
        data['cert_id'] = cert_id
        record_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        try:
            turso_client.execute(
                """INSERT INTO certificate_records
                   (id,certificate_id,source_type,source_ref,person_name,person_email,
                    subject_title,template_id,template_name,data_json,email_status,
                    created_at,updated_at)
                   VALUES (:id,:certificate_id,:source_type,:source_ref,:person_name,:person_email,
                           :subject_title,:template_id,:template_name,:data_json,'not_sent',
                           :created_at,:updated_at)""",
                {
                    'id': record_id,
                    'certificate_id': cert_id,
                    'source_type': source_type,
                    'source_ref': str(row['source_ref']),
                    'person_name': row['person_name'],
                    'person_email': row.get('person_email') or '',
                    'subject_title': row['subject_title'],
                    'template_id': template_id,
                    'template_name': template_name,
                    'data_json': json.dumps(data, ensure_ascii=False),
                    'created_at': now,
                    'updated_at': now,
                },
            )
        except turso_client.TursoError as exc:
            if 'UNIQUE' in str(exc).upper():
                skipped += 1
                continue
            raise
        if source_type == 'webinar':
            _mark_turso_certificate(str(row['source_ref']), cert_id)
        elif source_type == 'offer':
            _mark_offer_certificate(str(row['source_ref']), cert_id)
        stored = turso_client.execute(
            'SELECT * FROM certificate_records WHERE id=:id LIMIT 1',
            {'id': record_id},
        )
        if stored:
            created.append(_serialize_record(stored[0]))
    return JsonResponse({'created': created, 'created_count': len(created), 'skipped': skipped})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def certificate_records(request):
    turso_client.setup_tables()
    clauses = []
    params = {}
    source_type = request.query_params.get('source_type')
    if source_type:
        clauses.append('source_type=:source_type')
        params['source_type'] = source_type
    template_id = request.query_params.get('template_id')
    if template_id:
        clauses.append('template_id=:template_id')
        params['template_id'] = template_id
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ''
    records = turso_client.execute(
        f'SELECT * FROM certificate_records{where} ORDER BY created_at DESC LIMIT 1000',
        params,
    )
    return JsonResponse({'records': [_serialize_record(record) for record in records]})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def certificate_mark_emailed(request):
    turso_client.setup_tables()
    ids = request.data.get('record_ids') or []
    status = request.data.get('email_status') or 'sent'
    updated = 0
    now = datetime.now(timezone.utc).isoformat()
    for record_id in ids:
        rows = turso_client.execute(
            """UPDATE certificate_records
               SET email_status=:status,updated_at=:updated_at
               WHERE id=:id RETURNING id""",
            {'status': status, 'updated_at': now, 'id': str(record_id)},
        )
        updated += len(rows)
    return JsonResponse({'updated': updated})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def certificate_send_emails(request):
    """Bulk-send branded certificate notification emails (SES) for the selected
    records, then mark them emailed. Real sending only happens when
    CERT_EMAIL_ENABLED=True and SES creds are set; otherwise each is stubbed to
    the console. Returns per-record results."""
    from config.email_templates import send_template_email

    turso_client.setup_tables()
    ids = request.data.get('record_ids') or []
    selected_ids = {str(record_id) for record_id in ids}
    if not selected_ids:
        return JsonResponse({'detail': 'No certificate records selected.'}, status=400)

    all_records = turso_client.execute(
        'SELECT * FROM certificate_records ORDER BY created_at DESC LIMIT 1000'
    )
    records = [row for row in all_records if str(row.get('id')) in selected_ids]

    sent, stubbed, skipped = 0, 0, 0
    results = []
    now = datetime.now(timezone.utc).isoformat()

    for record in records:
        email = str(record.get('person_email') or '').strip()
        name = str(record.get('person_name') or 'there').strip()
        subject_title = str(record.get('subject_title') or 'Certificate').strip()
        cert_id = str(record.get('certificate_id') or '').strip()
        if not email:
            skipped += 1
            results.append({'id': record.get('id'), 'status': 'skipped', 'reason': 'no email'})
            continue

        ok = send_template_email('certificate_bulk', email, {
            'name': name,
            'subject_title': subject_title,
            'certificate_id': cert_id or '—',
        })
        if ok:
            sent += 1
        else:
            stubbed += 1

        turso_client.execute(
            """UPDATE certificate_records
               SET email_status=:status, updated_at=:updated_at
               WHERE id=:id""",
            {'status': 'sent' if ok else 'stubbed', 'updated_at': now, 'id': str(record.get('id'))},
        )
        results.append({'id': record.get('id'), 'status': 'sent' if ok else 'stubbed', 'email': email})

    return JsonResponse({
        'sent': sent, 'stubbed': stubbed, 'skipped': skipped, 'results': results,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def certificate_records_csv(request):
    turso_client.setup_tables()
    ids = request.data.get('record_ids') or []
    selected_ids = {str(record_id) for record_id in ids}
    records = [
        row for row in turso_client.execute(
            'SELECT * FROM certificate_records ORDER BY created_at DESC LIMIT 1000'
        )
        if str(row.get('id')) in selected_ids
    ]
    if not records:
        return JsonResponse({'detail': 'No certificate records selected.'}, status=400)

    record_data = [_safe_json(record.get('data_json')) for record in records]
    fieldnames = sorted({key for data in record_data for key in data.keys()})
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    for data in record_data:
        writer.writerow({key: data.get(key, '') for key in fieldnames})
    return HttpResponse(buffer.getvalue(), content_type='text/csv')


# ── Rendering through the ONE renderer ───────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def certificate_render(request):
    """Render certificates from the studio's Generate screen with the same
    renderer every send uses (accounts_app.campaign_jobs.render_certificate):
    the template's blank original with every element drawn by us, so a
    download here is the PDF a campaign or webinar send would attach.

    Body: { template_id, rows: [{variable: value}, ...], filename_var?: 'name' }
    One row answers with the PDF; several answer with a ZIP of PDFs. The
    X-Generated-Count / X-Generation-Error-Count headers match the generator's
    batch endpoint the screen used before. Nothing is recorded: this is the
    manual download path, not an issue. Capped at 500 rows per call.
    """
    import zipfile
    from accounts_app.campaign_jobs import render_certificate, template_and_original

    data = request.data or {}
    template_id = str(data.get('template_id') or '').strip()
    rows = data.get('rows') or []
    if not template_id or not isinstance(rows, list) or not rows:
        return JsonResponse({'detail': 'template_id and at least one row are required.'}, status=400)
    if len(rows) > 500:
        return JsonResponse({'detail': 'At most 500 certificates per call.'}, status=400)
    try:
        template, original = template_and_original(template_id)
    except Exception as exc:  # noqa: BLE001
        return JsonResponse({'detail': f'Template could not be loaded: {exc}'[:300]}, status=502)

    variables = template.get('variables') or []
    filename_var = str(data.get('filename_var') or '').strip().lower()
    if not filename_var:
        names = [str(v.get('name') or '').lower() for v in variables]
        filename_var = next((n for n in names if 'name' in n), names[0] if names else 'name')

    def one(row):
        values = {}
        for v in variables:
            name = str(v.get('name') or '').lower()
            raw = row.get(name)
            if raw is None:
                raw = next((val for key, val in row.items() if str(key).lower() == name), None)
            if raw is None or str(raw).strip() == '':
                raw = v.get('default_value') or ''
            values[name] = str(raw)
        cert_id = ''
        for v in variables:
            name = str(v.get('name') or '').lower()
            if 'id' in name and 'email' not in name and values.get(name):
                cert_id = values[name]
                break
        return render_certificate(template_id, values, cert_id=cert_id, template=template, original=original)

    if len(rows) == 1:
        try:
            pdf = one(rows[0] if isinstance(rows[0], dict) else {})
        except Exception as exc:  # noqa: BLE001
            return JsonResponse({'detail': f'Could not render: {exc}'[:300]}, status=502)
        resp = HttpResponse(pdf, content_type='application/pdf')
        resp['Content-Disposition'] = 'attachment; filename="certificate.pdf"'
        resp['X-Generated-Count'] = '1'
        resp['X-Generation-Error-Count'] = '0'
        return resp

    buf = io.BytesIO()
    generated = errors = 0
    used = set()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for i, row in enumerate(rows):
            try:
                pdf = one(row if isinstance(row, dict) else {})
            except Exception:  # noqa: BLE001
                errors += 1
                continue
            label = _slug(str((row or {}).get(filename_var) or ''), fallback='') or f'certificate-{i + 1}'
            name = f'{label}.pdf'
            n = 2
            while name in used:
                name = f'{label}-{n}.pdf'
                n += 1
            used.add(name)
            zf.writestr(name, pdf)
            generated += 1
    resp = HttpResponse(buf.getvalue(), content_type='application/zip')
    resp['Content-Disposition'] = 'attachment; filename="certificates.zip"'
    resp['X-Generated-Count'] = str(generated)
    resp['X-Generation-Error-Count'] = str(errors)
    return resp


# ── Import a designed PDF as a laid-out template ─────────────────────────────

def _generator_upload_pdf(pdf_bytes, filename):
    """Upload a PDF to the generator as a new template; returns its JSON."""
    from urllib.request import Request, urlopen
    from accounts_app.campaign_jobs import _gen_base
    boundary = f'----tiesverse-{uuid4().hex}'
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f'Content-Type: application/pdf\r\n\r\n'
    ).encode() + pdf_bytes + f'\r\n--{boundary}--\r\n'.encode()
    req = Request(f'{_gen_base()}/api/templates/upload', data=body,
                  headers={'Content-Type': f'multipart/form-data; boundary={boundary}'}, method='POST')
    with urlopen(req, timeout=240) as r:
        return json.loads(r.read())


def _generator_save_layout(template_id, name, elements, variables):
    from urllib.request import Request, urlopen
    from accounts_app.campaign_jobs import _gen_base
    req = Request(f'{_gen_base()}/api/templates/{template_id}/save-layout',
                  data=json.dumps({'name': name, 'text_elements': elements, 'variables': variables}).encode(),
                  headers={'Content-Type': 'application/json'}, method='POST')
    with urlopen(req, timeout=120) as r:
        return json.loads(r.read())


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def certificate_import_pdf(request):
    """Turn an uploaded design PDF (a Canva export) into a template that is
    already laid out: the placeholders typed in the design ("NAME HERE",
    "WEBINAR TITLE", "{{date}}") become fields at their exact position, font,
    size, colour and alignment, and are blanked out of the artwork.

    multipart: file (PDF), name (optional), dry_run ('1' to analyse only)
    Returns { report, template? }. With dry_run the design is analysed and
    nothing is stored; otherwise the cleaned artwork is uploaded to the
    generator and the fields saved, and `template` is the stored template.
    A flattened PDF (no text layer) imports as a plain artwork, as before.
    """
    from config.certificate_import import analyse
    from accounts_app.campaign_jobs import _load_generator_fonts

    upload = request.FILES.get('file')
    if not upload:
        return JsonResponse({'detail': 'Choose a PDF.'}, status=400)
    pdf_bytes = upload.read()
    if not pdf_bytes.startswith(b'%PDF'):
        return JsonResponse({'detail': 'That file is not a PDF.'}, status=400)
    if len(pdf_bytes) > 40 * 1024 * 1024:
        return JsonResponse({'detail': 'The PDF is over 40 MB.'}, status=400)
    name = str(request.POST.get('name') or '').strip() or re.sub(r'\.pdf$', '', upload.name or 'Template', flags=re.I)
    dry_run = str(request.POST.get('dry_run') or '').lower() in ('1', 'true', 'yes')
    # selection: JSON {line_key: variable} chosen on the review screen — the
    # designer's sample name or title, pointed at and named. Absent = auto.
    selection = None
    raw_selection = request.POST.get('selection')
    if raw_selection:
        try:
            parsed = json.loads(raw_selection)
            if isinstance(parsed, dict):
                selection = {str(k): str(v or '') for k, v in parsed.items()}
        except ValueError:
            return JsonResponse({'detail': 'selection must be JSON.'}, status=400)

    families = list(_load_generator_fonts().keys())
    # The generator lists families in their own case; the font map is lower-case.
    try:
        from urllib.request import urlopen
        from accounts_app.campaign_jobs import _gen_base
        with urlopen(f'{_gen_base()}/api/editor/fonts', timeout=30) as r:
            families = sorted({str(f.get('family') or '') for f in json.loads(r.read()) if f.get('family')})
    except Exception:  # noqa: BLE001 — the cached map is a fine fallback
        pass

    # substitutions: JSON {design family: stand-in family} chosen on the review
    # screen for a font Google Fonts does not have (a Canva-only face).
    substitutions = {}
    raw_subs = request.POST.get('substitutions')
    if raw_subs:
        try:
            parsed = json.loads(raw_subs)
            if isinstance(parsed, dict):
                substitutions = {str(k): str(v) for k, v in parsed.items() if v}
        except ValueError:
            return JsonResponse({'detail': 'substitutions must be JSON.'}, status=400)

    from config.certificate_import import _match_family
    from config.certificate_fonts import fetch_missing_fonts

    try:
        result = analyse(pdf_bytes, families, selection=selection, substitutions=substitutions)
    except ValueError as exc:
        return JsonResponse({'detail': str(exc)}, status=400)
    report = result['report']

    # Every font the design uses — not only the chosen lines' — is looked up
    # now, so the review can already say which faces are ready. Most Canva
    # fonts are Google Fonts: fetch those into the studio, plus any stand-in
    # the person picked, then read the design again with them known.
    wanted = {l['font'] for l in report.get('lines', []) if l.get('font')} | set(substitutions.values())
    unknown = sorted(f for f in wanted if not _match_family(f, families))
    fonts = fetch_missing_fonts(unknown, families) if unknown else {'fetched': {}, 'not_found': []}
    if fonts.get('fetched'):
        families = sorted(set(families) | {name for names in fonts['fetched'].values() for name in names})
    if fonts.get('fetched') or substitutions:
        result = analyse(pdf_bytes, families, selection=selection, substitutions=substitutions)
        report = result['report']
    still_missing = sorted(f for f in wanted if not _match_family(f, families) and f not in substitutions)
    report['fonts_fetched'] = fonts.get('fetched', {})
    report['fonts_not_found'] = still_missing
    report['fonts_substituted'] = {k: v for k, v in substitutions.items() if _match_family(v, families)}
    # Stand-ins the screen may offer for a face that cannot be fetched.
    report['stand_ins'] = {
        'script': ['Great Vibes', 'Alex Brush', 'Allura', 'Dancing Script', 'Parisienne', 'Sacramento'],
        'serif': ['Playfair Display', 'Cormorant Garamond', 'Libre Baskerville', 'Cinzel', 'Radley'],
        'sans': ['Montserrat', 'Poppins', 'Open Sans', 'Lato', 'Raleway'],
    }
    if dry_run:
        return JsonResponse({'report': report, 'name': name})

    # The generator is an external service that answers an occasional 500 to
    # a perfectly good request; one retry after a short pause covers that.
    import time as _time

    def _twice(call, *args):
        try:
            return call(*args)
        except Exception:  # noqa: BLE001
            _time.sleep(2)
            return call(*args)

    try:
        template = _twice(_generator_upload_pdf, result['cleaned_pdf'], (upload.name or 'template.pdf'))
        if result['elements']:
            template = _twice(_generator_save_layout, template['id'], name, result['elements'], result['variables'])
        elif name and template.get('name') != name:
            template = _twice(_generator_save_layout, template['id'], name, [], [])
    except Exception as exc:  # noqa: BLE001
        logger.error('certificate import upload failed: %s', exc)
        return JsonResponse({'detail': f'The template could not be stored: {exc}'[:300]}, status=502)
    return JsonResponse({'report': report, 'template': template, 'name': name})
