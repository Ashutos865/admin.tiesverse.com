"""Keep a record of what the website has published, for the newsletter.

SENDING IS OFF. Subscribers are emailed only when somebody in the admin
presses Broadcast on a particular post, report or media piece (see
accounts_app/announce.py). This job still runs so that everything published
is recorded in NewsletterNotice; without that record a later Broadcast could
not tell a new piece from an old one. Pass --send to restore the old
behaviour of mailing a digest automatically.

Originally: ran from cron every 15 minutes. It looks at what the website publishes —
blog posts written in the admin (tiesverse.com/blog) and articles on the
WordPress site (the newsroom) — and mails each subscriber once per new piece.
Several pieces published between two ticks go out as one email, not several.

Memory is the NewsletterNotice table: a piece is announced only when it has
no row. The very first run therefore SEEDS the table with everything already
published and sends nothing (use --seed to do that explicitly); from then on
only genuinely new publications are mailed.

    */15 * * * *  manage.py notify_subscribers
    manage.py notify_subscribers --dry-run
    manage.py notify_subscribers --seed
    manage.py notify_subscribers --test-to you@example.com   # preview with the latest pieces
"""
import html as _html
import re
import time
from datetime import timedelta

import requests
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts_app.models import EmailSendLog, EmailTemplate, MailContact, MailContactEvent, NewsletterNotice
from accounts_app.newsletter import NEWSLETTER_EVENT, _send_with_unsubscribe

SITE = 'https://www.tiesverse.com'
LOOKBACK_DAYS = 7          # anything older than this is never announced, even if unseen
MAX_ITEMS = 5
SEND_GAP_SECONDS = 0.1
DIGEST_TPL = 'custom_newsletter_new_post'
IWT_TAG = 'iwt'


def _strip(html_text, limit=220):
    t = re.sub(r'<[^>]+>', ' ', _html.unescape(str(html_text or '')))
    t = re.sub(r'\s+', ' ', t).strip()
    return (t[:limit].rsplit(' ', 1)[0] + '…') if len(t) > limit else t


def digest_template():
    """A stub row so the digest shows in the admin's Emails list with its
    sender; the body itself is assembled per send from the pieces."""
    tpl, _ = EmailTemplate.objects.update_or_create(
        key=DIGEST_TPL,
        defaults=dict(
            name='Newsletter — New publications',
            description='Sent automatically to subscribers when a new article or blog post is published. Body is built from the pieces.',
            subject='New on Tiesverse: {{title}}', from_name='Tiesverse', from_email='',
            body_html='<p>{{items}}</p>', is_enabled=True, allow_attachment=False, is_custom=True, html_mode=True,
            variables=[{'name': 'title', 'label': 'Title', 'default': ''}, {'name': 'items', 'label': 'Items', 'default': ''}],
        ))
    return tpl


def render_digest(name, items):
    """One card per new piece: picture, kind, title, a line of why, and a
    button. Nothing else. The button is the point of the email, so it is a
    real bordered block rather than a link buried in a sentence."""
    cards = []
    for it in items:
        img = (f'<a href="{_html.escape(it["url"])}" style="text-decoration:none;">'
               f'<img src="{_html.escape(it["image"])}" alt="" width="452" '
               f'style="display:block;width:100%;height:auto;border-radius:10px;margin:0 0 14px 0;"></a>'
               ) if it.get('image') else ''
        cards.append(
            f'<div style="padding:0 0 26px 0;">{img}'
            f'<p style="color:#ea580c;font-size:11px;font-weight:700;letter-spacing:1.1px;'
            f'text-transform:uppercase;margin:0 0 8px 0;">{_html.escape(it["kind_label"])}</p>'
            f'<h2 style="color:#09090b;font-size:19px;font-weight:700;line-height:1.35;margin:0 0 10px 0;">'
            f'{_html.escape(it["title"])}</h2>'
            + (f'<p style="color:#52525b;font-size:14px;line-height:1.65;margin:0 0 14px 0;">'
               f'{_html.escape(it["excerpt"])}</p>' if it.get('excerpt') else '')
            + f'<table role="presentation" border="0" cellpadding="0" cellspacing="0"><tr>'
              f'<td style="border-radius:9px;background:#09090b;">'
              f'<a href="{_html.escape(it["url"])}" target="_blank" style="display:inline-block;'
              f'padding:11px 22px;font-size:14px;font-weight:700;color:#ffffff;text-decoration:none;'
              f'border-radius:9px;">{_html.escape(it["cta"])}</a></td></tr></table>'
              f'</div>')
    divider = '<hr style="border:none;border-top:1px solid #f4f4f5;margin:0 0 24px 0;">'
    body = divider.join(cards)
    lead = ('Something new is up on Tiesverse.' if len(items) == 1
            else f'{len(items)} new pieces are up on Tiesverse.')
    return f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>New on Tiesverse</title></head>
<body style="margin:0;padding:30px 15px;background-color:#f4f4f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <div style="max-width:520px;margin:0 auto;background-color:#0d0f12;border-radius:28px;padding:32px 20px 24px 20px;box-sizing:border-box;">
    <div style="text-align:center;margin-bottom:24px;">
      <span style="font-size:24px;font-weight:800;color:#ffffff;letter-spacing:-0.5px;">.ties</span><span style="font-size:24px;font-weight:800;color:#ea580c;letter-spacing:-0.5px;">verse</span>
    </div>
    <div style="background-color:#ffffff;border-radius:20px;padding:30px 26px;box-sizing:border-box;">
      <p style="color:#3f3f46;font-size:15px;line-height:1.6;margin:0 0 24px 0;">
        Hi {_html.escape(name or 'there')}, {lead}
      </p>
      {body}
      <hr style="border:none;border-top:1px solid #f4f4f5;margin:0 0 16px 0;">
      <p style="margin:0;font-size:13px;color:#71717a;">Warm regards,</p>
      <p style="margin:3px 0 0 0;font-size:14px;font-weight:700;color:#18181b;">Tiesverse Team</p>
    </div>
    <div style="text-align:center;margin:18px 0 0 0;">
      <p style="font-size:11px;color:#71717a;margin:0;">Questions? Write to <a href="mailto:support@tiesverse.com" style="color:#ea580c;text-decoration:underline;">support@tiesverse.com</a></p>
    </div>
  </div>
</body></html>'''


class Command(BaseCommand):
    help = 'Email newsletter subscribers about newly published articles and blog posts.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--send', action='store_true',
                            help='Actually mail the digest. Off by default: announcing is a decision, not a timer.')
        parser.add_argument('--seed', action='store_true', help='Record everything already published without mailing')
        parser.add_argument('--test-to', default='', help='Send a preview of the latest pieces to this address only (not logged)')

    # ── sources ──────────────────────────────────────────────────────────
    def candidates(self):
        """Everything published recently, from every source the website shows.

        Each entry carries the words the email needs: what kind of thing it is,
        where it lives, and what its button should say. A piece with nowhere to
        send the reader is skipped: a card with a dead button is worse than no
        card.
        """
        since = timezone.now() - timedelta(days=LOOKBACK_DAYS)
        out = []

        # Blog posts written in the admin (IWT-only posts belong to that site).
        try:
            from tiesverse_app.models import BlogPost
            for p in BlogPost.objects.using('turso_db').filter(status='published').order_by('-published_at')[:30]:
                if IWT_TAG in (p.tags or []) or not p.published_at or p.published_at < since:
                    continue
                out.append({'kind': 'blog', 'ref': p.slug, 'kind_label': 'New blog post',
                            'title': p.title, 'url': f'{SITE}/blog/{p.slug}', 'image': p.cover_url or '',
                            'excerpt': p.dek or '', 'cta': 'Read full post', 'published_at': p.published_at})
        except Exception as exc:  # noqa: BLE001
            self.stdout.write(f'blog source unavailable: {exc}')

        # Research reports and timelines (tiesverse.com/research).
        try:
            from tiesverse_app.models import ResearchReport
            for r in ResearchReport.objects.using('turso_db').filter(is_active=True).order_by('-created_at')[:20]:
                if not r.created_at or r.created_at < since:
                    continue
                out.append({'kind': 'research', 'ref': r.slug, 'kind_label': f'New {(r.kind or "report").lower()}',
                            'title': r.title, 'url': f'{SITE}/research/{r.slug}', 'image': r.cover_url or '',
                            'excerpt': r.dek or '', 'cta': 'Read the full report', 'published_at': r.created_at})
        except Exception as exc:  # noqa: BLE001
            self.stdout.write(f'research source unavailable: {exc}')

        # Media showcase (tiesverse.com/media). A post may carry its own link
        # (a reel, a film); otherwise the media page is where it lives.
        try:
            from tiesverse_app.models import MediaPost
            for m in MediaPost.objects.using('turso_db').filter(is_active=True).order_by('-created_at')[:20]:
                if not m.created_at or m.created_at < since:
                    continue
                images = m.images if isinstance(m.images, list) else []
                out.append({'kind': 'media', 'ref': str(m.id), 'kind_label': 'New from the newsroom',
                            'title': m.title, 'url': (m.link or f'{SITE}/media'),
                            'image': (images[0] if images else ''),
                            'excerpt': ', '.join(m.tags or []) if isinstance(m.tags, list) else '',
                            'cta': 'See the full work', 'published_at': m.created_at})
        except Exception as exc:  # noqa: BLE001
            self.stdout.write(f'media source unavailable: {exc}')

        # Technology products (tiesverse.com/technology).
        try:
            from tiesverse_app.models import TechProduct
            for t in TechProduct.objects.using('turso_db').filter(is_active=True).order_by('-created_at')[:20]:
                if not t.created_at or t.created_at < since:
                    continue
                out.append({'kind': 'tech', 'ref': str(t.id), 'kind_label': 'New from the tech team',
                            'title': t.name, 'url': (t.cta_url or f'{SITE}/technology'),
                            'image': t.image_url or '', 'excerpt': t.description or '',
                            'cta': (t.cta_label or 'Take a look'), 'published_at': t.created_at})
        except Exception as exc:  # noqa: BLE001
            self.stdout.write(f'tech source unavailable: {exc}')

        # Articles on the WordPress newsroom.
        base = (getattr(settings, 'WORDPRESS_URL', '') or '').rstrip('/')
        if base:
            try:
                from config.newsroom import _simplify
                r = requests.get(f'{base}/wp-json/wp/v2/posts',
                                 params={'status': 'publish', 'per_page': 10, '_embed': 1, 'orderby': 'date', 'order': 'desc'},
                                 timeout=25)
                for raw in (r.json() if r.ok else []):
                    a = _simplify(raw)
                    when = parse_datetime(str(raw.get('date_gmt') or '') + '+00:00') if raw.get('date_gmt') else None
                    if not when or when < since:
                        continue
                    out.append({'kind': 'article', 'ref': str(a['id']), 'kind_label': 'New article',
                                'title': _strip(a['title'], 300), 'url': a['link'], 'image': a.get('image') or '',
                                'excerpt': _strip(a['excerpt']), 'cta': 'Read full article', 'published_at': when})
            except Exception as exc:  # noqa: BLE001
                self.stdout.write(f'article source unavailable: {exc}')

        out = [c for c in out if c.get('url') and c.get('title')]
        out.sort(key=lambda x: x['published_at'], reverse=True)
        return out

    def subscribers(self):
        rows = (MailContactEvent.objects.filter(event_key=NEWSLETTER_EVENT, contact__status=MailContact.ACTIVE)
                .select_related('contact'))
        return [e.contact for e in rows]

    # ── entry ────────────────────────────────────────────────────────────
    def handle(self, *args, **opts):
        self.stdout.write(f'--- {timezone.now().isoformat()} ---')
        found = self.candidates()
        known = {(n.kind, n.ref) for n in NewsletterNotice.objects.filter(
            kind__in=['blog', 'article']).only('kind', 'ref')}
        new = [c for c in found if (c['kind'], c['ref']) not in known]
        tpl = digest_template()

        if opts['test_to']:
            items = (new or found)[:MAX_ITEMS]
            if not items:
                self.stdout.write('nothing published recently to preview')
                return
            contact = MailContact.objects.filter(email=opts['test_to'].strip().lower()).first()
            if contact is None:
                from accounts_app.unsubscribe import get_or_create_contact
                contact = get_or_create_contact(opts['test_to'].strip().lower(), name='Ashutosh')
            subject = f'New on Tiesverse: {items[0]["title"]}' if len(items) == 1 else f'New on Tiesverse: {len(items)} new pieces'
            ok = _send_with_unsubscribe(contact, tpl, subject, render_digest(contact.name or 'there', items), 'newsletter_test')
            self.stdout.write(f'TEST to {contact.email}: {"sent" if ok else "FAILED"} — {subject}')
            return

        # A marker row records that seeding happened, so an empty back
        # catalogue does not leave every later run believing it is the first.
        first_run = not NewsletterNotice.objects.filter(kind='seed').exists()
        if opts['seed'] or first_run:
            for c in found:
                NewsletterNotice.objects.get_or_create(kind=c['kind'], ref=c['ref'], defaults={
                    'title': c['title'][:300], 'url': c['url'], 'image': c['image'], 'excerpt': c['excerpt'],
                    'published_at': c['published_at'], 'sent_count': 0})
            NewsletterNotice.objects.get_or_create(kind='seed', ref='done', defaults={
                'title': 'Back catalogue acknowledged', 'url': SITE, 'sent_count': 0})
            self.stdout.write(f'seeded {len(found)} already-published pieces; nothing mailed')
            return

        if not new:
            self.stdout.write(f'no new publications ({len(found)} recent, all announced)')
            return

        items = new[:MAX_ITEMS]
        if not opts['send']:
            # Record them so a later Broadcast knows they are not new, and stop.
            for c in items:
                NewsletterNotice.objects.get_or_create(kind=c['kind'], ref=c['ref'], defaults={
                    'title': c['title'][:300], 'url': c['url'], 'image': c['image'],
                    'excerpt': c['excerpt'], 'published_at': c['published_at'], 'sent_count': 0})
            self.stdout.write(f'recorded {len(items)} new piece(s); sending is off '
                              '(use the admin Broadcast button, or --send for a digest)')
            return

        # Claim the pieces first so a crash mid-send cannot announce them again.
        notices = []
        for c in items:
            n, _ = NewsletterNotice.objects.get_or_create(kind=c['kind'], ref=c['ref'], defaults={
                'title': c['title'][:300], 'url': c['url'], 'image': c['image'], 'excerpt': c['excerpt'],
                'published_at': c['published_at'], 'sent_count': 0})
            notices.append(n)
        batch_key = 'nl-' + '-'.join(str(n.id) for n in notices)
        subject = (f'New on Tiesverse: {items[0]["title"]}' if len(items) == 1
                   else f'New on Tiesverse: {len(items)} new pieces')
        people = self.subscribers()
        done = {e.lower() for e in EmailSendLog.objects.filter(context='newsletter', event_key=batch_key, status='sent')
                .values_list('recipient_email', flat=True)}
        todo = [c for c in people if c.email.lower() not in done]
        self.stdout.write(f'{len(items)} new piece(s): ' + '; '.join(i['title'][:50] for i in items))
        self.stdout.write(f'subscribers: {len(people)}, to send: {len(todo)}' + (' [DRY RUN]' if opts['dry_run'] else ''))
        if opts['dry_run']:
            return
        sent = 0
        for contact in todo:
            # Logged under the batch key, which is what a re-run checks before sending.
            ok = _send_with_unsubscribe(contact, tpl, subject, render_digest(contact.name or 'there', items),
                                        'newsletter', event_key=batch_key)
            sent += 1 if ok else 0
            time.sleep(SEND_GAP_SECONDS)
        for n in notices:
            n.sent_count = sent
            n.save(update_fields=['sent_count'])
        self.stdout.write(f'sent {sent} of {len(todo)}')
