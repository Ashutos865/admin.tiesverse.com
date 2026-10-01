from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from .brics_followup_delivery import Recipient, audience
from .management.commands.send_brics_followups import _deliver, _prior_state


class BricsFollowupDeliveryTests(SimpleTestCase):
    def test_attendance_is_per_person_including_plus_ones(self):
        people, problems = audience([
            Mock(id=1, data={
                'full_name': 'Main', 'email': 'MAIN@example.com',
                'guest_name': 'Guest', 'guest_email': 'guest@example.com',
                'guest_arrived_at': '2026-09-22T16:00:00',
            }),
            Mock(id=2, data={
                'full_name': 'Waiting', 'email': 'waiting@example.com',
                'waitlisted': True, 'arrived_at': '2026-09-22T16:00:00',
            }),
        ])
        self.assertFalse(problems)
        self.assertEqual({p.email: p.kind for p in people}, {
            'main@example.com': 'no_show',
            'guest@example.com': 'attended',
            'waiting@example.com': 'waitlisted',
        })

    def test_rejected_waitlist_stays_unconfirmed(self):
        people, problems = audience([Mock(id=3, data={
            'full_name': 'Waiting', 'email': 'waiting@example.com',
            'waitlist_rejected': True,
        })])
        self.assertFalse(problems)
        self.assertEqual(people[0].kind, 'waitlisted')

    def test_duplicate_and_missing_identity_block_batch(self):
        people, problems = audience([
            Mock(id=1, data={'full_name': 'First', 'email': 'same@example.com'}),
            Mock(id=2, data={'full_name': 'Second', 'email': 'SAME@example.com'}),
            Mock(id=3, data={'full_name': 'No email', 'email': ''}),
        ])
        self.assertEqual(len(people), 1)
        self.assertEqual(len(problems), 2)

    @patch('tiesverse_app.management.commands.send_brics_followups.EmailSendLog')
    def test_accepted_send_and_uncertain_send_are_not_retried(self, log_model):
        person = Recipient('guest@example.com', 'Guest', 'attended', 'guest', 1)
        log_model.objects.filter.return_value.order_by.return_value.values_list.return_value = [
            'failed', 'delivered',
        ]
        self.assertEqual(_prior_state(person), 'already_sent')
        log_model.objects.filter.return_value.order_by.return_value.values_list.return_value = ['sending']
        self.assertEqual(_prior_state(person), 'uncertain_send')
        log_model.objects.filter.return_value.order_by.return_value.values_list.return_value = ['failed']
        self.assertEqual(_prior_state(person), '')

    @patch('tiesverse_app.management.commands.send_brics_followups._verified_certificate')
    @patch('tiesverse_app.management.commands.send_brics_followups.send_email')
    @patch('tiesverse_app.management.commands.send_brics_followups.EmailSendLog')
    @patch('tiesverse_app.management.commands.send_brics_followups.get_or_create_contact')
    @patch('tiesverse_app.management.commands.send_brics_followups.MailContact')
    def test_non_attendee_mail_never_generates_or_attaches_certificate(
        self, contact_model, get_contact, log_model, send_email, certificate,
    ):
        contact_model.objects.filter.return_value.first.return_value = None
        get_contact.return_value = Mock(unsubscribe_token='token')
        send_email.return_value = {'ok': True, 'message_id': 'ses-1'}
        for kind in ('waitlisted', 'no_show'):
            person = Recipient(f'{kind}@example.com', 'Person', kind, 'main', 1)
            self.assertEqual(_deliver(person), 'sent')
            self.assertIsNone(send_email.call_args.kwargs['attachments'])
        certificate.assert_not_called()
        self.assertEqual(log_model.objects.create.call_count, 2)
