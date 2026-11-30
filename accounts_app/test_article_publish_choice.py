import json
from datetime import timedelta
from unittest import mock

import requests
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts_app.models import EmailCampaign, MailContact, MailContactEvent, NewsletterNotice, UserProfile
from accounts_app.newsletter import NEWSLETTER_EVENT
from accounts_app.test_article_notifications import post, wp_response


@override_settings(WORDPRESS_URL='https://wordpress.test', WORDPRESS_USER='service',
                   WORDPRESS_APP_PASSWORD='synthetic-only')
class ArticlePublishChoiceTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        user = User.objects.create_user('publish-choice-admin', is_superuser=True)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.active_portal_session = f'test-session-{user.pk}'
        profile.portal_last_activity_at = timezone.now()
        profile.save(update_fields=['active_portal_session', 'portal_last_activity_at'])
        token = AccessToken.for_user(user)
        token['portal_sid'] = profile.active_portal_session
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + str(token))
        self.url = '/api/wordpress/wp-json/wp/v2/posts/11'

    def publish(self, choice, upstream):
        with mock.patch('config.wordpress_proxy.requests.request', side_effect=upstream) as request:
            response = self.client.post(self.url, {
                'title': 'Article 11', 'status': 'publish', 'notify_subscribers': choice,
            }, format='json')
        return response, request

    def test_unchecked_choice_is_recorded_before_wordpress_and_not_forwarded(self):
        def upstream(**kwargs):
            self.assertTrue(NewsletterNotice.objects.filter(kind='article', ref='11').exists())
            self.assertNotIn('notify_subscribers', json.loads(kwargs['data']))
            return wp_response({'id': 11, 'status': 'publish'})

        response, request = self.publish(False, upstream)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(NewsletterNotice.objects.get(kind='article', ref='11').sent_count, 0)

    def test_checked_choice_leaves_article_for_newsletter_scanner(self):
        def upstream(**kwargs):
            self.assertFalse(NewsletterNotice.objects.filter(kind='article', ref='11').exists())
            self.assertNotIn('notify_subscribers', json.loads(kwargs['data']))
            return wp_response({'id': 11, 'status': 'publish'})

        response, _ = self.publish(True, upstream)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(NewsletterNotice.objects.filter(kind='article', ref='11').exists())

    def test_unchecked_article_is_not_queued_by_scanner(self):
        now = timezone.now()
        rows = [post(10, now - timedelta(days=1))]
        with mock.patch('accounts_app.management.commands.queue_article_notifications.requests.get',
                        side_effect=lambda *args, **kwargs: wp_response(rows)):
            call_command('queue_article_notifications', verbosity=0)
            self.publish(False, lambda **kwargs: wp_response({'id': 11, 'status': 'publish'}))
            contact = MailContact.objects.create(email='reader@example.test', name='Reader',
                                                  status=MailContact.ACTIVE,
                                                  unsubscribe_token=MailContact.new_token())
            MailContactEvent.objects.create(contact=contact, event_key=NEWSLETTER_EVENT,
                                            registered_at=now - timedelta(days=2))
            rows.insert(0, post(11, now - timedelta(minutes=1)))
            call_command('queue_article_notifications', verbosity=0)
        self.assertEqual(EmailCampaign.objects.count(), 0)

    def test_definitive_upstream_rejection_releases_new_skip(self):
        response, _ = self.publish(False, lambda **kwargs: wp_response({'code': 'rest_forbidden'}, 403))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(NewsletterNotice.objects.filter(kind='article', ref='11').exists())

    def test_ambiguous_upstream_failure_keeps_skip(self):
        with mock.patch('config.wordpress_proxy.requests.request',
                        side_effect=requests.Timeout('timed out')):
            response = self.client.post(self.url, {
                'status': 'publish', 'notify_subscribers': False,
            }, format='json')
        self.assertEqual(response.status_code, 502)
        self.assertTrue(NewsletterNotice.objects.filter(kind='article', ref='11').exists())

    def test_invalid_choice_cannot_reach_wordpress(self):
        with mock.patch('config.wordpress_proxy.requests.request') as request:
            for path, body in ((self.url, {'status': 'publish', 'notify_subscribers': 'false'}),
                               (self.url, {'status': 'draft', 'notify_subscribers': False}),
                               ('/api/wordpress/wp-json/wp/v2/posts',
                                {'status': 'publish', 'notify_subscribers': False})):
                with self.subTest(path=path, body=body):
                    response = self.client.post(path, body, format='json')
                    self.assertEqual(response.status_code, 400)
        request.assert_not_called()
