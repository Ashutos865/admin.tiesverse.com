import shutil
import tempfile
from pathlib import Path
from datetime import timedelta
from urllib.parse import parse_qs, urlparse
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from cryptography.fernet import Fernet
from PIL import Image
from rest_framework.test import APIRequestFactory, force_authenticate

from .models import SocialAccount, SocialOAuthApp, SocialOAuthAttempt, SocialPublication, SocialRoute
from .social_sync import _youtube_description, media_parts, sync_owned_media
from .social_views import SocialItemView, SocialQueueView
from .social_worker import _active_route, _safe_media_url, render_media, upload_to_youtube
from .social_connections import consume_attempt, seal, start_authorization, unseal
from .social_connection_views import SocialAccountDisconnectView, SocialOAuthAppView, SocialRouteDetailView, SocialRouteListView


class SocialMediaParsingTests(SimpleTestCase):
    def test_carousel_order_is_preserved(self):
        detail = {'media_type': 'CAROUSEL_ALBUM', 'children': {'data': [
            {'id': '1', 'media_type': 'IMAGE', 'media_url': 'https://scontent.fbcdn.net/first'},
            {'id': '2', 'media_type': 'VIDEO', 'media_url': 'https://scontent.fbcdn.net/second'},
        ]}}
        self.assertEqual([part['id'] for part in media_parts(detail)], ['1', '2'])

    def test_missing_asset_fails_closed(self):
        with self.assertRaises(ValueError):
            media_parts({'media_type': 'VIDEO'})

    def test_youtube_description_is_utf8_byte_bounded(self):
        value = _youtube_description('अ' * 3000 + '<tag>', 'https://instagram.com/p/abc')
        self.assertLessEqual(len(value.encode('utf-8')), 5000)
        self.assertTrue(value.endswith('https://instagram.com/p/abc'))
        self.assertNotIn('<', value)

    def test_untrusted_hosts_are_rejected_before_network(self):
        for url in ('http://scontent.fbcdn.net/a', 'https://fbcdn.net.evil.test/a',
                    'https://127.0.0.1/a', 'https://localhost/a'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                _safe_media_url(url)

    @mock.patch('content_app.social_worker.socket.getaddrinfo', return_value=[
        (None, None, None, None, ('8.8.8.8', 443))])
    def test_approved_public_cdn(self, _dns):
        self.assertEqual(_safe_media_url('https://scontent.fbcdn.net/photo'),
                         'https://scontent.fbcdn.net/photo')

    @mock.patch('content_app.social_worker.social_settings', return_value={'monthly_limit': 20})
    @mock.patch('content_app.social_worker._monthly_uploads', return_value=20)
    def test_monthly_cap_prevents_upload(self, _count, _settings):
        with self.assertRaisesRegex(Exception, 'Monthly upload cap'):
            upload_to_youtube(SimpleNamespace(), Path('unused.mp4'))

    @mock.patch('content_app.social_worker.SocialPublication.objects.filter')
    @mock.patch('content_app.social_worker.MediaFileUpload')
    @mock.patch('content_app.social_worker._youtube_client')
    @mock.patch('content_app.social_worker.social_settings')
    @mock.patch('content_app.social_worker._monthly_uploads', return_value=0)
    def test_public_upload_requires_both_audit_flags(self, _count, settings, client, _media, _filter):
        insert = client.return_value.videos.return_value.insert
        insert.return_value.next_chunk.return_value = (None, {'id': 'ABCDEFGHIJK'})
        item = SimpleNamespace(pk=1, youtube_title='Approved', youtube_description='Description',
                               youtube_privacy='private', made_for_kids=False)
        settings.return_value = {'public_allowed': True, 'auto_public': False}
        self.assertEqual(upload_to_youtube(item, Path('unused.mp4'))[1], 'private')
        item.youtube_privacy = 'public'
        self.assertEqual(upload_to_youtube(item, Path('unused.mp4'))[1], 'public')
        self.assertEqual(insert.call_args.kwargs['body']['status']['privacyStatus'], 'public')
        settings.return_value['public_allowed'] = False
        with self.assertRaisesRegex(Exception, 'audit'):
            upload_to_youtube(item, Path('unused.mp4'))

    @mock.patch('content_app.social_worker._download_media')
    def test_two_photos_render_as_video(self, download):
        if not shutil.which('ffmpeg'):
            self.skipTest('FFmpeg is not installed locally')

        def fake_download(_url, path, _remaining):
            Image.new('RGB', (120, 80), '#e66b32').save(path, format='PNG')
            return Path(path).stat().st_size

        download.side_effect = fake_download
        parts = [{'type': 'IMAGE', 'url': 'https://scontent.fbcdn.net/a'},
                 {'type': 'IMAGE', 'url': 'https://scontent.fbcdn.net/b'}]
        with tempfile.TemporaryDirectory() as folder:
            result = render_media(parts, folder)
            self.assertGreater(result.stat().st_size, 1000)
            self.assertEqual(result.suffix, '.mp4')


class SocialPermissionTests(SimpleTestCase):
    def test_regular_user_cannot_read_queue(self):
        request = APIRequestFactory().get('/api/content/social/')
        force_authenticate(request, user=User(username='member', is_superuser=False))
        response = SocialQueueView.as_view()(request)
        self.assertEqual(response.status_code, 403)


class SocialQueueActionTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.user = User.objects.create_user(username='social-admin', password='local-test-only',
                                             is_superuser=True)
        source = SocialAccount.objects.create(provider='instagram', provider_id='123',
                                              display_name='source', expires_at=timezone.now() + timedelta(days=30))
        destination = SocialAccount.objects.create(provider='youtube', provider_id='UCtest',
                                                   display_name='destination')
        self.route = SocialRoute.objects.create(source=source, destination=destination,
                                                enabled=True, enabled_at=timezone.now())
        self.item = SocialPublication.objects.create(
            instagram_account_id='123', instagram_media_id='456',
            youtube_channel_id='UCtest', media_type='IMAGE',
            youtube_title='Original title', route=self.route)

    def action(self, name, body=None):
        request = APIRequestFactory().post(
            f'/api/content/social/{self.item.pk}/{name}/', body or {}, format='json')
        force_authenticate(request, user=self.user)
        return SocialItemView.as_view()(request, pk=self.item.pk, action=name)

    def test_approval_requires_rights_and_sets_approved_state(self):
        body = {'title': 'YouTube title', 'description': 'Description'}
        self.assertEqual(self.action('approve', body).status_code, 400)
        response = self.action('approve', {**body, 'rights_confirmed': True})
        self.assertEqual(response.status_code, 200)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, 'approved')
        self.assertTrue(self.item.rights_confirmed)
        self.assertEqual(self.item.youtube_title, 'YouTube title')

    def test_attempted_upload_cannot_be_retried(self):
        self.item.status = 'failed'
        self.item.upload_started = True
        self.item.save()
        self.assertEqual(self.action('retry').status_code, 409)
        self.assertEqual(self.action('skip').status_code, 409)

    def test_public_approval_is_audit_gated(self):
        response = self.action('approve', {'title': 'Public test',
                                           'youtube_privacy': 'public',
                                           'rights_confirmed': True})
        self.assertEqual(response.status_code, 403)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, 'review')

    def test_same_post_cannot_create_second_destination_row(self):
        self.assertTrue(SocialPublication.objects.filter(
            instagram_account_id='123', instagram_media_id='456',
            youtube_channel_id='UCtest').exists())
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic(using='turso_db'):
            SocialPublication.objects.create(
                instagram_account_id='123', instagram_media_id='456',
                youtube_channel_id='UCtest', media_type='VIDEO', youtube_title='Duplicate')

    @mock.patch('content_app.social_sync._graph_get')
    @mock.patch('content_app.social_sync.social_settings')
    def test_one_source_fans_out_and_another_can_share_destination(self, settings, graph):
        settings.return_value = {'enabled': True, 'auto_approve': False,
                                 'rights_attested': False, 'public_allowed': False,
                                 'auto_public': False}
        second_destination = SocialAccount.objects.create(
            provider='youtube', provider_id='UCsecond', display_name='second channel')
        second_source = SocialAccount.objects.create(
            provider='instagram', provider_id='789', display_name='second IG',
            expires_at=timezone.now() + timedelta(days=30))
        yesterday = timezone.now() - timedelta(days=1)
        self.route.enabled_at = yesterday
        self.route.save(update_fields=['enabled_at'])
        SocialRoute.objects.create(source=self.route.source, destination=second_destination,
                                   enabled=True, enabled_at=yesterday)
        SocialRoute.objects.create(source=second_source, destination=self.route.destination,
                                   enabled=True, enabled_at=yesterday)
        published = timezone.now().isoformat()
        old = (timezone.now() - timedelta(days=3)).isoformat()
        graph.side_effect = [
            {'id': '123', 'username': 'first'},
            {'data': [{'id': '111', 'media_type': 'IMAGE', 'caption': 'Event photo', 'timestamp': published},
                      {'id': '222', 'media_type': 'IMAGE', 'timestamp': old}]},
            {'id': '789', 'username': 'second'},
            {'data': [{'id': '333', 'media_type': 'VIDEO', 'media_product_type': 'STORY',
                       'timestamp': published}]},
        ] * 2
        first = sync_owned_media()
        second = sync_owned_media()
        self.assertEqual(first['discovered'], 3)
        self.assertEqual(second['discovered'], 0)
        self.assertEqual(first['checked_accounts'], 2)
        self.assertEqual(first['active_sources'], 2)
        self.assertEqual(first['errors'], [])
        self.assertEqual(SocialPublication.objects.filter(instagram_media_id='111').count(), 2)
        self.assertEqual(SocialPublication.objects.filter(instagram_media_id='333', status='skipped').count(), 1)
        self.assertFalse(SocialPublication.objects.filter(instagram_media_id='222').exists())

    def test_disconnected_route_cannot_upload(self):
        self.route.enabled = False
        self.route.save(update_fields=['enabled'])
        with self.assertRaisesRegex(Exception, 'disabled or disconnected'):
            _active_route(self.item)

    @mock.patch('content_app.social_sync._graph_get')
    @mock.patch('content_app.social_sync.social_settings')
    def test_sync_rotates_sources_in_bounded_batches(self, settings, graph):
        settings.return_value = {'enabled': True, 'auto_approve': False,
                                 'rights_attested': False, 'public_allowed': False,
                                 'auto_public': False}
        for provider_id in ('789', '901'):
            account = SocialAccount.objects.create(
                provider='instagram', provider_id=provider_id,
                display_name=provider_id, expires_at=timezone.now() + timedelta(days=30))
            SocialRoute.objects.create(source=account, destination=self.route.destination,
                                       enabled=True, enabled_at=timezone.now())

        def graph_response(path, account, **_kwargs):
            return {'id': account.provider_id} if path == 'me' else {'data': []}

        graph.side_effect = graph_response
        with mock.patch.dict('os.environ', {'SOCIAL_SYNC_ACCOUNTS_PER_RUN': '2'}):
            first = sync_owned_media()
            second = sync_owned_media()
        self.assertEqual(first['checked_accounts'], 2)
        self.assertEqual(second['checked_accounts'], 2)
        checked = [call.args[1].provider_id for call in graph.call_args_list
                   if call.args[0] == 'me']
        self.assertEqual(checked[:2], ['123', '789'])
        self.assertEqual(checked[2], '901')

    def test_pause_skips_pending_publications(self):
        request = APIRequestFactory().patch('/api/content/social/routes/1/', {'enabled': False}, format='json')
        force_authenticate(request, user=self.user)
        response = SocialRouteDetailView.as_view()(request, pk=self.route.pk)
        self.assertEqual(response.status_code, 200)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, 'skipped')

    def test_route_pair_is_unique(self):
        request = APIRequestFactory().post('/api/content/social/routes/',
                                           {'source_id': self.route.source_id,
                                            'destination_id': self.route.destination_id}, format='json')
        force_authenticate(request, user=self.user)
        response = SocialRouteListView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SocialRoute.objects.count(), 1)

    def test_queue_paginates_each_status_without_hiding_older_posts(self):
        SocialPublication.objects.bulk_create([
            SocialPublication(route=self.route, instagram_account_id='123',
                              instagram_media_id=str(media_id), youtube_channel_id='UCtest',
                              media_type='IMAGE', youtube_title=f'Post {media_id}')
            for media_id in range(1000, 1031)
        ])
        request = APIRequestFactory().get('/api/content/social/?status=review&page=2')
        force_authenticate(request, user=self.user)
        response = SocialQueueView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['counts']['review'], 32)
        self.assertEqual(response.data['pages'], 2)
        self.assertEqual(len(response.data['items']), 2)

    def test_disconnect_clears_credentials_and_pauses_route(self):
        self.route.source.access_token_encrypted = 'encrypted-placeholder'
        self.route.source.save(update_fields=['access_token_encrypted'])
        request = APIRequestFactory().post('/api/content/social/accounts/1/disconnect/', {}, format='json')
        force_authenticate(request, user=self.user)
        response = SocialAccountDisconnectView.as_view()(request, pk=self.route.source_id)
        self.assertEqual(response.status_code, 200)
        self.route.refresh_from_db()
        self.route.source.refresh_from_db()
        self.assertFalse(self.route.enabled)
        self.assertFalse(self.route.source.connected)
        self.assertEqual(self.route.source.access_token_encrypted, '')

    def test_oauth_state_is_one_use_and_credentials_are_encrypted(self):
        key = Fernet.generate_key().decode('ascii')
        with mock.patch.dict('os.environ', {'SOCIAL_TOKEN_ENCRYPTION_KEY': key}):
            SocialOAuthApp.objects.create(provider='instagram', client_id='app-id',
                                          client_secret_encrypted=seal('secret'))
            self.assertNotIn('secret', SocialOAuthApp.objects.get(provider='instagram').client_secret_encrypted)
            self.assertEqual(unseal(SocialOAuthApp.objects.get(provider='instagram').client_secret_encrypted), 'secret')
            url = start_authorization('instagram', self.user.pk,
                                      'https://admin.example.test/api/content/social/oauth/instagram/callback/')
            state = parse_qs(urlparse(url).query)['state'][0]
            self.assertEqual(consume_attempt('instagram', state).admin_user_id, self.user.pk)
            with self.assertRaisesRegex(Exception, 'already used'):
                consume_attempt('instagram', state)

    def test_non_superuser_cannot_store_oauth_secret(self):
        member = User.objects.create_user(username='social-member', password='local-test-only')
        request = APIRequestFactory().post('/api/content/social/apps/instagram/',
                                           {'client_id': 'id', 'client_secret': 'secret'}, format='json')
        force_authenticate(request, user=member)
        self.assertEqual(SocialOAuthAppView.as_view()(request, provider='instagram').status_code, 403)
