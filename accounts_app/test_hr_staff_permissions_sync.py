from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from accounts_app.account_status import account_access_allowed
from career_app.models import MemberAccount, OffboardingRequest, OnboardingSubmission


class HRStaffPermissionsSyncTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser('hr-sync-admin', 'admin@example.invalid', 'test-only')
        self.current = self.member('current', 'verified', 'ACTIVE', True)
        self.former = self.member('former', 'offboarded', 'OFFBOARDED', False)
        self.rejected = self.member('rejected', 'rejected', 'ACTIVE', True)
        self.completed = self.member('completed', 'verified', 'ACTIVE', True)
        OffboardingRequest.objects.create(member=self.completed[1], status='completed')
        self.standalone = User.objects.create_user('standalone', 'standalone@example.invalid', 'test-only')
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def member(self, name, status, lifecycle, active):
        user = get_user_model().objects.create_user(name, f'{name}@example.invalid', 'test-only')
        user.is_active = active
        user.save(update_fields=['is_active'])
        member = OnboardingSubmission.objects.create(
            candidate_name=name, candidate_email=user.email, token=f'hr-sync-{name}',
            status=status, account_status=lifecycle, assigned_departments=['Webinar'])
        MemberAccount.objects.create(user=user, submission=member, is_active=active)
        return user, member

    def test_permissions_list_uses_hr_membership_and_keeps_management_history(self):
        response = self.client.get('/api/accounts/users/?current_team=1')
        self.assertEqual(response.status_code, 200)
        shown = {row['id'] for row in response.json()}
        self.assertIn(self.current[0].id, shown)
        self.assertIn(self.standalone.id, shown)
        for user, _ in (self.former, self.rejected, self.completed):
            self.assertNotIn(user.id, shown)
            self.assertIn(user.id, {row['id'] for row in self.client.get('/api/accounts/users/').json()})
            self.assertFalse(account_access_allowed(user))

    def test_stale_flags_are_deactivated_and_cannot_be_restored_from_permissions(self):
        rejected_user = self.rejected[0]
        self.assertEqual(self.client.patch(f'/api/accounts/users/{rejected_user.id}/',
                                           {'permissions': ['view_event']}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(f'/api/accounts/users/{self.former[0].id}/',
                                           {'is_active': True}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(f'/api/accounts/users/{rejected_user.id}/delegate/',
                                           {'permissions': ['view_event']}, format='json').status_code, 409)
        output = StringIO()
        call_command('sync_hr_disabled_accounts', stdout=output)
        self.assertIn('Would deactivate 2 login(s) and 2 member link(s).', output.getvalue())
        rejected_user.refresh_from_db()
        self.assertTrue(rejected_user.is_active)
        call_command('sync_hr_disabled_accounts', '--apply', stdout=StringIO())
        for user, member in (self.rejected, self.completed):
            user.refresh_from_db()
            self.assertFalse(user.is_active)
            self.assertFalse(MemberAccount.objects.get(submission=member).is_active)
        current_user = self.current[0]
        current_user.refresh_from_db()
        self.assertTrue(current_user.is_active)
        output = StringIO()
        call_command('sync_hr_disabled_accounts', '--apply', stdout=output)
        self.assertIn('Deactivated 0 login(s) and 0 member link(s).', output.getvalue())

    def test_hr_rejecting_an_existing_member_disables_its_login_immediately(self):
        user, member = self.current
        response = self.client.patch(f'/api/career/onboarding/{member.id}/verify/',
                                     {'status': 'rejected'}, format='json')
        self.assertEqual(response.status_code, 200)
        member.refresh_from_db()
        user.refresh_from_db()
        self.assertEqual(member.status, 'rejected')
        self.assertEqual(member.account_status, 'CANCELLED')
        self.assertFalse(user.is_active)
        self.assertFalse(MemberAccount.objects.get(submission=member).is_active)
        self.assertFalse(account_access_allowed(user))
