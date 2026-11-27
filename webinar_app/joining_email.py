"""The joining-link email, shared by every path that hands someone a Meet link.

One design, three moments:
  * the confirmation sent the moment a seat is confirmed (paid, or free),
  * the reminder a day before,
  * the reminder an hour before.

The template lives in the admin's Emails list under `custom_webinar_joining_link`
so it can be previewed there, but this module is its source of truth: the body
and subject are written back on every run, so an edit here reaches the next
send without a manual step. Tokens: name, headline, intro, topic, date, time,
where, speakers, join_link.

Event time is read from the listing's structured start_date and typed time_tz
in IST, with legacy date text and meeting_start as fallbacks. Older meeting
timestamps stored IST wall-clock digits under UTC, so their zone cannot be
trusted when used as the last fallback.
"""
import logging
import time as _time
from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify
from .event_email import EVENT_FROM_EMAIL, event_art_url, render_event_email, sender_for_kind

logger = logging.getLogger(__name__)

IST = ZoneInfo('Asia/Kolkata')
DB = 'turso_db'
TEMPLATE_KEY = 'custom_webinar_joining_link'
SEND_GAP_SECONDS = 0.1

INTRO_CONFIRMED = ('Thank you for registering. Your seat is confirmed, and your joining link is below. '
                   'Keep this email handy for the day of the event.')
INTRO_24H = ('This is a reminder that the session begins soon. Your joining link is below. '
             'Please join a few minutes early so we can begin on time.')
INTRO_1H = ('The session begins in about an hour. Use the joining link below and arrive a few minutes early.')

# Keep the admin's email preview on the same layout used by real sends.
HTML = render_event_email(
    event_title='{{topic}}', heading='{{headline}}', message='{{intro}}',
    name='{{name}}', date='{{date}}', time='{{time}}',
    button_label='Open your joining page', button_url='{{join_link}}',
    detail_rows=(('Where', '{{where}}'), ('Speakers', '{{speakers}}')),
    note='Use the email address you registered with on the joining page.',
    art_url='{{hero_url}}',
)

VARIABLES = [
    {'name': 'name', 'label': 'Name', 'default': 'there'},
    {'name': 'headline', 'label': 'Headline', 'default': 'Your joining link'},
    {'name': 'intro', 'label': 'Intro', 'default': INTRO_CONFIRMED},
    {'name': 'topic', 'label': 'Webinar title', 'default': ''},
    {'name': 'date', 'label': 'Date', 'default': ''},
    {'name': 'time', 'label': 'Time', 'default': ''},
    {'name': 'where', 'label': 'Where', 'default': 'Online, on Google Meet'},
    {'name': 'speakers', 'label': 'Speakers (HTML lines)', 'default': 'To be announced'},
    {'name': 'join_link', 'label': 'Join page link', 'default': ''},
    {'name': 'hero_url', 'label': 'Event card image', 'default': ''},
]


def ensure_template():
    from accounts_app.models import EmailTemplate
    tpl, _ = EmailTemplate.objects.update_or_create(
        key=TEMPLATE_KEY,
        defaults=dict(
            name='Webinar — Joining link',
            description=('Transactional confirmation and reminders that carry the joining link. '
                         'Sent automatically on confirmation, 24 h before and 1 h before. Tokens: name, headline, '
                         'intro, topic, date, time, where, speakers, join_link.'),
            subject='{{headline}}: {{topic}}',
            from_name='Tiesverse Events', from_email='noreply-webinar@mail.tiesverse.com',
            body_html=HTML, is_enabled=True, allow_attachment=False, is_custom=True, html_mode=True,
            variables=VARIABLES,
        ))
    return tpl


# ── event facts ───────────────────────────────────────────────────────────────
def event_start(ev):
    """The listed first day and clock time are the source for attendee mail.

    Multi-day listings are free text, so use the structured start_date first.
    The meeting timestamp is only a fallback: older records stored the intended
    IST wall-clock under UTC, and converting it as UTC adds a false 5½ hours.
    """
    from tiesverse_app.event_time import parse_date_text, parse_time_text

    day = getattr(ev, 'start_date', None) or parse_date_text(getattr(ev, 'date', ''))
    clock = parse_time_text(getattr(ev, 'time_tz', ''))
    if day and clock:
        return datetime(day.year, day.month, day.day, clock[0], clock[1], tzinfo=IST)
    ms = getattr(ev, 'meeting_start', None)
    if ms:
        naive = ms.replace(tzinfo=None) if timezone.is_aware(ms) else ms
        return naive.replace(tzinfo=IST)
    return None


def event_labels_at(start):
    """('Wednesday, 27 August 2026', '11:00 AM IST', '27 Aug') for an aware start."""
    return (start.strftime('%A, %d %B %Y'), start.strftime('%I:%M %p').lstrip('0') + ' IST', start.strftime('%d %b'))


def event_labels(ev):
    """Human date and IST clock for every message about this event."""
    start = event_start(ev)
    if start is None:
        return (str(ev.date or ''), str(ev.time_tz or ''), str(ev.date or ''))
    date_long, time_label, date_short = event_labels_at(start)
    last = getattr(ev, 'end_date', None)
    if last and last > start.date():
        first = start.date()
        if first.year == last.year and first.month == last.month:
            date_long = f'{first.day} and {last.day} {first:%B %Y}'
        elif first.year == last.year:
            date_long = f'{first:%d %B} and {last:%d %B %Y}'
        else:
            date_long = f'{first:%d %B %Y} and {last:%d %B %Y}'
        date_short = f'{first:%d %b} and {last:%d %b}'
    return date_long, time_label, date_short


def speakers_html(ev):
    try:
        from tiesverse_app.models import EventSpeaker
        rows = list(EventSpeaker.objects.using(DB).filter(event_id=ev.id).order_by('id'))
    except Exception:  # noqa: BLE001
        rows = []
    import html as _html
    lines = []
    for s in rows:
        detail = ', '.join(x for x in (s.role, s.org) if x)
        lines.append(f'&bull; <strong>{_html.escape(s.name or "")}</strong>'
                     + (f' ({_html.escape(detail)})' if detail else ''))
    if not lines and (ev.host or ''):
        detail = ', '.join(x for x in (ev.host_role, ev.host_org) if x)
        lines.append(f'&bull; <strong>{_html.escape(ev.host)}</strong>' + (f' ({_html.escape(detail)})' if detail else ''))
    return '<br>'.join(lines) or 'To be announced'


def confirmed_attendees(ev):
    """{email: name} of everyone with a confirmed seat: paid, or free of charge
    (a free event, or a coupon that covered the full price, including crew).
    Pending, failed and refunded payments are not seats."""
    from . import turso_client
    from .views import _load_event_registrants
    # By every slug spelling of the title, plus by the exact title: a listing
    # renamed after people registered leaves rows under an older event id.
    rows = list(_load_event_registrants(ev.title, 'all'))
    try:
        seen = {r.get('id') for r in rows}
        for r in turso_client.execute("SELECT * FROM registrations WHERE event_title = :t LIMIT 2000", {'t': ev.title}):
            if r.get('id') not in seen:
                rows.append(r)
    except Exception:  # noqa: BLE001
        pass
    out = {}
    for r in sorted(rows, key=lambda x: str(x.get('registered_at') or '')):
        em = str(r.get('email') or '').strip().lower()
        if not em or '@' not in em:
            continue
        status = str(r.get('payment_status') or 'free').lower()
        required = str(r.get('payment_required') or '0') not in ('0', '', 'False', 'false')
        if str(r.get('coupon_code') or '').upper().startswith('TEST'):
            continue   # a dry-run seat, not an attendee
        paid_up = status == 'paid' or (status == 'free' and (not required or int(r.get('final_amount') or 0) == 0))
        if paid_up:
            out[em] = str(r.get('name') or '').strip()
        elif status in ('refunded', 'partially_refunded') and em in out:
            out.pop(em)   # a later refund cancels an earlier confirmed row for the same address
    return out


# ── sending ───────────────────────────────────────────────────────────────────
def _join_page_url(ev):
    from webinar_app.join import join_page_url
    return join_page_url(ev)


def render(ev, name, headline, intro):
    from config.email_templates import render_tokens, variable_defaults
    tpl = ensure_template()
    date_long, time_label, date_short = event_labels(ev)
    ctx = {**variable_defaults(tpl.variables), 'name': name or 'there', 'headline': headline, 'intro': intro,
           'topic': ev.title, 'date': date_long, 'date_short': date_short, 'time': time_label,
           'where': 'Online, on Google Meet', 'speakers': speakers_html(ev),
           # The page, not the Meet: the person verifies their inbox there and
           # presses Join Now, which records their attendance.
           'join_link': _join_page_url(ev)}
    body = render_event_email(
        event_title=ev.title, heading=headline, message=intro, name=name or 'there',
        date=date_long, time=time_label, button_label='Open your joining page',
        button_url=_join_page_url(ev),
        detail_rows=(('Where', 'Online, on Google Meet'),),
        note='Use the email address you registered with on the joining page.',
        art_url=event_art_url(ev.title),
        eyebrow='WORKSHOP' if ev.kind == 'workshop' else 'WEBINAR',
    )
    return tpl, render_tokens(tpl.subject, ctx), body


def send(ev, to_email, name, headline, intro, *, context, marketing=False, log=True, sent_by='webinar_auto'):
    """Send one joining-link email. Returns (ok, subject, error).

    Confirmation and reminder messages are transactional: the recipient asked
    for them by registering, and the link is needed to attend. ``marketing`` is
    available only for a caller that deliberately adds promotional content.
    """
    from config.email_utils import send_email
    from accounts_app.models import EmailSendLog, MailContact
    tpl, subject, body = render(ev, name, headline, intro)
    headers = None
    if marketing:
        try:
            from accounts_app.unsubscribe import get_or_create_contact, unsubscribe_headers, unsubscribe_link
            contact = get_or_create_contact(to_email, name=name)
            headers = unsubscribe_headers(contact) or None
            url = unsubscribe_link(contact)
            if url:
                footer = ('<div style="margin-top:28px;padding-top:16px;border-top:1px solid #e5e7eb;'
                          'font-family:Arial,sans-serif;font-size:12px;line-height:1.5;color:#6b7280;'
                          'text-align:center">You are receiving this because you registered with TIESVERSE.'
                          f'<br><a href="{url}" style="color:#6b7280;text-decoration:underline">'
                          'Unsubscribe from these emails</a></div>')
                body = body.replace('</body>', footer + '</body>', 1) if '</body>' in body else body + footer
        except Exception:  # noqa: BLE001
            pass
    reply_to = getattr(settings, 'WEBINAR_REPLY_TO_EMAIL', 'hello@tiesverse.com')
    res = send_email(
        to_email, subject, body, from_email=sender_for_kind(ev.kind), enabled=True,
        detailed=True, headers=headers, reply_to=reply_to,
    )
    ok = bool(res.get('ok')) if isinstance(res, dict) else bool(res)
    msg_id = (res.get('message_id') if isinstance(res, dict) else '') or ''
    err = (res.get('error') if isinstance(res, dict) else '') or ''
    if log:
        EmailSendLog.objects.create(
            recipient_email=to_email, recipient_name=name or '', template_key=tpl.key, template_name=tpl.name,
            subject=subject[:300], context=context[:40], event_key=slugify(ev.title)[:200], event_type='webinar',
            status='sent' if ok else 'failed', error=str(err)[:500], message_id=str(msg_id)[:200], sent_by=sent_by,
        )
        if ok:
            MailContact.objects.filter(email=to_email).update(last_mailed_at=timezone.now())
    return ok, subject, err


def already_sent(ev, context):
    from accounts_app.models import EmailSendLog
    return {e.strip().lower() for e in EmailSendLog.objects
            .filter(context=context, event_key=slugify(ev.title), status__in=('sent', 'delivered'))
            .values_list('recipient_email', flat=True)}


def suppressed():
    """Addresses we must not mail — for TRANSACTIONAL sends.

    Only genuinely undeliverable addresses are skipped (bounced, junk).
    'unsubscribed' deliberately is NOT in this list: it means opted out of
    MARKETING, and a paying attendee who once unsubscribed from newsletters
    still bought a seat and must receive their joining link. This exact bug
    shipped in the first version — an unsubscribed-but-paid attendee would
    silently never get the Meet link (integration audit, gap G3).
    """
    from accounts_app.models import MailContact
    return set(MailContact.objects
               .filter(status__in=[MailContact.BOUNCED, MailContact.JUNK])
               .values_list('email', flat=True))


def send_to_confirmed(ev, headline, intro, *, context, dry_run=False, out=print):
    """One email per confirmed attendee not already mailed under `context`."""
    people = confirmed_attendees(ev)
    skip = suppressed() | already_sent(ev, context)
    todo = [(e, n) for e, n in sorted(people.items()) if e not in skip]
    out(f'{ev.title[:50]} | {context}: {len(people)} confirmed, {len(people) - len(todo)} skipped, {len(todo)} to send'
        + (' [DRY RUN]' if dry_run else ''))
    sent = failed = 0
    for em, name in todo:
        if dry_run:
            continue
        ok, _subject, err = send(
            ev, em, name, headline, intro, context=context, marketing=False,
        )
        sent += 1 if ok else 0
        failed += 0 if ok else 1
        if not ok:
            out(f'  FAILED {em}: {err}')
        _time.sleep(SEND_GAP_SECONDS)
    if not dry_run:
        out(f'{ev.title[:50]} | {context}: sent {sent}, failed {failed}')
    return sent, failed
