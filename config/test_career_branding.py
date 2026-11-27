from unittest import TestCase
from unittest.mock import patch

from .career_branding import HEADER_URLS, MARKER, apply_career_header


class CareerBrandingTests(TestCase):
    def test_both_supplied_variants_can_be_selected(self):
        for url in HEADER_URLS:
            with self.subTest(url=url), patch('config.career_branding.choice', return_value=url):
                result = apply_career_header('<body><p>Dear Alex</p></body>')
                self.assertIn(url, result)
                self.assertIn('height:auto', result)
                self.assertIn('<p>Dear Alex</p>', result)

    def test_replaces_table_wordmark_without_touching_content_or_tokens(self):
        content = '<h1>Hello {{name}}</h1><a href="{{edit_url}}">Edit</a><p>&lt;private&gt;</p>'
        source = '<table><tr><td><span>.ties</span><span>verse</span></td></tr><tr><td>' + content + '</td></tr></table>'
        result = apply_career_header(source, url=HEADER_URLS[0])
        self.assertIn('<tr><td data-ties-career-header=', result)
        self.assertIn(content, result)
        self.assertNotIn('<span>.ties</span>', result)
        self.assertEqual(result.count(MARKER), 1)

    def test_replaces_nested_shell_wordmark_and_keeps_message(self):
        source = '<div><div><span>.ties</span><span>verse</span></div><div><p>Application update</p></div></div>'
        result = apply_career_header(source)
        self.assertIn('<p>Application update</p>', result)
        self.assertEqual(result.count(MARKER), 1)

    def test_reselects_a_saved_banner_without_adding_another(self):
        original = apply_career_header('<body><p>Receipt</p></body>', url=HEADER_URLS[0])
        updated = apply_career_header(original, url=HEADER_URLS[1])
        self.assertNotIn(HEADER_URLS[0], updated)
        self.assertEqual(updated.count(HEADER_URLS[1]), 1)
        self.assertEqual(updated.count(MARKER), 1)

    def test_unrecognized_custom_design_keeps_its_content(self):
        source = '<body><table><tr><td>My custom design and {{name}}</td></tr></table></body>'
        self.assertIn(source.removeprefix('<body>'), apply_career_header(source))

    def test_no_html_does_not_turn_text_only_mail_into_html(self):
        self.assertEqual(apply_career_header(''), '')

    def test_custom_image_with_empty_alt_does_not_break_sending(self):
        source = '<body><img src="https://example.invalid/image.png" alt><p>Application received</p></body>'
        result = apply_career_header(source)
        self.assertIn('<p>Application received</p>', result)
        self.assertEqual(result.count(MARKER), 1)
