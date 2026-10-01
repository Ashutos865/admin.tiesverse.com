import json
from unittest import mock
from urllib.parse import urlparse

import requests
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from career_app.models import OnboardingSubmission
from config.wordpress_authors import AuthorError, WordPressClient, ensure_author, resolve_author


def reply(data, status=200, headers=None):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(data).encode()
    response.headers.update({'Content-Type': 'application/json', **(headers or {})})
    return response


@override_settings(WORDPRESS_URL='https://wordpress.test', WORDPRESS_USER='service', WORDPRESS_APP_PASSWORD='test-password')
class WordPressAuthorTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.admin = User.objects.create_user('admin', email='admin@example.test', is_superuser=True)
        self.writer = User.objects.create_user('writer', email='writer@example.test')
        self.other = User.objects.create_user('other', email='other@example.test')
        self.lead = User.objects.create_user('lead', email='lead@example.test')
        self.outsider = User.objects.create_user('outsider', email='outsider@example.test')
        for user in (self.writer, self.other, self.lead):
            OnboardingSubmission.objects.create(candidate_id=user.username, candidate_email=user.email,
                                                token=f'test-token-{user.username}',
                                                candidate_name=user.username.title(), assigned_departments=['Content'],
                                                portal_role='team_lead' if user == self.lead else 'member', status='verified')
        self.users = [{'id': n, 'email': user.email, 'name': user.username.title(), 'slug': user.username,
                       'roles': ['contributor'], 'capabilities': {'edit_posts': True},
                       'link': f'https://wordpress.test/author/{user.username}/'}
                      for n, user in ((1, self.admin), (41, self.writer), (42, self.other), (43, self.lead))]
        self.posts = {101: {'id': 101, 'author': 41, 'status': 'draft', 'excerpt': {'raw': 'Original summary'}},
                      102: {'id': 102, 'author': 42, 'status': 'draft'},
                      103: {'id': 103, 'author': 41, 'status': 'publish'}}
        self.remote = mock.patch('requests.request', side_effect=self.upstream).start()
        self.addCleanup(mock.patch.stopall)
        self.client = APIClient()

    def upstream(self, method=None, url=None, **kwargs):
        path = urlparse(url).path.removeprefix('/wp-json/wp/v2/')
        if path == 'users' and method == 'GET':
            search = kwargs.get('params', {}).get('search', '').lower()
            rows = [row for row in self.users if search in row['email'].lower()]
            return reply(rows, headers={'X-WP-TotalPages': '1'})
        if path == 'users' and method == 'POST':
            body = kwargs['json']
            self.users.append({'id': 99, **body, 'link': 'https://wordpress.test/author/new/'})
            return reply(self.users[-1], 201)
        if path.startswith('users/') and method == 'GET':
            row = next((row for row in self.users if row['id'] == int(path.split('/')[1])), None)
            return reply(row if row else {'code': 'rest_user_invalid_id'}, 200 if row else 404)
        if path.startswith('users/') and method == 'POST':
            row = next(row for row in self.users if row['id'] == int(path.split('/')[1]))
            row.update(kwargs['json'])
            return reply(row)
        if path.startswith(('posts/', 'pages/')) and method == 'GET':
            return reply(self.posts[int(path.split('/')[1])])
        if path in ('posts', 'pages') and method == 'POST':
            body = json.loads(kwargs['data'])
            return reply({'id': 200, **body}, 201)
        if path.startswith(('posts/', 'pages/')) and method in ('POST', 'PATCH', 'PUT'):
            body = json.loads(kwargs['data'])
            row = self.posts[int(path.split('/')[1])]
            row.update(body)
            return reply(row)
        return reply([])

    def login(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')

    def post(self, body, path='posts', user=None):
        self.login(user or self.writer)
        return self.client.post(f'/api/wordpress/wp-json/wp/v2/{path}', body, format='json')

    def test_new_draft_uses_real_author_and_keeps_excerpt(self):
        response = self.post({'title': 'Report', 'excerpt': 'Custom summary'})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['author'], 41)
        self.assertEqual(response.json()['status'], 'draft')
        self.assertEqual(response.json()['excerpt'], 'Custom summary')
        self.assertNotIn('meta', response.json())

    def test_full_publisher_defaults_to_own_author(self):
        permission = Permission.objects.get(codename='can_publish_articles', content_type__app_label='accounts_app')
        self.writer.user_permissions.add(permission)
        response = self.post({'status': 'publish'})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['author'], 41)

    def test_admin_new_page_defaults_to_own_author(self):
        response = self.post({'title': 'Page', 'status': 'publish'}, 'pages', self.admin)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['author'], 1)

    def test_lead_publishing_retains_writer_byline(self):
        response = self.post({'status': 'publish', 'content': 'Reviewed'}, 'posts/101', self.lead)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['author'], 41)
        self.assertNotIn('author', json.loads(self.remote.call_args.kwargs['data']))

    def test_lead_cannot_select_even_a_connected_writer(self):
        response = self.post({'author': 42, 'title': 'Assigned report'}, user=self.lead)
        self.assertEqual(response.status_code, 400)
        self.remote.assert_not_called()

    def test_lead_cannot_credit_unconnected_account(self):
        self.assertEqual(self.post({'author': 999}, user=self.lead).status_code, 400)

    def test_writer_cannot_impersonate_another_author(self):
        self.assertEqual(self.post({'author': 42}).status_code, 400)
        self.assertFalse(any(c.kwargs.get('method') == 'POST' for c in self.remote.call_args_list))

    def test_manual_author_selection_is_rejected_for_non_superusers(self):
        for user, author in ((self.writer, 41), (self.lead, 43)):
            with self.subTest(user=user.username):
                self.assertEqual(self.post({'author': author}, user=user).status_code, 400)
        self.remote.assert_not_called()

    def test_superadmin_can_change_an_existing_writer_byline(self):
        response = self.post({'author': 42, 'status': 'publish'}, 'posts/101', self.admin)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.posts[101]['author'], 42)
        self.assertEqual(self.posts[101]['status'], 'publish')
        self.assertEqual(json.loads(self.remote.call_args.kwargs['data'])['author'], 42)

    def test_superadmin_new_post_uses_explicit_author_without_changing_profiles(self):
        users_before = json.loads(json.dumps(self.users))
        response = self.post({'author': 42, 'status': 'publish', 'excerpt': 'Report summary'}, user=self.admin)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['author'], 42)
        self.assertEqual(response.json()['excerpt'], 'Report summary')
        self.assertEqual(self.users, users_before)
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.email, 'admin@example.test')
        self.assertTrue(self.admin.is_superuser)
        self.assertEqual(self.remote.call_count, 2)
        lookup = self.remote.call_args_list[0]
        self.assertEqual(lookup.args[:2], ('GET', 'https://wordpress.test/wp-json/wp/v2/users/42'))
        self.assertEqual(lookup.kwargs['params']['context'], 'edit')

    def test_superadmin_new_post_without_selection_keeps_automatic_author(self):
        response = self.post({'title': 'Automatic credit'}, user=self.admin)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['author'], 1)

    def test_superadmin_edit_without_selection_retains_original_byline(self):
        self.posts[101]['author'] = 777
        response = self.post({'status': 'publish'}, 'posts/101', self.admin)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['author'], 777)
        self.assertNotIn('author', json.loads(self.remote.call_args.kwargs['data']))
        self.assertEqual(self.remote.call_count, 1)

    def test_explicit_credit_does_not_require_superadmins_own_connection(self):
        self.users = [row for row in self.users if row['id'] != 1]
        self.assertEqual(self.post({'title': 'Unlinked default'}, user=self.admin).status_code, 409)
        response = self.post({'author': 41, 'title': 'Writer credit'}, user=self.admin)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['author'], 41)

    def test_explicit_credit_does_not_require_superadmins_own_email_identity(self):
        original = self.admin.email
        for email in ('invalid-address', original):
            with self.subTest(email=email):
                self.admin.email = email
                self.admin.save(update_fields=['email'])
                if email == original:
                    User.objects.create_user('duplicate-admin-email', email=original.upper())
                self.assertEqual(self.post({'author': 41}, user=self.admin).json()['author'], 41)

    def test_superadmin_cannot_override_wordpress_page_author(self):
        for path in ('pages', 'pages/101'):
            with self.subTest(path=path):
                self.assertEqual(self.post({'author': 42}, path, self.admin).status_code, 400)
        self.remote.assert_not_called()

    def test_superadmin_author_override_on_each_supported_write_method(self):
        self.login(self.admin)
        for method in ('post', 'put', 'patch'):
            with self.subTest(method=method):
                response = getattr(self.client, method)('/api/wordpress/wp-json/wp/v2/posts/101', {'author': 42}, format='json')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['author'], 42)

    def test_non_superuser_author_override_is_blocked_on_each_write_method(self):
        for user in (self.writer, self.lead):
            self.login(user)
            for method in ('post', 'put', 'patch'):
                with self.subTest(user=user.username, method=method):
                    response = getattr(self.client, method)('/api/wordpress/wp-json/wp/v2/posts/101', {'author': 42}, format='json')
                    self.assertEqual(response.status_code, 400)
        self.remote.assert_not_called()

    def test_staff_and_delegated_publisher_cannot_select_author(self):
        self.writer.is_staff = True
        self.writer.save(update_fields=['is_staff'])
        self.writer.user_permissions.add(*Permission.objects.filter(
            content_type__app_label='accounts_app',
            codename__in=['can_publish_articles', 'can_delegate_permissions']))
        response = self.post({'author': 42}, user=self.writer)
        self.assertEqual(response.status_code, 400)
        self.remote.assert_not_called()
        directory = self.client.get('/api/wordpress-authors/').json()
        self.assertTrue(directory['can_manage'])
        self.assertFalse(directory['can_select_author'])
        self.assertNotIn('selectable_authors', directory)

    def test_client_claim_cannot_grant_superadmin_author_override(self):
        token = AccessToken.for_user(self.lead)
        token['is_superuser'] = True
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        response = self.client.post('/api/wordpress/wp-json/wp/v2/posts', {'author': 42}, format='json')
        self.assertEqual(response.status_code, 400)
        self.remote.assert_not_called()
        self.assertFalse(self.client.get('/api/wordpress-authors/').json()['can_select_author'])

    def test_revoked_superadmin_cannot_use_existing_token_to_select_author(self):
        self.login(self.admin)
        self.admin.is_superuser = False
        self.admin.save(update_fields=['is_superuser'])
        self.admin.user_permissions.add(Permission.objects.get(
            codename='can_publish_articles', content_type__app_label='accounts_app'))
        response = self.client.post('/api/wordpress/wp-json/wp/v2/posts', {'author': 42}, format='json')
        self.assertEqual(response.status_code, 400)
        self.remote.assert_not_called()

    def test_superadmin_author_id_must_be_a_positive_json_integer(self):
        for author in (None, 0, -1, True, False, 1.5, 'no', '42', '', [], {}):
            with self.subTest(author=author):
                self.assertEqual(self.post({'author': author}, user=self.admin).status_code, 400)
        self.remote.assert_not_called()

    def test_unknown_wordpress_author_blocks_write(self):
        response = self.post({'author': 999}, 'posts/101', self.admin)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.posts[101]['author'], 41)
        self.assertEqual(self.remote.call_count, 1)
        self.assertEqual(self.remote.call_args.args[0], 'GET')

    def test_selected_author_needs_actual_writing_capability(self):
        for capabilities in (None, {}, {'edit_posts': False}, {'edit_posts': 'true'}, ['edit_posts']):
            with self.subTest(capabilities=capabilities):
                self.users[2]['capabilities'] = capabilities
                self.remote.reset_mock()
                response = self.post({'author': 42}, 'posts/101', self.admin)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(self.posts[101]['author'], 41)
                self.assertEqual(self.remote.call_count, 1)
                self.assertEqual(self.remote.call_args.args[0], 'GET')

    def test_custom_wordpress_writer_role_is_selectable(self):
        self.users[2]['roles'] = ['custom_editor']
        self.assertEqual(self.post({'author': 42}, user=self.admin).json()['author'], 42)

    def test_selected_author_is_revalidated_after_directory_load(self):
        self.login(self.admin)
        directory = self.client.get('/api/wordpress-authors/').json()
        self.assertIn(42, [author['id'] for author in directory['selectable_authors']])
        self.users[2]['capabilities']['edit_posts'] = False
        self.assertEqual(self.post({'author': 42}, 'posts/101', self.admin).status_code, 409)
        self.assertEqual(self.posts[101]['author'], 41)

    def test_invalid_selected_author_response_blocks_write(self):
        for data in ([], None, {}, {'id': 41}, {'id': '42'}, {'id': True}):
            with self.subTest(data=data):
                self.remote.reset_mock()
                self.remote.side_effect = None
                self.remote.return_value = reply(data)
                self.assertEqual(self.post({'author': 42}, 'posts/101', self.admin).status_code, 502)
                self.assertEqual(self.posts[101]['author'], 41)
                self.assertEqual(self.remote.call_count, 1)

    def test_author_lookup_failure_never_writes_or_leaks_secrets(self):
        for failure in (requests.Timeout('private credentials'), reply({}, 401), reply({}, 403), reply({}, 500)):
            with self.subTest(failure=failure):
                self.remote.reset_mock()
                self.remote.side_effect = failure if isinstance(failure, Exception) else None
                self.remote.return_value = failure
                response = self.post({'author': 42}, 'posts/101', self.admin)
                self.assertEqual(response.status_code, 502)
                self.assertEqual(self.posts[101]['author'], 41)
                self.assertNotIn('private credentials', response.content.decode())
                self.assertNotIn('test-password', response.content.decode())
                self.assertEqual(self.remote.call_count, 1)

    def test_reassigned_draft_uses_new_author_for_writer_ownership(self):
        self.assertEqual(self.post({'author': 42}, 'posts/101', self.admin).status_code, 200)
        self.assertEqual(self.post({'content': 'Old author edit'}, 'posts/101', self.writer).status_code, 403)
        self.assertEqual(self.post({'content': 'New author edit'}, 'posts/101', self.other).status_code, 200)

    def test_new_lead_post_is_credited_to_the_lead_automatically(self):
        response = self.post({'title': 'Lead report'}, user=self.lead)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['author'], 43)

    def test_writer_can_update_own_draft(self):
        response = self.post({'content': 'Revised'}, 'posts/101')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['author'], 41)

    def test_writer_cannot_update_someone_elses_draft(self):
        self.assertEqual(self.post({'content': 'Hijacked'}, 'posts/102').status_code, 403)

    def test_writer_cannot_demote_or_edit_published_post(self):
        self.assertEqual(self.post({'content': 'Revised'}, 'posts/103').status_code, 403)
        self.assertEqual(self.posts[103]['status'], 'publish')

    def test_writer_cannot_publish_or_delete(self):
        self.assertEqual(self.post({'status': 'publish'}).status_code, 403)
        self.assertEqual(self.client.delete('/api/wordpress/wp-json/wp/v2/posts/101').status_code, 403)

    def test_writer_cannot_use_prefix_or_path_bypass(self):
        for path in ('posts-extra', 'posts/101/revisions', 'posts/../users', 'media/settings'):
            with self.subTest(path=path):
                self.assertIn(self.post({'roles': ['administrator']}, path).status_code, (400, 403))

    def test_rest_route_override_is_rejected(self):
        self.assertEqual(self.post({}, 'posts?rest_route=/wp/v2/users').status_code, 400)

    def test_wordpress_method_override_cannot_turn_read_into_delete(self):
        self.login(self.writer)
        self.assertEqual(self.client.get('/api/wordpress/wp-json/wp/v2/posts/101?_method=DELETE').status_code, 400)
        self.remote.assert_not_called()

    def test_author_query_parameter_cannot_bypass_checks(self):
        for user in (self.writer, self.lead, self.admin):
            for query in ('author=42', 'author=41&status=publish', 'author=', 'author[]=42', 'author[id]=42'):
                with self.subTest(user=user.username, query=query):
                    self.assertEqual(self.post({}, f'posts?{query}', user).status_code, 400)
        self.remote.assert_not_called()

    def test_status_query_parameter_cannot_publish_a_draft(self):
        response = self.post({}, 'posts?status=publish')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['status'], 'draft')
        self.assertNotIn('status', self.remote.call_args.kwargs['params'])

    def test_malformed_post_json_is_rejected(self):
        self.login(self.writer)
        for raw in ('[]', 'null', '{broken'):
            with self.subTest(raw=raw):
                response = self.client.post('/api/wordpress/wp-json/wp/v2/posts', data=raw, content_type='application/json')
                self.assertEqual(response.status_code, 400)

    def test_post_file_upload_is_rejected_without_a_server_error(self):
        for user in (self.writer, self.admin):
            self.login(user)
            file = SimpleUploadedFile('photo.jpg', b'image', content_type='image/jpeg')
            response = self.client.post('/api/wordpress/wp-json/wp/v2/posts', {'file': file}, format='multipart')
            self.assertEqual(response.status_code, 400)

    def test_uncertain_user_creation_rechecks_email_instead_of_creating_twice(self):
        self.remote.side_effect = [reply([]), requests.Timeout(), reply([{**self.users[1], 'id': 99}])]
        author, created = ensure_author(self.writer, WordPressClient(), create_missing=True)
        self.assertEqual(author['id'], 99)
        self.assertFalse(created)
        self.assertEqual(sum(c.args[0] == 'POST' for c in self.remote.call_args_list if c.args), 1)

    def test_malformed_rename_response_is_a_provider_error(self):
        self.login(self.lead)
        self.remote.side_effect = [reply([self.users[1]]), reply([])]
        response = self.client.post('/api/wordpress-authors/', {'action': 'rename', 'user_id': self.writer.pk, 'name': 'Writer'}, format='json')
        self.assertEqual(response.status_code, 502)

    def test_author_id_validation(self):
        for author in (None, 0, -1, True, 1.5, 'no'):
            with self.subTest(author=author):
                self.assertEqual(self.post({'author': author}, user=self.lead).status_code, 400)

    def test_missing_author_blocks_shared_account_fallback(self):
        self.users = [row for row in self.users if row['id'] != 41]
        response = self.post({'title': 'Unlinked writer'})
        self.assertEqual(response.status_code, 409)
        self.assertIn('No WordPress author', response.json()['detail'])

    def test_duplicate_portal_email_is_not_an_identity(self):
        User.objects.create_user('duplicate', email=self.writer.email.upper())
        self.assertEqual(self.post({}).status_code, 409)

    def test_duplicate_wordpress_email_blocks_publication(self):
        self.users.append({**self.users[1], 'id': 77})
        self.assertEqual(self.post({}).status_code, 409)

    def test_email_match_is_exact_and_case_insensitive(self):
        self.users[1]['email'] = 'WRITER@EXAMPLE.TEST'
        self.users.append({'id': 78, 'email': 'extra-writer@example.test'})
        self.assertEqual(resolve_author(self.writer, WordPressClient())['id'], 41)

    def test_writer_cannot_access_raw_wordpress_users(self):
        for user in (self.writer, self.lead):
            self.login(user)
            self.assertEqual(self.client.get('/api/wordpress/wp-json/wp/v2/users').status_code, 403)
            self.assertEqual(self.client.post('/api/wordpress/wp-json/wp/v2/users', {'roles': ['administrator']}, format='json').status_code, 403)

    def test_directory_returns_only_own_identity_to_writer(self):
        self.login(self.writer)
        response = self.client.get('/api/wordpress-authors/')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['can_manage'])
        self.assertFalse(response.json()['can_select_author'])
        self.assertNotIn('selectable_authors', response.json())
        self.assertEqual([row['user_id'] for row in response.json()['members']], [self.writer.pk])
        self.assertEqual(response.json()['members'][0]['author']['id'], 41)
        self.assertIsNone(response.json()['members'][0]['problem_status'])
        self.assertNotIn('password', response.content.decode())

    def test_lead_directory_excludes_admin_and_other_department(self):
        self.login(self.lead)
        data = self.client.get('/api/wordpress-authors/').json()
        self.assertTrue(data['can_manage'])
        self.assertFalse(data['can_select_author'])
        self.assertNotIn('selectable_authors', data)
        self.assertEqual({row['user_id'] for row in data['members']}, {self.writer.pk, self.other.pk, self.lead.pk})

    def test_directory_distinguishes_identity_and_provider_failures(self):
        self.users = [row for row in self.users if row['id'] != 41]
        self.users[1]['id'] = 'bad-id'
        self.login(self.admin)
        data = self.client.get('/api/wordpress-authors/').json()
        members = {member['user_id']: member for member in data['members']}
        self.assertEqual(members[self.writer.pk]['problem_status'], 409)
        self.assertEqual(members[self.other.pk]['problem_status'], 502)
        self.assertIsNone(members[self.admin.pk]['problem_status'])

    def test_superadmin_directory_only_exposes_safe_eligible_author_fields(self):
        self.users.extend([
            {'id': 88, 'name': 'External Editor', 'email': 'external@example.test',
             'slug': 'external', 'roles': ['custom_writer'], 'capabilities': {'edit_posts': True},
             'password': 'never-expose', 'link': 'https://wordpress.test/author/external/'},
            {'id': 89, 'name': 'Subscriber', 'email': 'subscriber@example.test', 'capabilities': {'read': True}},
            {'id': 90, 'name': 'Missing capability', 'email': 'unknown@example.test'},
            {'id': True, 'name': 'Invalid ID', 'email': 'invalid@example.test', 'capabilities': {'edit_posts': True}},
        ])
        self.login(self.admin)
        data = self.client.get('/api/wordpress-authors/').json()
        self.assertTrue(data['can_manage'])
        self.assertTrue(data['can_select_author'])
        self.assertEqual({author['id'] for author in data['selectable_authors']}, {1, 41, 42, 43, 88})
        for author in data['selectable_authors']:
            self.assertEqual(set(author), {'id', 'name', 'slug', 'link'})
        self.assertNotIn('never-expose', json.dumps(data))
        self.assertEqual(self.remote.call_count, 1)

    def test_new_portal_user_automatically_matches_existing_wordpress_email(self):
        self.login(self.admin)
        created = self.client.post('/api/accounts/users/', {'username': 'new-editor', 'email': 'new@example.test', 'password': 'test-only-password'}, format='json')
        self.assertEqual(created.status_code, 201)
        self.users.append({'id': 80, 'name': 'New Editor', 'email': 'new@example.test'})
        data = self.client.get('/api/wordpress-authors/').json()
        row = next(row for row in data['members'] if row['user_id'] == created.json()['id'])
        self.assertEqual(row['author']['id'], 80)

    def test_existing_author_is_reused_without_a_password_change(self):
        author, created = ensure_author(self.writer, WordPressClient(), create_missing=True)
        self.assertFalse(created)
        self.assertEqual(author['id'], 41)
        self.assertFalse(any(c.args[0] == 'POST' for c in self.remote.call_args_list if c.args))

    def test_lead_can_create_missing_contributor_then_writer_can_post(self):
        self.users = [row for row in self.users if row['id'] != 41]
        self.login(self.lead)
        response = self.client.post('/api/wordpress-authors/', {'action': 'ensure', 'user_id': self.writer.pk, 'create_missing': True, 'roles': ['administrator']}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['created'])
        self.assertNotIn('password', response.content.decode())
        self.assertEqual(self.users[-1]['roles'], ['contributor'])
        self.assertGreaterEqual(len(self.users[-1]['password']), 48)
        self.assertEqual(self.post({}).json()['author'], 99)

    def test_lead_cannot_provision_an_outsider_or_admin(self):
        self.login(self.lead)
        for user in (self.outsider, self.admin):
            self.assertEqual(self.client.post('/api/wordpress-authors/', {'action': 'ensure', 'user_id': user.pk, 'create_missing': True}, format='json').status_code, 403)

    def test_writer_cannot_manage_profiles(self):
        self.login(self.writer)
        self.assertEqual(self.client.post('/api/wordpress-authors/', {'action': 'rename', 'user_id': self.writer.pk, 'name': 'Other'}, format='json').status_code, 403)

    def test_public_name_edit_does_not_change_identity_or_permissions(self):
        self.login(self.lead)
        response = self.client.post('/api/wordpress-authors/', {'action': 'rename', 'user_id': self.writer.pk, 'name': 'Credited Writer', 'email': 'other@example.test', 'roles': ['administrator']}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.users[1]['name'], 'Credited Writer')
        self.assertEqual(self.users[1]['email'], self.writer.email)
        self.assertEqual(self.users[1]['roles'], ['contributor'])

    def test_unauthed_and_unrelated_users_are_rejected(self):
        self.assertEqual(self.client.get('/api/wordpress-authors/').status_code, 401)
        self.login(self.outsider)
        self.assertEqual(self.client.get('/api/wordpress-authors/').status_code, 403)

    def test_upstream_failure_is_clear_and_does_not_leak_credentials(self):
        self.remote.side_effect = requests.Timeout('secret provider details')
        response = self.post({})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn('secret', response.content.decode())
        self.assertNotIn('test-password', response.content.decode())

    def test_user_pagination_does_not_silently_drop_authors(self):
        self.remote.side_effect = [reply([{'id': 2, 'email': 'other@example.test'}], headers={'X-WP-TotalPages': '2'}),
                                   reply([self.users[1]], headers={'X-WP-TotalPages': '2'})]
        self.assertEqual(resolve_author(self.writer, WordPressClient())['id'], 41)
        self.assertEqual(self.remote.call_args.kwargs['params']['page'], 2)

    def test_excessive_or_invalid_remote_directory_is_bounded(self):
        for data, headers in (([], {'X-WP-TotalPages': '21'}), ([], {'X-WP-TotalPages': 'oops'}), ({'wrong': []}, {})):
            with self.subTest(data=data, headers=headers):
                self.remote.side_effect = None
                self.remote.return_value = reply(data, headers=headers)
                with self.assertRaises(AuthorError):
                    WordPressClient().users()

    def test_profile_cannot_change_email_permissions_or_password(self):
        self.login(self.writer)
        old_password = self.writer.password
        for payload in ({'email': self.other.email}, {'is_superuser': True}, {'is_staff': True},
                        {'permissions': ['can_publish_articles']}, {'password': 'bypass-otp'}, {'username': 'admin'}):
            with self.subTest(payload=payload):
                response = self.client.put('/api/accounts/profile/', payload, format='json')
                self.assertEqual(response.status_code, 400)
                self.assertIn('error', response.json())
        self.writer.refresh_from_db()
        self.assertEqual(self.writer.email, 'writer@example.test')
        self.assertEqual(self.writer.password, old_password)
        self.assertFalse(self.writer.is_superuser)
        self.assertFalse(self.writer.user_permissions.exists())

    def test_profile_settings_still_save(self):
        self.login(self.writer)
        response = self.client.put('/api/accounts/profile/', {'email': self.writer.email, 'profile': {'display_name': 'Writer Name', 'theme': 'dark'}}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['profile']['display_name'], 'Writer Name')
        self.assertEqual(response.json()['profile']['theme'], 'dark')

    def test_admin_user_management_still_changes_identity(self):
        self.login(self.admin)
        response = self.client.patch(f'/api/accounts/users/{self.writer.pk}/', {'email': 'updated@example.test'}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['email'], 'updated@example.test')
