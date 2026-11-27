"""Webinar certificates — one set of rules for every path that issues one.

Two code paths send webinar certificates: the inline broadcast (25 recipients
or fewer, `webinar_app.views`) and the queued campaign worker
(`accounts_app.campaign_jobs`). They used to disagree on everything that
matters — the number format (TIES-WATER-3F9A2C against WEBINAR-396971), the
verify record (a webinar certificate against a generic "Certificate" carrying
the person's job role) and whether the event was recorded at all. Both now
call into here for:

  * event_context()        the facts a template can print — title, date,
                           speakers, type, poster — resolved from the event
  * certificate_number()   the number a person holds for an event (reused on a
                           re-send, minted once otherwise)
  * record_certificate()   the verify row + the registration write-back
  * warehouse()            everything issued, joined with the mail log, for the
                           Certificates page of the webinar portal
"""
import json
import logging
import re
from datetime import datetime

logger = logging.getLogger(__name__)

DOC_TYPE = 'Certificate of Participation'
SOURCE_TYPES = ('webinar', 'campaign')   # campaign: worker rows issued before the unification


def effective_template(ev):
    """The design used by automatic and manual webinar certificate sends."""
    template_id = (ev.certificate_template_id or '').strip()
    if template_id:
        return {
            'template_id': template_id,
            'template_name': (ev.certificate_template_name or '').strip() or template_id,
            'template_source': 'event',
            'template_error': '',
        }

    from career_app.cert_slots import get_slot, template_for
    try:
        template_id, _id_var, error = template_for('webinar.default')
        slot = get_slot('webinar.default') if template_id else None
    except Exception:  # noqa: BLE001
        logger.exception('Could not resolve the default webinar certificate design')
        template_id, error, slot = '', 'Default certificate configuration is unavailable.', None
    return {
        'template_id': template_id,
        'template_name': ((slot.template_name or '').strip() if slot else '') or template_id,
        'template_source': 'default' if template_id else 'none',
        'template_error': error if not template_id else '',
    }


def fold(text):
    """Letters and digits only — the one spelling every caller agrees on."""
    return re.sub(r'[^a-z0-9]+', '', str(text or '').lower())


def slug_key(title):
    """The browser's slug of a title (its event_key)."""
    return re.sub(r'^-|-$', '', re.sub(r'[^a-z0-9]+', '-', str(title or '').lower().strip()))


def same_event(a, b):
    """Two spellings of one event: equal once folded, or one a long prefix of
    the other (some callers truncate long titles)."""
    fa, fb = fold(a), fold(b)
    if not fa or not fb:
        return False
    if fa == fb:
        return True
    short, longer = (fa, fb) if len(fa) <= len(fb) else (fb, fa)
    return len(short) >= 24 and longer.startswith(short)


# ── the event ────────────────────────────────────────────────────────────────

def find_event(event_key='', event_title=''):
    """The EventRegistration behind a key (id, title, slug) or a title."""
    from tiesverse_app.models import Event, EventRegistration
    # Events live in Turso; on a box whose default database is empty the
    # plain manager finds nothing (webinar_vars does the same).
    qs = EventRegistration.objects.using('turso_db')
    for key in (event_key, event_title):
        key = str(key or '').strip()
        if not key:
            continue
        if key.isdigit():
            ev = qs.filter(id=int(key)).first()
            if ev:
                return ev
        ev = qs.filter(title__iexact=key).first()
        if ev:
            return ev
    events = list(qs.all())
    for key in (event_key, event_title):
        key = str(key or '').strip()
        if not key:
            continue
        for ev in events:
            if same_event(ev.title, key):
                return ev
    return None


def find_event_by_template_name(name):
    """The event a certificate TEMPLATE was made for, from its name — worker
    rows issued before the unification carry only that ('Water, War and Words
    — Certificate'). The name minus the word 'certificate' must be the start
    of exactly ONE event title; anything ambiguous returns None."""
    stem = fold(re.sub(r'certificate|template|webinar|workshop', ' ', str(name or ''), flags=re.I))
    if len(stem) < 12:
        return None
    ev = find_event('', name)
    if ev is not None:
        return ev
    from tiesverse_app.models import EventRegistration
    hits = [e for e in EventRegistration.objects.using('turso_db').all() if fold(e.title).startswith(stem)]
    return hits[0] if len(hits) == 1 else None


_MONTHS = {m.lower(): i for i, m in enumerate(
    ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
     'September', 'October', 'November', 'December'], 1)}


def format_event_date(raw):
    """'27 AUG 2026' / '06 Sept 2026' / '2026-08-27' → '27 August, 2026' (two-digit day, comma after the month).
    Anything unparseable comes back untouched — better the admin's own words
    than a blank."""
    s = str(raw or '').strip()
    if not s:
        return ''
    m = re.match(r'^\s*(\d{1,2})\s+([A-Za-z]+)\.?,?\s+(\d{4})', s)
    if m:
        day, mon, year = int(m.group(1)), m.group(2).lower(), int(m.group(3))
        month = next((n for name, n in _MONTHS.items() if name.startswith(mon[:3])), None)
        if month:
            try:
                return datetime(year, month, day).strftime('%d %B, %Y')
            except ValueError:
                return s
    m = re.match(r'^\s*(\d{4})-(\d{2})-(\d{2})', s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime('%d %B, %Y')
        except ValueError:
            return s
    m = re.match(r'^\s*([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})', s)   # 'August 27, 2026'
    if m:
        mon, day, year = m.group(1).lower(), int(m.group(2)), int(m.group(3))
        month = next((n for name, n in _MONTHS.items() if name.startswith(mon[:3])), None)
        if month:
            try:
                return datetime(year, month, day).strftime('%d %B, %Y')
            except ValueError:
                return s
    return s


def event_context(event_key='', event_title=''):
    """{token: value} a certificate can print for this event. Every key is
    present (empty when unknown) so a mapping never lands on a missing column.

    event_speakers is the LIST form ('A; B') — the certificate text engine
    joins it as 'A and B' / 'A, B and C' and knows the count for Speaker(s).
    """
    ctx = {
        'event_pk': '', 'event_key': slug_key(event_key or event_title),
        'event_title': str(event_title or event_key or '').strip(),
        'event_date': '', 'event_date_raw': '', 'event_time': '',
        'event_type': 'Policy Dialogue', 'event_speakers': '', 'event_speaker_names': '',
        'event_cover_url': '',
    }
    try:
        ev = find_event(event_key, event_title)
    except Exception as exc:  # noqa: BLE001 — a lookup failure must not stop a send
        logger.info('event_context: lookup failed for %r: %s', event_key or event_title, exc)
        ev = None
    if ev is None:
        return ctx
    try:
        from tiesverse_app.models import EventSpeaker
        names = [str(s.name or '').strip() for s in EventSpeaker.objects.using('turso_db').filter(event_id=ev.id).order_by('id')]
        names = [n for n in names if n]
    except Exception:  # noqa: BLE001
        names = []
    kind = str(getattr(ev, 'kind', '') or 'webinar').strip().lower()
    from webinar_app.joining_email import event_labels
    event_date, event_time, _ = event_labels(ev)
    ctx.update({
        'event_pk': str(ev.id),
        'event_key': slug_key(ev.title),
        'event_title': str(ev.title or '').strip(),
        'event_date': event_date or format_event_date(ev.date),
        'event_date_raw': str(ev.date or '').strip(),
        'event_time': event_time,
        # What the certificate calls it: a webinar is a Policy Dialogue on the
        # certificate ("For participating in the Policy Dialogue on ...").
        'event_type': 'Workshop' if kind == 'workshop' else 'Policy Dialogue',
        'event_speakers': '; '.join(names),
        'event_speaker_names': (names[0] if len(names) == 1 else
                                (', '.join(names[:-1]) + ' and ' + names[-1] if names else '')),
        'event_cover_url': str(getattr(ev, 'cover_url', '') or ''),
    })
    return ctx


# ── the number ───────────────────────────────────────────────────────────────

def mint_certificate_id(event_title, attempts=25):
    """TIES-<PREFIX>-<6 HEX>, prefix from the event title, guaranteed unused.
    (The bare uuid slice this once returned could repeat — and certificate_id
    is the key the public verify page looks up.)"""
    import uuid
    from django.utils.text import slugify
    prefix = (slugify(event_title)[:6].strip('-') or 'WEB').upper()
    cid = ''
    for _ in range(attempts):
        cid = f"TIES-{prefix}-{uuid.uuid4().hex[:6].upper()}"
        try:
            from accounts_app.campaign_jobs import _cert_id_exists
            if not _cert_id_exists(cid):
                return cid
        except Exception:  # noqa: BLE001 — store unreachable: the id is still random
            return cid
    return cid


def existing_number(email, event_title, event_key=''):
    """The number this person already holds for this event, or ''.

    The number follows the PERSON + EVENT — never the template file (a design
    swap must not hand everyone new numbers) and never the template alone (one
    template now serves every webinar, so a template match would re-issue a
    Water number on the Japanese webinar). Oldest record wins: that is the one
    already printed on a certificate in someone's inbox.
    """
    email = str(email or '').strip().lower()
    if not email:
        return ''
    try:
        from webinar_app import turso_client
        if not turso_client.is_configured():
            return ''
        rows = turso_client.execute(
            """SELECT certificate_id, source_type, source_ref, subject_title, template_name, data_json
               FROM certificate_records
               WHERE LOWER(person_email) = :e AND source_type IN ('webinar', 'campaign')
               ORDER BY created_at ASC""",
            {'e': email}) or []
    except Exception as exc:  # noqa: BLE001
        logger.warning('existing_number: store unreachable: %s', exc)
        return ''
    for r in rows:
        if record_event_title(r) and (same_event(record_event_title(r), event_title)
                                      or same_event(record_event_title(r), event_key)):
            return str(r.get('certificate_id') or '')
    return ''


def record_event_title(row):
    """Which event a certificate_records row belongs to — from data_json.event,
    the event half of a webinar source_ref, or (worker rows issued before the
    unification) the template it was printed from."""
    try:
        data = json.loads(row.get('data_json') or '{}') or {}
    except Exception:  # noqa: BLE001
        data = {}
    if data.get('event'):
        return str(data['event'])
    if row.get('source_type') == 'webinar':
        ref = str(row.get('source_ref') or '').split('|')[0]
        if ref and ref not in ('', 'row'):
            return str(row.get('subject_title') or ref)
    return ''


def certificate_number(email, event_title, event_key='', template_id=''):
    """(cert_id, reused) for this person on this event."""
    prior = existing_number(email, event_title, event_key)
    if prior:
        return prior, True
    return mint_certificate_id(event_title or event_key), False


# ── the record ───────────────────────────────────────────────────────────────

def record_certificate(cert_id, name, email, ctx, template_id='', template_name='', position=''):
    """Write the verify row and put the number on the registration row. Best
    effort: the PDF is generated and about to be sent, so an unreachable store
    is logged, never raised."""
    from config.certificate_workflow import record_certificate as _record
    title = ctx.get('event_title') or ''
    who = (email or name or cert_id).strip().lower()
    try:
        _record(
            cert_id, name or 'Participant', title,
            source_type='webinar',
            source_ref=f'{fold(title)[:120]}|{who}'[:255],
            person_email=email or '',
            template_id=str(template_id or ''),
            template_name=template_name or title,
            position=position or 'Participant',
            extra={'doc_type': DOC_TYPE, 'event': title, 'event_key': ctx.get('event_key') or '',
                   'event_date': ctx.get('event_date') or '', 'event_type': ctx.get('event_type') or 'Webinar',
                   'speakers': ctx.get('event_speaker_names') or ''},
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning('recording webinar certificate %s failed: %s', cert_id, exc)
    try:
        from webinar_app.turso_client import store_registration_certificate
        store_registration_certificate(title, email, cert_id)
    except Exception:  # noqa: BLE001
        pass


# ── the warehouse ────────────────────────────────────────────────────────────

def _registration_stats(portal_kind='webinar'):
    """{folded title: {'title', 'registered', 'attended'}} in one query."""
    from webinar_app import turso_client
    out = {}
    try:
        rows = turso_client.execute(
            """SELECT event_title, COUNT(*) AS n,
                      SUM(CASE WHEN attended = 1 THEN 1 ELSE 0 END) AS a
               FROM registrations WHERE lower(event_type)=:kind GROUP BY event_title""",
            {'kind': portal_kind}) or []
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        key = fold(r.get('event_title'))
        rec = out.setdefault(key, {'title': r.get('event_title') or '', 'registered': 0, 'attended': 0})
        rec['registered'] += int(r.get('n') or 0)
        rec['attended'] += int(r.get('a') or 0)
    return out


def warehouse(event_key='', q='', limit=1000, portal_kind='webinar'):
    """Every webinar certificate on record, each joined with its mail log.

    Returns {events, certificates, people}. `event_key` narrows the list to one
    event; `q` matches name, email or certificate id across every event and
    fills `people` (one row per person, with how many certificates they hold).
    Reads the existing tables only: certificate_records and registrations in
    Turso, email_send_logs in Django.
    """
    from tiesverse_app.models import Event, EventRegistration
    from accounts_app.models import EmailSendLog
    from webinar_app import turso_client

    from webinar_app.joining_email import event_labels

    events = []
    listings = (Event.objects.using('turso_db').order_by('-id') if portal_kind == 'event'
                else EventRegistration.objects.using('turso_db').filter(kind=portal_kind).order_by('-id'))
    for ev in listings:
        events.append({
            'id': ev.id, 'key': slug_key(ev.title), 'title': ev.title or '',
            'date': str(ev.date or '') if portal_kind == 'event' else event_labels(ev)[0],
            'kind': portal_kind,
            'cover_url': getattr(ev, 'cover_url', '') or '',
            'template_id': getattr(ev, 'certificate_template_id', '') or '',
            'template_name': getattr(ev, 'certificate_template_name', '') or '',
            'registered': 0, 'attended': 0, 'issued': 0, 'mailed': 0, 'people': 0,
        })
    stats = _registration_stats(portal_kind)
    for e in events:
        st = next((v for k, v in stats.items() if same_event(k, e['title'])), None)
        if st:
            e['registered'], e['attended'] = st['registered'], st['attended']

    title_kinds = {}
    if portal_kind == 'event':
        for row in Event.objects.using('turso_db').values('title'):
            title_kinds.setdefault(slug_key(row['title']), set()).add('event')
        for row in EventRegistration.objects.using('turso_db').values('title', 'kind'):
            title_kinds.setdefault(slug_key(row['title']), set()).add(row['kind'])
    else:
        for row in EventRegistration.objects.using('turso_db').values('title', 'kind'):
            title_kinds.setdefault(slug_key(row['title']), set()).add(row['kind'])

    def event_for(title):
        if len(title_kinds.get(slug_key(title), set())) != 1:
            return None
        return next((e for e in events if same_event(e['title'], title)), None)

    try:
        rows = turso_client.execute(
            """SELECT certificate_id, source_type, source_ref, person_name, person_email,
                      subject_title, template_name, data_json, email_status, created_at
               FROM certificate_records WHERE source_type IN ('webinar', 'campaign')
               ORDER BY created_at DESC""", {}) or []
    except Exception as exc:  # noqa: BLE001
        logger.warning('warehouse: certificate_records unreachable: %s', exc)
        rows = []

    # The mail log, folded per certificate id: how many mails carried it, when
    # the last one went, and how SES reported it (delivered / bounced / ...).
    mail = {}
    for lg in (EmailSendLog.objects.exclude(certificate_id='').exclude(certificate_id__isnull=True)
               .values('certificate_id', 'status', 'sent_at', 'recipient_email', 'subject')):
        rec = mail.setdefault(str(lg['certificate_id']).upper(), {'count': 0, 'last': None, 'status': '', 'subject': ''})
        rec['count'] += 1
        if rec['last'] is None or (lg['sent_at'] and lg['sent_at'] > rec['last']):
            rec['last'], rec['status'], rec['subject'] = lg['sent_at'], lg['status'], lg['subject'] or ''

    certificates = []
    for r in rows:
        title = record_event_title(r)
        ev = event_for(title) if title else None
        if ev is None and not title and r.get('source_type') == 'campaign':
            # A worker row from before the unification: the template it was
            # printed from is named after the event.
            found = find_event_by_template_name(r.get('template_name'))
            if found is not None:
                title = found.title
                ev = event_for(title)
        if ev is None:
            continue   # no verified listing in this portal
        try:
            data = json.loads(r.get('data_json') or '{}') or {}
        except Exception:  # noqa: BLE001
            data = {}
        cid = str(r.get('certificate_id') or '')
        m = mail.get(cid.upper(), {})
        email = str(r.get('person_email') or '').strip().lower()
        certificates.append({
            'certificate_id': cid,
            'name': r.get('person_name') or '',
            'email': email,
            'event_title': (ev or {}).get('title') or title,
            'event_key': (ev or {}).get('key') or slug_key(title),
            'event_date': (ev or {}).get('date') or data.get('event_date') or '',
            'issued_on': r.get('created_at') or '',
            'template_name': r.get('template_name') or '',
            'position': data.get('position') or '',
            'mails': m.get('count', 0),
            'last_sent': m['last'].isoformat() if m.get('last') else '',
            'delivery': m.get('status') or ('recorded' if r.get('email_status') == 'not_sent' else 'sent'),
            'verify_url': f'https://tiesverse.com/verify?id={cid}',
        })
        if ev is not None:
            ev['issued'] += 1
            if m.get('count'):
                ev['mailed'] += 1

    # Distinct holders per event, and the person's attendance flag from the
    # registration row (one query per selected event only).
    for e in events:
        e['people'] = len({c['email'] for c in certificates if c['event_key'] == e['key'] and c['email']})

    if event_key:
        want = next((e for e in events if e['key'] == event_key or same_event(e['title'], event_key)), None)
        certificates = [c for c in certificates if want and c['event_key'] == want['key']]
        if want:
            try:
                regs = turso_client.execute(
                    'SELECT email, attended, role, organization, registered_at FROM registrations '
                    'WHERE event_title = :t AND lower(event_type)=:kind',
                    {'t': want['title'], 'kind': portal_kind}) or []
            except Exception:  # noqa: BLE001
                regs = []
            by_email = {str(x.get('email') or '').strip().lower(): x for x in regs}
            for c in certificates:
                reg = by_email.get(c['email'])
                c['attended'] = bool(int(reg.get('attended') or 0)) if reg else None
                c['organization'] = (reg or {}).get('organization') or ''
                c['role'] = (reg or {}).get('role') or c['position']

    people = []
    if q:
        needle = fold(q)
        certificates = [c for c in certificates
                        if needle and (needle in fold(c['name']) or needle in fold(c['email'])
                                       or needle in fold(c['certificate_id']))]
        by = {}
        for c in certificates:
            key = c['email'] or c['name'].lower()
            p = by.setdefault(key, {'email': c['email'], 'name': c['name'], 'count': 0, 'events': [], 'certificate_ids': []})
            p['count'] += 1
            p['certificate_ids'].append(c['certificate_id'])
            if c['event_title'] not in p['events']:
                p['events'].append(c['event_title'])
            if len(c['name']) > len(p['name']):
                p['name'] = c['name']
        people = sorted(by.values(), key=lambda p: (-p['count'], p['name']))

    total = len(certificates)
    if limit and total > limit:
        certificates = certificates[:limit]
    return {
        'events': events,
        'certificates': certificates,
        'people': people,
        'total': total,
        'summary': {
            'issued': sum(e['issued'] for e in events),
            'mailed': sum(e['mailed'] for e in events),
            'events_with_certificates': sum(1 for e in events if e['issued']),
        },
    }
