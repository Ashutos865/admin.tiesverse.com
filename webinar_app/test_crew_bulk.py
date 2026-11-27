import sqlite3
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from career_app.models import OnboardingSubmission
from tiesverse_app.models import EventRegistration
from webinar_app import turso_client, views


class CrewBulkRegistrationTests(TransactionTestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.event = EventRegistration.objects.using('turso_db').create(
            kind='webinar', title='Crew Registration Test', date='31 October 2026',
            price=500, status='upcoming',
        )
        members = [
            ('manual@example.com', 'Manual Member', 'ACTIVE', 'verified'),
            ('new@example.com', 'New Member', 'ACTIVE', 'verified'),
            ('new@example.com', 'Older Duplicate', 'ACTIVE', 'verified'),
            ('former@example.com', 'Former Member', 'OFFBOARDED', 'offboarded'),
            ('pending@example.com', 'Pending Member', 'PENDING', 'pending'),
        ]
        OnboardingSubmission.objects.using('turso_db').bulk_create([
            OnboardingSubmission(
                candidate_id=f'candidate-{i}', candidate_name=name,
                candidate_email=email, crew_id=f'CRW-A-{i:04d}',
                token=f'crew-bulk-test-{i}', account_status=account_status,
                status=status,
            )
            for i, (email, name, account_status, status) in enumerate(members, 1)
        ])
        self.user = get_user_model().objects.create_superuser(
            username='crew-bulk-admin', email='admin@example.com', password='test-password',
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.store = sqlite3.connect(':memory:')
        self.store.row_factory = sqlite3.Row
        self.store.execute('''CREATE TABLE registrations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, event_title TEXT,
            event_type TEXT, event_date TEXT, name TEXT, email TEXT, role TEXT,
            organization TEXT, source TEXT, registered_at TEXT,
            payment_required INTEGER DEFAULT 0, amount INTEGER DEFAULT 0,
            payment_status TEXT DEFAULT 'free', coupon_code TEXT,
            discount_amount INTEGER DEFAULT 0, final_amount INTEGER DEFAULT 0,
            email_sent INTEGER DEFAULT 0
        )''')
        self.enterContext(patch.object(turso_client, 'is_configured', return_value=True))
        self.enterContext(patch.object(turso_client, 'setup_tables', return_value=None))
        self.enterContext(patch.object(turso_client, 'execute', side_effect=self.execute))
        self.enterContext(patch.object(views, '_deliver_meeting_link', return_value='https://meet.example.invalid/test'))
        self.send = self.enterContext(patch.object(views, 'send_registration_confirmation', return_value=True))

    def tearDown(self):
        self.store.close()

    def execute(self, sql, params=None):
        cursor = self.store.execute(sql, params or {})
        return [dict(row) for row in cursor.fetchall()] if cursor.description else []

    def add_manual_registration(self):
        self.store.execute(
            'INSERT INTO registrations (event_id,event_title,event_type,name,email,registered_at,'
            'payment_required,payment_status,email_sent) VALUES (?,?,?,?,?,?,?,?,?)',
            ('crew-registration-test', self.event.title, 'webinar', 'Manual Member',
             'MANUAL@example.com', timezone.now().isoformat(), 1, 'paid', 1),
        )

    def preview(self):
        return self.client.get('/api/webinar/register-active-crew/', {'event_id': self.event.id})

    def run_batch(self, max_member_id):
        return self.client.post('/api/webinar/register-active-crew/', {
            'event_id': self.event.id, 'after_id': 0, 'max_member_id': max_member_id,
        }, format='json')

    def test_skips_manual_and_inactive_members_and_reruns_without_duplicate_mail(self):
        self.add_manual_registration()
        preview = self.preview()
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.data['eligible'], 2)
        self.assertEqual(preview.data['already_registered'], 1)
        self.assertEqual(preview.data['to_register'], 1)

        first = self.run_batch(preview.data['max_member_id'])
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data['registered'], 1)
        self.assertEqual(first.data['skipped'], 1)
        self.assertEqual(first.data['emailed'], 1)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(self.send.call_args.args[0], 'new@example.com')
        rows = self.execute('SELECT email,payment_status,coupon_code,amount,discount_amount,final_amount FROM registrations')
        self.assertEqual(len(rows), 2)
        crew = next(row for row in rows if row['email'] == 'new@example.com')
        self.assertEqual((crew['payment_status'], crew['coupon_code']), ('free', 'TIES-CREW'))
        self.assertEqual((crew['amount'], crew['discount_amount'], crew['final_amount']), (50000, 50000, 0))

        again = self.run_batch(preview.data['max_member_id'])
        self.assertEqual((again.data['registered'], again.data['emailed']), (0, 0))
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(len(self.execute('SELECT id FROM registrations')), 2)

    def test_failed_confirmation_retries_only_unsent_batch_registration(self):
        self.send.side_effect = [False, False, True, True]
        max_id = self.preview().data['max_member_id']
        first = self.run_batch(max_id)
        self.assertEqual((first.data['registered'], first.data['email_failed']), (2, 2))
        self.assertEqual(self.preview().data['email_retry'], 2)
        second = self.run_batch(max_id)
        self.assertEqual((second.data['registered'], second.data['emailed']), (0, 2))
        self.assertEqual(len(self.execute('SELECT id FROM registrations')), 2)
        self.assertEqual(self.preview().data['email_retry'], 0)

    def test_uncertain_mail_outcome_requires_review_not_automatic_resend(self):
        for email in ('manual@example.com', 'new@example.com'):
            self.store.execute(
                'INSERT INTO registrations (event_id,event_title,event_type,name,email,source,'
                'registered_at,payment_status,email_sent) VALUES (?,?,?,?,?,?,?,?,?)',
                ('crew-registration-test', self.event.title, 'webinar', 'Crew Member', email,
                 'TIES crew batch (CRW-A-0001)', timezone.now().isoformat(), 'free', 2),
            )
        preview = self.preview().data
        self.assertEqual((preview['to_register'], preview['email_retry'], preview['email_review']), (0, 0, 2))
        result = self.run_batch(preview['max_member_id'])
        self.assertEqual((result.data['registered'], result.data['emailed'], result.data['skipped']), (0, 0, 2))
        self.send.assert_not_called()

    def test_newer_offboarding_record_supersedes_older_active_email(self):
        preview = self.preview().data
        OnboardingSubmission.objects.using('turso_db').create(
            candidate_id='candidate-offboarded-newer', candidate_name='Former Member',
            candidate_email='NEW@example.com', crew_id='CRW-A-0999',
            token='crew-bulk-test-offboarded-newer', account_status='OFFBOARDED',
            status='offboarded',
        )
        current = self.preview().data
        self.assertEqual((current['eligible'], current['to_register']), (1, 1))
        result = self.run_batch(preview['max_member_id'])
        self.assertEqual((result.data['registered'], result.data['emailed']), (1, 1))
        self.assertEqual(self.send.call_args.args[0], 'manual@example.com')

    def test_send_permission_is_required_and_anonymous_preview_is_denied(self):
        with patch.object(views, 'webinar_can', return_value=False):
            response = self.run_batch(self.preview().data['max_member_id'])
        self.assertEqual(response.status_code, 403)
        self.send.assert_not_called()
        self.client.force_authenticate(user=None)
        self.assertIn(self.preview().status_code, (401, 403))
