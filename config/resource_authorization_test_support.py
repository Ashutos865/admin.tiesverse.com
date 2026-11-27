"""Synthetic identities and HTTP observations for resource authorization tests."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import TestCase
from django.urls import resolve
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from career_app.models import MemberAccount, OnboardingSubmission


HTTP_OBSERVATIONS = []


def evidence_path(url):
    parts = urlsplit(url)
    sensitive = {'token', 't', 'p', 'code', 'seat_token', 'challenge', 'api_key'}
    query = urlencode([(key, '[redacted]' if key.lower() in sensitive else value)
                       for key, value in parse_qsl(parts.query, keep_blank_values=True)])
    return urlunsplit(('', '', parts.path, query, ''))


class ResourceAuthorizationCase(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        cache.clear()
        self.users, self.members, self.tokens = {}, {}, {}
        for name, department, role in (
            ('user_a', 'Research', 'member'), ('user_b', 'Design', 'member'),
            ('teamlead', 'Research', 'team_lead'),
            ('recruiter', 'Recruitment', 'member'),
            ('advisory', 'Advisory', 'advisory'),
            ('finance', 'Finance', 'member'),
            ('suspended', 'Finance', 'member'),
        ):
            self.actor(name, department, role)
        self.actor('admin', superuser=True)
        self.actor('unmapped')
        # The token predates suspension, as it would in a still-open browser.
        get_user_model().objects.filter(pk=self.users['suspended'].pk).update(is_active=False)
        MemberAccount.objects.filter(user_id=self.users['suspended'].pk).update(is_active=False)
        OnboardingSubmission.objects.filter(pk=self.members['suspended'].pk).update(account_status='SUSPENDED')

    def actor(self, name, department=None, role='member', superuser=False):
        user = get_user_model().objects.create_user(
            username='resource-' + name, email=name + '@example.invalid',
            password='synthetic-test-only', is_superuser=superuser, is_staff=superuser)
        self.users[name] = user
        self.tokens[name] = str(AccessToken.for_user(user))
        if department:
            member = OnboardingSubmission.objects.create(
                candidate_name=name, candidate_email=user.email, token='resource-' + name,
                status='verified', account_status='ACTIVE', portal_role=role,
                assigned_departments=[department])
            MemberAccount.objects.create(user=user, submission=member)
            self.members[name] = member
        return user

    def grant(self, actor, app, codename):
        self.users[actor].user_permissions.add(Permission.objects.get(
            content_type__app_label=app, codename=codename))

    def request(self, actor, method, url, data=None, expected=None, evidence_actor=None,
                request_format='json', **headers):
        client = APIClient()
        if actor not in (None, 'anonymous'):
            client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.tokens[actor])
        response = getattr(client, method)(url, data or {}, format=request_format, **headers)
        match = resolve(url.split('?', 1)[0])
        handler = getattr(match.func, 'cls', None) or match.func
        HTTP_OBSERVATIONS.append({
            'test': self.id(), 'actor': evidence_actor or actor or 'anonymous', 'method': method.upper(),
            'path': evidence_path(url), 'route': str(match.route), 'status': response.status_code,
            'expected': expected,
            'handler': handler.__module__ + '.' + handler.__name__,
        })
        if expected is not None:
            allowed = expected if isinstance(expected, (list, tuple)) else [expected]
            detail = getattr(response, 'data', None)
            if detail is None and not getattr(response, 'streaming', False):
                detail = response.content[:250]
            self.assertIn(response.status_code, allowed,
                          (actor, method, url, detail))
        return response

    @staticmethod
    def rows(response):
        data = response.json()
        return data.get('results', []) if isinstance(data, dict) else data
