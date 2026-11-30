"""Match portal identities to real WordPress authors by administrator-owned email."""

import secrets
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.text import slugify
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from career_app import access


class AuthorError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


class WordPressClient:
    def __init__(self):
        self.base = (getattr(settings, 'WORDPRESS_URL', '') or '').rstrip('/')
        self.auth = (getattr(settings, 'WORDPRESS_USER', ''),
                     getattr(settings, 'WORDPRESS_APP_PASSWORD', ''))
        if not self.base or not all(self.auth):
            raise AuthorError('WordPress connection is not configured on the server.', 503)

    def request(self, method, path, **kwargs):
        try:
            response = requests.request(method, f'{self.base}/wp-json/wp/v2/{path}',
                                        auth=self.auth, timeout=(5, 20), allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise AuthorError('WordPress is unreachable. No author change was made.', 502) from None
        if not 200 <= response.status_code < 300:
            if response.status_code in (401, 403):
                raise AuthorError('The WordPress connection needs permission to list users and assign authors.', 502)
            raise AuthorError('WordPress refused the author request. Refresh before trying again.', 502)
        try:
            return response.json(), response.headers
        except ValueError:
            raise AuthorError('WordPress returned an invalid author response.', 502) from None

    def users(self, email=None):
        users = []
        page = 1
        while True:
            params = {'context': 'edit', 'per_page': 100, 'page': page,
                      '_fields': 'id,name,email,roles,slug,link,capabilities'}
            if email:
                params['search'] = email
            rows, headers = self.request('GET', 'users', params=params)
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise AuthorError('WordPress returned an invalid author list.', 502)
            users.extend(rows)
            try:
                pages = int(headers.get('X-WP-TotalPages', page if len(rows) < 100 else page + 1))
            except (ValueError, TypeError):
                raise AuthorError('WordPress returned invalid pagination.', 502) from None
            if pages > 20:
                raise AuthorError('The WordPress directory is too large for this request.', 502)
            if page >= pages:
                return users
            page += 1


def can_manage_authors(user):
    from accounts_app.article_permissions import article_capabilities
    return 'authors' in article_capabilities(user)


def eligible_users(actor):
    from accounts_app.article_permissions import article_capabilities
    users = User.objects.filter(is_active=True).select_related('profile').order_by('username')
    if actor.is_superuser:
        return list(users)
    if not (can_manage_authors(actor) or 'credit_any' in article_capabilities(actor)):
        return [actor]
    return [user for user in users if not user.is_superuser
            and access._in_content_department(access.get_member_for_user(user))]


def identity_email(user):
    email = (user.email or '').strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        raise AuthorError('This portal account needs a valid email in User Management.') from None
    if User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
        raise AuthorError('Multiple portal accounts use this email. An admin must resolve the duplicate.')
    return email


def resolve_author(user, client, rows=None):
    email = identity_email(user)
    candidates = rows if rows is not None else client.users(email)
    if not isinstance(candidates, list) or any(not isinstance(row, dict) for row in candidates):
        raise AuthorError('WordPress returned an invalid author list.', 502)
    matches = [row for row in candidates
               if str(row.get('email') or '').strip().lower() == email]
    if len(matches) != 1:
        raise AuthorError('Multiple WordPress users match this email.' if matches
                          else 'No WordPress author matches this email. Open Articles & Reports > Authors.')
    author = matches[0]
    if type(author.get('id')) is not int or author['id'] <= 0:
        raise AuthorError('WordPress returned an invalid author ID.', 502)
    return author


def public_author(author):
    return {key: author.get(key) for key in ('id', 'name', 'slug', 'link')}


def is_post_author(author):
    capabilities = author.get('capabilities')
    return (type(author.get('id')) is int and author['id'] > 0
            and isinstance(capabilities, dict) and capabilities.get('edit_posts') is True)


def selected_author(author_id, client):
    if type(author_id) is not int or author_id <= 0:
        raise AuthorError('Choose a valid WordPress author ID.', 400)
    author, _ = client.request('GET', f'users/{author_id}', params={
        'context': 'edit', '_fields': 'id,name,slug,link,capabilities',
    })
    if not isinstance(author, dict) or type(author.get('id')) is not int or author['id'] != author_id:
        raise AuthorError('WordPress returned an invalid author response. Refresh before trying again.', 502)
    if not is_post_author(author):
        raise AuthorError('This WordPress account cannot author posts. Choose an account with writing access.')
    return author


def ensure_author(user, client, create_missing=False):
    email = identity_email(user)
    rows = client.users(email)
    if any(str(row.get('email') or '').strip().lower() == email for row in rows):
        return resolve_author(user, client, rows), False
    if not create_missing:
        raise AuthorError('No WordPress account matches this email. Create an author profile first.')
    member = access.get_member_for_user(user)
    name = ((getattr(member, 'candidate_name', '') or '').strip()
            or user.get_full_name().strip() or getattr(getattr(user, 'profile', None), 'display_name', '').strip()
            or user.username)
    # WordPress enforces unique emails. A retry checks that identity before creating again.
    try:
        author, _ = client.request('POST', 'users', json={
            'username': f'tv-{user.pk}-{slugify(user.username)[:40] or "writer"}',
            'email': email, 'name': name[:250], 'roles': ['contributor'],
            'password': secrets.token_urlsafe(48),
        })
    except AuthorError:
        rows = client.users(email)
        if any(str(row.get('email') or '').strip().lower() == email for row in rows):
            return resolve_author(user, client, rows), False
        raise
    if not isinstance(author, dict):
        raise AuthorError('WordPress returned an invalid author response.', 502)
    return resolve_author(user, client, [author]), True


def sync_author_photo(user, client=None, rows=None):
    """Copy the public portal photo to the matching WordPress author only."""
    client = client or WordPressClient()
    author = resolve_author(user, client, rows)
    url = (getattr(getattr(user, 'profile', None), 'avatar_url', '') or '').strip()
    if url:
        parts = urlparse(url)
        if parts.scheme != 'https' or parts.hostname != 'res.cloudinary.com' or '/image/upload/' not in parts.path:
            raise AuthorError('The profile photo must be a public Cloudinary image.', 400)
    updated, _ = client.request('POST', f'users/{author["id"]}', json={
        'meta': {'tiesverse_avatar_url': url},
    })
    if not isinstance(updated, dict) or not isinstance(updated.get('meta'), dict) or updated['meta'].get('tiesverse_avatar_url') != url:
        raise AuthorError('WordPress did not save the author photo. Check the author photo plugin.', 502)
    return author


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def wordpress_authors(request):
    from accounts_app.article_permissions import article_capabilities
    if not article_capabilities(request.user):
        return Response({'detail': 'You do not have access to Articles & Reports.'}, status=403)
    manage = can_manage_authors(request.user)
    if request.method == 'POST' and not manage:
        return Response({'detail': 'Only a content lead or admin can manage author profiles.'}, status=403)
    try:
        client = WordPressClient()
        users = eligible_users(request.user)
        select_author = 'credit_any' in article_capabilities(request.user)
        if request.method == 'POST':
            if not isinstance(request.data, dict):
                raise AuthorError('Send an author action as a JSON object.', 400)
            target = next((u for u in users if str(u.pk) == str(request.data.get('user_id'))), None)
            if not target:
                raise AuthorError('That portal user is not in your author directory.', 403)
            action = request.data.get('action')
            if action == 'ensure':
                if not isinstance(request.data.get('create_missing', False), bool):
                    raise AuthorError('create_missing must be true or false.', 400)
                author, created = ensure_author(target, client, request.data.get('create_missing', False))
                photo_synced = False
                try:
                    sync_author_photo(target, client)
                    photo_synced = True
                except AuthorError:
                    pass
                return Response({'author': public_author(author), 'created': created, 'photo_synced': photo_synced})
            if action == 'sync_photo':
                author = sync_author_photo(target, client)
                return Response({'author': public_author(author), 'photo_synced': True})
            if action == 'rename':
                name = request.data.get('name')
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 250:
                    raise AuthorError('Public author name must be 1 to 250 characters.', 400)
                author = resolve_author(target, client)
                changed, _ = client.request('POST', f'users/{author["id"]}', json={'name': name.strip()})
                return Response({'author': public_author(resolve_author(target, client, [changed]))})
            raise AuthorError('Unknown author action.', 400)
        wp_users = client.users() if manage or select_author else client.users(identity_email(request.user))
        members = []
        for user in users:
            try:
                author = public_author(resolve_author(user, client, wp_users))
                problem, problem_status = '', None
            except AuthorError as exc:
                author, problem, problem_status = None, str(exc), exc.status
            members.append({'user_id': user.pk, 'username': user.username,
                            'name': user.get_full_name() or getattr(getattr(user, 'profile', None), 'display_name', '') or user.username,
                            'email': user.email, 'avatar_url': getattr(getattr(user, 'profile', None), 'avatar_url', ''),
                            'author': author, 'problem': problem,
                            'problem_status': problem_status,
                            'article_access': access.get_article_access(user)[0]})
        data = {'members': members, 'me_user_id': request.user.pk, 'can_manage': manage,
                'can_select_author': select_author}
        if select_author:
            data['selectable_authors'] = [public_author(author) for author in wp_users if is_post_author(author)]
            data['selectable_authors'].sort(key=lambda author: (str(author.get('name') or '').casefold(), author['id']))
        return Response(data)
    except AuthorError as exc:
        return Response({'detail': str(exc)}, status=exc.status)
