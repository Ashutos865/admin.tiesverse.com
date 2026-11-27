from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase


@override_settings(TURNSTILE_SECRET_KEY='turnstile-is-enabled')
class MobileTokenObtainPairTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.password = 'test-password-with-enough-entropy'
        self.user = get_user_model().objects.create_superuser(
            username='native-test-user',
            email='native@example.com',
            password=self.password,
        )

    def tearDown(self):
        cache.clear()

    def test_mobile_login_uses_password_without_turnstile(self):
        response = self.client.post(
            '/api/mobile/token/',
            {'username': self.user.email, 'password': self.password},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['access'])
        self.assertTrue(response.data['refresh'])

    def test_mobile_login_rejects_invalid_password(self):
        response = self.client.post(
            '/api/mobile/token/',
            {'username': self.user.username, 'password': 'wrong-password'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_web_login_still_requires_turnstile(self):
        response = self.client.post(
            '/api/token/',
            {'username': self.user.username, 'password': self.password},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data['detail'], 'Human verification failed. Please try again.')

    def test_mobile_login_is_limited_to_five_attempts_per_minute(self):
        payload = {'username': self.user.username, 'password': 'wrong-password'}

        for _ in range(5):
            response = self.client.post('/api/mobile/token/', payload, format='json')
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

        response = self.client.post('/api/mobile/token/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
