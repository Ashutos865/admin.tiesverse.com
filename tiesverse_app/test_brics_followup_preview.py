from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import SimpleTestCase

from .brics_followup_preview import BRAND_LOGO_URL, GALLERY_URL, LINKEDIN_URL, build_previews
from .management.commands.send_brics_followup_previews import was_checked_in


class BricsFollowupPreviewTests(SimpleTestCase):
    def test_three_messages_have_only_one_certificate(self):
        previews = build_previews('Sample Attendee')
        self.assertEqual([p.kind for p in previews], ['attended', 'waitlisted', 'no_show'])
        self.assertEqual([p.has_certificate for p in previews], [True, False, False])
        for preview in previews:
            self.assertIn(GALLERY_URL, preview.html)
            self.assertIn(GALLERY_URL, preview.text)
            self.assertIn(BRAND_LOGO_URL, preview.html)
            self.assertIn('alt=".tiesverse"', preview.html)
            self.assertIn('Sample Attendee', preview.html)
            self.assertIn('Sample Attendee', preview.text)
            self.assertNotIn('priority list', preview.text.lower())
        self.assertIn(LINKEDIN_URL, previews[0].html)
        self.assertIn('@TIES', previews[0].html)
        self.assertIn('certificate of participation is attached', previews[0].text)
        self.assertNotIn('certificate', previews[1].text.lower())
        self.assertNotIn('certificate', previews[2].text.lower())

    def test_name_is_escaped_in_html(self):
        preview = build_previews('<script>alert(1)</script>')[0]
        self.assertNotIn('<script>', preview.html)
        self.assertIn('&lt;script&gt;', preview.html)

    def test_check_in_is_per_person_including_plus_one(self):
        store = Mock()
        store.records.all.return_value.only.return_value = [Mock(data={
            'email': 'main@example.com', 'arrived_at': '',
            'guest_email': 'guest@example.com', 'guest_arrived_at': '2026-09-22T16:00:00',
        })]
        self.assertTrue(was_checked_in(store, 'GUEST@example.com'))
        self.assertFalse(was_checked_in(store, 'main@example.com'))

    def test_waitlist_arrival_marker_cannot_issue_certificate(self):
        store = Mock()
        store.records.all.return_value.only.return_value = [Mock(data={
            'waitlisted': True, 'email': 'waiting@example.com',
            'arrived_at': '2026-09-22T16:00:00',
        })]
        self.assertFalse(was_checked_in(store, 'waiting@example.com'))

    @patch('tiesverse_app.management.commands.send_brics_followup_previews.attendee_certificate')
    def test_command_does_not_render_or_send_without_explicit_flag(self, certificate):
        call_command('send_brics_followup_previews')
        certificate.assert_not_called()

    @patch('webinar_app.turso_client.execute')
    @patch('config.certificate_workflow.record_certificate', return_value=True)
    @patch('config.email_utils.send_email')
    @patch('accounts_app.unsubscribe.unsubscribe_headers', return_value={})
    @patch('accounts_app.unsubscribe.unsubscribe_link', return_value='')
    @patch('accounts_app.unsubscribe.get_or_create_contact', return_value=Mock())
    @patch('accounts_app.models.MailContact')
    @patch('accounts_app.models.EmailSendLog')
    @patch('tiesverse_app.models.DataStore')
    @patch('tiesverse_app.management.commands.send_brics_followup_previews.attendee_certificate')
    def test_send_is_locked_to_one_inbox_and_only_first_mail_has_pdf(
        self, certificate, store_model, send_log, contact_model, _contact, _link,
        _headers, send_email, _record, _turso,
    ):
        certificate.return_value = (
            ('certificate.pdf', b'%PDF-sample', 'pdf'), 'TIES-TEST-123456',
            'template', 'Webinar Certificate', False,
        )
        store_model.objects.filter.return_value.first.return_value.records.all.return_value.only.return_value = [
            Mock(data={'email': 'ashutosp865@gmail.com', 'arrived_at': '2026-09-22T16:00:00'})
        ]
        contact_model.objects.filter.return_value.first.return_value = None
        send_log.objects.filter.return_value.exists.return_value = False
        send_email.return_value = {'ok': True, 'message_id': 'test', 'error': ''}

        call_command('send_brics_followup_previews', '--send')

        self.assertEqual(send_email.call_count, 3)
        for call in send_email.call_args_list:
            self.assertEqual(call.args[0], 'ashutosp865@gmail.com')
        self.assertEqual(send_email.call_args_list[0].kwargs['attachments'], [certificate.return_value[0]])
        self.assertIsNone(send_email.call_args_list[1].kwargs['attachments'])
        self.assertIsNone(send_email.call_args_list[2].kwargs['attachments'])
        self.assertEqual(send_log.objects.create.call_count, 3)
