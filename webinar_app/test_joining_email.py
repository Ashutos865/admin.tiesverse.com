from types import SimpleNamespace
from unittest.mock import patch
from datetime import timedelta

from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from webinar_app import joining_email
from webinar_app.management.commands.send_webinar_reminders import headline_for


class JoiningEmailTemplateTests(SimpleTestCase):
    def test_reminder_headlines_use_actual_approximate_lead_time(self):
        now = timezone.now()
        headline, intro = headline_for('24h', now + timedelta(hours=23, minutes=56), now)
        self.assertEqual(headline, 'Starting in about 24 hours')
        self.assertIn('about 24 hours', intro)

        headline, intro = headline_for('1h', now + timedelta(minutes=58), now)
        self.assertEqual(headline, 'Starting in about 1 hour')
        self.assertIn('about 1 hour', intro)

    def test_template_is_compact_transactional_and_repliable(self):
        template = SimpleNamespace()
        with patch(
            'accounts_app.models.EmailTemplate.objects.update_or_create',
            return_value=(template, True),
        ) as update:
            joining_email.ensure_template()

        defaults = update.call_args.kwargs['defaults']
        self.assertEqual(defaults['subject'], '{{headline}}: {{topic}}')
        self.assertEqual(defaults['from_name'], 'Tiesverse Events')
        self.assertIn('Reply to this email', defaults['body_html'])
        self.assertNotIn('Please do not reply', defaults['body_html'])
        self.assertNotIn('background-color: #0d0f12', defaults['body_html'])
        self.assertIn('Open your joining page', defaults['body_html'])
        self.assertNotIn('personal joining link', defaults['body_html'])

    @patch('webinar_app.joining_email.speakers_html', return_value='Speaker')
    @patch('webinar_app.joining_email.ensure_template')
    def test_render_only_links_to_the_tiesverse_join_page(self, ensure_template, _speakers):
        ensure_template.return_value = SimpleNamespace(
            subject='{{headline}}: {{topic}}',
            body_html=joining_email.HTML,
            variables=[],
        )
        event = SimpleNamespace(
            title='Example webinar', date='26 Sep 2026', time_tz='4:00 PM',
            meeting_link='https://meet.google.com/abc-defg-hij',
        )
        _, _, body = joining_email.render(event, 'Attendee', 'Starting soon', 'You registered for this session.')
        self.assertIn('https://www.tiesverse.com/join/example-webinar', body)
        self.assertNotIn(event.meeting_link, body)

    @patch('webinar_app.joining_email._time.sleep')
    @patch('webinar_app.joining_email.send', return_value=(True, 'Reminder', ''))
    @patch('webinar_app.joining_email.already_sent', return_value={'sent@example.com'})
    @patch('webinar_app.joining_email.suppressed', return_value={'bounced@example.com'})
    @patch('webinar_app.joining_email.confirmed_attendees', return_value={
        'sent@example.com': 'Already sent', 'bounced@example.com': 'Undeliverable',
        'waiting@example.com': 'Waiting',
    })
    def test_retry_only_sends_to_remaining_eligible_attendees(self, _people, _suppressed, _sent, send, _sleep):
        result = joining_email.send_to_confirmed(
            SimpleNamespace(title='Example webinar'), 'Starting soon', 'Reminder',
            context='reminder_custom_1', out=lambda _: None,
        )
        self.assertEqual(result, (1, 0))
        send.assert_called_once()
        self.assertEqual(send.call_args.args[1], 'waiting@example.com')

    @override_settings(WEBINAR_REPLY_TO_EMAIL='events@example.com')
    @patch('config.email_utils.send_email')
    @patch('webinar_app.joining_email.render')
    def test_default_send_is_transactional_with_reply_to(self, render, send_email):
        template = SimpleNamespace(
            key=joining_email.TEMPLATE_KEY,
            name='Webinar - Joining link',
            from_name='Tiesverse Events',
            from_email='webinar@tiesverse.com',
        )
        render.return_value = (template, 'Reminder: Event', '<p>Event details</p>')
        send_email.return_value = {'ok': True, 'message_id': 'ses-id', 'error': ''}

        ok, subject, error = joining_email.send(
            SimpleNamespace(title='Event'),
            'attendee@example.com',
            'Attendee',
            'Tomorrow at 4:00 PM IST',
            joining_email.INTRO_24H,
            context='reminder_24h',
            log=False,
        )

        self.assertTrue(ok)
        self.assertEqual(subject, 'Reminder: Event')
        self.assertEqual(error, '')
        kwargs = send_email.call_args.kwargs
        self.assertEqual(kwargs['reply_to'], 'events@example.com')
        self.assertIsNone(kwargs['headers'])
        self.assertEqual(kwargs['from_email'], '"Tiesverse Events" <webinar@tiesverse.com>')
