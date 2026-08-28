"""Announce ONE published item to the newsletter, on the sender's command.

The automatic digest is off: nothing reaches a subscriber unless somebody in
the admin presses Broadcast on a particular post or report. That press queues
this email, about that item alone.

The sending itself is handed to the always-on campaign worker, not done in the
web request: a list of several thousand takes half an hour to send politely,
and a browser request is cut off after two minutes. Pressing Broadcast is
therefore a decision, not a wait — close the tab, sign out, restart the server,
and the send still finishes. Progress and cancellation live on the campaign
row, in the admin's Emails screen, like every other bulk send.

The email carries up to two buttons. When the item has its own link (a YouTube
film, an Instagram post, a product site) that comes first, because it is where
the work actually lives; the Tiesverse page follows. An item without its own
link gets one button.

  POST /api/mail/announce/   {kind, ref, test_to?}
       kind: blog | research | media | tech | article
       ref:  slug (blog, research) or id (media, tech, article)
       test_to: send one copy there and log nothing
  GET  /api/mail/announce/?kind=&ref=     what would be sent, and to how many
"""
import html as _html
import logging
import time

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import EmailSendLog, EmailTemplate, MailContact, MailContactEvent, NewsletterNotice
from .newsletter import NEWSLETTER_EVENT, _send_with_unsubscribe

logger = logging.getLogger(__name__)

SITE = 'https://www.tiesverse.com'
# Where a counted link comes back to. The mail subdomain proxies /api/mail/ to
# this same backend, and it is the domain a reader expects to see in an email —
# "admin" in a hovered link looks wrong and invites distrust. Unsubscribe links
# already live on this host.
ADMIN = 'https://mail.tiesverse.com'
DB = 'turso_db'
TPL_KEY = 'custom_newsletter_announce'
CONTEXT = 'newsletter_announce'
SEND_GAP_SECONDS = 0.12
# A list this size is mostly people who registered for an event rather than
# asking for a newsletter. Mail servers judge a sender by how a send *arrives*,
# so it goes out in batches with a pause between them rather than as one burst:
# the same reach, spread over an hour or two, which is what protects delivery
# for everything else (webinar joining links included).
# The worker paces itself against the live SES rate; these remain as the shape
# of a polite send for anything that sends here directly (the test copy).
BATCH_SIZE = 200
BATCH_PAUSE_SECONDS = 90


def tagged(url, kind, ref, placement):
    """The same address, marked so Analytics can attribute the visit.

    Only our own pages are tagged: adding parameters to somebody else's link
    (a YouTube video, a partner's site) is at best noise and at worst breaks
    their routing.
    """
    if not url or 'tiesverse.com' not in url:
        return url
    from urllib.parse import urlencode, urlparse, parse_qsl, urlunparse
    parts = urlparse(url)
    q = dict(parse_qsl(parts.query))
    q.setdefault('utm_source', 'newsletter')
    q.setdefault('utm_medium', 'email')
    q.setdefault('utm_campaign', f'{kind}-{ref}'[:60])
    q.setdefault('utm_content', placement)
    return urlunparse(parts._replace(query=urlencode(q)))


def _url(raw):
    """An address typed without a scheme (vyomalabs.ai) is not a link an email
    client can open: it resolves against the message itself and the button
    dies. Anything that is not obviously a path gets https://."""
    u = str(raw or '').strip()
    if not u:
        return ''
    if u.startswith(('http://', 'https://', 'mailto:')):
        return u
    if u.startswith('/'):
        return SITE + u
    return 'https://' + u.lstrip('/')


# ── what to say about each kind of thing ─────────────────────────────────────
def _blog(ref):
    from tiesverse_app.models import BlogPost
    p = BlogPost.objects.using(DB).filter(slug=ref, status='published').first()
    if not p:
        return None
    return {'label': 'New blog post', 'title': p.title, 'excerpt': p.dek or '',
            'image': p.cover_url or '', 'site_url': _url(f'{SITE}/blog/{p.slug}'),
            'site_cta': 'Read full post', 'direct_url': '', 'direct_cta': ''}


def _research(ref):
    from tiesverse_app.models import ResearchReport
    r = ResearchReport.objects.using(DB).filter(slug=ref, is_active=True).first()
    if not r:
        return None
    kind = (r.kind or 'report').strip().lower()
    return {'label': f'New {kind}', 'title': r.title, 'excerpt': r.dek or '',
            'image': r.cover_url or '', 'site_url': _url(f'{SITE}/research/{r.slug}'),
            'site_cta': f'Read the full {kind}',
            'direct_url': _url(r.source_url), 'direct_cta': 'Open the source'}


def _media(ref):
    from tiesverse_app.models import MediaPost
    m = MediaPost.objects.using(DB).filter(pk=ref, is_active=True).first()
    if not m:
        return None
    images = m.images if isinstance(m.images, list) else []
    tags = m.tags if isinstance(m.tags, list) else []
    direct = _url(m.link)
    host = direct.split('/')[2].replace('www.', '') if direct.count('/') > 2 else ''
    cta = 'Watch on YouTube' if 'youtu' in host else ('View on Instagram' if 'instagram' in host
                                                      else (f'View on {host}' if host else ''))
    return {'label': 'New from the newsroom', 'title': m.title,
            'excerpt': ', '.join(t.title() for t in tags), 'image': (images[0] if images else ''),
            'site_url': f'{SITE}/media', 'site_cta': 'See it on Tiesverse',
            'direct_url': direct, 'direct_cta': cta}


def _tech(ref):
    from tiesverse_app.models import TechProduct
    t = TechProduct.objects.using(DB).filter(pk=ref, is_active=True).first()
    if not t:
        return None
    return {'label': 'New from the tech team', 'title': t.name, 'excerpt': t.description or '',
            'image': t.image_url or '', 'site_url': f'{SITE}/technology',
            'site_cta': 'See it on Tiesverse',
            'direct_url': _url(t.cta_url), 'direct_cta': (t.cta_label or 'Take a look')}


def _article(ref):
    import requests
    from django.conf import settings
    from config.newsroom import _simplify
    base = (getattr(settings, 'WORDPRESS_URL', '') or '').rstrip('/')
    if not base:
        return None
    try:
        r = requests.get(f'{base}/wp-json/wp/v2/posts/{ref}', params={'_embed': 1}, timeout=20)
        if not r.ok:
            return None
        a = _simplify(r.json())
    except Exception:  # noqa: BLE001
        return None
    import re
    strip = lambda h, n=220: (lambda t: (t[:n].rsplit(' ', 1)[0] + '...') if len(t) > n else t)(
        re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', _html.unescape(str(h or '')))).strip())
    return {'label': 'New article', 'title': strip(a['title'], 300), 'excerpt': strip(a['excerpt']),
            'image': a.get('image') or '', 'site_url': _url(a['link']), 'site_cta': 'Read full article',
            'direct_url': '', 'direct_cta': ''}


LOADERS = {'blog': _blog, 'research': _research, 'media': _media, 'tech': _tech, 'article': _article}


def load_item(kind, ref):
    fn = LOADERS.get(str(kind or '').strip().lower())
    return fn(str(ref).strip()) if fn else None


# ── the email ────────────────────────────────────────────────────────────────
def _button(url, text, primary=True):
    bg = '#09090b' if primary else '#ffffff'
    fg = '#ffffff' if primary else '#09090b'
    border = '' if primary else 'border:1px solid #d4d4d8;'
    # quote=False: an ampersand between query parameters must stay an
    # ampersand. Escaped to &amp; it reaches some clients as part of the
    # parameter name, and the UTM tags arrive mangled.
    return (f'<td style="border-radius:9px;background:{bg};{border}">'
            f'<a href="{_html.escape(url, quote=False)}" target="_blank" style="display:inline-block;padding:11px 22px;'
            f'font-size:14px;font-weight:700;color:{fg};text-decoration:none;border-radius:9px;">'
            f'{_html.escape(text)}</a></td>')


def render(item, name, kind='', ref='', email=''):
    """One item, one picture, one line of context, and the buttons.

    Links go out through our own counter so the admin can say how many people
    clicked, without a tracking service rewriting the address to a domain the
    reader does not recognise. `email` is only hashed, never stored.
    """
    from .clicks import pixel_url, track_url
    site_url = tagged(item['site_url'], kind, ref, 'site-button')
    direct_url = tagged(item.get('direct_url') or '', kind, ref, 'direct-button')
    if kind and ref:
        site_url = track_url(ADMIN, site_url, kind, ref, 'site-button', email)
        if direct_url:
            direct_url = track_url(ADMIN, direct_url, kind, ref, 'direct-button', email)
    buttons = []
    if direct_url and item.get('direct_cta'):
        buttons.append(_button(direct_url, item['direct_cta'], primary=True))
        buttons.append('<td style="width:10px;"></td>')
        buttons.append(_button(site_url, item['site_cta'], primary=False))
    else:
        buttons.append(_button(site_url, item['site_cta'], primary=True))
    # The picture is not itself a link. Three links (image, button, button) is
    # the shape of an advert; one destination is the shape of a note.
    img = (f'<img src="{_html.escape(item["image"])}" alt="" width="452" '
           f'style="display:block;width:100%;height:auto;border-radius:10px;margin:0 0 16px 0;">'
           ) if item.get('image') else ''
    excerpt = (f'<p style="color:#52525b;font-size:14px;line-height:1.65;margin:0 0 18px 0;">'
               f'{_html.escape(item["excerpt"])}</p>') if item.get('excerpt') else ''
    pixel = (f'<img src="{pixel_url(ADMIN, kind, ref, email)}" alt="" width="1" height="1" '
             f'style="display:block;width:1px;height:1px;border:0;">') if (kind and ref) else ''
    return f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>New on Tiesverse</title></head>
<body style="margin:0;padding:30px 15px;background-color:#f4f4f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <div style="max-width:520px;margin:0 auto;background-color:#0d0f12;border-radius:28px;padding:32px 20px 24px 20px;box-sizing:border-box;">
    <div style="text-align:center;margin-bottom:24px;">
      <span style="font-size:24px;font-weight:800;color:#ffffff;letter-spacing:-0.5px;">.ties</span><span style="font-size:24px;font-weight:800;color:#ea580c;letter-spacing:-0.5px;">verse</span>
    </div>
    <div style="background-color:#ffffff;border-radius:20px;padding:30px 26px;box-sizing:border-box;">
      <p style="color:#3f3f46;font-size:15px;line-height:1.6;margin:0 0 22px 0;">Hi {_html.escape(name or 'there')},</p>
      {img}
      <p style="color:#ea580c;font-size:11px;font-weight:700;letter-spacing:1.1px;text-transform:uppercase;margin:0 0 8px 0;">{_html.escape(item['label'])}</p>
      <h1 style="color:#09090b;font-size:20px;font-weight:700;line-height:1.35;margin:0 0 12px 0;">{_html.escape(item['title'])}</h1>
      {excerpt}
      <table role="presentation" border="0" cellpadding="0" cellspacing="0"><tr>{''.join(buttons)}</tr></table>
      <p style="color:#71717a;font-size:13px;line-height:1.65;margin:20px 0 0 0;">
        If you would rather read it later, the link keeps working.
      </p>
      <hr style="border:none;border-top:1px solid #f4f4f5;margin:26px 0 16px 0;">
      <p style="margin:0;font-size:13px;color:#71717a;">Warm regards,</p>
      <p style="margin:3px 0 0 0;font-size:14px;font-weight:700;color:#18181b;">Tiesverse Team</p>
    </div>
    <div style="text-align:center;margin:18px 0 0 0;">
      <p style="font-size:11px;color:#71717a;margin:0;">Questions? Write to <a href="mailto:support@tiesverse.com" style="color:#ea580c;text-decoration:underline;">support@tiesverse.com</a></p>
    </div>
  </div>
  {pixel}
</body></html>'''


def _stats(kind, ref):
    """How the last broadcast of this item did, if there was one."""
    try:
        from .clicks import stats_for
        st = stats_for(kind, ref)
        st['last_at'] = st['last_at'].isoformat() if st.get('last_at') else ''
        return st
    except Exception:  # noqa: BLE001 — numbers are never worth an error page
        return None


def subject_for(item):
    """A subject in the register of a person, not a campaign.

    "New on Tiesverse: X" is the shape of every marketing blast in the inbox.
    Naming the thing, and what it is, reads as somebody telling you something.
    """
    title = (item.get('title') or '').strip()
    kind = (item.get('label') or '').lower()
    if 'blog' in kind:
        return f'{title}'[:300]
    if 'report' in kind or 'timeline' in kind or 'explainer' in kind:
        return f'{title} (our new {kind.replace("new ", "")})'[:300]
    if 'newsroom' in kind:
        return f'{title}, our latest from the newsroom'[:300]
    if 'tech' in kind:
        return f'{title} is live'[:300]
    return f'{title}'[:300]


def template():
    tpl, _ = EmailTemplate.objects.update_or_create(
        key=TPL_KEY,
        defaults=dict(
            name='Newsletter: one new piece',
            description='Sent from the admin when somebody broadcasts a single post, report, media piece or product.',
            subject='New on Tiesverse: {{title}}', from_name='Tiesverse', from_email='',
            body_html='<p>{{item}}</p>', is_enabled=True, allow_attachment=False, is_custom=True, html_mode=True,
            variables=[{'name': 'title', 'label': 'Title', 'default': ''}],
        ))
    return tpl


def subscribers():
    """Everyone the list may write to.

    There is one list, not two: the master sheet IS the audience. A person who
    registered for a webinar, applied to the Dialogue or pressed Subscribe free
    all sit in the same table, and a contact is mailable unless they said
    otherwise (unsubscribed, bounced, junk).
    """
    return list(MailContact.objects.filter(status=MailContact.ACTIVE).order_by('id'))


def opted_in_emails():
    """Addresses that arrived through Subscribe free, for the admin's own view."""
    return set(MailContactEvent.objects
               .filter(event_key=NEWSLETTER_EVENT)
               .values_list('contact__email', flat=True))


def already_sent(kind, ref):
    return {e.strip().lower() for e in EmailSendLog.objects
            .filter(context=CONTEXT, event_key=f'{kind}:{ref}', status='sent')
            .values_list('recipient_email', flat=True)}


# ── the endpoint ─────────────────────────────────────────────────────────────
@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def announce(request):
    data = request.data if request.method == 'POST' else request.query_params
    kind = str(data.get('kind') or '').strip().lower()
    ref = str(data.get('ref') or '').strip()
    if kind not in LOADERS or not ref:
        return Response({'error': 'Give a kind (blog, research, media, tech, article) and a ref.'}, status=400)

    item = load_item(kind, ref)
    if item is None:
        return Response({'error': 'That item was not found, or it is not published yet.'}, status=404)

    people = subscribers()
    done = already_sent(kind, ref)
    todo = [c for c in people if c.email.lower() not in done]

    if request.method == 'GET':
        # A send already under way is the thing somebody most wants to see, so
        # the same call that previews an item also reports its progress.
        from .models import EmailCampaign
        camp = (EmailCampaign.objects
                .filter(job_config__event_key=f'{kind}:{ref}')
                .order_by('-id').first())
        if camp is None:
            # Older campaigns, queued before job_config carried the key.
            camp = (EmailCampaign.objects
                    .filter(subject__startswith=f'New on Tiesverse: {item["title"]}'[:80])
                    .order_by('-id').first())
        progress = None
        if camp is not None:
            progress = {
                'campaign_id': camp.id,
                'status': camp.status,                     # queued | running | done | error | canceled
                'total': camp.recipient_count or 0,
                'sent': camp.sent_count or 0,
                'failed': camp.failed_count or 0,
                'skipped': camp.skipped_count or 0,
                'processed': camp.processed_count or 0,
                'updated_at': camp.updated_at.isoformat() if camp.updated_at else '',
            }
        return Response({'item': {k: item[k] for k in ('label', 'title', 'excerpt', 'image',
                                                       'site_url', 'site_cta', 'direct_url', 'direct_cta')},
                         'subscribers': len(people), 'already_sent': len(done), 'to_send': len(todo),
                         'opted_in': len(opted_in_emails()),
                         'batches': (len(todo) + BATCH_SIZE - 1) // BATCH_SIZE,
                         'batch_size': BATCH_SIZE,
                         'progress': progress,
                         'engagement': _stats(kind, ref)})

    tpl = template()
    subject = subject_for(item)

    test_to = str(data.get('test_to') or '').strip().lower()
    if test_to:
        from .unsubscribe import get_or_create_contact
        contact = MailContact.objects.filter(email=test_to).first() or get_or_create_contact(test_to, name='')
        if contact is None:
            return Response({'error': 'That test address is not valid.'}, status=400)
        ok = _send_with_unsubscribe(contact, tpl, subject,
                                    render(item, contact.name or 'there', kind, ref, contact.email),
                                    'newsletter_announce_test', event_key=f'{kind}:{ref}')
        return Response({'test': True, 'sent': ok, 'to': test_to, 'subject': subject,
                         'would_reach': len(todo)})

    if not todo:
        return Response({'sent': 0, 'already_sent': len(done),
                         'message': ('Everybody on the list has already had this one.' if done
                                     else 'There is nobody to send to yet.')})

    # The body is the same for everybody, so it is rendered once and the
    # worker only fills in the name.
    from config.email_templates import resolve_from
    from .campaign_jobs import enqueue_campaign
    from .models import EmailCampaign

    campaign = EmailCampaign.objects.create(
        name=f'{item["label"]}: {item["title"]}'[:200],
        template_key=tpl.key, template_name=tpl.name, subject=subject,
        from_name=getattr(tpl, 'from_name', '') or '', from_email=resolve_from(tpl),
        body_html=render(item, '{{name}}', kind, ref, '{{email}}'),
        recipient_count=len(todo), status='queued',
        created_by=(request.user.get_full_name() or request.user.get_username() or '')[:200],
    )
    enqueue_campaign(campaign.id, {
        'recipients': [{'email': c.email, 'name': c.name or 'there'} for c in todo],
        'defaults': {},
        'subject_src': subject,
        'body_src': render(item, '{{name}}', kind, ref, '{{email}}'),
        'source': resolve_from(tpl),
        'email_field': 'email',
        'actor': (request.user.get_username() or '')[:200],
        'tpl_key': tpl.key, 'tpl_name': tpl.name,
        'certificate': None,
        'event_key': f'{kind}:{ref}',
        'event_type': 'newsletter',
    })

    # Remember it, so the digest job can never announce the same thing again.
    NewsletterNotice.objects.update_or_create(
        kind=kind, ref=str(ref), defaults={
            'title': item['title'][:300], 'url': item['direct_url'] or item['site_url'],
            'image': item['image'], 'excerpt': item['excerpt'],
            'published_at': timezone.now(), 'sent_count': len(todo)})
    logger.info('Queued announce %s:%s for %d recipients (campaign %s)', kind, ref, len(todo), campaign.id)
    return Response({
        'queued': True, 'campaign_id': campaign.id, 'total': len(todo),
        'subscribers': len(people), 'already_sent': len(done), 'subject': subject,
        'message': (f'Sending to {len(todo)} people in the background. '
                    'You can close this page: the send continues on the server, '
                    'and progress is on the Emails screen.'),
    })
