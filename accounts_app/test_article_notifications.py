import json
from datetime import timedelta, timezone as utc_timezone
from unittest import mock

import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts_app.models import (EmailCampaign, EmailSendLog, MailContact,
                                 MailContactEvent, NewsletterNotice)
from accounts_app.newsletter import NEWSLETTER_EVENT


def post(post_id, published_at, status='publish'):
    return {
        'id': post_id, 'status': status,
        'title': {'rendered': f'Article {post_id}'},
        'excerpt': {'rendered': '<p>Reporting from the newsroom.</p>'},
        'link': f'https://ties.tiesverse.com/article-{post_id}/',
        'date_gmt': published_at.astimezone(utc_timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'),
    }


def wp_response(rows, status=200):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(rows).encode()
    response.headers['Content-Type'] = 'application/json'
    response.headers['X-WP-TotalPages'] = '1'
    return response


@override_settings(WORDPRESS_URL='https://wordpress.test')
class ArticleNotificationTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.now = timezone.now()
        self.posts = [post(10, self.now - timedelta(days=1))]
        patcher = mock.patch(
            'accounts_app.management.commands.queue_article_notifications.requests.get',
            side_effect=lambda *args, **kwargs: wp_response(self.posts),
        )
        self.remote = patcher.start()
        self.addCleanup(patcher.stop)

    def subscriber(self, email, *, opted_in=True, status=MailContact.ACTIVE,
                   registered_at=None):
        contact = MailContact.objects.create(
            email=email, name='Reader', status=status,
            unsubscribe_token=MailContact.new_token(),
        )
        if opted_in:
            MailContactEvent.objects.create(
                contact=contact, event_key=NEWSLETTER_EVENT,
                registered_at=registered_at or self.now - timedelta(days=2),
            )
        return contact

    def test_first_scan_seeds_without_sending_then_queues_new_article_once(self):
        self.subscriber('reader@example.test')
        call_command('queue_article_notifications', verbosity=0)
        self.assertTrue(NewsletterNotice.objects.filter(kind='article', ref='10').exists())
        self.assertEqual(EmailCampaign.objects.count(), 0)

        self.posts.insert(0, post(11, self.now - timedelta(minutes=1)))
        call_command('queue_article_notifications', verbosity=0)
        campaign = EmailCampaign.objects.get()
        self.assertEqual(campaign.status, 'queued')
        self.assertEqual(campaign.job_config['event_key'], 'article:11')
        self.assertTrue(campaign.job_config['require_newsletter_opt_in'])
        self.assertEqual(campaign.job_config['recipients'][0]['email'], 'reader@example.test')
        self.assertIn('Article 11', campaign.subject)
        self.assertIn('https://ties.tiesverse.com/article-11/', campaign.body_html)

        call_command('queue_article_notifications', verbosity=0)
        self.assertEqual(EmailCampaign.objects.count(), 1)

    def test_only_existing_active_newsletter_subscribers_are_queued(self):
        call_command('queue_article_notifications', verbosity=0)
        self.subscriber('eligible@example.test')
        self.subscriber('webinar@example.test', opted_in=False)
        self.subscriber('unsubscribed@example.test', status=MailContact.UNSUBSCRIBED)
        self.subscriber('newer@example.test', registered_at=self.now)
        self.posts.insert(0, post(11, self.now - timedelta(minutes=1)))
        call_command('queue_article_notifications', verbosity=0)
        recipients = EmailCampaign.objects.get().job_config['recipients']
        self.assertEqual([row['email'] for row in recipients], ['eligible@example.test'])

    def test_draft_and_previous_manual_send_do_not_queue(self):
        call_command('queue_article_notifications', verbosity=0)
        self.subscriber('reader@example.test')
        self.posts.insert(0, post(11, self.now - timedelta(minutes=1), status='draft'))
        call_command('queue_article_notifications', verbosity=0)
        self.assertFalse(NewsletterNotice.objects.filter(kind='article', ref='11').exists())

        self.posts[0]['status'] = 'publish'
        EmailSendLog.objects.create(
            recipient_email='reader@example.test', context='campaign',
            event_key='article:11', status='sent',
        )
        call_command('queue_article_notifications', verbosity=0)
        self.assertTrue(NewsletterNotice.objects.filter(kind='article', ref='11').exists())
        self.assertEqual(EmailCampaign.objects.count(), 0)

    def test_wordpress_failure_does_not_seed_or_queue(self):
        self.remote.side_effect = lambda *args, **kwargs: wp_response({'error': 'offline'}, 503)
        with self.assertRaises(CommandError):
            call_command('queue_article_notifications', verbosity=0)
        self.assertEqual(NewsletterNotice.objects.count(), 0)
        self.assertEqual(EmailCampaign.objects.count(), 0)

    def test_dry_run_does_not_claim_article(self):
        call_command('queue_article_notifications', '--dry-run', verbosity=0)
        self.assertEqual(NewsletterNotice.objects.count(), 0)

    def test_queued_manual_broadcast_is_not_duplicated(self):
        call_command('queue_article_notifications', verbosity=0)
        self.posts.insert(0, post(11, self.now - timedelta(minutes=1)))
        EmailCampaign.objects.create(
            template_key='custom_newsletter_announce', status='queued',
            job_config={'event_key': 'article:11'},
        )
        self.subscriber('reader@example.test')
        call_command('queue_article_notifications', verbosity=0)
        self.assertEqual(EmailCampaign.objects.count(), 1)
        self.assertTrue(NewsletterNotice.objects.filter(kind='article', ref='11').exists())

    def test_scan_catches_publications_after_a_long_scheduler_outage(self):
        call_command('queue_article_notifications', verbosity=0)
        marker = NewsletterNotice.objects.get(kind='seed', ref='auto-articles-v1')
        marker.published_at = self.now - timedelta(days=10)
        marker.save(update_fields=['published_at'])
        self.subscriber('reader@example.test', registered_at=self.now - timedelta(days=12))
        self.posts.insert(0, post(11, self.now - timedelta(days=8)))
        call_command('queue_article_notifications', verbosity=0)
        self.assertEqual(EmailCampaign.objects.get().job_config['event_key'], 'article:11')

    def test_worker_rechecks_opt_in_before_delivery(self):
        from accounts_app.campaign_jobs import process_campaign

        call_command('queue_article_notifications', verbosity=0)
        contact = self.subscriber('reader@example.test')
        self.posts.insert(0, post(11, self.now - timedelta(minutes=1)))
        call_command('queue_article_notifications', verbosity=0)
        campaign = EmailCampaign.objects.get()
        MailContactEvent.objects.filter(contact=contact, event_key=NEWSLETTER_EVENT).delete()

        with (mock.patch('config.email_utils.send_email') as send_email,
              mock.patch.object(MailContact.objects, 'filter') as contacts_filter,
              mock.patch.object(MailContactEvent.objects, 'filter') as events_filter):
            contacts_filter.return_value.exclude.return_value.exists.return_value = False
            events_filter.return_value.exists.return_value = False
            process_campaign(campaign)
        campaign.refresh_from_db()
        self.assertEqual(campaign.status, 'done')
        self.assertEqual(campaign.skipped_count, 1)
        self.assertEqual(EmailSendLog.objects.get(campaign=campaign).error, 'newsletter opt-in removed')
        send_email.assert_not_called()

    def test_editorial_signup_stores_name_and_receives_new_article_link(self):
        call_command('queue_article_notifications', verbosity=0)
        client = APIClient()
        with mock.patch('accounts_app.newsletter._send_with_unsubscribe', return_value=True):
            response = client.post('/api/mail/subscribe/', {
                'name': 'Asha Rao', 'email': 'asha@example.test',
                'source': 'ties-wordpress-home', 'website': '',
            }, format='json')
        self.assertEqual(response.status_code, 200)
        contact = MailContact.objects.get(email='asha@example.test')
        self.assertEqual(contact.name, 'Asha Rao')
        self.assertEqual(contact.referrer, 'ties-wordpress-home')
        self.assertTrue(contact.events.filter(event_key=NEWSLETTER_EVENT).exists())
        contact.events.filter(event_key=NEWSLETTER_EVENT).update(
            registered_at=timezone.now() - timedelta(minutes=1))

        self.posts.insert(0, post(11, timezone.now()))
        call_command('queue_article_notifications', verbosity=0)
        campaign = EmailCampaign.objects.get()
        self.assertEqual(campaign.job_config['recipients'], [
            {'email': 'asha@example.test', 'name': 'Asha Rao'},
        ])
        self.assertIn('https://ties.tiesverse.com/article-11/', campaign.body_html)
