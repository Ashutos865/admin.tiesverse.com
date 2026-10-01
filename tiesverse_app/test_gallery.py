import io
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from .models import EventGalleryPhoto


def image_upload(name, colour):
    output = io.BytesIO()
    Image.new('RGB', (1600, 1000), colour).save(output, 'JPEG', quality=95)
    return SimpleUploadedFile(name, output.getvalue(), content_type='image/jpeg')


class EventGalleryTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(
            EVENT_GALLERY_STORAGE='local',
            EVENT_GALLERY_LOCAL_ROOT=Path(self.temp.name),
        )
        self.settings_override.enable()
        self.user = get_user_model().objects.create_superuser(
            username='gallery-admin', email='gallery-admin@example.com',
            password='test-password')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.collection = '/api/event-gallery/brics-2026/photos/'

    def tearDown(self):
        self.settings_override.disable()
        self.temp.cleanup()

    def upload(self, name='photo.jpg', colour=(40, 70, 120)):
        response = self.client.post(
            self.collection, {'files': [image_upload(name, colour)]}, format='multipart')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data['photos'][0]

    def test_upload_compresses_and_public_feed_only_lists_visible_photos(self):
        created = self.upload()
        photo = EventGalleryPhoto.objects.get(pk=created['id'])
        self.assertLessEqual(max(photo.width, photo.height), 2400)
        self.assertLess(photo.image_bytes, 1536 * 1024)
        self.assertLess(photo.thumbnail_bytes, 320 * 1024)
        self.assertTrue((Path(self.temp.name) / photo.image_key).is_file())

        public = self.client.get('/api/public/event-gallery/brics-2026/')
        self.assertEqual(public.status_code, 200)
        self.assertEqual(len(public.data['photos']), 1)
        download = self.client.get(public.data['photos'][0]['download_url'])
        self.assertEqual(download.status_code, 200)
        self.assertIn('attachment;', download['Content-Disposition'])
        b''.join(download.streaming_content)
        download.close()

        hidden = self.client.patch(
            f'{self.collection}{photo.pk}/', {'is_visible': False}, format='json')
        self.assertEqual(hidden.status_code, 200)
        public = self.client.get('/api/public/event-gallery/brics-2026/')
        self.assertEqual(public.data['photos'], [])

    def test_edit_feature_reorder_and_delete(self):
        first = self.upload('first.jpg', (80, 30, 20))
        second = self.upload('second.jpg', (20, 90, 40))

        updated = self.client.patch(
            f'{self.collection}{second["id"]}/',
            {'caption': 'Closing conversation', 'alt_text': 'Guests in conversation',
             'is_featured': True}, format='json')
        self.assertEqual(updated.status_code, 200)
        self.assertTrue(updated.data['photo']['is_featured'])
        self.assertFalse(EventGalleryPhoto.objects.get(pk=first['id']).is_featured)

        reordered = self.client.post(
            '/api/event-gallery/brics-2026/reorder/',
            {'ids': [second['id'], first['id']]}, format='json')
        self.assertEqual(reordered.status_code, 200)
        self.assertEqual([item['id'] for item in reordered.data['photos']],
                         [second['id'], first['id']])

        photo = EventGalleryPhoto.objects.get(pk=first['id'])
        stored = Path(self.temp.name) / photo.image_key
        deleted = self.client.delete(f'{self.collection}{first["id"]}/')
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(stored.exists())

    def test_gallery_management_uses_registration_admin_permissions(self):
        regular = get_user_model().objects.create_user(
            username='regular-user', password='test-password')
        self.client.force_authenticate(regular)

        listed = self.client.get(self.collection)
        uploaded = self.client.post(
            self.collection, {'files': [image_upload('blocked.jpg', (10, 20, 30))]},
            format='multipart')

        self.assertEqual(listed.status_code, 403)
        self.assertEqual(uploaded.status_code, 403)
        self.assertEqual(EventGalleryPhoto.objects.count(), 0)
