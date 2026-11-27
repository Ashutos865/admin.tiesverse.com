"""Queue one newsletter email when a WordPress article is first published.

The first successful scan acknowledges the existing catalogue. Later scans
only queue unseen, recently published posts. The campaign worker sends mail;
this command never sends from the scheduler process.
"""

from datetime import timedelta, timezone as utc_timezone

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts_app.announce import render, subject_for, template
from accounts_app.management.commands.notify_subscribers import _strip
from accounts_app.models import EmailCampaign, EmailSendLog, MailContact, NewsletterNotice
from accounts_app.newsletter import NEWSLETTER_EVENT
from accounts_app.campaign_jobs import enqueue_campaign
from config.email_templates import resolve_from
from config.newsroom import _simplify

INITIAL_LOOKBACK_DAYS = 7
SCAN_OVERLAP_HOURS = 24
SEED_REF = 'auto-articles-v1'
PAGE_SIZE = 30


def published_articles(cutoff):
    base = (getattr(settings, 'WORDPRESS_URL', '') or '').rstrip('/')
    if not base:
        raise CommandError('WORDPRESS_URL is not configured; article notifications were not scanned.')

    articles = []
    for page in range(1, 101):
        try:
            response = requests.get(
                f'{base}/wp-json/wp/v2/posts',
                params={'status': 'publish', 'per_page': PAGE_SIZE, 'page': page,
                        'after': cutoff.isoformat(),
                        '_embed': 1, 'orderby': 'date', 'order': 'desc'},
                timeout=25,
            )
            response.raise_for_status()
            rows = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise CommandError(f'WordPress article scan failed on page {page}: {exc}') from exc
        if not isinstance(rows, list):
            raise CommandError('WordPress article scan returned an unexpected response.')

        for raw in rows:
            if raw.get('status') not in (None, 'publish'):
                continue
            date_raw = str(raw.get('date_gmt') or '')
            when = parse_datetime(date_raw) if date_raw else None
            if when is None:
                continue
            if timezone.is_naive(when):
                when = when.replace(tzinfo=utc_timezone.utc)
            if when < cutoff:
                continue
            post = _simplify(raw)
            if not post.get('id') or not post.get('link') or not post.get('title'):
                continue
            articles.append({
                'ref': str(post['id']), 'title': _strip(post['title'], 300),
                'url': post['link'], 'image': post.get('image') or '',
                'excerpt': _strip(post.get('excerpt')), 'published_at': when,
            })

        last_date = parse_datetime(str(rows[-1].get('date_gmt') or '')) if rows else None
        if last_date and timezone.is_naive(last_date):
            last_date = last_date.replace(tzinfo=utc_timezone.utc)
        if len(rows) < PAGE_SIZE or (last_date and last_date < cutoff):
            break
        total_pages = response.headers.get('X-WP-TotalPages')
        if total_pages and page >= int(total_pages):
            break
    else:
        raise CommandError('WordPress article scan exceeded 100 pages; no notices were queued.')
    return sorted(articles, key=lambda article: article['published_at'])


def notice_defaults(article):
    return {
        'title': article['title'], 'url': article['url'],
        'image': article['image'], 'excerpt': article['excerpt'],
        'published_at': article['published_at'], 'sent_count': 0,
    }


def active_subscribers(article):
    people = (MailContact.objects.filter(status=MailContact.ACTIVE,
                                         events__event_key=NEWSLETTER_EVENT)
              .filter(Q(events__registered_at__lte=article['published_at']) |
                      Q(events__registered_at__isnull=True))
              .distinct().order_by('id'))
    already_sent = set(EmailSendLog.objects.filter(
        event_key=f'article:{article["ref"]}',
        status__in=['sent', 'delivered', 'bounced', 'complained'],
    ).filter(Q(context='campaign') | Q(context='newsletter_announce'))
                       .values_list('recipient_email', flat=True))
    return [person for person in people if person.email not in already_sent]


def queue_article(article):
    ref = article['ref']
    with transaction.atomic():
        _, created = NewsletterNotice.objects.get_or_create(
            kind='article', ref=ref, defaults=notice_defaults(article))
        if not created:
            return None

        # A manual broadcast may have been queued immediately before this scan.
        pending = EmailCampaign.objects.filter(
            job_config__event_key=f'article:{ref}', status__in=['queued', 'running']).exists()
        if pending:
            return None

        people = active_subscribers(article)
        if not people:
            return 0

        item = {
            'label': 'New article', 'title': article['title'],
            'excerpt': article['excerpt'], 'image': article['image'],
            'site_url': article['url'], 'site_cta': 'Read full article',
            'direct_url': '', 'direct_cta': '',
        }
        tpl = template()
        subject = subject_for(item)
        source = resolve_from(tpl)
        body = render(item, '{{name}}', track=False)
        campaign = EmailCampaign.objects.create(
            name=f'New article: {article["title"]}'[:200],
            template_key=tpl.key, template_name=tpl.name,
            subject=subject, from_name=tpl.from_name or 'Tiesverse',
            from_email=source, body_html=body,
            recipient_count=len(people), status='queued', created_by='scheduler',
        )
        enqueue_campaign(campaign.id, {
            'recipients': [{'email': person.email, 'name': person.name or 'there'} for person in people],
            'defaults': {}, 'subject_src': subject, 'body_src': body,
            'source': source, 'reply_to': None, 'list_headers': True,
            'text_only': False, 'email_field': 'email', 'actor': 'scheduler',
            'tpl_key': tpl.key, 'tpl_name': tpl.name, 'certificate': None,
            'event_key': f'article:{ref}', 'event_type': 'newsletter',
            'require_newsletter_opt_in': True,
        })
        return len(people)


class Command(BaseCommand):
    help = 'Queue newly published WordPress articles for opted-in newsletter subscribers.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Scan and report without changing the database.')

    def handle(self, *args, **options):
        scan_started = timezone.now()
        marker = NewsletterNotice.objects.filter(kind='seed', ref=SEED_REF).first()
        cutoff = ((marker.published_at or marker.created_at) - timedelta(hours=SCAN_OVERLAP_HOURS)
                  if marker else scan_started - timedelta(days=INITIAL_LOOKBACK_DAYS))
        articles = published_articles(cutoff)
        if marker is None:
            if options['dry_run']:
                self.stdout.write(f'Would acknowledge {len(articles)} existing articles without sending.')
                return
            with transaction.atomic():
                for article in articles:
                    NewsletterNotice.objects.get_or_create(
                        kind='article', ref=article['ref'], defaults=notice_defaults(article))
                NewsletterNotice.objects.get_or_create(
                    kind='seed', ref=SEED_REF,
                    defaults={'title': 'Automatic article notifications initialized',
                              'url': 'https://ties.tiesverse.com', 'sent_count': 0,
                              'published_at': scan_started},
                )
            self.stdout.write(f'Acknowledged {len(articles)} existing articles; no emails queued.')
            return

        known = set(NewsletterNotice.objects.filter(
            kind='article', ref__in=[article['ref'] for article in articles])
            .values_list('ref', flat=True))
        unseen = [article for article in articles if article['ref'] not in known]
        if options['dry_run']:
            self.stdout.write(f'Would queue {len(unseen)} new article(s).')
            return
        queued = 0
        for article in unseen:
            recipients = queue_article(article)
            if recipients:
                queued += 1
                self.stdout.write(f'Article {article["ref"]}: queued for {recipients} subscriber(s).')
            elif recipients == 0:
                self.stdout.write(f'Article {article["ref"]}: recorded; no eligible subscribers.')
        marker.published_at = scan_started
        marker.save(update_fields=['published_at'])
        self.stdout.write(f'Scanned {len(articles)} article(s); queued {queued} campaign(s).')
