"""Calendar interview links and email-based host authorization."""

import unittest
import requests
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from config import ties_meet_interviews as meet


class InterviewIntegrationTests(unittest.TestCase):
    def setUp(self):
        settings_patch = patch.object(meet, 'settings', SimpleNamespace(
            TIES_MEET_BASE_URL='https://meet.example.test',
            TIES_MEET_INTEGRATION_KEY='server-only-key',
            GOOGLE_CAL_TIMEZONE='Asia/Kolkata'))
        settings_patch.start()
        self.addCleanup(settings_patch.stop)

    def test_create_uses_stable_guest_link_and_first_interviewer_as_owner(self):
        start = (datetime.now(ZoneInfo('Asia/Kolkata')) + timedelta(days=1)).isoformat()
        with patch.object(meet, 'interviewer_display_name', return_value='Ahan Sardar'), \
             patch.object(meet, '_request', return_value={'code': 'abc-defg-hij'}) as request:
            link = meet.create_interview('candidate', 42, 'Interview', start, 30,
                                         'Career interview', ['First@tiesverse.com', 'second@tiesverse.com'])
        self.assertEqual(link, 'https://meet.example.test/interview/abc-defg-hij')
        payload = request.call_args.args[2]
        self.assertEqual(payload['externalRef'], 'admin-interview-candidate-42')
        self.assertEqual(payload['owner']['userId'], 'first@tiesverse.com')
        self.assertEqual(payload['owner']['name'], 'Ahan Sardar')
        self.assertEqual(payload['interviewerEmails'], ['first@tiesverse.com', 'second@tiesverse.com'])
        self.assertTrue(payload['allowGuestLink'])
        self.assertEqual(payload['sessionKind'], 'interview')

    def test_only_listed_email_receives_host_ticket(self):
        with patch.object(meet, '_request', side_effect=[
            {'owner': {'userId': 'first@tiesverse.com'}},
            {'launchUrl': 'https://meet.example.test/external/enter?ticket=abc'},
        ]) as request:
            url = meet.host_launch('form', 17, 'second@tiesverse.com', 'Second',
                                   ['first@tiesverse.com', 'second@tiesverse.com'])
        self.assertIn('/external/enter?', url)
        self.assertEqual(request.call_args.args[2]['role'], 'host')
        with patch.object(meet, '_request') as request:
            with self.assertRaises(PermissionError):
                meet.host_launch('form', 17, 'booker@tiesverse.com', 'Booker',
                                 ['first@tiesverse.com'])
            request.assert_not_called()

    def test_removed_interviewer_is_revoked_when_panel_changes(self):
        with patch.object(meet, '_request') as request:
            meet.revoke_removed_hosts('candidate', 42,
                ['first@tiesverse.com', 'second@tiesverse.com'],
                ['second@tiesverse.com', 'third@tiesverse.com'])
        request.assert_called_once_with('POST',
            'admin-interview-candidate-42/revoke', {'userId': 'first@tiesverse.com'})

    def test_ended_interview_gets_new_room_and_preserves_host_lookup(self):
        start = (datetime.now(ZoneInfo('Asia/Kolkata')) + timedelta(days=1)).isoformat()
        with patch.object(meet, 'interviewer_display_name', return_value='Ahan Sardar'), \
             patch.object(meet, '_request', side_effect=[
            meet.TiesMeetError(409, 'Only a scheduled session can be updated.'),
            {'status': 'ended'},
            {'code': 'new-room-code'},
        ]) as request:
            result = meet.reschedule_interview('candidate', 42, 'Interview', start, 30,
                'Career interview', ['first@tiesverse.com'],
                'https://meet.example.test/interview/old-room-code')
        self.assertFalse(result['link_unchanged'])
        self.assertIn('/interview/new-room-code?ref=admin-interview-candidate-42-r', result['link'])
        replacement_ref = request.call_args.args[2]['externalRef']
        self.assertEqual(meet.ref_for_link('candidate', 42, result['link']), replacement_ref)

    def test_network_failure_has_actionable_admin_error(self):
        with patch.object(meet.requests, 'request', side_effect=requests.Timeout()):
            with self.assertRaisesRegex(meet.TiesMeetError, 'Could not reach Ties Meet'):
                meet._request('GET', 'admin-interview-candidate-42')


if __name__ == '__main__':
    unittest.main()
