import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from .models import SocialAccount, SocialAutomationConfig, SocialOAuthApp, SocialPublication, SocialRoute
from .social_config_views import SocialAutomationSettingsView, SocialPublicAccountView
from .social_connection_views import SocialRouteDetailView
from .social_connections import COMMENT_SCOPE, seal, start_authorization
from .social_metadata import MetadataRetry, generate_metadata, validate_metadata
from .social_public_source import _run, parse_username, public_media_detail
from .social_schedule import due_at, reserve_slot
from .social_sync import sync_owned_media
from .social_views import SocialItemView, SocialSyncView
from .social_worker import discover_if_due, post_first_comment, prepare_one_metadata, process_one


def metadata():
    return {'needs_review': False, 'review_reason': '', 'title': 'Indus Waters Treaty: What Changed?',
            'alternate_titles': ['Indus Waters Treaty Explained', 'What Changed for the Indus Treaty?'],
            'description': 'A factual treaty discussion.\n\nContext from the event.\n\nShare your question.',
            'tags': ['Indus Waters Treaty', 'India water policy', 'treaty discussion'],
            'hashtags': ['#IndusWatersTreaty', '#India'], 'first_comment': 'What question should we cover next?'}


class SourceAndMetadataValidationTests(SimpleTestCase):
    def test_profile_names_accept_only_profiles_on_instagram(self):
        self.assertEqual(parse_username('https://www.instagram.com/Ties.In/'), 'ties.in')
        self.assertEqual(parse_username('@ties.in'), 'ties.in')
        for value in ('https://instagram.com.evil.test/ties', 'https://localhost/x',
                      'https://www.instagram.com/p/abc', 'https://www.instagram.com/ties?token=secret',
                      'name/other', '--flag', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_username(value)

    @mock.patch('content_app.social_public_source.subprocess.run')
    def test_public_scraper_failure_is_bounded_and_does_not_echo_provider_data(self, run):
        run.return_value = SimpleNamespace(returncode=1, stdout='', stderr='private provider response')
        with self.assertRaisesRegex(Exception, 'public access failed') as caught:
            _run('profile', 'ties.in')
        self.assertNotIn('private provider response', str(caught.exception))
        self.assertEqual(run.call_args.kwargs['timeout'], 45)
        self.assertNotIn('shell', run.call_args.kwargs)

    @mock.patch('content_app.social_public_source._run', return_value={'owner_id': '999', 'detail': {}})
    def test_download_refuses_a_post_from_a_different_account(self, _request):
        with self.assertRaisesRegex(Exception, 'owner'):
            public_media_detail('ABC123', SimpleNamespace(provider_id='123'))

    def test_generated_copy_obeys_youtube_limits(self):
        self.assertEqual(validate_metadata(metadata())['title'], metadata()['title'])
        for changes in ({'title': 'x' * 60}, {'tags': ['tag'] * 21},
                        {'hashtags': ['#Tag'] * 6}, {'description': 'x' * 4001}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_metadata({**metadata(), **changes})
        self.assertTrue(validate_metadata({'needs_review': True, 'review_reason': 'What does the video show?'})['needs_review'])


class SocialAutomationTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.user = User.objects.create_user(username='automation-admin', is_superuser=True)
        self.source = SocialAccount.objects.create(provider='instagram', provider_id='123', display_name='source',
                                                    username='source', expires_at=timezone.now() + timedelta(days=30))
        self.destination = SocialAccount.objects.create(provider='youtube', provider_id='UCtest', display_name='channel')
        self.route = SocialRoute.objects.create(source=self.source, destination=self.destination,
                                                 enabled=True, enabled_at=timezone.now() - timedelta(days=1))
        self.item = SocialPublication.objects.create(route=self.route, instagram_account_id='123',
                                                      instagram_media_id='456', youtube_channel_id='UCtest',
                                                      instagram_url='https://www.instagram.com/p/ABC/',
                                                      media_type='IMAGE', youtube_title='Initial', instagram_caption='Treaty discussion')
        self.config = SocialAutomationConfig.objects.create(pk=1, enabled=True)

    def call(self, view, method, data=None, **kwargs):
        request = getattr(APIRequestFactory(), method)('/api/content/social/', data or {}, format='json')
        force_authenticate(request, user=self.user)
        return view.as_view()(request, **kwargs)

    def test_delay_and_gap_reserve_stable_slots(self):
        start = timezone.now() + timedelta(days=10)
        self.route.starts_at = start
        self.route.interval_minutes = 300
        self.route.save()
        first = reserve_slot(self.item)
        self.assertEqual(first, start)
        self.assertEqual(reserve_slot(self.item), first)
        second = SocialPublication.objects.create(route=self.route, instagram_account_id='123',
                                                   instagram_media_id='789', youtube_channel_id='UCtest',
                                                   media_type='VIDEO', youtube_title='Second')
        self.assertEqual(reserve_slot(second), start + timedelta(hours=5))

    def test_actual_upload_gap_prevents_catchup_bursts(self):
        now = timezone.now()
        self.route.interval_minutes = 300
        self.route.last_uploaded_at = now
        self.item.scheduled_for = now - timedelta(hours=5)
        self.assertEqual(due_at(self.item, now), now + timedelta(hours=5))
        self.route.ends_at = now + timedelta(hours=1)
        self.assertIsNone(due_at(self.item, now))

    @mock.patch('content_app.social_worker.fetch_media_detail')
    def test_future_or_unprepared_posts_never_start_download(self, fetch):
        self.item.status = 'approved'
        self.item.rights_confirmed = True
        self.item.scheduled_for = timezone.now() + timedelta(hours=10)
        self.item.save()
        self.assertIsNone(process_one())
        self.item.scheduled_for = timezone.now() - timedelta(hours=1)
        self.item.metadata_required = True
        self.item.save()
        self.assertIsNone(process_one())
        fetch.assert_not_called()

    @mock.patch('content_app.social_worker.generate_metadata')
    def test_missing_visual_context_returns_to_review_and_blocks_upload(self, generate):
        self.item.status = 'approved'
        self.item.metadata_required = True
        self.item.save()
        generate.return_value = {'needs_review': True, 'review_reason': 'What is shown?'}
        prepare_one_metadata()
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, 'review')
        self.assertEqual(self.item.metadata_status, 'needs_review')
        self.assertIsNone(process_one())

    @mock.patch('content_app.social_worker.generate_metadata', side_effect=lambda item: metadata())
    def test_metadata_is_saved_with_tags_and_one_source_link(self, _generate):
        self.item.metadata_required = True
        self.item.save()
        prepare_one_metadata()
        self.item.refresh_from_db()
        self.assertEqual(self.item.metadata_status, 'ready')
        self.assertEqual(self.item.youtube_tags, metadata()['tags'])
        self.assertEqual(self.item.youtube_description.count(self.item.instagram_url), 1)
        self.assertIn('#IndusWatersTreaty', self.item.youtube_description)
        self.assertEqual(self.item.first_comment, metadata()['first_comment'])

    @mock.patch('content_app.social_metadata.requests.post')
    def test_free_ai_never_falls_back_to_a_paid_model_and_respects_cap(self, post):
        with mock.patch.dict('os.environ', {'SOCIAL_TOKEN_ENCRYPTION_KEY': Fernet.generate_key().decode()}):
            self.config.ai_key_encrypted = seal('test-only-key')
            self.config.ai_daily_limit = 1
            self.config.save()
            post.return_value = SimpleNamespace(status_code=429)
            with self.assertRaises(MetadataRetry):
                generate_metadata(self.item)
            with self.assertRaisesRegex(MetadataRetry, 'Daily AI request cap'):
                generate_metadata(self.item)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(post.call_args.kwargs['json']['model'], 'openrouter/free')

    def test_settings_encrypt_keys_and_do_not_return_them(self):
        with mock.patch.dict('os.environ', {'SOCIAL_TOKEN_ENCRYPTION_KEY': Fernet.generate_key().decode()}):
            response = self.call(SocialAutomationSettingsView, 'patch', {'ai_key': 'test-secret', 'ai_model': 'openrouter/free'})
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('test-secret', json.dumps(response.data, default=str))
            self.config.refresh_from_db()
            self.assertNotIn('test-secret', self.config.ai_key_encrypted)
            self.assertTrue(response.data['ai_configured'])
        self.assertEqual(self.call(SocialAutomationSettingsView, 'patch', {'ai_model': 'paid/model'}).status_code, 400)

    def test_public_profile_connects_without_meta_credentials(self):
        response = self.call(SocialPublicAccountView, 'post', {'profile': '@owned.profile'})
        self.assertEqual(response.status_code, 201)
        account = SocialAccount.objects.get(pk=response.data['id'])
        self.assertEqual(account.source_mode, 'public')
        self.assertEqual(account.access_token_encrypted, '')

    def test_settings_updates_do_not_overwrite_worker_usage_or_discovery_state(self):
        stale_config = SocialAutomationConfig.objects.get(pk=1)
        checked_at = timezone.now()
        SocialAutomationConfig.objects.filter(pk=1).update(ai_usage_count=7, last_discovery_at=checked_at)
        with mock.patch('content_app.social_config_views.SocialAutomationConfig.objects.get_or_create',
                        return_value=(stale_config, False)):
            response = self.call(SocialAutomationSettingsView, 'patch', {'sync_interval_minutes': 10})
        self.assertEqual(response.status_code, 200)
        self.config.refresh_from_db()
        self.assertEqual(self.config.ai_usage_count, 7)
        self.assertEqual(self.config.last_discovery_at, checked_at)

    @mock.patch('content_app.social_public_source.list_public_posts')
    def test_public_profile_discovers_only_new_posts_once(self, posts):
        self.source.source_mode = 'public'
        self.source.provider_id = 'public:source'
        self.source.save()
        posts.return_value = {'profile_id': '123', 'data': [
            {'id': '987', 'media_type': 'IMAGE', 'caption': 'Event photo', 'permalink': 'https://www.instagram.com/p/NEW/', 'timestamp': timezone.now().isoformat()},
            {'id': '988', 'media_type': 'IMAGE', 'timestamp': (timezone.now() - timedelta(days=2)).isoformat()},
        ]}
        self.assertEqual(sync_owned_media(include_public=True)['discovered'], 1)
        self.assertEqual(sync_owned_media(include_public=True)['discovered'], 0)
        self.assertFalse(SocialPublication.objects.filter(instagram_media_id='988').exists())
        self.source.refresh_from_db()
        self.assertEqual(self.source.provider_id, '123')

    def test_sync_is_queued_without_network_calls(self):
        response = self.call(SocialSyncView, 'post')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['queued'])
        self.config.refresh_from_db()
        self.assertIsNotNone(self.config.sync_requested_at)

    @mock.patch('content_app.social_worker.sync_owned_media')
    def test_manual_sync_without_active_routes_is_acknowledged_once(self, sync):
        self.route.enabled = False
        self.route.save()
        self.config.sync_requested_at = timezone.now()
        self.config.save()
        self.assertIsNone(discover_if_due())
        self.config.refresh_from_db()
        self.assertGreaterEqual(self.config.last_discovery_at, self.config.sync_requested_at)
        sync.assert_not_called()

    @mock.patch('content_app.social_worker.sync_owned_media', return_value={'discovered': 0})
    def test_discovery_obeys_poll_interval_and_error_backoff(self, sync):
        self.source.last_synced_at = timezone.now() - timedelta(minutes=6)
        self.source.connection_error = 'Instagram blocked anonymous access.'
        self.source.save()
        self.assertIsNone(discover_if_due())
        sync.assert_not_called()
        self.source.last_synced_at = timezone.now() - timedelta(minutes=16)
        self.source.save()
        self.assertEqual(discover_if_due(), {'discovered': 0})
        self.assertTrue(sync.call_args.kwargs['include_public'])
        self.assertIsNotNone(sync.call_args.kwargs['due_before'])

    @mock.patch('content_app.social_public_source.list_public_posts')
    def test_bounded_source_batches_rotate_without_repolling_recent_accounts(self, posts):
        self.source.source_mode = 'public'
        self.source.save()
        for name in ('second', 'third'):
            source = SocialAccount.objects.create(provider='instagram', provider_id='public:' + name,
                                                  username=name, display_name=name, source_mode='public')
            SocialRoute.objects.create(source=source, destination=self.destination, enabled=True,
                                       enabled_at=timezone.now())
        ids = {'source': '123', 'second': '124', 'third': '125'}
        posts.side_effect = lambda name: {'profile_id': ids[name], 'data': []}
        with mock.patch.dict('os.environ', {'SOCIAL_SYNC_ACCOUNTS_PER_RUN': '2'}):
            self.assertEqual(discover_if_due()['checked_accounts'], 2)
            self.assertEqual(discover_if_due()['checked_accounts'], 1)
            self.assertIsNone(discover_if_due())
        self.assertEqual(posts.call_count, 3)

    @mock.patch('content_app.social_worker.generate_metadata')
    def test_late_ai_response_cannot_restore_a_paused_post(self, generate):
        self.item.metadata_required = True
        self.item.save()

        def pause_during_request(item):
            SocialPublication.objects.filter(pk=item.pk).update(status='skipped')
            return {'needs_review': True, 'review_reason': 'More context needed.'}

        generate.side_effect = pause_during_request
        prepare_one_metadata()
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, 'skipped')

    def test_approval_date_must_fit_route_window(self):
        self.route.ends_at = timezone.now() + timedelta(hours=2)
        self.route.save()
        response = self.call(SocialItemView, 'post', {
            'title': 'A factual title', 'rights_confirmed': True,
            'scheduled_for': (timezone.now() + timedelta(hours=3)).isoformat(),
        }, pk=self.item.pk, action='approve')
        self.assertEqual(response.status_code, 400)

    def test_route_settings_recalculate_pending_times_without_new_post_cutoff_change(self):
        cutoff = self.route.enabled_at
        start = timezone.now() + timedelta(days=10)
        response = self.call(SocialRouteDetailView, 'patch', {'starts_at': start.isoformat(), 'interval_minutes': 300, 'reschedule_pending': True}, pk=self.route.pk)
        self.assertEqual(response.status_code, 200)
        self.item.refresh_from_db()
        self.route.refresh_from_db()
        self.assertEqual(self.item.scheduled_for, start)
        self.assertEqual(self.route.enabled_at, cutoff)
        self.assertEqual(self.call(SocialRouteDetailView, 'patch', {'ends_at': (start - timedelta(hours=1)).isoformat()}, pk=self.route.pk).status_code, 400)

    def test_auto_approval_needs_route_rights_confirmation(self):
        self.assertEqual(self.call(SocialRouteDetailView, 'patch', {'auto_approve': True}, pk=self.route.pk).status_code, 400)

    @mock.patch('content_app.social_worker._youtube_client')
    def test_first_comment_uses_scope_and_is_never_automatically_repeated(self, client):
        self.destination.oauth_scopes = [COMMENT_SCOPE]
        self.destination.save()
        self.route.post_first_comment = True
        self.route.save()
        self.item.status = 'published'
        self.item.youtube_video_id = 'ABCDEFGHIJK'
        self.item.first_comment = 'What do you think?'
        self.item.save()
        insert = client.return_value.commentThreads.return_value.insert
        insert.return_value.execute.side_effect = TimeoutError()
        post_first_comment(self.item)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, 'published')
        self.assertTrue(self.item.comment_started)
        post_first_comment(self.item)
        self.assertEqual(insert.call_count, 1)

    def test_comment_oauth_access_is_explicit(self):
        with mock.patch.dict('os.environ', {'SOCIAL_TOKEN_ENCRYPTION_KEY': Fernet.generate_key().decode()}):
            SocialOAuthApp.objects.create(provider='youtube', client_id='local-client', client_secret_encrypted=seal('local-secret'))
            ordinary = start_authorization('youtube', self.user.pk, 'https://example.test/callback')
            comments = start_authorization('youtube', self.user.pk, 'https://example.test/callback', comments=True)
            self.assertNotIn('youtube.force-ssl', ordinary)
            self.assertIn('youtube.force-ssl', comments)

    def test_members_cannot_read_or_change_automation_secrets(self):
        self.user.is_superuser = False
        self.assertEqual(self.call(SocialAutomationSettingsView, 'get').status_code, 403)
        self.assertEqual(self.call(SocialPublicAccountView, 'post', {'profile': 'someone'}).status_code, 403)

    def test_unprepared_ai_metadata_cannot_be_approved(self):
        self.item.metadata_required = True
        self.item.save()
        response = self.call(SocialItemView, 'post', {'title': 'A title', 'rights_confirmed': True}, pk=self.item.pk, action='approve')
        self.assertEqual(response.status_code, 409)
