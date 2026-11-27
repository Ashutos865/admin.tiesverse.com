from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from .models import Form
from .serializers import FormSerializer, PublicFormSerializer
from .views import _send_form_confirmation


class CareerFormBrandingTests(SimpleTestCase):
    @override_settings(AWS_SES_ACCESS_KEY_ID='offline', AWS_SES_SECRET_ACCESS_KEY='offline')
    def test_sender_applies_one_banner_per_career_message_and_preserves_other_mail(self):
        from email import message_from_string
        from config.career_branding import HEADER_URLS
        from config.email_utils import send_email
        from config.email_templates import send_template_email
        from types import SimpleNamespace
        template = SimpleNamespace(subject='Received', body_html='<body><div>Tiesverse</div><p>Hello</p></body>',
                                   variables=[], allow_attachment=False, from_email='hr@example.invalid',
                                   from_name='HR', key='career_application', is_enabled=True)
        with patch('boto3.client') as client, patch('config.email_templates.get_template', return_value=template):
            client.return_value.send_raw_email.return_value = {'MessageId': 'offline-fixture'}
            for url in HEADER_URLS:
                with patch('config.career_branding.choice', return_value=url):
                    self.assertTrue(send_template_email('career_application', 'qa@example.invalid'))
                message = message_from_string(client.return_value.send_raw_email.call_args.kwargs['RawMessage']['Data'])
                html = next(part.get_payload(decode=True).decode('utf-8') for part in message.walk()
                            if part.get_content_type() == 'text/html')
                self.assertIn(url, html)
                self.assertEqual(html.count('data-ties-career-header'), 1)
            self.assertTrue(send_email('qa@example.invalid', 'Other department', '<p>Unchanged message</p>'))
            message = message_from_string(client.return_value.send_raw_email.call_args.kwargs['RawMessage']['Data'])
            html = next(part.get_payload(decode=True).decode('utf-8') for part in message.walk()
                        if part.get_content_type() == 'text/html')
            self.assertEqual(html, '<p>Unchanged message</p>')

    def test_only_boolean_career_flags_are_accepted(self):
        for value in ('false', 'true', 0, 1, None, [], {}):
            with self.subTest(value=value):
                serializer = FormSerializer(Form(), data={'settings': {'is_career': value}}, partial=True)
                self.assertFalse(serializer.is_valid())
        for value in (False, True):
            serializer = FormSerializer(Form(), data={'settings': {'is_career': value}}, partial=True)
            self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_public_form_receives_career_flag_without_private_settings(self):
        result = PublicFormSerializer(Form(settings={'is_career': True, 'from_email': 'hr@example.invalid'})).data
        self.assertTrue(result['settings']['is_career'])
        self.assertNotIn('from_email', result['settings'])

    @patch('config.email_utils.send_email')
    def test_default_receipt_respects_saved_form_purpose_and_keeps_answers_private(self, send):
        for career in (False, True):
            form = Form(title='Example', settings={'is_career': career})
            _send_form_confirmation(form, 'test@example.invalid', 'Alex', answers={'private': 'NEVER-EMAIL-THIS'})
            body = send.call_args.kwargs['html_body']
            self.assertEqual('data-ties-career-header' in body, career)
            self.assertNotIn('NEVER-EMAIL-THIS', body)

    @patch('config.email_utils.send_email')
    def test_custom_receipt_uses_same_career_flag(self, send):
        form = Form(title='Application', settings={'is_career': True,
                    'receipt_email': {'enabled': True, 'subject': 'Received', 'html': '<p>Hi {{name}}</p>'}})
        _send_form_confirmation(form, 'test@example.invalid', 'Alex')
        self.assertTrue(send.call_args.kwargs['career_related'])
        self.assertIn('<p>Hi Alex</p>', send.call_args.kwargs['html_body'])
