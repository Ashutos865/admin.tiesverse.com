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

Event time is read from the listing's own `date` and `time_tz` strings, in
IST — that is what the admin typed and what registrants were told. The stored
`meeting_start` is used only as a fallback, read as an IST clock: the project
runs on UTC and the meeting generator made the admin's naive IST time aware in
UTC, so its wall-clock digits are right and its zone is not.
"""
import logging
import time as _time
from datetime import datetime
from zoneinfo import ZoneInfo

from django.utils import timezone
from django.utils.text import slugify

logger = logging.getLogger(__name__)

IST = ZoneInfo('Asia/Kolkata')
DB = 'turso_db'
TEMPLATE_KEY = 'custom_webinar_joining_link'
SEND_GAP_SECONDS = 0.1

INTRO_CONFIRMED = ('Thank you for registering. Your seat is confirmed, and here is your joining link. '
                   'Keep this email handy — you will use the same link on the day.')
INTRO_24H = ('A quick reminder that the session is tomorrow. Here is your joining link — the same one '
             'as in your confirmation, in case it is easier to find here.')
INTRO_1H = ('We go live in about an hour. Here is your joining link — join a few minutes early so we '
            'can start on time.')

HTML = r'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{{headline}}</title>
</head>
<body style="margin: 0; padding: 30px 15px; background-color: #f4f4f5; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">
  <div style="max-width: 520px; margin: 0 auto; background-color: #0d0f12; border-radius: 28px; padding: 32px 20px 24px 20px; box-sizing: border-box;">
    <div style="text-align: center; margin-bottom: 24px;">
      <span style="font-size: 24px; font-weight: 800; color: #ffffff; letter-spacing: -0.5px;">.ties</span><span style="font-size: 24px; font-weight: 800; color: #ea580c; letter-spacing: -0.5px;">verse</span>
    </div>
    <div style="background-color: #ffffff; border-radius: 20px; padding: 32px 28px; text-align: left; box-sizing: border-box;">
      <p style="color: #ea580c; font-size: 11px; font-weight: 700; letter-spacing: 1.2px; text-transform: uppercase; margin: 0 0 14px 0;">
        WEBINAR &middot; {{headline}}
      </p>
      <h1 style="color: #09090b; font-size: 20px; font-weight: 700; line-height: 1.35; margin: 0 0 18px 0;">{{topic}}</h1>
      <p style="color: #3f3f46; font-size: 14px; line-height: 1.6; margin: 0 0 16px 0;">Dear {{name}},</p>
      <p style="color: #52525b; font-size: 14px; line-height: 1.6; margin: 0 0 20px 0;">{{intro}}</p>

      <table style="width: 100%; border-collapse: collapse; margin-bottom: 24px; font-size: 14px; color: #3f3f46;">
        <tr>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; vertical-align: top; width: 85px;"><strong style="color: #18181b;">Date:</strong></td>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; color: #52525b;">{{date}}</td>
        </tr>
        <tr>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; vertical-align: top;"><strong style="color: #18181b;">Time:</strong></td>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; color: #52525b;">{{time}}</td>
        </tr>
        <tr>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; vertical-align: top;"><strong style="color: #18181b;">Where:</strong></td>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; color: #52525b;">{{where}}</td>
        </tr>
        <tr>
          <td style="padding: 8px 0; vertical-align: top;"><strong style="color: #18181b;">Speakers:</strong></td>
          <td style="padding: 8px 0; color: #52525b; line-height: 1.5;">{{speakers}}</td>
        </tr>
      </table>

      <table role="presentation" border="0" cellpadding="0" cellspacing="0" style="margin-bottom: 14px;">
        <tr>
          <td style="border-radius: 10px; background-color: #09090b;">
            <a href="{{join_link}}" target="_blank"
               style="display: inline-block; padding: 13px 26px; font-size: 14px; font-weight: 600; color: #ffffff; text-decoration: none; border-radius: 10px; text-align: center;">
               Join on Google Meet
            </a>
          </td>
        </tr>
      </table>
      <p style="color: #52525b; font-size: 13px; line-height: 1.6; margin: 0 0 24px 0;">
        Or copy this link into your browser:<br>
        <a href="{{join_link}}" style="color: #ea580c; font-family: Menlo, Consolas, monospace; font-size: 13px; word-break: break-all;">{{join_link}}</a>
      </p>

      <div style="background-color: #fff7ed; border-radius: 12px; padding: 14px 16px; margin-bottom: 24px;">
        <p style="color: #9a3412; font-size: 12px; font-weight: 700; letter-spacing: .6px; text-transform: uppercase; margin: 0 0 8px 0;">Before you join</p>
        <ul style="margin: 0; padding-left: 18px; color: #52525b; font-size: 13px; line-height: 1.7;">
          <li>Join 5 minutes early so we can start on time.</li>
          <li>Use the Google account you registered with, so the host recognises you.</li>
          <li>Keep your microphone muted; put questions for the speakers in the chat.</li>
          <li>This link is personal to your registration &mdash; please do not forward it.</li>
        </ul>
      </div>

      <hr style="border: none; border-top: 1px solid #f4f4f5; margin: 24px 0 16px 0;">
      <p style="margin: 0; font-size: 13px; color: #71717a;">See you there,</p>
      <p style="margin: 3px 0 0 0; font-size: 14px; font-weight: 700; color: #18181b;">Tiesverse Team</p>
    </div>
    <div style="text-align: center; margin: 18px 0 0 0;">
      <p style="font-size: 11px; color: #71717a; margin: 0 0 6px 0;">
        Questions? Write to <a href="mailto:support@tiesverse.com" style="color: #ea580c; text-decoration: underline;">support@tiesverse.com</a>
      </p>
      <p style="font-size: 11px; color: #71717a; margin: 0;">This is an automated message. Please do not reply directly to this address.</p>
    </div>
  </div>
</body>
</html>
'''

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
]


def ensure_template():
    from accounts_app.models import EmailTemplate
    tpl, _ = EmailTemplate.objects.update_or_create(
        key=TEMPLATE_KEY,
        defaults=dict(
            name='Webinar — Joining link',
            description=('Confirmation and reminders that carry the Meet link, on the invitation’s layout. '
                         'Sent automatically on confirmation, 24 h before and 1 h before. Tokens: name, headline, '
                         'intro, topic, date, time, where, speakers, join_link.'),
            subject='{{headline}}: {{topic}} · {{date_short}}, {{time}}',
            from_name='Tiesverse', from_email='webinar@tiesverse.com',
            body_html=HTML, is_enabled=True, allow_attachment=False, is_custom=True, html_mode=True,
            variables=VARIABLES,
        ))
    return tpl


# ── event facts ───────────────────────────────────────────────────────────────
_DATE_FORMATS = ('%d %b %Y', '%d %B %Y', '%d %b, %Y', '%d %B, %Y', '%Y-%m-%d', '%d/%m/%Y', '%b %d, %Y', '%B %d, %Y')
_TIME_FORMATS = ('%I:%M %p', '%I %p', '%H:%M', '%I:%M%p', '%I%p')


def event_start(ev):
    """Aware start datetime (IST) from the listing's date + time strings; falls
    back to meeting_start read as an IST clock. None when nothing parses."""
    date_s = ' '.join(str(ev.date or '').replace(',', ' ').split()).title()
    time_s = ' '.join(str(ev.time_tz or '').upper().replace('IST', '').replace('.', '').split())
    for df in _DATE_FORMATS:
        try:
            d = datetime.strptime(date_s, df.replace(', ', ' ')).date()
        except ValueError:
            continue
        for tf in _TIME_FORMATS:
            try:
                t = datetime.strptime(time_s, tf).time()
            except ValueError:
                continue
            return datetime.combine(d, t, tzinfo=IST)
        break
    ms = getattr(ev, 'meeting_start', None)
    if ms:
        naive = ms.replace(tzinfo=None) if timezone.is_aware(ms) else ms
        return naive.replace(tzinfo=IST)
    return None


def event_labels_at(start):
    """('Wednesday, 27 August 2026', '11:00 AM IST', '27 Aug') for an aware start."""
    return (start.strftime('%A, %d %B %Y'), start.strftime('%I:%M %p').lstrip('0') + ' IST', start.strftime('%d %b'))


def event_labels(ev):
    """As above, from the event; the raw strings when the date/time are unparsable."""
    start = event_start(ev)
    if start is None:
        return (str(ev.date or ''), str(ev.time_tz or ''), str(ev.date or ''))
    return event_labels_at(start)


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
           # The page, not the Meet: the person enters their email there and
           # presses Join Now, which is what records their attendance.
           'join_link': _join_page_url(ev)}
    return tpl, render_tokens(tpl.subject, ctx), render_tokens(tpl.body_html, ctx)


def send(ev, to_email, name, headline, intro, *, context, marketing=True, log=True, sent_by='webinar_auto'):
    """Send one joining-link email. Returns (ok, subject, error). Reminders are
    marketing-adjacent and carry the unsubscribe headers; a confirmation is
    transactional and does not."""
    from config.email_templates import resolve_from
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
    res = send_email(to_email, subject, body, from_email=resolve_from(tpl), enabled=True, detailed=True, headers=headers)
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
            .filter(context=context, event_key=slugify(ev.title), status='sent')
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
        ok, _subject, err = send(ev, em, name, headline, intro, context=context)
        sent += 1 if ok else 0
        failed += 0 if ok else 1
        if not ok:
            out(f'  FAILED {em}: {err}')
        _time.sleep(SEND_GAP_SECONDS)
    if not dry_run:
        out(f'{ev.title[:50]} | {context}: sent {sent}, failed {failed}')
    return sent, failed
