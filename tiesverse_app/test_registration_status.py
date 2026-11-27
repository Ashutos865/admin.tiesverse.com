from django.test import TestCase
from rest_framework.test import APIClient

from .models import DataStore


class RegistrationStatusTests(TestCase):
    databases = {'default', 'turso_db'}

    def test_inactive_store_reports_registration_closed(self):
        DataStore.objects.create(
            name='Concluded event', slug='concluded-event', is_active=False,
            notify={'capacity': 210, 'waitlist': True},
        )

        response = APIClient().get('/api/data/v1/concluded-event/capacity/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {
            'show': False,
            'full': True,
            'closed': True,
        })
