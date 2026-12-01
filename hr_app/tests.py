from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from .models import (
    HRCertificate, InternVolunteer, OfferLetterLog, OfferTemplate,
    RecruitmentCandidate,
)


class HRApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('hr-admin', 'hr@example.com', 'test-password')
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_hr_workflow_from_candidate_to_offer(self):
        candidate_response = self.client.post('/api/hr/recruitment/', {
            'full_name': 'Asha Rao',
            'email': 'asha@example.com',
            'position': 'People Operations Associate',
            'department': 'HR',
            'stage': 'selected',
        }, format='json')
        self.assertEqual(candidate_response.status_code, 201)

        template_response = self.client.post('/api/hr/offer-templates/', {
            'name': 'Standard employment offer',
            'offer_type': 'employment',
            'subject': 'Offer from Tiesverse',
            'body_template': 'Dear {{candidate_name}}, welcome as {{role}}.',
            'version': 1,
            'is_active': True,
        }, format='json')
        self.assertEqual(template_response.status_code, 201)

        offer_response = self.client.post('/api/hr/offer-letters/', {
            'candidate': candidate_response.data['id'],
            'template': template_response.data['id'],
            'candidate_name': 'Asha Rao',
            'candidate_email': 'asha@example.com',
            'role': 'People Operations Associate',
            'department': 'HR',
            'issue_date': '2026-07-03',
            'joining_date': '2026-07-15',
            'status': 'approved',
        }, format='json')
        self.assertEqual(offer_response.status_code, 201)
        self.assertIn('Asha Rao', offer_response.data['body'])
        self.assertIn('People Operations Associate', offer_response.data['body'])

        sent_response = self.client.post(
            f"/api/hr/offer-letters/{offer_response.data['id']}/mark_sent/",
            {}, format='json'
        )
        self.assertEqual(sent_response.status_code, 200)
        self.assertEqual(sent_response.data['status'], 'sent')
        self.assertEqual(
            RecruitmentCandidate.objects.get(pk=candidate_response.data['id']).stage,
            'offer_sent',
        )

    def test_intern_date_validation_and_certificate_creation(self):
        invalid = self.client.post('/api/hr/interns-volunteers/', {
            'kind': 'intern',
            'full_name': 'Neel Shah',
            'email': 'neel@example.com',
            'department': 'Engineering',
            'role': 'Frontend Intern',
            'start_date': '2026-08-10',
            'end_date': '2026-08-01',
        }, format='json')
        self.assertEqual(invalid.status_code, 400)

        issued = self.client.post('/api/hr/interns-volunteers/', {
            'kind': 'intern',
            'full_name': 'Neel Shah',
            'email': 'neel@example.com',
            'department': 'Engineering',
            'role': 'Frontend Intern',
            'start_date': '2026-07-01',
            'end_date': '2026-08-31',
            'status': 'completed',
            'certificate_status': 'issued',
            'certificate_number': 'TV-INT-2026-001',
        }, format='json')
        self.assertEqual(issued.status_code, 201)
        self.assertTrue(HRCertificate.objects.filter(certificate_number='TV-INT-2026-001').exists())

        certificate = self.client.post('/api/hr/certificates/', {
            'certificate_number': 'TV-HR-2026-001',
            'holder_name': 'Neel Shah',
            'holder_email': 'neel@example.com',
            'category': 'internship',
            'title': 'Internship Completion',
            'issue_date': '2026-09-01',
            'status': 'valid',
        }, format='json')
        self.assertEqual(certificate.status_code, 201)
        self.assertEqual(HRCertificate.objects.count(), 2)

    @patch('hr_app.views.cloudflare_proxy.get_candidates')
    def test_imports_hosted_career_applications_without_duplicates(self, get_candidates):
        get_candidates.return_value = [{
            'id': 42, 'first_name': 'Riya', 'last_name': 'Sen',
            'email': 'riya@example.com', 'roles': 'Designer',
            'department': 'Design', 'final_decision': 'Selected',
        }]
        first = self.client.post('/api/hr/recruitment/import-career/', {}, format='json')
        second = self.client.post('/api/hr/recruitment/import-career/', {}, format='json')
        self.assertEqual(first.data['created'], 1)
        self.assertEqual(second.data['updated'], 1)
        self.assertEqual(RecruitmentCandidate.objects.count(), 1)

    @patch('career_app.cloudflare_proxy._query', return_value=[{'total': '3'}])
    def test_dashboard_returns_cross_module_counts(self, _query):
        response = self.client.get('/api/hr/dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['certificates_total'], 3)
        self.assertIn('recruitment_by_stage', response.data)

    @patch('hr_app.views.send_document_request_email', return_value=True)
    @patch('hr_app.views.cloudflare_store.create_document_request', return_value=('req-1', 'secure-token'))
    def test_sends_pre_joining_document_request(self, _create, _email):
        candidate = RecruitmentCandidate.objects.create(
            full_name='Asha Rao', email='asha@example.com',
            position='People Operations Associate',
        )
        response = self.client.post(
            f'/api/hr/recruitment/{candidate.id}/send-document-link/',
            {'phase': 'pre_joining'}, format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['emailed'])
        self.assertIn('/candidate-documents/secure-token', response.data['upload_url'])

    def test_non_admin_cannot_edit_hr_policy_or_mail_template(self):
        from django.contrib.auth.models import User
        member = User.objects.create_user('member', 'member@example.com', 'member-password')
        self.client.force_authenticate(member)
        self.assertEqual(self.client.post('/api/hr/policies/', {'policy_name': 'Private'}, format='json').status_code, 403)
        self.assertEqual(self.client.patch('/api/hr/mail-templates/pre_joining/', {'name': 'Changed'}, format='json').status_code, 403)
