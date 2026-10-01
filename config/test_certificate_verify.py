import json
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory

from config.certificate_workflow import verify_certificate


class CertificateVerifyDateTests(SimpleTestCase):
    @patch('webinar_app.certificates.event_context')
    @patch('webinar_app.certificates.find_event', return_value=None)
    @patch('config.certificate_workflow.turso_client.execute')
    @patch('config.certificate_workflow.turso_client.setup_tables')
    @patch('config.certificate_workflow.turso_client.is_configured', return_value=True)
    def test_issued_date_takes_precedence_over_abbreviated_event_record(
        self, _configured, _setup, execute, _find_event, event_context,
    ):
        execute.return_value = [{
            'certificate_id': 'TIES-AFTER-ABC123',
            'source_type': 'webinar',
            'source_ref': 'after the summit|attendee@example.com',
            'person_name': 'Attendee Name',
            'subject_title': 'After the Summit',
            'template_name': 'Webinar Certificate',
            'created_at': '2026-10-01T00:00:00Z',
            'data_json': json.dumps({
                'doc_type': 'Certificate of Participation',
                'event': 'After the Summit',
                'event_date': '22 September 2026',
            }),
        }]
        event_context.return_value = {
            'event_title': 'After the Summit',
            'event_date': '22 Sept',
            'event_type': 'Policy Dialogue',
            'event_speaker_names': '',
            'event_cover_url': '',
        }

        response = verify_certificate(APIRequestFactory().get(
            '/api/public/verify-certificate/', {'id': 'TIES-AFTER-ABC123'}))

        self.assertEqual(response.status_code, 200)
        body = json.loads(response.content)
        self.assertTrue(body['valid'])
        self.assertEqual(body['event']['date'], '22 September 2026')
