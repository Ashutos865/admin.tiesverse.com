"""Fill a mail template's webinar tokens from the webinar actually being sent.

An invite template used to carry one webinar's title, date, time, speakers and
link written into the HTML. Reusing it for the next webinar meant editing the
body by hand, and forgetting one line sent people to last month's event.

Now the template carries {{webinar_title}}, {{webinar_date}} and so on, and
these are resolved from the event the campaign is aimed at. Change the event,
and the email changes with it.

Other declared tokens may still be filled for a one-off message. The built-in
event mail actions lock date and time to this event's current schedule.
"""
import logging
import re

logger = logging.getLogger(__name__)

# Everything a webinar invite might reasonably want to say. Kept flat and
# obvious so the variable list in the editor reads as documentation.
WEBINAR_TOKENS = (
    'webinar_title',
    'webinar_date',
    'webinar_time',
    'webinar_datetime',      # "06 Sept 2026 · 3:00 PM IST"
    'webinar_speakers',      # "Dr. A (Role, Org) and Dr. B (Role, Org)"
    'webinar_speaker_names', # "Dr. A and Dr. B" — names only, no role/org
    'webinar_speaker_line',  # "with Dr. A and Dr. B", or EMPTY when none listed
    'webinar_speaker_row',   # the whole styled <tr> for that line, or EMPTY
    'webinar_speaker_lines', # one <li> per speaker, for a bulleted list
    'webinar_speaker_lines_plain',  # "• Name (Role, Org)<br>" — for a table cell
    'webinar_link',          # registration page, UTM-tagged
    'webinar_description',
    'webinar_cover',
)


def _speaker_text(speakers):
    """'Prof. A (Professor of IR, OPJGU) and Dr. B (Senior Fellow, MP-IDSA)'."""
    parts = []
    for s in speakers:
        bits = ', '.join(x for x in ((s.role or '').strip(), (s.org or '').strip()) if x)
        parts.append(f'{(s.name or "").strip()} ({bits})' if bits else (s.name or '').strip())
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return parts[0] if parts else ''
    return ', '.join(parts[:-1]) + ' and ' + parts[-1]


def _speaker_names(speakers):
    """'Dr. A and Dr. B' — names only.

    The certificate mail writes "with Dr. Shamika Ravi" under the event
    title, where the role and organisation would be noise; _speaker_text
    carries those for the invite, which wants the full billing.
    """
    parts = [(s.name or '').strip() for s in speakers]
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return parts[0] if parts else ''
    return ', '.join(parts[:-1]) + ' and ' + parts[-1]


def _speaker_lines(speakers):
    """Bulleted markup, so a template can list several speakers cleanly."""
    out = []
    for s in speakers:
        bits = ', '.join(x for x in ((s.role or '').strip(), (s.org or '').strip()) if x)
        name = (s.name or '').strip()
        if not name:
            continue
        suffix = f' <span style="color:#6b7280">({bits})</span>' if bits else ''
        out.append(f'<li style="margin:0 0 6px"><strong>{name}</strong>{suffix}</li>')
    return ''.join(out)


def _speaker_lines_plain(speakers):
    """Bulleted lines for a plain table cell, matching the existing invite:
    "• <strong>Name</strong> (Role, Org)<br>" per speaker."""
    out = []
    for s in speakers:
        name = (s.name or '').strip()
        if not name:
            continue
        bits = ', '.join(x for x in ((s.role or '').strip(), (s.org or '').strip()) if x)
        out.append(f'• <strong>{name}</strong>' + (f' ({bits})' if bits else ''))
    return '<br>\n             '.join(out)


def tag_link(url, campaign_key='', medium='email', source='webinar_invite'):
    """Add UTM parameters so a click from this email is attributable.

    The website already reads utm_* on arrival and attaches them to the
    registration, so a tagged link here shows up in the existing source
    reports with no extra plumbing.
    """
    url = (url or '').strip()
    if not url:
        return ''
    try:
        from urllib.parse import urlencode, urlparse, parse_qsl, urlunparse
        parts = urlparse(url)
        q = dict(parse_qsl(parts.query, keep_blank_values=True))
        # Never overwrite tags the sender put there deliberately.
        q.setdefault('utm_source', source)
        q.setdefault('utm_medium', medium)
        if campaign_key:
            q.setdefault('utm_campaign', campaign_key)
        return urlunparse(parts._replace(query=urlencode(q)))
    except Exception:  # noqa: BLE001 — a malformed URL must still send
        return url


def webinar_context(event_key):
    """{token: value} for one webinar, or {} when it cannot be resolved.

    Never raises: a missing event must leave the tokens empty (the renderer
    strips them) rather than break a send.
    """
    key = (event_key or '').strip()
    if not key:
        return {}
    try:
        from django.utils.text import slugify
        from tiesverse_app.models import EventRegistration, EventSpeaker

        qs = EventRegistration.objects.using('turso_db')
        # Callers identify an event by id, exact title, or a slug of the title.
        # The slug cannot be compared with Django's slugify alone: the browser
        # builds its key with its own JS slugifier, and the two disagree on
        # punctuation — "China's" becomes "chinas" here and "china-s" there, so
        # an exact comparison silently matched nothing and every token came
        # back empty. Compare on letters and digits only, which both agree on.
        def _fold(text):
            return re.sub(r'[^a-z0-9]+', '', (text or '').lower())

        ev = None
        if key.isdigit():
            ev = qs.filter(id=int(key)).first()
        if ev is None:
            ev = qs.filter(title__iexact=key).first()
        if ev is None:
            ev = next((e for e in qs.all() if slugify(e.title or '') == slugify(key)), None)
        if ev is None:
            folded = _fold(key)
            ev = next((e for e in qs.all() if _fold(e.title) == folded), None)
        if ev is None:
            # Last resort: a key that is a prefix of the title (long titles get
            # truncated by some callers).
            folded = _fold(key)
            if len(folded) >= 12:
                ev = next((e for e in qs.all() if _fold(e.title).startswith(folded)), None)
        if ev is None:
            logger.info('webinar_context: no event matched %r', key)
            return {}

        speakers = list(EventSpeaker.objects.using('turso_db').filter(event_id=ev.id).order_by('id'))
        from webinar_app.joining_email import event_labels
        date_s, time_s, _ = event_labels(ev)

        return {
            'webinar_title': (ev.title or '').strip(),
            'webinar_date': date_s,
            'webinar_time': time_s,
            'webinar_datetime': ' · '.join(x for x in (date_s, time_s) if x),
            # The legacy email designer uses {{date}}/{{time}}, while newer
            # event artwork uses {{webinar_date}}/{{webinar_time}}. Both must
            # reflect the same current listing after a schedule edit.
            'date': date_s,
            'time': time_s,
            'event_date': date_s,
            'event_time': time_s,
            'webinar_speakers': _speaker_text(speakers),
            'webinar_speaker_names': _speaker_names(speakers),
            # Ready-made line, so a template can write {{webinar_speaker_line}}
            # on its own row and have the ROW disappear when no speaker is on
            # record — 13 of 15 events here have none, and a bare "with " left
            # hanging under the title reads as a bug.
            'webinar_speaker_line': (f'with {_speaker_names(speakers)}'
                                     if _speaker_names(speakers) else ''),
            # The whole table row, because render_tokens has no conditionals:
            # an empty {{token}} on its own row would still leave the styled
            # <tr> (and its padding) behind. Emitting the row from here means
            # "no speakers on record" costs exactly nothing in the layout.
            'webinar_speaker_row': (
                '<tr><td style="font-size:14px;line-height:1.5;color:#6b7280;'
                f'padding-top:4px;">with {_speaker_names(speakers)}</td></tr>'
                if _speaker_names(speakers) else ''),
            'webinar_speaker_lines': _speaker_lines(speakers),
            'webinar_speaker_lines_plain': _speaker_lines_plain(speakers),
            'webinar_link': tag_link(getattr(ev, 'register_url', '') or '',
                                     campaign_key=slugify(ev.title or '')),
            'webinar_description': (getattr(ev, 'description', '') or '').strip(),
            'webinar_cover': (getattr(ev, 'cover_url', '') or '').strip(),
        }
    except Exception as exc:  # noqa: BLE001 — a send must not die on a lookup
        logger.warning('webinar_context failed for %r: %s', event_key, exc)
        return {}
