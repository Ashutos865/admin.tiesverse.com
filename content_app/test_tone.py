from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import router
from django.test import TestCase
from rest_framework.test import APIClient

from .models import NotificationTone
from .push import (
    DATA_NOTIFICATION_CAPABILITY,
    _message_payload,
    registration_prefs,
)
from .tone import _create_tone


class NotificationToneApiTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='tone-admin', password='test-only', is_superuser=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_built_in_tone_is_available_before_an_upload(self):
        current = self.client.get('/api/content/push/tone/current/')
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.data['version'], 0)
        self.assertTrue(current.data['built_in'])

        audio = self.client.get('/api/content/push/tone/download/')
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio['Content-Type'], 'audio/mpeg')
        self.assertGreater(len(audio.content), 1_000)

    def test_superadmin_can_replace_the_tone(self):
        upload = SimpleUploadedFile(
            'replacement.mp3', b'ID3' + (b'\x00' * 200), content_type='audio/mpeg',
        )
        response = self.client.post('/api/content/push/tone/', {'audio': upload}, format='multipart')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['current']['version'], 1)
        self.assertFalse(response.data['current']['built_in'])
        self.assertEqual(NotificationTone.objects.count(), 1)

    def test_download_reports_the_uploaded_audio_type_from_its_signature(self):
        upload = SimpleUploadedFile(
            'replacement.ogg', b'OggS' + (b'\x00' * 200), content_type='application/octet-stream',
        )
        self.client.post('/api/content/push/tone/', {'audio': upload}, format='multipart')

        audio = self.client.get('/api/content/push/tone/download/')

        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio['Content-Type'], 'audio/ogg')

    def test_regular_user_cannot_replace_the_tone(self):
        regular = get_user_model().objects.create_user(username='regular', password='test-only')
        self.client.force_authenticate(regular)
        response = self.client.post(
            '/api/content/push/tone/',
            {'audio': SimpleUploadedFile('tone.mp3', b'ID3' + b'x' * 20)},
            format='multipart',
        )
        self.assertEqual(response.status_code, 403)

    def test_legacy_fcm_message_keeps_notification_payload(self):
        payload = _message_payload('legacy-device', 'Title', 'Body', 'assigned', 42)
        message = payload['message']
        self.assertEqual(message['notification'], {'title': 'Title', 'body': 'Body'})
        self.assertEqual(
            message['android']['notification'],
            {'channel_id': 'ties_content_v5'},
        )

    def test_registration_records_only_the_known_native_capability(self):
        prefs = registration_prefs(
            {'assigned': False},
            [DATA_NOTIFICATION_CAPABILITY, 'made_up_capability'],
        )
        self.assertEqual(prefs['assigned'], False)
        self.assertEqual(prefs['_capabilities'], [DATA_NOTIFICATION_CAPABILITY])

    def test_capable_fcm_message_is_data_only_and_carries_tone_version(self):
        NotificationTone.objects.create(
            version=7, audio=b'ID3audio', filename='tone.mp3', size_bytes=8,
        )
        payload = _message_payload(
            'device', 'Title', 'Body', 'assigned', 42,
            data_notifications=True,
        )
        message = payload['message']
        self.assertNotIn('notification', message)
        self.assertEqual(message['android'], {'priority': 'HIGH'})
        self.assertEqual(message['data']['tone_version'], '7')
        self.assertEqual(message['data']['title'], 'Title')

    def test_tone_creation_uses_the_routed_database_and_increments(self):
        first = _create_tone(
            data=b'ID3first', filename='first.mp3', duration_ms=100,
            uploaded_by_name='Admin',
        )
        second = _create_tone(
            data=b'ID3second', filename='second.mp3', duration_ms=200,
            uploaded_by_name='Admin',
        )

        database = router.db_for_write(NotificationTone)
        self.assertEqual(database, 'turso_db')
        self.assertEqual(first._state.db, database)
        self.assertEqual(second._state.db, database)
        self.assertEqual((first.version, second.version), (1, 2))
