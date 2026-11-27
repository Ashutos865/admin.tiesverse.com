"""The website newsletter: "Subscribe free".

A subscriber is a MailContact — the master sheet — carrying a `newsletter`
MailContactEvent, so the same record answers three questions: who subscribed
(this module), who may be mailed at all (contact status + unsubscribe), and
who to invite to a webinar (the master-sheet audience, which reads contacts).
Nothing is stored twice.

Public:  POST /api/mail/subscribe/          {name, email, source?}
Staff:   GET  /api/mail/subscribers/?q=&page=&all=1
"""
import logging
from urllib.parse import urlsplit, urlunsplit

from django.core.cache import cache
from django.db import transaction
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import EmailSendLog, EmailTemplate, MailContact, MailContactEvent, NewsletterConsent

logger = logging.getLogger(__name__)

NEWSLETTER_EVENT = 'newsletter'
NEWSLETTER_TITLE = 'Tiesverse newsletter'
WELCOME_TPL = 'custom_newsletter_welcome'
RATE_PER_HOUR = 10
SITE = 'https://www.tiesverse.com'
NEWSLETTER_NOTICE_VERSION = 'website-newsletter-2026-11-01-v2'
NEWSLETTER_LEGACY_VERSION = 'website-newsletter-legacy-no-notice'

WELCOME_HTML = r'''<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>You're in</title></head>
<body style="margin: 0; padding: 30px 15px; background-color: #f4f4f5; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">
  <div style="max-width: 520px; margin: 0 auto; background-color: #0d0f12; border-radius: 28px; padding: 32px 20px 24px 20px; box-sizing: border-box;">
    <div style="text-align: center; margin-bottom: 24px;">
      <span style="font-size: 24px; font-weight: 800; color: #ffffff; letter-spacing: -0.5px;">.ties</span><span style="font-size: 24px; font-weight: 800; color: #ea580c; letter-spacing: -0.5px;">verse</span>
    </div>
    <div style="background-color: #ffffff; border-radius: 20px; padding: 32px 28px; text-align: left; box-sizing: border-box;">
      <p style="color: #ea580c; font-size: 11px; font-weight: 700; letter-spacing: 1.2px; text-transform: uppercase; margin: 0 0 14px 0;">Welcome to the network</p>
      <h1 style="color: #09090b; font-size: 22px; font-weight: 700; line-height: 1.3; margin: 0 0 18px 0;">You&rsquo;re in, {{name}}.</h1>
      <p style="color: #52525b; font-size: 14px; line-height: 1.7; margin: 0 0 14px 0;">
        Thanks for subscribing to Tiesverse. From now on, every new article, blog post and piece of research we publish lands in this inbox &mdash; rigorous, unfiltered, and unmistakably ours.
      </p>
      <p style="color: #52525b; font-size: 14px; line-height: 1.7; margin: 0 0 24px 0;">
        Until the next one arrives, here is where the writing lives:
      </p>
      <table role="presentation" border="0" cellpadding="0" cellspacing="0" style="margin-bottom: 8px;">
        <tr>
          <td style="border-radius: 10px; background-color: #09090b;">
            <a href="https://www.tiesverse.com/newsroom" target="_blank" style="display: inline-block; padding: 12px 24px; font-size: 14px; font-weight: 600; color: #ffffff; text-decoration: none; border-radius: 10px;">Read the newsroom</a>
          </td>
          <td style="width: 10px;"></td>
          <td style="border-radius: 10px; border: 1px solid #e4e4e7;">
            <a href="https://www.tiesverse.com/blog" target="_blank" style="display: inline-block; padding: 11px 22px; font-size: 14px; font-weight: 600; color: #09090b; text-decoration: none; border-radius: 10px;">The blog</a>
          </td>
        </tr>
      </table>
      <hr style="border: none; border-top: 1px solid #f4f4f5; margin: 24px 0 16px 0;">
      <p style="margin: 0; font-size: 13px; color: #71717a;">Warm regards,</p>
      <p style="margin: 3px 0 0 0; font-size: 14px; font-weight: 700; color: #18181b;">Tiesverse Team</p>
    </div>
    <div style="text-align: center; margin: 18px 0 0 0;">
      <p style="font-size: 11px; color: #71717a; margin: 0 0 6px 0;">Questions? Write to <a href="mailto:support@tiesverse.com" style="color: #ea580c; text-decoration: underline;">support@tiesverse.com</a></p>
    </div>
  </div>
</body>
</html>
'''


def ensure_welcome_template():
    tpl, _ = EmailTemplate.objects.update_or_create(
        key=WELCOME_TPL,
        defaults=dict(
            name='Newsletter — Welcome',
            description='Sent once when somebody subscribes on the website. Token: name.',
            subject='You’re in — welcome to Tiesverse',
            from_name='Tiesverse', from_email='',
            body_html=WELCOME_HTML, is_enabled=True, allow_attachment=False, is_custom=True, html_mode=True,
            variables=[{'name': 'name', 'label': 'Name', 'default': 'there'}],
        ))
    return tpl


def _client_ip(request):
    fwd = request.META.get('HTTP_X_FORWARDED_FOR', '')
    return (fwd.split(',')[0].strip() if fwd else request.META.get('REMOTE_ADDR', '')) or '0.0.0.0'


def _consent_source(request, reported_path, fallback):
    page = urlsplit(request.META.get('HTTP_REFERER', ''))
    if page.scheme != 'https' or page.hostname not in {'tiesverse.com', 'www.tiesverse.com'}:
        page = urlsplit(request.META.get('HTTP_ORIGIN', ''))
    if page.scheme == 'https' and page.hostname in {'tiesverse.com', 'www.tiesverse.com'}:
        path = reported_path if reported_path.startswith('/') and not reported_path.startswith('//') else page.path
        category = urlsplit(path).path.strip('/').split('/', 1)[0]
        if category in {'newsroom', 'blog', 'research', 'events', 'webinars', 'workshops', 'contact'}:
            return urlunsplit(('https', page.hostname, '/' + category, '', ''))
        return urlunsplit(('https', page.hostname, '/', '', ''))
    return fallback if fallback in {'website', 'cta-band', 'home-about'} else 'website'


def html_to_text(html, unsubscribe_url=''):
    """A readable plain-text version of an HTML email.

    A message sent as HTML alone is one of the plainest signals of bulk mail
    there is: ordinary correspondence carries both parts. This keeps the words
    and the links and throws away the layout.
    """
    import re
    t = re.sub(r'(?is)<(script|style).*?</\1>', ' ', html or '')
    # Keep a link's text and its address, the way a person would write it out.
    t = re.sub(r'(?is)<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>',
               lambda m: f'{re.sub(r"<[^>]+>", "", m.group(2)).strip()}: {m.group(1)}', t)
    t = re.sub(r'(?i)<br\s*/?>', '\n', t)
    t = re.sub(r'(?i)</(p|div|h1|h2|h3|tr|table)>', '\n\n', t)
    t = re.sub(r'<[^>]+>', ' ', t)
    import html as _h
    t = _h.unescape(t)
    t = re.sub(r'[ \t]+', ' ', t)
    t = re.sub(r'\n\s*\n\s*\n+', '\n\n', t).strip()
    if unsubscribe_url and unsubscribe_url not in t:
        t += f'\n\nTo stop receiving these: {unsubscribe_url}'
    return t


def _send_with_unsubscribe(contact, tpl, subject, body, context, event_key=NEWSLETTER_EVENT,
                           reply_to=None, from_email=None, list_headers=True, text_only=False):
    """Send one templated email to a contact with the unsubscribe headers and
    footer every marketing message carries; logs it.

    `from_email` overrides the template's sender (the plain newsletter edition
    sends as a named person); `reply_to` sets where a reply lands. The footer
    is only appended when the body does not already carry the unsubscribe
    link - the same rule the broadcast worker applies - so a test copy and the
    real send look the same and never show the link twice.

    `list_headers=False` leaves out List-Unsubscribe and its one-click
    partner. They are the loudest "mailing list" signal a message can carry,
    and Gmail requires them only above 5,000 messages a day to Gmail; our
    busiest day to every provider combined was under 4,000. The visible
    unsubscribe line in the body stays regardless, so opting out never gets
    harder. `text_only=True` sends a single text/plain message with no HTML
    part at all - the shape of a note from a person's mail client.
    """
    from config.email_templates import resolve_from
    from config.email_utils import send_email
    from .unsubscribe import unsubscribe_headers, unsubscribe_link
    if not MailContact.objects.filter(pk=contact.pk, status=MailContact.ACTIVE).exists():
        return False
    headers = (unsubscribe_headers(contact) or None) if list_headers else None
    url = unsubscribe_link(contact)
    if url and url not in body:
        footer = ('<div style="margin-top:28px;padding-top:16px;border-top:1px solid #e5e7eb;'
                  'font-family:Arial,sans-serif;font-size:12px;line-height:1.5;color:#6b7280;'
                  'text-align:center">You are receiving this because you subscribed at tiesverse.com.'
                  f'<br><a href="{url}" style="color:#6b7280;text-decoration:underline">Unsubscribe</a></div>')
        body = body.replace('</body>', footer + '</body>', 1) if '</body>' in body else body + footer
    res = send_email(contact.email, subject, '' if text_only else body,
                     text_body=html_to_text(body, url),
                     from_email=from_email or resolve_from(tpl), enabled=True, detailed=True,
                     headers=headers, reply_to=reply_to)
    ok = bool(res.get('ok')) if isinstance(res, dict) else bool(res)
    EmailSendLog.objects.create(
        recipient_email=contact.email, recipient_name=contact.name or '', template_key=tpl.key,
        template_name=tpl.name, subject=subject[:300], context=context[:40], event_key=str(event_key)[:200],
        event_type='newsletter', status='sent' if ok else 'failed',
        error=str((res.get('error') if isinstance(res, dict) else '') or '')[:500],
        message_id=str((res.get('message_id') if isinstance(res, dict) else '') or '')[:200], sent_by='newsletter')
    if ok:
        contact.last_mailed_at = timezone.now()
        contact.save(update_fields=['last_mailed_at'])
    return ok


@api_view(['POST'])
@permission_classes([AllowAny])
def subscribe(request):
    data = request.data or {}
    # A bot fills every field; a person never sees this one.
    if str(data.get('website') or '').strip():
        return Response({'ok': True})
    email = str(data.get('email') or '').strip().lower()
    name = str(data.get('name') or '').strip()[:200]
    source = str(data.get('source') or '').strip()[:120]
    source_page = str(data.get('source_page') or '')[:300]
    notice_version = (NEWSLETTER_NOTICE_VERSION if data.get('notice_version') == NEWSLETTER_NOTICE_VERSION
                      else NEWSLETTER_LEGACY_VERSION)
    try:
        validate_email(email)
    except ValidationError:
        return Response({'error': 'Please enter a valid email address.'}, status=400)

    key = f'nl_sub:{_client_ip(request)}'
    hits = cache.get(key, 0)
    if hits >= RATE_PER_HOUR:
        return Response({'error': 'Too many attempts. Please try again in a while.'}, status=429)
    cache.set(key, hits + 1, 3600)

    from .unsubscribe import get_or_create_contact
    with transaction.atomic():
        contact = get_or_create_contact(email, name=name, utm_source='newsletter', utm_medium='website',
                                        referrer=source or 'website subscribe')
        if contact is None:
            return Response({'error': 'Please enter a valid email address.'}, status=400)
        if contact.status == MailContact.UNSUBSCRIBED:
            MailContact.objects.filter(pk=contact.pk, status=MailContact.UNSUBSCRIBED).update(
                status=MailContact.ACTIVE, status_reason='Subscribed again on the website',
                status_changed_at=timezone.now())
            contact.refresh_from_db()

        _, new = MailContactEvent.objects.update_or_create(
            contact=contact, event_key=NEWSLETTER_EVENT,
            defaults={'event_title': NEWSLETTER_TITLE, 'event_date': '', 'registered_at': timezone.now()})
        NewsletterConsent.objects.create(
            contact=contact, notice_version=notice_version,
            source_page=_consent_source(request, source_page, source))
    if new and contact.status == MailContact.ACTIVE:
        try:
            from config.email_templates import render_tokens
            tpl = ensure_welcome_template()
            ctx = {'name': (name.split(' ')[0] if name else 'there')}
            _send_with_unsubscribe(contact, tpl, render_tokens(tpl.subject, ctx),
                                   render_tokens(tpl.body_html, ctx), 'newsletter_welcome')
        except Exception as exc:  # noqa: BLE001 — the subscription stands even if the welcome fails
            logger.warning('Newsletter welcome failed for %s: %s', email, exc)
    return Response({'ok': True, 'already': not new})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def subscribers(request):
    """The mailing list: every contact, however they arrived.

    There is one list, not two. Somebody who pressed Subscribe free, somebody
    who registered for a webinar and somebody imported from a spreadsheet are
    the same kind of row here, because they are the same kind of person to the
    mail that goes out. `via` says how each one came in, and `opted_in` marks
    the ones who asked for the newsletter by name.

    ?q=      search name or email          ?status=active|unsubscribed|bounced|junk
    ?via=newsletter|webinar|iwt            ?all=1 for the whole list (export)
    """
    q = str(request.GET.get('q') or '').strip().lower()
    status = str(request.GET.get('status') or '').strip().lower()
    via = str(request.GET.get('via') or '').strip().lower()

    qs = MailContact.objects.all().order_by('-created_at', '-id')
    if status and status != 'all':
        qs = qs.filter(status=status)
    if q:
        from django.db.models import Q
        qs = qs.filter(Q(email__icontains=q) | Q(name__icontains=q))
    if via == 'newsletter':
        qs = qs.filter(events__event_key=NEWSLETTER_EVENT)
    elif via == 'iwt':
        qs = qs.filter(events__event_key__startswith='iwt-')
    elif via == 'webinar':
        qs = qs.exclude(events__event_key=NEWSLETTER_EVENT).filter(events__isnull=False)
    qs = qs.distinct()

    total = MailContact.objects.count()
    active = MailContact.objects.filter(status=MailContact.ACTIVE).count()
    opted = MailContactEvent.objects.filter(event_key=NEWSLETTER_EVENT).count()
    count = qs.count()

    if str(request.GET.get('all') or '') in ('1', 'true'):
        page, per_page = 1, max(count, 1)
    else:
        per_page = min(max(int(request.GET.get('per_page') or 100), 1), 500)
        page = max(int(request.GET.get('page') or 1), 1)
    start = (page - 1) * per_page
    rows_qs = qs[start:start + per_page].prefetch_related('events')

    rows = []
    for c in rows_qs:
        events = list(c.events.all())
        newsletter = next((e for e in events if e.event_key == NEWSLETTER_EVENT), None)
        # How they came in, in the words somebody would use out loud.
        if newsletter:
            via_label = 'Subscribed on the website'
        elif any(e.event_key.startswith('iwt-') for e in events):
            via_label = 'IWT Dialogue'
        elif events:
            via_label = events[0].event_title or 'Webinar'
        else:
            via_label = 'Imported'
        joined = newsletter.registered_at if newsletter else c.created_at
        rows.append({
            'email': c.email, 'name': c.name or '',
            'status': c.status, 'status_reason': c.status_reason or '',
            'opted_in': bool(newsletter),
            'via': via_label,
            'events': len(events),
            'subscribed_at': joined.isoformat() if joined else '',
            'last_mailed_at': c.last_mailed_at.isoformat() if c.last_mailed_at else '',
            'source': c.referrer or c.utm_source or '',
        })
    return Response({'rows': rows, 'count': count, 'total': total, 'active': active,
                     'opted_in': opted, 'page': page,
                     'pages': max(1, -(-count // per_page))})
