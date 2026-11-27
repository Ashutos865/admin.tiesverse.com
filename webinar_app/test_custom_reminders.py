from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from tiesverse_app.models import EventRegistration
from webinar_app.joining_email import IST
from webinar_app.management.commands.send_webinar_reminders import Command
from webinar_app.models import WebinarReminderSchedule


class CustomReminderTests(TransactionTestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        start = (timezone.now() + timedelta(hours=4)).astimezone(IST).replace(second=0, microsecond=0)
        self.start = start
        self.event = EventRegistration.objects.using('turso_db').create(
            kind='webinar',
            title='Custom reminder test webinar',
            date=start.strftime('%d %b %Y'),
            time_tz=start.strftime('%I:%M %p'),
            meeting_link='https://meet.google.com/abc-defg-hij',
        )
        self.user = get_user_model().objects.create_superuser(
            username='reminder-admin',
            email='admin@example.com',
            password='test-password',
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_admin_can_schedule_reject_duplicate_and_cancel(self):
        scheduled_for = timezone.now() + timedelta(hours=1)
        payload = {
            'event_pk': self.event.id,
            'action': 'schedule',
            'scheduled_for': scheduled_for.isoformat(),
        }
        response = self.client.post('/api/webinar/custom-reminders/', payload, format='json')
        self.assertEqual(response.status_code, 201)
        row = response.data['custom_reminders'][0]
        self.assertEqual(row['status'], WebinarReminderSchedule.STATUS_SCHEDULED)
        self.assertGreater(row['lead_minutes'], 0)

        duplicate = self.client.post('/api/webinar/custom-reminders/', payload, format='json')
        self.assertEqual(duplicate.status_code, 409)

        cancelled = self.client.post('/api/webinar/custom-reminders/', {
            'event_pk': self.event.id,
            'action': 'cancel',
            'reminder_id': row['id'],
        }, format='json')
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.data['custom_reminders'][0]['status'], WebinarReminderSchedule.STATUS_CANCELLED)

    @patch('webinar_app.management.commands.send_webinar_reminders.J.already_sent')
    @patch('webinar_app.management.commands.send_webinar_reminders.J.send_to_confirmed')
    def test_scheduler_sends_due_custom_reminder_only_once(self, send_to_confirmed, already_sent):
        send_to_confirmed.return_value = (3, 0)
        already_sent.return_value = {'a@example.com', 'b@example.com', 'c@example.com'}
        job = WebinarReminderSchedule.objects.using('turso_db').create(
            event_id=self.event.id,
            event_title=self.event.title,
            scheduled_for=timezone.now() - timedelta(minutes=1),
        )

        command = Command()
        now = timezone.now()
        command.custom_reminders(now, {'dry_run': False, 'event': 0})
        job.refresh_from_db(using='turso_db')

        self.assertEqual(job.status, WebinarReminderSchedule.STATUS_SENT)
        self.assertEqual(job.sent_count, 3)
        self.assertIsNotNone(job.sent_at)
        send_to_confirmed.assert_called_once()

        command.custom_reminders(now + timedelta(minutes=10), {'dry_run': False, 'event': 0})
        send_to_confirmed.assert_called_once()

    @patch('webinar_app.management.commands.send_webinar_reminders.J.send_to_confirmed')
    def test_paused_or_past_event_does_not_send_custom_reminder(self, send_to_confirmed):
        job = WebinarReminderSchedule.objects.using('turso_db').create(
            event_id=self.event.id, event_title=self.event.title,
            scheduled_for=timezone.now() - timedelta(minutes=1),
        )
        self.event.reminders_paused = True
        self.event.save(using='turso_db')
        command = Command()
        command.custom_reminders(timezone.now(), {'dry_run': False, 'event': 0})
        job.refresh_from_db(using='turso_db')
        self.assertEqual(job.status, WebinarReminderSchedule.STATUS_SCHEDULED)
        self.assertIsNone(job.claimed_at)
        send_to_confirmed.assert_not_called()

        self.event.status = 'past'
        self.event.save(using='turso_db')
        command.custom_reminders(timezone.now(), {'dry_run': False, 'event': 0})
        job.refresh_from_db(using='turso_db')
        self.assertEqual(job.status, WebinarReminderSchedule.STATUS_MISSED)
        send_to_confirmed.assert_not_called()

    def test_rejects_past_send_time_and_unauthenticated_requests(self):
        payload = {'event_pk': self.event.id, 'scheduled_for': (timezone.now() - timedelta(minutes=1)).isoformat()}
        response = self.client.post('/api/webinar/custom-reminders/', payload, format='json')
        self.assertEqual(response.status_code, 400)
        self.client.force_authenticate(user=None)
        response = self.client.post('/api/webinar/custom-reminders/', payload, format='json')
        self.assertEqual(response.status_code, 401)
        self.assertFalse(WebinarReminderSchedule.objects.using('turso_db').exists())
