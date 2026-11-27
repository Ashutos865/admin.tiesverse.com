import hashlib
import io
import json
import os
import tempfile
import zipfile

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient


class AppUpdateApiTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='ota-user', password='test-only',
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        handle = tempfile.NamedTemporaryFile(suffix='.apk', delete=False)
        handle.write(b'fake-apk-for-endpoint-contract')
        handle.close()
        self.addCleanup(lambda: os.path.exists(handle.name) and os.unlink(handle.name))
        self.apk_path = handle.name

    @override_settings(APP_APK_PATH='')
    def test_update_is_unavailable_without_a_published_apk(self):
        response = self.client.get('/api/content/app/update/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['available'], False)

    def test_update_requires_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.get('/api/content/app/update/')
        download_response = self.client.get('/api/content/app/update/download/')

        self.assertEqual(response.status_code, 401)
        self.assertEqual(download_response.status_code, 401)

    def test_manifest_has_machine_version_checksum_and_download_url(self):
        with override_settings(
            APP_APK_PATH=self.apk_path,
            APP_APK_VERSION='1.2.0',
            APP_APK_VERSION_CODE=10002,
            APP_APK_MIN_SUPPORTED_VERSION_CODE=10001,
            APP_APK_MANDATORY=True,
            APP_APK_RELEASE_NOTES='Safer updates and notification delivery.',
        ):
            response = self.client.get('/api/content/app/update/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['version_name'], '1.2.0')
        self.assertEqual(response.data['version_code'], 10002)
        self.assertEqual(response.data['minimum_supported_version_code'], 10001)
        self.assertEqual(response.data['mandatory'], True)
        self.assertEqual(
            response.data['sha256'],
            hashlib.sha256(b'fake-apk-for-endpoint-contract').hexdigest(),
        )
        self.assertEqual(
            response.data['download_url'],
            'http://testserver/api/content/app/update/download/',
        )
        self.assertEqual(
            response.data['public_download_url'],
            'http://testserver/api/content/app/latest.apk',
        )

    def test_download_streams_the_same_apk_and_checksum(self):
        with override_settings(APP_APK_PATH=self.apk_path, APP_APK_VERSION='1.2.0'):
            response = self.client.get('/api/content/app/update/download/')
            body = b''.join(response.streaming_content)

        expected = hashlib.sha256(body).hexdigest()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body, b'fake-apk-for-endpoint-contract')
        self.assertEqual(response['X-Checksum-SHA256'], expected)
        self.assertEqual(response['ETag'], f'"sha256:{expected}"')
        self.assertIn('tiesverse-hq-1.2.0.apk', response['Content-Disposition'])

    def test_public_latest_build_streams_without_authentication(self):
        self.client.force_authenticate(user=None)

        with override_settings(APP_APK_PATH=self.apk_path, APP_APK_VERSION='1.2.0'):
            response = self.client.get('/api/content/app/latest.apk')
            body = b''.join(response.streaming_content)

        expected = hashlib.sha256(body).hexdigest()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body, b'fake-apk-for-endpoint-contract')
        self.assertEqual(response['Content-Type'], 'application/vnd.android.package-archive')
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(response['X-Checksum-SHA256'], expected)
        self.assertEqual(response['ETag'], f'"sha256:{expected}"')
        self.assertIn('tiesverse-hq-latest.apk', response['Content-Disposition'])

    def test_published_sidecar_overrides_process_environment(self):
        manifest_path = f'{self.apk_path}.json'
        self.addCleanup(
            lambda: os.path.exists(manifest_path) and os.unlink(manifest_path)
        )
        with open(manifest_path, 'w', encoding='utf-8') as handle:
            json.dump({
                'version_name': '2.0.0',
                'version_code': 20000,
                'minimum_supported_version_code': 20000,
                'mandatory': True,
                'release_notes': 'A required release.',
            }, handle)

        with override_settings(
            APP_APK_PATH=self.apk_path,
            APP_APK_MANIFEST_PATH=manifest_path,
            APP_APK_VERSION='1.0.0',
            APP_APK_VERSION_CODE=1,
        ):
            response = self.client.get('/api/content/app/update/')

        self.assertEqual(response.data['version_name'], '2.0.0')
        self.assertEqual(response.data['version_code'], 20000)
        self.assertEqual(response.data['minimum_supported_version_code'], 20000)
        self.assertEqual(response.data['mandatory'], True)
        self.assertEqual(response.data['release_notes'], 'A required release.')

    def test_publish_command_replaces_apk_and_manifest_together(self):
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, 'source.apk')
            destination = os.path.join(directory, 'published', 'tiesverse-hq.apk')
            manifest = f'{destination}.json'
            with zipfile.ZipFile(source, 'w') as archive:
                archive.writestr('AndroidManifest.xml', b'test-manifest')

            output = io.StringIO()
            with override_settings(
                APP_APK_PATH=destination,
                APP_APK_MANIFEST_PATH=manifest,
            ):
                call_command(
                    'publish_mobile_app',
                    apk=source,
                    version_name='1.2.0',
                    version_code=10002,
                    release_notes='Required updater.',
                    stdout=output,
                )

            with open(source, 'rb') as source_file, open(destination, 'rb') as published:
                self.assertEqual(published.read(), source_file.read())
            with open(manifest, encoding='utf-8') as handle:
                release = json.load(handle)
            self.assertEqual(release['version_name'], '1.2.0')
            self.assertEqual(release['version_code'], 10002)
            self.assertEqual(release['minimum_supported_version_code'], 10002)
            self.assertEqual(release['mandatory'], True)
            self.assertIn('Published 1.2.0 (10002)', output.getvalue())
