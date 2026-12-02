from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from .certificate_delivery import delivery_state, send_document
from .models import OnboardingSubmission


class CertificateDeliveryTests(TestCase):
    databases = {'default', 'turso_db'}

    def setUp(self):
        self.member = OnboardingSubmission.objects.create(
            candidate_id='test-candidate', candidate_name='Test Member',
            candidate_email='member@example.invalid', token='test-token',
            status=OnboardingSubmission.STATUS_OFFBOARDED,
        )
        self.pdfs = {}
        storage = SimpleNamespace(
            put_object=lambda key, data, _kind: self.pdfs.update({key: data}),
            get_object=lambda key: self.pdfs[key],
        )
        self.patches = [
            patch('career_app.certificate_delivery.R2Storage', return_value=storage),
            patch('career_app.certificate_delivery.generator_get_template', return_value={
                'variables': [{'name': 'cert_id', 'generator_enabled': True}]}),
            patch('career_app.certificate_delivery.preflight_certificate_values', return_value=''),
            patch('career_app.certificate_delivery.generate_single_certificate',
                  return_value=(b'%PDF-1.4 fixed', 'TIES-TEST-001', '')),
            patch('career_app.certificate_delivery.get_template', return_value=SimpleNamespace(
                subject='Your {{document}}', body_html='Number {{certificate_id}}')),
            patch('career_app.certificate_delivery.resolve_from', return_value='hr@example.invalid'),
            patch('config.certificate_workflow.record_certificate', return_value=True),
            patch('webinar_app.turso_client.is_configured', return_value=False),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def send(self, **kwargs):
        return send_document(
            self.member, 'internship_cert', template_id='design-1',
            values={'name': 'Test Member'}, id_var='cert_id', **kwargs,
        )

    @patch('career_app.certificate_delivery.send_email', return_value=True)
    def test_issue_once_then_resend_keeps_id_and_pdf(self, mail):
        first = self.send()
        self.assertTrue(first['sent'])
        duplicate = self.send()
        self.assertEqual(duplicate['code'], 'already_sent')
        self.assertEqual(mail.call_count, 1)
        resent = self.send(resend=True)
        self.assertTrue(resent['sent'])
        self.assertEqual(resent['certificate_id'], first['certificate_id'])
        self.assertEqual(mail.call_count, 2)
        self.assertEqual(mail.call_args.kwargs['attachments'][0][1], b'%PDF-1.4 fixed')
        self.assertEqual(len(self.pdfs), 1)
        self.member.refresh_from_db()
        self.assertEqual(self.member.certificate_ids['internship_cert'], 'TIES-TEST-001')
        self.assertEqual(delivery_state(self.member, 'internship_cert')['status'], 'sent')

    @patch('career_app.certificate_delivery.send_email', side_effect=[False, True])
    def test_failed_send_retries_original_number(self, mail):
        first = self.send()
        self.assertFalse(first['sent'])
        self.assertEqual(first['certificate_id'], 'TIES-TEST-001')
        self.member.refresh_from_db()
        self.assertEqual(delivery_state(self.member, 'internship_cert')['status'], 'failed')
        second = self.send()
        self.assertTrue(second['sent'])
        self.assertEqual(second['certificate_id'], first['certificate_id'])
        self.assertEqual(mail.call_count, 2)
        self.assertEqual(len(self.pdfs), 1)

    def test_old_issued_number_is_not_replaced(self):
        self.member.certificate_ids = {'internship_cert': 'TIES-OLD-007'}
        self.member.save(update_fields=['certificate_ids'])
        with patch('career_app.certificate_delivery.generate_single_certificate',
                   return_value=(b'%PDF-1.4 new', 'TIES-NEW-008', '')):
            result = self.send()
        self.assertFalse(result['sent'])
        self.assertIn('changed', result['error'])
        self.member.refresh_from_db()
        self.assertEqual(self.member.certificate_ids['internship_cert'], 'TIES-OLD-007')

    @patch('career_app.certificate_delivery.send_email', return_value=True)
    def test_old_number_can_be_sent_after_offboarding(self, mail):
        self.member.certificate_ids = {'internship_cert': 'TIES-OLD-007'}
        self.member.save(update_fields=['certificate_ids'])
        with patch('career_app.certificate_delivery.generate_single_certificate',
                   return_value=(b'%PDF-1.4 old', 'TIES-OLD-007', '')) as generate:
            result = self.send()
        self.assertTrue(result['sent'])
        self.assertEqual(result['certificate_id'], 'TIES-OLD-007')
        self.assertEqual(generate.call_args.args[1]['cert_id'], 'TIES-OLD-007')
        self.assertEqual(mail.call_args.kwargs['attachments'][0][1], b'%PDF-1.4 old')
