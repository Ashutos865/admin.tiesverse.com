import hashlib
import html as _html
import logging

from django.conf import settings
from django.utils.text import slugify
from .event_email import EVENT_FROM_EMAIL, render_event_email, sender_for_kind

logger = logging.getLogger(__name__)

# Served from the public site, never from admin.tiesverse.com: every recipient's
# mail client fetches this image, which would otherwise advertise the admin
# hostname to anyone who looks at the message source.
BRAND_LOGO_URL = 'https://www.tiesverse.com/brand-logo.png'

# Ticket palette. The saffron is the site's own --accent; the ink is the near
# black used on paper stock so the barcode and rules read as printed.
# The slip is near-white paper, matching what the registrant just saw on the
# confirmation screen; saffron is the accent on the dispenser and the seal, not
# the whole card.
TICKET_PAPER = '#fdfaf3'
TICKET_INK = '#1d160d'
TICKET_ACCENT = '#fe7a00'
TICKET_PAGE = '#f4efe7'
TICKET_MUTED = '#8a8078'
TICKET_RULE = '#e6ded2'


def _ticket_ref(email, event_title):
    """A short, stable reference for a ticket — same input, same code."""
    digest = hashlib.sha1(f'{email}|{event_title}'.encode('utf-8')).hexdigest()
    return f'TIES-{digest[:8].upper()}'


def _barcode_cells(seed, count=26):
    """A row of table cells that reads as a barcode.

    Barcode fonts are not installed on the machines that render email and a
    background-image barcode is stripped by several clients, so the bars are
    table cells with a width and a background colour. Kept narrow enough to fit
    a 320px-wide phone without forcing the message to scroll sideways.
    """
    digest = hashlib.sha1(seed.encode('utf-8')).hexdigest()
    cells = []
    for i in range(count):
        w = 2 + int(digest[i % len(digest)], 16) % 2
        cells.append(
            f'<td width="{w}" height="26" style="width:{w}px;height:26px;'
            f'background:{TICKET_INK};font-size:0;line-height:0;">&nbsp;</td>'
            f'<td width="2" height="26" style="width:2px;height:26px;'
            f'font-size:0;line-height:0;">&nbsp;</td>'
        )
    return ''.join(cells)


def _teeth_cells(count=22):
    """The torn foot of the slip, as table cells.

    clip-path does not exist in email, so each notch is a cell holding a
    triangle drawn with borders — the one shape CSS can make without images
    and Word's renderer still honours.
    """
    cell = (
        f'<td style="font-size:0;line-height:0;padding:0;">'
        f'<div style="width:0;height:0;border-left:6px solid transparent;'
        f'border-right:6px solid transparent;border-top:7px solid {TICKET_PAGE};">'
        f'</div></td>'
    )
    return cell * count


def send_registration_confirmation(to_email, name, event_title, event_type, event_date='', meeting_link=''):
    """
    Send a confirmation email via AWS SES.
    Silently logs a warning if SES is not configured — never raises.

    A confirmation that carries the Meet link goes out on the joining-link
    design (webinar_app.joining_email) — the same email the reminders use, so
    a registrant sees one consistent message three times. The ticket below
    remains for confirmations without a link (a paid webinar before payment).
    """
    try:
        from .views import _find_event_registration
        from .joining_email import event_labels
        ev = _find_event_registration(event_key=event_title)
        if ev is not None:
            event_date, event_time, _ = event_labels(ev)
        else:
            event_time = ''
    except Exception:  # noqa: BLE001
        ev, event_time = None, ''

    if meeting_link:
        try:
            from .joining_email import send as _send_joining
            if ev is not None:
                # Even the plain ticket below must not print the Meet address.
                from .join import join_page_url
                meeting_link = join_page_url(ev)
            else:
                meeting_link = ''
            if ev is not None and (ev.meeting_link or '').strip():
                ok, _subject, err = _send_joining(
                    ev, to_email, name, 'Your seat is confirmed', None or
                    ('Thank you for registering. Your seat is confirmed, and here is your joining link. '
                     'Keep this email handy \u2014 you will use the same link on the day.'),
                    context='webinar_confirmation', marketing=False, sent_by='registration')
                if ok:
                    return True
                logger.warning('Joining-link confirmation failed for %s (%s); falling back to the ticket', to_email, err)
        except Exception as exc:  # noqa: BLE001
            logger.warning('Joining-link confirmation unavailable for %s: %s; falling back to the ticket', to_email, exc)
    key_id = getattr(settings, 'AWS_SES_ACCESS_KEY_ID', '') or getattr(settings, 'AWS_ACCESS_KEY_ID', '')
    secret = getattr(settings, 'AWS_SES_SECRET_ACCESS_KEY', '') or getattr(settings, 'AWS_SECRET_ACCESS_KEY', '')
    region = getattr(settings, 'AWS_SES_REGION', 'ap-south-1')
    from_email = sender_for_kind(event_type)

    if not all([key_id, secret, from_email]):
        logger.warning('SES not configured — skipping confirmation email to %s', to_email)
        return False

    try:
        import boto3
        ses = boto3.client(
            'ses',
            region_name=region,
            aws_access_key_id=key_id,
            aws_secret_access_key=secret,
        )

        # An event title is written in the admin, so it can legitimately hold
        # an ampersand or an angle bracket. Unescaped, those break the markup
        # around them; escaped once here, every interpolation below is safe.
        raw_name, raw_title, raw_date = name, event_title, event_date
        name = _html.escape(str(name or ''), quote=False)
        event_title = _html.escape(str(event_title or ''), quote=False)
        event_date = _html.escape(str(event_date or ''), quote=False)

        kind_label = event_type if event_type in ('webinar', 'workshop', 'event') else 'event'
        date_line = f'<p style="margin:0 0 8px">Date: {event_date}</p>' if event_date else ''
        # A row, not a div: this sits inside the outer table beneath the ticket,
        # and a stray div between <tr>s is dropped by Outlook.
        meet_block = (
            f'<tr><td style="padding:22px 4px 0;">'
            f'<a href="{meeting_link}" style="display:inline-block;background:{TICKET_INK};'
            f'color:#ffffff;text-decoration:none;padding:13px 28px;border-radius:6px;'
            f'font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;">'
            f'Join the meeting</a>'
            f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:12px;color:#7a6f63;'
            f'padding-top:10px;word-break:break-all;">Or open this link at the scheduled time:<br />'
            f'{meeting_link}</div>'
            f'</td></tr>'
        ) if meeting_link else ''

        # The ticket, built as nested tables with inline styles. The design it
        # follows uses clip-path, CSS custom properties and Tailwind, none of
        # which survive an email client — Gmail strips <style>, Outlook renders
        # through Word. The notch, perforation and stub are therefore drawn
        # with borders and cells, which every client has supported for years.
        ref = _ticket_ref(to_email, event_title)
        slip_kind = 'CONFIRMED TICKET'
        kind_word = 'Session' if event_type == 'webinar' else 'Event'
        date_upper = event_date.upper() if event_date else ''
        barcode = _barcode_cells(ref)
        teeth = _teeth_cells()
        date_cell = (
            f'<td style="padding:0 0 0 18px;border-left:1px solid rgba(29,22,13,.18);">'
            f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:9px;font-weight:bold;'
            f'letter-spacing:1px;text-transform:uppercase;color:rgba(29,22,13,.62);">Date</div>'
            f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;'
            f'color:{TICKET_INK};padding-top:4px;">{event_date}</div></td>'
        ) if event_date else ''

        html_body = f"""\
<!doctype html>
<html>
<head>
<meta name="color-scheme" content="light only" />
<meta name="supported-color-schemes" content="light only" />
<style>
  /* Gmail on Android re-colours a light email for dark mode and, because the
     logo is a transparent PNG with dark ink, paints a light plate behind it
     to keep it legible - that is the white patch. Declaring the scheme stops
     most clients inverting; the slip also carries its own explicit
     background so that if one inverts anyway, the mark still sits on a
     surface we chose rather than one the client invented. */
  :root {{ color-scheme: light only; supported-color-schemes: light only; }}
  [data-ogsc] .slip {{ background: #fdfaf3 !important; }}
  [data-ogsc] .slip-muted {{ color: #8a8078 !important; }}
</style>
</head>
<body class="body" style="margin:0;padding:0;background:{TICKET_PAGE};">
<table role="presentation" cellpadding="0" cellspacing="0" border="0"
       style="width:100%;background:{TICKET_PAGE};padding:30px 12px;">
<tr><td align="center">

  <table role="presentation" cellpadding="0" cellspacing="0" border="0"
         style="width:100%;max-width:400px;">

    <!-- The dispenser hood the slip is printed from. Two flat bands rather
         than the screen's gradient, which Outlook drops. -->
    <tr><td style="padding:0 14px;">
      <div style="height:9px;background:{TICKET_ACCENT};border-radius:8px 8px 0 0;
                  font-size:0;line-height:0;">&nbsp;</div>
      <div style="height:6px;background:{TICKET_INK};font-size:0;line-height:0;">&nbsp;</div>
    </td></tr>

    <tr><td style="padding:0 22px;">
      <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%"
             class="slip" bgcolor="{TICKET_PAPER}"
             style="width:100%;background:{TICKET_PAPER};">
        <tr><td style="padding:20px 20px 16px;">

          <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%">
            <tr>
              <td style="padding:0;">
                <img src="{BRAND_LOGO_URL}" width="104" alt="Tiesverse"
                     style="display:block;width:104px;max-width:104px;height:auto;
                            border:0;outline:none;" />
                <div class="slip-muted" style="font-family:Arial,Helvetica,sans-serif;
                            font-size:9px;font-weight:bold;letter-spacing:1.2px;
                            color:{TICKET_MUTED};padding-top:7px;">{slip_kind}</div>
              </td>
              <td align="right" width="26" style="width:26px;">
                <div style="width:24px;height:24px;background:{TICKET_ACCENT};border-radius:12px;
                            color:#ffffff;font-family:Arial,Helvetica,sans-serif;font-size:13px;
                            font-weight:bold;text-align:center;line-height:24px;">&#10003;</div>
              </td>
            </tr>
          </table>

          <div style="font-family:Georgia,'Times New Roman',serif;font-size:23px;line-height:1.15;
                      font-weight:bold;color:{TICKET_INK};padding:18px 0 0;">SEAT CONFIRMED</div>
          <div style="font-family:Arial,Helvetica,sans-serif;font-size:10px;font-weight:bold;
                      letter-spacing:1.1px;color:{TICKET_MUTED};padding:6px 0 0;">{date_upper}</div>

          <div style="border-top:1px dashed {TICKET_RULE};font-size:0;line-height:0;
                      margin:16px 0 0;height:0;">&nbsp;</div>

          <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%"
                 style="padding-top:14px;">
            <tr>
              <td valign="top" style="font-family:Arial,Helvetica,sans-serif;font-size:12px;
                         color:{TICKET_MUTED};padding:0 10px 9px 0;white-space:nowrap;">{kind_word}</td>
              <td valign="top" align="right" style="font-family:Arial,Helvetica,sans-serif;
                         font-size:12px;font-weight:bold;color:{TICKET_INK};padding:0 0 9px;">{event_title}</td>
            </tr>
            <tr>
              <td valign="top" style="font-family:Arial,Helvetica,sans-serif;font-size:12px;
                         color:{TICKET_MUTED};padding:0 10px 9px 0;">Name</td>
              <td valign="top" align="right" style="font-family:Arial,Helvetica,sans-serif;
                         font-size:12px;font-weight:bold;color:{TICKET_INK};padding:0 0 9px;">{name}</td>
            </tr>
            <tr>
              <td valign="top" style="font-family:Arial,Helvetica,sans-serif;font-size:12px;
                         color:{TICKET_MUTED};padding:0 10px 0 0;">Email</td>
              <td valign="top" align="right" style="font-family:Arial,Helvetica,sans-serif;
                         font-size:12px;font-weight:bold;color:{TICKET_INK};
                         padding:0;word-break:break-all;">{to_email}</td>
            </tr>
          </table>

          <div style="text-align:center;padding:20px 0 0;font-family:Arial,Helvetica,sans-serif;
                      font-size:9px;font-weight:bold;letter-spacing:1.2px;color:{TICKET_MUTED};">
            YOU ARE ON THE LIST</div>

          <table role="presentation" cellpadding="0" cellspacing="0" border="0" align="center"
                 style="margin:12px auto 0;">
            <tr>{barcode}</tr>
          </table>
          <div style="text-align:center;font-family:'Courier New',Courier,monospace;font-size:9px;
                      letter-spacing:1.4px;color:{TICKET_MUTED};padding:6px 0 0;">{ref}</div>

        </td></tr>
      </table>

      <!-- Torn edge, cut into the foot of the slip -->
      <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%"
             class="slip" bgcolor="{TICKET_PAPER}"
             style="width:100%;background:{TICKET_PAPER};">
        <tr>{teeth}</tr>
      </table>
    </td></tr>

    {meet_block}

    <tr><td style="padding:24px 6px 0;font-family:Arial,Helvetica,sans-serif;font-size:13px;
                   line-height:1.6;color:#5b5147;">
      We will send the joining link and venue details before the {kind_label} begins.
      Questions? Reply to this email or write to contact@tiesverse.com.
    </td></tr>

    <tr><td style="padding:18px 6px 0;font-family:Arial,Helvetica,sans-serif;font-size:11px;
                   line-height:1.6;color:#9a8f83;">
      &copy; Tiesverse &middot; India&#39;s leading youth-led organisation in research, media
      &amp; technology.
    </td></tr>

  </table>

</td></tr>
</table>
</body>
</html>"""

        html_body = render_event_email(
            event_title=raw_title, heading='Your seat is confirmed',
            message='Your registration is confirmed. Keep this email for your records. We will send joining details before the session.',
            name=raw_name, date=raw_date, time=event_time, button_label='View event details',
            button_url=f'https://tiesverse.com/{"webinars" if event_type == "webinar" else "workshops" if event_type == "workshop" else "events"}/{slugify(raw_title)}',
            eyebrow=kind_label.upper(),
        )
        text_body = (
            f"Hi {raw_name},\n\n"
            f"You're registered for: {raw_title}\n"
            + (f"Date: {raw_date}\n" if raw_date else "")
            + (f"Time: {event_time}\n" if event_time else "")
            + (f"Join link: {meeting_link}\n" if meeting_link else "")
            + "\nWe'll email you the joining link / venue details before the event.\n\n"
            "Questions? contact@tiesverse.com\n\n— Tiesverse"
        )

        ses.send_email(
            Source=from_email,
            Destination={'ToAddresses': [to_email]},
            Message={
                'Subject': {'Data': f'Confirmed: {event_title}'},
                'Body': {
                    'Text': {'Data': text_body},
                    'Html': {'Data': html_body},
                },
            },
        )
        logger.info('Confirmation email sent to %s for "%s"', to_email, event_title)
        return True
    except Exception as exc:
        logger.error('SES send failed for %s: %s', to_email, exc)
        return False


def send_payment_reminder(to_email, name, event_title, event_url, *, discount_amount=None,
                          coupon_code='', marketing=False, event_type='webinar'):
    """Email an abandoned/failed payer a link to finish their webinar payment.
    Silently returns False if SES is not configured — never raises."""
    key_id = getattr(settings, 'AWS_SES_ACCESS_KEY_ID', '') or getattr(settings, 'AWS_ACCESS_KEY_ID', '')
    secret = getattr(settings, 'AWS_SES_SECRET_ACCESS_KEY', '') or getattr(settings, 'AWS_SECRET_ACCESS_KEY', '')
    region = getattr(settings, 'AWS_SES_REGION', 'ap-south-1')
    from_email = sender_for_kind(event_type)
    if not all([key_id, secret, from_email]):
        logger.warning('SES not configured — skipping payment reminder to %s', to_email)
        return False
    try:
        import boto3
        ses = boto3.client('ses', region_name=region, aws_access_key_id=key_id, aws_secret_access_key=secret)
        try:
            from .views import _find_event_registration
            from .joining_email import event_labels
            ev = _find_event_registration(event_key=event_title)
            date_label, time_label, _ = event_labels(ev) if ev is not None else ('', '', '')
        except Exception:  # noqa: BLE001
            date_label, time_label = '', ''
        offer = (f'Use your personal code {coupon_code} to save ₹{discount_amount}.'
                 if coupon_code and discount_amount else '')
        contact, unsub = None, ''
        if marketing:
            from accounts_app.models import MailContact
            from accounts_app.unsubscribe import get_or_create_contact, unsubscribe_link
            contact = get_or_create_contact(to_email, name=name)
            if not contact or contact.status != MailContact.ACTIVE:
                return False
            unsub = unsubscribe_link(contact)
        html_body = render_event_email(
            event_title=event_title, heading='Complete your registration', name=name,
            message='Your payment was not completed, so your seat is not confirmed yet.',
            date=date_label, time=time_label,
            button_label='Complete payment', button_url=event_url,
            detail_rows=(('Your discount', f'₹{discount_amount}'), ('Your code', coupon_code))
            if offer else (),
            note='Already paid? Please ignore this email.',
            unsubscribe_url=unsub,
            eyebrow=str(event_type or 'webinar').upper(),
        )
        text_body = (
            f"Hi {name or 'there'},\n\n"
            f"Your payment for {event_title} wasn't completed, so your spot isn't confirmed yet.\n"
            + (f"Date: {date_label}\n" if date_label else '')
            + (f"Time: {time_label}\n" if time_label else '')
            + f"Complete it here: {event_url}\n\n"
            + (offer + '\n' if offer else '')
            + "Already paid? Please ignore this. Questions? contact@tiesverse.com\n\n- Tiesverse"
        )
        if marketing:
            from accounts_app.unsubscribe import unsubscribe_headers
            from config.email_utils import send_email
            if unsub:
                text_body += f'\nUnsubscribe: {unsub}\n'
            return bool(send_email(
                to_email, f'Complete your registration for {event_title}', html_body,
                text_body=text_body, from_email=from_email, enabled=True,
                headers=unsubscribe_headers(contact),
            ))
        ses.send_email(
            Source=from_email,
            Destination={'ToAddresses': [to_email]},
            Message={'Subject': {'Data': f'Complete your registration for {event_title}'},
                     'Body': {'Text': {'Data': text_body}, 'Html': {'Data': html_body}}},
        )
        logger.info('Payment reminder sent to %s for "%s"', to_email, event_title)
        return True
    except Exception as exc:
        logger.error('SES payment reminder failed for %s: %s', to_email, exc)
        return False
