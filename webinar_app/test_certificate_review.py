from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from pypdf import PdfReader
from reportlab.pdfgen import canvas
from rest_framework.test import APIRequestFactory, force_authenticate

from accounts_app.campaign_jobs import render_certificate
from webinar_app.certificate_review import (default_wording, fingerprint, reviewed_elements,
                                            wording_for)


class CertificateReviewTests(SimpleTestCase):
    def setUp(self):
        self.event = SimpleNamespace(pk=7, kind='webinar', title='A Japanese Perspective for India: Maritime Aggression and Hard Power Politics', certificate_wording={},
                                     certificate_review_fingerprint='')
        self.context = {
            'event_title': 'A Japanese Perspective for India: Maritime Aggression and Hard Power Politics',
            'event_speakers': 'Dr. Satoru Nagao', 'event_date': '06 September 2026',
        }
        self.elements = [
            {'id': 'name', 'element_type': 'text', 'content': '{{name}}', 'x': 35,
             'y': 60, 'width': 730, 'height': 45, 'font_size': 25},
            {'id': 'statement', 'element_type': 'text',
             'content': 'For participating in the **{{kind}}** on **{{ptitle}}** featuring **{{people}}** as Guest Speaker.\n\nOrganised on {{date}}.',
             'x': 35, 'y': 135, 'width': 590, 'height': 140, 'font_size': 12,
             'wrap': True, 'max_lines': 0, 'line_height': 1.35},
            {'id': 'qr', 'element_type': 'text', 'content': '{{qr}}',
             'x': 700, 'y': 400, 'width': 80, 'height': 80},
        ]

    def test_title_and_whole_paragraph_can_change_but_speaker_name_is_protected(self):
        wording = {**default_wording(self.event), 'title': 'A new certificate title',
                   'paragraph': 'Awarded for {{title}}.\n\nWith {{speaker}} as our guest.\n\nHeld on {{date}}.'}
        wording = wording_for(self.event, wording)
        changed, values = reviewed_elements(self.elements, self.context, wording)
        self.assertIn('Awarded for', changed[1]['content'])
        self.assertIn('**{{ptitle}}**', changed[1]['content'])
        self.assertIn('**{{people}}**', changed[1]['content'])
        self.assertEqual(values['ptitle'], 'A new certificate title')
        self.assertEqual(values['people'], self.context['event_speakers'])
        self.assertEqual(self.elements[1]['content'].startswith('For participating'), True)
        self.assertNotEqual(fingerprint(self.event, self.context, 'design',
                                        {'text_elements': self.elements}, wording),
                            fingerprint(self.event, self.context, 'design',
                                        {'text_elements': self.elements},
                                        {**wording, 'title': 'Another title'}))

    def test_cannot_approve_without_speaker_or_required_placeholders(self):
        with self.assertRaisesRegex(ValueError, 'speaker'):
            reviewed_elements(self.elements, {**self.context, 'event_speakers': ''},
                              default_wording(self.event))
        with self.assertRaisesRegex(ValueError, 'plain text'):
            wording_for(self.event, {**default_wording(self.event),
                                     'title': '{{event_title}}'})
        with self.assertRaisesRegex(ValueError, 'Keep'):
            wording_for(self.event, {**default_wording(self.event),
                                     'paragraph': 'Awarded for {{title}} on {{date}}.'})

    def test_reviewed_pdf_contains_long_name_event_speaker_and_qr(self):
        original = BytesIO()
        page = canvas.Canvas(original, pagesize=(842, 595))
        page.showPage()
        page.save()
        elements, protected = reviewed_elements(self.elements, self.context,
                                                default_wording(self.event))
        name = 'Alexandria Catherine-Marie Venkataraman-Singh'
        pdf = render_certificate('design', {'name': name, **protected},
                                 cert_id='TEST-PREVIEW',
                                 template={'pages': [{'width': 842, 'height': 595}]},
                                 original=original.getvalue(), text_elements=elements,
                                 compress=False)
        page = PdfReader(BytesIO(pdf)).pages[0]
        text = ' '.join(page.extract_text().split())
        self.assertIn(name, text)
        self.assertIn(self.context['event_title'], text)
        self.assertIn(self.context['event_speakers'], text)
        self.assertIn('For participating', text)
        self.assertTrue(page['/Resources'].get('/XObject'))

    def test_legacy_five_field_wording_is_shown_in_new_editor(self):
        self.event.certificate_wording = {
            'before_title': 'For joining', 'before_speaker': 'with',
            'after_speaker': 'as speaker.', 'before_date': 'On', 'closing': 'Thank you.'}
        wording = wording_for(self.event)
        self.assertEqual(wording['title'], self.event.title)
        self.assertIn('For joining {{title}} with {{speaker}}', wording['paragraph'])

    def test_rewritten_title_and_paragraph_render_with_unchanged_names(self):
        wording = wording_for(self.event, {
            'title': 'Special dialogue on maritime policy',
            'paragraph': 'Awarded for {{title}}.\n\nGuest: {{speaker}}.\n\nDate: {{date}}.',
        })
        elements, values = reviewed_elements(self.elements, self.context, wording)
        blank = BytesIO()
        pdf_canvas = canvas.Canvas(blank, pagesize=(842, 595))
        pdf_canvas.showPage()
        pdf_canvas.save()
        recipient = 'Alexandria Catherine-Marie Venkataraman-Singh'
        pdf = render_certificate('design', {'name': recipient, **values},
                                 cert_id='TEST-CUSTOM', template={'pages': [{'width': 842, 'height': 595}]},
                                 original=blank.getvalue(), text_elements=elements, compress=False)
        text = ' '.join(PdfReader(BytesIO(pdf)).pages[0].extract_text().split())
        self.assertIn(wording['title'], text)
        self.assertIn(self.context['event_speakers'], text)
        self.assertIn(recipient, text)
        self.assertNotIn(self.context['event_title'], text)

    def test_real_send_and_auto_enable_require_a_pdf_review(self):
        from webinar_app.views import webinar_auto_certificates
        user = User(username='reviewer', is_superuser=True)
        event = SimpleNamespace(pk=7, id=7, title='Sample webinar', kind='webinar',
                                certificate_review_fingerprint='')
        design = {'template_id': 'sample-design', 'template_error': ''}
        with patch('webinar_app.views._find_event_registration', return_value=event), \
             patch('webinar_app.certificates.effective_template', return_value=design):
            for action in ({'send_now': True}, {'enabled': True}):
                request = APIRequestFactory().post('/api/webinar/auto-certificates/',
                                                   {'event_pk': 7, **action}, format='json')
                force_authenticate(request, user=user)
                response = webinar_auto_certificates(request)
                self.assertEqual(response.status_code, 422)
                self.assertIn('review', response.data['error'].lower())
