import json
from unittest import mock
from urllib.parse import urlparse

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts_app.models import NewsletterNotice, UserProfile
from accounts_app.test_wordpress_authors import reply
from career_app.models import OnboardingSubmission


@override_settings(WORDPRESS_URL='https://wordpress.test', WORDPRESS_USER='service',
                   WORDPRESS_APP_PASSWORD='synthetic-only')
class ArticleCapabilityTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.user = User.objects.create_user('writer', email='writer@example.test')
        self.other = User.objects.create_user('other', email='other@example.test')
        self.lead = User.objects.create_user('lead', email='lead@example.test')
        for u in (self.user, self.other, self.lead):
            OnboardingSubmission.objects.create(candidate_id=u.username, candidate_email=u.email,
                token=f'token-{u.username}', candidate_name=u.username.title(),
                assigned_departments=['Content'], portal_role='team_lead' if u == self.lead else 'member',
                status='verified')
        self.profile, _ = UserProfile.objects.get_or_create(user=self.user)
        self.profile.article_capabilities = ['view_own', 'create_draft', 'edit_own']
        self.profile.save(update_fields=['article_capabilities'])
        self.client = APIClient()
        self.login(self.user)

    def login(self, user):
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.active_portal_session = f'test-session-{user.pk}'
        profile.portal_last_activity_at = timezone.now()
        profile.save(update_fields=['active_portal_session', 'portal_last_activity_at'])
        token = AccessToken.for_user(user)
        token['portal_sid'] = profile.active_portal_session
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + str(token))

    def upstream(self, method=None, url=None, **kwargs):
        path = urlparse(url).path.removeprefix('/wp-json/wp/v2/')
        if path == 'users':
            return reply([{'id': 41, 'email': self.user.email, 'name': 'Writer', 'roles': ['contributor']}],
                         headers={'X-WP-TotalPages': '1'})
        if path in ('posts/1', 'posts/2') and method == 'GET':
            return reply({'id': int(path[-1]), 'author': 41 if path == 'posts/1' else 42,
                          'status': 'draft'})
        if path.startswith('posts/') and method == 'POST':
            return reply({'id': int(path[-1]), **json.loads(kwargs['data'])})
        return reply([])

    def test_own_view_filters_list_and_rejects_other_detail(self):
        with mock.patch('requests.request', side_effect=self.upstream) as remote:
            response = self.client.get('/api/wordpress/wp-json/wp/v2/posts')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(remote.call_args.kwargs['params']['author'], 41)
            self.assertEqual(self.client.get('/api/wordpress/wp-json/wp/v2/posts/2').status_code, 403)

    def test_own_editor_cannot_edit_other_author_or_publish(self):
        with mock.patch('requests.request', side_effect=self.upstream):
            root = '/api/wordpress/wp-json/wp/v2/posts/'
            self.assertEqual(self.client.post(root + '2', {'title': 'Changed'}, format='json').status_code, 403)
            self.assertEqual(self.client.post(root + '1', {'status': 'publish'}, format='json').status_code, 403)
            self.assertEqual(self.client.post(root + '1', {'author': 42}, format='json').status_code, 400)

    def test_publishing_and_subscriber_email_are_separate(self):
        self.profile.article_capabilities = ['view_own', 'create_draft', 'edit_own', 'publish_own']
        self.profile.save(update_fields=['article_capabilities'])
        with mock.patch('requests.request', side_effect=self.upstream):
            root = '/api/wordpress/wp-json/wp/v2/posts/1'
            self.assertEqual(self.client.post(root, {'status': 'publish', 'notify_subscribers': True}, format='json').status_code, 403)
            self.assertEqual(self.client.post(root, {'status': 'publish', 'notify_subscribers': False}, format='json').status_code, 200)
            NewsletterNotice.objects.filter(kind='article', ref='1').delete()
            self.assertEqual(self.client.post(root, {'status': 'publish'}, format='json').status_code, 200)
            self.assertTrue(NewsletterNotice.objects.filter(kind='article', ref='1').exists())

    def test_manager_grants_active_member_specific_capabilities(self):
        self.login(self.lead)
        endpoint = '/api/career/article-access/'
        response = self.client.post(endpoint, {'user_id': self.user.pk,
            'capabilities': ['view_all', 'create_draft', 'media']}, format='json')
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.article_capabilities, ['create_draft', 'media', 'view_all'])
        self.login(self.user)
        with mock.patch('requests.request', side_effect=self.upstream):
            self.assertEqual(self.client.get('/api/wordpress/wp-json/wp/v2/media').status_code, 200)
            self.assertEqual(self.client.post('/api/wordpress/wp-json/wp/v2/posts/1', {'status': 'publish'}, format='json').status_code, 403)

    def test_content_lead_cannot_grant_another_department(self):
        outsider = User.objects.create_user('finance', email='finance@example.test')
        OnboardingSubmission.objects.create(candidate_id='finance', candidate_email=outsider.email,
            token='token-finance', candidate_name='Finance', assigned_departments=['Finance'],
            portal_role='member', status='verified')
        self.login(self.lead)
        response = self.client.post('/api/career/article-access/', {
            'user_id': outsider.pk, 'capabilities': ['view_all']}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_navigation_grant_controls_navigation_api(self):
        endpoint = '/api/accounts/nav-categories/'
        self.assertEqual(self.client.get(endpoint).status_code, 403)
        self.profile.article_capabilities = ['navigation']
        self.profile.save(update_fields=['article_capabilities'])
        self.assertEqual(self.client.get(endpoint).status_code, 200)
