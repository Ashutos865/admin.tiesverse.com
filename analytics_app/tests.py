import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .identity import link_verified_registration
from .models import AnalyticsIdentity, VisitorEvent


EVENTS_URL = '/api/visitor-analytics/events/'
SUMMARY_URL = '/api/visitor-analytics/summary/'
ORIGIN = 'https://www.tiesverse.com'


@override_settings(DEBUG=True)
class VisitorAnalyticsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.visitor = uuid.uuid4()
        self.payload = {
            'consent': True, 'visitor_id': str(self.visitor),
            'session_id': str(uuid.uuid4()), 'event': 'event_view',
            'path': '/events/public-summit', 'source': 'google',
            'medium': 'organic', 'campaign': 'autumn_event',
            'referrer_domain': 'google.com', 'device': 'mobile',
        }

    def post(self, payload=None, **headers):
        headers.setdefault('HTTP_ORIGIN', ORIGIN)
        return self.client.post(
            EVENTS_URL, data=json.dumps(self.payload if payload is None else payload),
            content_type='application/json', **headers,
        )

    def test_collector_stores_only_bounded_fields_and_route_shape(self):
        response = self.post()
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response['Access-Control-Allow-Origin'], ORIGIN)
        self.assertNotIn('Access-Control-Allow-Credentials', response)
        row = VisitorEvent.objects.get()
        self.assertEqual(row.path, '/events/public-summit')
        self.assertEqual(row.site, 'www.tiesverse.com')
        self.assertEqual(row.referrer_domain, 'google.com')
        self.assertEqual(row.visitor_id, self.visitor)
        self.assertNotIn('email', [field.name for field in row._meta.fields])

    def test_origin_and_preflight_are_restricted(self):
        self.assertEqual(self.client.post(EVENTS_URL, self.payload, format='json').status_code, 403)
        self.assertEqual(self.post(HTTP_ORIGIN='https://evil.example').status_code, 403)
        good = self.client.options(
            EVENTS_URL, HTTP_ORIGIN=ORIGIN,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST',
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS='content-type',
        )
        self.assertEqual(good.status_code, 204)
        self.assertEqual(good['Access-Control-Allow-Origin'], ORIGIN)
        self.assertNotIn('Access-Control-Allow-Credentials', good)
        bad = self.client.options(
            EVENTS_URL, HTTP_ORIGIN=ORIGIN,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST',
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS='authorization',
        )
        self.assertEqual(bad.status_code, 403)

    def test_rejects_unconsented_unbounded_and_personal_inputs(self):
        bad = [
            {'consent': False}, {'email': 'person@example.com'},
            {'visitor_id': str(uuid.uuid1())}, {'event': 'keystroke'},
            {'path': '/events/a?email=person@example.com'},
            {'path': '/onboarding/private-token'},
            {'device': 'iPhone 15'},
        ]
        for change in bad:
            with self.subTest(change=change):
                self.assertEqual(self.post({**self.payload, **change}).status_code, 400)
        self.assertEqual(VisitorEvent.objects.count(), 0)
        self.assertEqual(self.client.post(
            EVENTS_URL + '?secret=value', self.payload, format='json', HTTP_ORIGIN=ORIGIN,
        ).status_code, 400)
        self.assertEqual(self.post({**self.payload, 'campaign': 'x' * 1000}).status_code, 413)

    def test_attribution_sanitizes_without_losing_event(self):
        payload = {**self.payload, 'source': 'LinkedIn.COM', 'campaign': 'Autumn_Event',
                   'medium': 'full name', 'referrer_domain': 'https://example.com/personal'}
        self.assertEqual(self.post(payload).status_code, 202)
        row = VisitorEvent.objects.get()
        self.assertEqual(row.source, 'linkedin.com')
        self.assertEqual(row.campaign, 'autumn_event')
        self.assertEqual(row.medium, '')
        self.assertEqual(row.referrer_domain, '')

    def test_public_webinar_and_workshop_slugs_are_retained(self):
        for path in ('/webinars/leadership-2026', '/workshops/design-lab'):
            self.assertEqual(self.post({**self.payload, 'path': path}).status_code, 202)
        self.assertEqual(set(VisitorEvent.objects.values_list('path', flat=True)), {
            '/webinars/leadership-2026', '/workshops/design-lab',
        })
        self.assertEqual(self.post({**self.payload, 'path': '/join/private-token'}).status_code, 400)

    def test_per_address_rate_limit(self):
        for _ in range(60):
            self.assertEqual(self.post(REMOTE_ADDR='192.0.2.241').status_code, 202)
        self.assertEqual(self.post(REMOTE_ADDR='192.0.2.241').status_code, 429)
        self.assertEqual(VisitorEvent.objects.count(), 60)

    @patch('analytics_app.views._rate_limited', return_value=True)
    def test_rate_failure_closes_collector(self, unused):
        self.assertEqual(self.post().status_code, 429)
        self.assertEqual(VisitorEvent.objects.count(), 0)

    def test_summary_requires_superuser_and_counts_funnel_and_linked_visitors(self):
        self.assertEqual(self.client.get(SUMMARY_URL).status_code, 401)
        user = get_user_model().objects.create_user('analyticstest')
        self.client.force_authenticate(user=user)
        self.assertEqual(self.client.get(SUMMARY_URL).status_code, 403)
        user.is_staff = True
        user.is_superuser = True
        user.save()
        self.assertEqual(self.post().status_code, 202)
        row = VisitorEvent.objects.get()
        VisitorEvent.objects.filter(pk=row.pk).update(occurred_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.post({**self.payload, 'event': 'registration_complete'}).status_code, 202)
        self.assertFalse(link_verified_registration(self.visitor, 'registration_123'))
        self.assertTrue(link_verified_registration(self.visitor, 'registration_123', email_verified=True))
        self.assertFalse(link_verified_registration(None, 'registration_124'))
        self.assertFalse(link_verified_registration(uuid.uuid4(), 'registration_125', email_verified=True))
        self.assertTrue(link_verified_registration(
            self.visitor, 'registration_126', email_verified=True, namespace='turso'))
        self.assertEqual(AnalyticsIdentity.objects.count(), 2)
        response = self.client.get(SUMMARY_URL)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['total_events'], 2)
        self.assertEqual(data['page_views'], 0)
        self.assertEqual(data['sessions'], 1)
        self.assertEqual(data['unique_visitors'], 1)
        self.assertEqual(data['returning_visitors'], 1)
        self.assertEqual(data['named_visitors'], 1)
        self.assertEqual(data['funnel']['registration_complete'], 1)
        self.assertEqual(data['breakdown'][0]['path'], '/events/public-summit')
        self.assertEqual(data['daily_sites'][0]['site'], 'www.tiesverse.com')
        self.assertEqual(len(data['daily']), 2)
        self.assertEqual(data['daily'][0]['sessions'], 1)
        self.assertNotIn('registration_id', response.content.decode())
        self.assertEqual(self.client.get(SUMMARY_URL, HTTP_ORIGIN=ORIGIN).status_code, 403)
        people = self.client.get('/api/visitor-analytics/people/')
        self.assertEqual(people.status_code, 200)
        self.assertEqual({item['registration_id'] for item in people.json()['people']},
                         {'registration_123', 'turso:registration_126'})
        self.assertNotIn('visitor_id', people.content.decode())

    def test_people_endpoint_caps_results_and_requires_superuser(self):
        self.assertEqual(self.client.get('/api/visitor-analytics/people/').status_code, 401)
        user = get_user_model().objects.create_user('peopleadmin', is_superuser=True, is_staff=True)
        self.client.force_authenticate(user=user)
        AnalyticsIdentity.objects.bulk_create([
            AnalyticsIdentity(visitor_id=uuid.uuid4(), registration_id=f'reg_{number}')
            for number in range(101)
        ])
        self.assertEqual(len(self.client.get('/api/visitor-analytics/people/').json()['people']), 100)

    def test_daily_page_views_and_distinct_sessions(self):
        user = get_user_model().objects.create_user('dailyadmin', is_superuser=True, is_staff=True)
        self.client.force_authenticate(user=user)
        empty = self.client.get(SUMMARY_URL).json()
        self.assertEqual(empty['page_views'], 0)
        self.assertEqual(empty['daily'], [])
        page = {**self.payload, 'event': 'page_view'}
        self.assertEqual(self.post(page).status_code, 202)
        self.assertEqual(self.post(page).status_code, 202)
        self.assertEqual(self.post({**page, 'session_id': str(uuid.uuid4())}).status_code, 202)
        data = self.client.get(SUMMARY_URL).json()
        self.assertEqual(data['page_views'], 3)
        self.assertEqual(data['sessions'], 2)
        self.assertEqual(data['daily'][0]['page_views'], 3)
        self.assertEqual(data['daily'][0]['sessions'], 2)

    def test_registration_link_cannot_be_reassigned(self):
        self.assertEqual(self.post().status_code, 202)
        self.assertTrue(link_verified_registration(
            self.visitor, 'registration_1', email_verified=True))
        another = uuid.uuid4()
        self.assertEqual(self.post({**self.payload, 'visitor_id': str(another)}).status_code, 202)
        self.assertFalse(link_verified_registration(
            another, 'registration_1', email_verified=True))
        self.assertEqual(AnalyticsIdentity.objects.get().visitor_id, self.visitor)

    def test_retention_prunes_old_events_and_links(self):
        self.post()
        link_verified_registration(self.visitor, 'registration_123', email_verified=True)
        old = timezone.now() - timedelta(days=31)
        VisitorEvent.objects.update(occurred_at=old)
        AnalyticsIdentity.objects.update(linked_at=old)
        call_command('prune_visitor_analytics', verbosity=0)
        self.assertFalse(VisitorEvent.objects.exists())
        self.assertFalse(AnalyticsIdentity.objects.exists())
