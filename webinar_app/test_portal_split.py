"""The two staff portals must never expose each other's hosted sessions."""
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework_simplejwt.tokens import AccessToken

from config.resource_authorization_test_support import ResourceAuthorizationCase
from accounts_app.models import UserProfile
from career_app.models import HRDepartment, WebinarAccess, WorkshopAccess, EventAccess
from tiesverse_app.models import Event, EventRegistration, EventSpeaker


class EventPortalSplitTests(ResourceAuthorizationCase):
    def setUp(self):
        super().setUp()
        self.actor('webinar_staff', 'Webinar')
        self.actor('workshop_staff', 'Workshop')
        self.actor('event_staff', 'Events')
        self.actor('hr_staff', 'HR', 'hr')
        self.actor('webinar_lead', 'Webinar', 'team_lead')
        self.actor('webinar_colead', 'Webinar')
        self.actor('workshop_lead', 'Workshop', 'team_lead')
        self.actor('workshop_colead', 'Workshop')
        self.actor('admin_staff', 'Operations')
        self.actor('advisory_group', 'Operations')
        self.actor('role_admin', 'Operations', 'admin')
        for name, user in self.users.items():
            sid = f'portal-split-test-{name}'
            UserProfile.objects.filter(user=user).update(
                active_portal_session=sid, portal_last_activity_at=timezone.now())
            token = AccessToken.for_user(user)
            token['portal_sid'] = sid
            token['portal_client'] = 'browser'
            self.tokens[name] = str(token)
        self.webinar = EventRegistration.objects.create(title='Synthetic webinar', kind='webinar')
        self.workshop = EventRegistration.objects.create(title='Synthetic workshop', kind='workshop')

    def test_department_view_and_direct_lookup_are_kind_scoped(self):
        for actor, visible, hidden in (
            ('webinar_staff', self.webinar, self.workshop),
            ('workshop_staff', self.workshop, self.webinar),
        ):
            rows = self.rows(self.request(actor, 'get', '/api/landing/event_registrations/', expected=200))
            self.assertEqual([row['id'] for row in rows], [visible.id])
            self.request(actor, 'get', f'/api/landing/event_registrations/{visible.id}/', expected=200)
            self.request(actor, 'get', f'/api/landing/event_registrations/{hidden.id}/', expected=404)

    def test_grants_are_independent(self):
        WebinarAccess.objects.create(member=self.members['user_a'], capabilities=['edit_event'])
        WorkshopAccess.objects.create(member=self.members['user_a'], capabilities=['send_emails'])
        EventAccess.objects.create(member=self.members['user_a'], capabilities=['manage_registrations'])
        webinar = self.request('user_a', 'get', '/api/webinar/my-access/?portal_kind=webinar', expected=200).json()
        workshop = self.request('user_a', 'get', '/api/webinar/my-access/?portal_kind=workshop', expected=200).json()
        event = self.request('user_a', 'get', '/api/webinar/my-access/?portal_kind=event', expected=200).json()
        self.assertIn('edit_event', webinar['capabilities'])
        self.assertNotIn('edit_event', workshop['capabilities'])
        self.assertIn('send_emails', workshop['capabilities'])
        self.assertNotIn('send_emails', webinar['capabilities'])
        self.assertIn('manage_registrations', event['capabilities'])
        self.assertNotIn('manage_registrations', webinar['capabilities'])
        self.assertNotIn('edit_event', event['capabilities'])

    def test_event_is_shared_for_viewing_but_actions_stay_separate(self):
        ordinary = Event.objects.create(title='Shared event', date='01 Dec 2026')
        for actor in ('webinar_staff', 'workshop_staff'):
            mine = self.request(actor, 'get', '/api/career/me/', expected=200).json()
            self.assertIn('view', mine['event_access'])
            self.assertNotIn('edit_event', mine['event_access'])
            self.assertEqual([row['id'] for row in self.rows(
                self.request(actor, 'get', '/api/landing/events/', expected=200))], [ordinary.id])
            self.request(actor, 'post', '/api/landing/events/',
                         {'title': 'Not allowed', 'date': '01 Dec 2026'}, expected=403)
        self.request('webinar_staff', 'get', '/api/landing/event_registrations/', expected=200)
        self.request('workshop_staff', 'get', '/api/landing/event_registrations/', expected=200)
        self.request('user_a', 'get', '/api/landing/events/', expected=403)

    def test_senior_roles_are_automatic_but_hr_needs_a_grant(self):
        self.users['admin_staff'].groups.add(Group.objects.create(name='Admins'))
        self.users['advisory_group'].groups.add(Group.objects.create(name='Advisory'))
        for actor in ('admin', 'advisory', 'admin_staff', 'advisory_group', 'role_admin'):
            mine = self.request(actor, 'get', '/api/career/me/', expected=200).json()
            for kind in ('webinar', 'workshop', 'event'):
                self.assertIn('edit_event', mine[f'{kind}_access'])
                self.assertTrue(mine[f'{kind}_can_grant'])
        hr = self.request('hr_staff', 'get', '/api/career/me/', expected=200).json()
        for kind in ('webinar', 'workshop', 'event'):
            self.assertEqual(hr[f'{kind}_access'], [])
            self.assertFalse(hr[f'{kind}_can_grant'])
        members = self.request('admin_staff', 'get',
                               '/api/webinar/access/?portal_kind=event', expected=200).json()['members']
        by_name = {row['name']: row for row in members}
        self.assertEqual(by_name['admin_staff']['automatic_access'], 'role')
        self.assertEqual(by_name['advisory_group']['automatic_access'], 'role')
        self.assertEqual(by_name['hr_staff']['automatic_access'], '')

    def test_other_team_can_receive_view_only_access_and_lose_it(self):
        endpoint = '/api/webinar/access/'
        payload = {'portal_kind': 'event', 'member_id': self.members['user_a'].id,
                   'capabilities': ['view']}
        self.request('admin', 'post', endpoint, payload, expected=200)
        mine = self.request('user_a', 'get', '/api/career/me/', expected=200).json()
        self.assertEqual(mine['event_access'], ['view'])
        self.assertEqual(mine['webinar_access'], [])
        self.assertEqual(mine['workshop_access'], [])
        self.request('user_a', 'get', '/api/landing/events/', expected=200)
        self.request('user_a', 'post', '/api/landing/events/',
                     {'title': 'Not allowed', 'date': '01 Dec 2026'}, expected=403)
        self.request('admin', 'post', endpoint, {**payload, 'capabilities': []}, expected=200)
        self.assertEqual(self.request('user_a', 'get', '/api/career/me/', expected=200)
                         .json()['event_access'], [])

    def test_lead_and_colead_can_grant_and_revoke_only_their_team(self):
        HRDepartment.objects.create(name='Webinar', lead_name='webinar_lead',
                                    co_lead_name='webinar_colead')
        HRDepartment.objects.create(name='Workshop', lead_name='workshop_lead',
                                    co_lead_name='workshop_colead')
        from career_app import access
        self.assertIn('Webinar', access.led_department_names(
            access.get_member_for_user(self.users['webinar_colead'])))
        own_members = self.request('webinar_lead', 'get',
                                   '/api/webinar/access/?portal_kind=event', expected=200).json()['members']
        self.assertEqual(next(row for row in own_members if row['name'] == 'webinar_colead')
                         ['automatic_access'], 'lead')
        endpoint = '/api/webinar/access/'
        for actor, kind, own, other in (
            ('webinar_lead', 'webinar', 'webinar_staff', 'workshop_staff'),
            ('webinar_colead', 'webinar', 'webinar_staff', 'workshop_staff'),
            ('workshop_lead', 'workshop', 'workshop_staff', 'webinar_staff'),
            ('workshop_colead', 'workshop', 'workshop_staff', 'webinar_staff'),
            ('webinar_lead', 'event', 'webinar_staff', 'workshop_staff'),
            ('webinar_colead', 'event', 'webinar_staff', 'workshop_staff'),
            ('workshop_lead', 'event', 'workshop_staff', 'webinar_staff'),
            ('workshop_colead', 'event', 'workshop_staff', 'webinar_staff'),
        ):
            allowed = self.request(actor, 'get', endpoint + f'?portal_kind={kind}', expected=200).json()
            ids = {member['id'] for member in allowed['members']}
            self.assertIn(self.members[own].id, ids)
            self.assertNotIn(self.members[other].id, ids)
            payload = {'portal_kind': kind, 'member_id': self.members[own].id,
                       'capabilities': ['edit_event']}
            self.request(actor, 'post', endpoint, payload, expected=200)
            self.assertIn('edit_event', self.request(own, 'get', '/api/career/me/', expected=200)
                          .json()[f'{kind}_access'])
            self.request(actor, 'post', endpoint,
                         {**payload, 'member_id': self.members[other].id}, expected=403)
            self.request(actor, 'post', endpoint, {**payload, 'capabilities': []}, expected=200)
            self.assertNotIn('edit_event', self.request(own, 'get', '/api/career/me/', expected=200)
                             .json()[f'{kind}_access'])
        self.request('webinar_lead', 'get', endpoint + '?portal_kind=workshop', expected=403)
        self.request('workshop_colead', 'get', endpoint + '?portal_kind=webinar', expected=403)
        # An org-wide manager can grant a Research member any one portal.
        self.request('advisory', 'post', endpoint,
                     {'portal_kind': 'event', 'member_id': self.members['user_a'].id,
                      'capabilities': ['edit_event']}, expected=200)

    def test_ordinary_events_are_independent_of_webinar_and_workshop_access(self):
        with patch('tiesverse_app.views.supabase_sync.upsert'):
            ordinary = Event.objects.create(title='Ordinary summit', date='01 Dec 2026')
        rows = self.rows(self.request('event_staff', 'get', '/api/landing/events/', expected=200))
        self.assertEqual([row['id'] for row in rows], [ordinary.id])
        self.request('webinar_staff', 'get', '/api/landing/events/', expected=200)
        self.request('workshop_staff', 'get', '/api/landing/events/', expected=200)
        self.grant('user_a', 'tiesverse_app', 'view_event')
        mine = self.request('user_a', 'get', '/api/career/me/', expected=200).json()
        self.assertIn('view', mine['event_access'])
        self.request('user_a', 'get', '/api/landing/events/', expected=200)

    def test_event_form_and_certificate_warehouse_use_event_grants(self):
        Event.objects.create(title='Ordinary summit', date='01 Dec 2026')
        EventAccess.objects.create(member=self.members['event_staff'],
                                   capabilities=['manage_questions'])
        payload = {'event_key': 'ordinary-summit', 'event_type': 'event',
                   'label': 'Your organization', 'field_type': 'text', 'order': 1}
        self.request('event_staff', 'post', '/api/webinar/form-questions/', payload, expected=201)
        self.request('webinar_staff', 'post', '/api/webinar/form-questions/', payload, expected=403)
        with patch('webinar_app.turso_client.execute', return_value=[]):
            rows = self.request('event_staff', 'get',
                                '/api/webinar/certificates/?portal_kind=event', expected=200).json()
        self.assertEqual([item['title'] for item in rows['events']], ['Ordinary summit'])

    def test_speaker_rows_and_direct_ids_are_kind_scoped(self):
        webinar_speaker = EventSpeaker.objects.create(name='Webinar speaker', role='Guest', event=self.webinar)
        workshop_speaker = EventSpeaker.objects.create(name='Workshop speaker', role='Guest', event=self.workshop)
        for actor, visible, hidden in (
            ('webinar_staff', webinar_speaker, workshop_speaker),
            ('workshop_staff', workshop_speaker, webinar_speaker),
        ):
            rows = self.rows(self.request(actor, 'get', '/api/landing/event_speakers/', expected=200))
            self.assertEqual([row['id'] for row in rows], [visible.id])
            self.request(actor, 'get', f'/api/landing/event_speakers/{hidden.id}/', expected=404)

    def test_superuser_can_manage_global_speakers_without_widening_portal_grants(self):
        WebinarAccess.objects.create(member=self.members['webinar_staff'],
                                     capabilities=['manage_speakers'])
        with patch('tiesverse_app.views.supabase_sync.upsert'), patch(
            'tiesverse_app.views.supabase_sync.delete',
        ):
            created = self.request('admin', 'post', '/api/landing/event_speakers/',
                                   {'name': 'Global speaker', 'role': 'Guest'}, expected=201).json()
            speaker_id = created['id']
            self.assertIn(speaker_id, [row['id'] for row in self.rows(
                self.request('admin', 'get', '/api/landing/event_speakers/', expected=200))])
            self.request('admin', 'patch', f'/api/landing/event_speakers/{speaker_id}/',
                         {'org': 'Research'}, expected=200)
            self.request('webinar_staff', 'post', '/api/landing/event_speakers/',
                         {'name': 'Not global', 'role': 'Guest'}, expected=403)
            self.assertNotIn(speaker_id, [row['id'] for row in self.rows(
                self.request('webinar_staff', 'get', '/api/landing/event_speakers/', expected=200))])
            self.request('admin', 'delete', f'/api/landing/event_speakers/{speaker_id}/', expected=204)

    def test_wrong_kind_write_and_kind_switch_are_denied(self):
        WebinarAccess.objects.create(member=self.members['user_a'], capabilities=['edit_event'])
        with patch('tiesverse_app.views.supabase_sync.upsert'):
            self.request('user_a', 'patch', f'/api/landing/event_registrations/{self.workshop.id}/',
                         {'title': 'Forbidden'}, expected=404)
            self.request('user_a', 'patch', f'/api/landing/event_registrations/{self.webinar.id}/',
                         {'kind': 'workshop'}, expected=403)
            self.request('user_a', 'post', '/api/landing/event_registrations/',
                         {'title': 'Forbidden', 'kind': 'workshop'}, expected=403)
        self.workshop.refresh_from_db()
        self.webinar.refresh_from_db()
        self.assertEqual(self.workshop.title, 'Synthetic workshop')
        self.assertEqual(self.webinar.kind, 'webinar')

    def test_coupon_list_and_direct_id_do_not_cross_portals(self):
        WebinarAccess.objects.create(member=self.members['webinar_staff'],
                                     capabilities=['manage_registrations'])
        WorkshopAccess.objects.create(member=self.members['workshop_staff'],
                                      capabilities=['manage_registrations'])
        coupon_rows = [
            {'id': 11, 'event_type': 'webinar', 'event_id': 'synthetic-webinar'},
            {'id': 12, 'event_type': 'workshop', 'event_id': 'synthetic-workshop'},
            {'id': 13, 'event_type': 'event', 'event_id': 'ordinary-summit'},
        ]

        def read_coupon(sql, params=None):
            if 'WHERE id=:id' in sql:
                return [row for row in coupon_rows if row['id'] == (params or {}).get('id')]
            return coupon_rows

        with patch('webinar_app.turso_client.setup_tables'), patch(
            'webinar_app.turso_client.execute', side_effect=read_coupon,
        ):
            webinar = self.request('webinar_staff', 'get', '/api/webinar/coupons/', expected=200).json()
            workshop = self.request('workshop_staff', 'get',
                                    '/api/webinar/coupons/?portal_kind=workshop', expected=200).json()
            EventAccess.objects.create(member=self.members['event_staff'], capabilities=['manage_registrations'])
            event = self.request('event_staff', 'get',
                                 '/api/webinar/coupons/?portal_kind=event', expected=200).json()
            self.assertEqual([row['id'] for row in webinar['rows']], [11])
            self.assertEqual([row['id'] for row in workshop['rows']], [12])
            self.assertEqual([row['id'] for row in event['rows']], [13])
            self.request('webinar_staff', 'delete', '/api/webinar/coupons/12/', expected=403)
            self.request('webinar_staff', 'delete', '/api/webinar/coupons/13/', expected=403)
            self.request('workshop_staff', 'delete', '/api/webinar/coupons/11/', expected=403)

    def test_unscoped_registration_lists_are_portal_scoped(self):
        WebinarAccess.objects.create(member=self.members['webinar_staff'],
                                     capabilities=['manage_registrations'])
        WorkshopAccess.objects.create(member=self.members['workshop_staff'],
                                      capabilities=['manage_registrations'])
        EventAccess.objects.create(member=self.members['event_staff'],
                                   capabilities=['manage_registrations'])
        rows = [
            {'id': 1, 'event_type': 'webinar', 'event_id': 'synthetic-webinar'},
            {'id': 2, 'event_type': 'workshop', 'event_id': 'synthetic-workshop'},
            {'id': 3, 'event_type': 'event', 'event_id': 'general-event'},
        ]
        with patch('webinar_app.turso_client.is_configured', return_value=True), patch(
            'webinar_app.turso_client.setup_tables',
        ), patch('webinar_app.turso_client.execute', return_value=rows):
            webinar = self.request('webinar_staff', 'get',
                                   '/api/webinar/registrations-full/', expected=200).json()
            workshop = self.request('workshop_staff', 'get',
                                    '/api/webinar/registrations-full/?portal_kind=workshop',
                                    expected=200).json()
            event = self.request('event_staff', 'get',
                                 '/api/webinar/registrations-full/?portal_kind=event', expected=200).json()
            self.assertEqual([row['id'] for row in webinar['rows']], [1])
            self.assertEqual([row['id'] for row in workshop['rows']], [2])
            self.assertEqual([row['id'] for row in event['rows']], [3])

    def test_share_analytics_keeps_ordinary_events_and_blocks_other_portal(self):
        EventAccess.objects.create(member=self.members['event_staff'],
                                   capabilities=['manage_registrations'])
        Event.objects.create(title='Ordinary summit', date='01 Dec 2026')
        with patch('webinar_app.turso_client.setup_tables'), patch(
            'webinar_app.turso_client.execute', return_value=[],
        ):
            self.request('event_staff', 'get',
                         '/api/webinar/share-analytics/?event_id=ordinary-summit', expected=200)
            self.request('event_staff', 'get',
                         f'/api/webinar/share-analytics/?event_id={self.workshop.id}', expected=403)
