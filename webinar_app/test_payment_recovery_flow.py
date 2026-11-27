"""A checkout retry keeps one seat and schedules one follow-up for its latest order."""
from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIClient

from webinar_app import turso_client, views


class CheckoutRetryTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.prior = None
        self.writes = []
        self.enterContext(patch.object(views, '_resolve_hosted_price', return_value=Decimal('500')))
        self.enterContext(patch.object(views, 'crew_free_access', return_value=None))
        self.enterContext(patch.object(turso_client, 'setup_tables'))
        self.enterContext(patch.object(turso_client, 'is_configured', return_value=True))
        self.enterContext(patch.object(views.razorpay_client, 'is_configured', return_value=True))
        self.create = self.enterContext(patch.object(views.razorpay_client, 'create_order',
                                                     side_effect=[{'order_id': 'order_A'},
                                                                  {'order_id': 'order_B'}]))
        self.enterContext(patch.object(turso_client, 'execute', side_effect=self.execute))
        self.record = self.enterContext(patch('webinar_app.payment_recovery_jobs.record_order'))
        self.schedule = self.enterContext(patch('webinar_app.payment_recovery_jobs.schedule'))

    def execute(self, sql, params=None):
        self.writes.append(sql)
        if 'SELECT id,coupon_code,coupon_redeemed,razorpay_order_id FROM registrations' in sql:
            return [self.prior] if self.prior else []
        if 'SELECT payment_status FROM registrations' in sql:
            return []
        if 'INSERT INTO registrations' in sql:
            self.prior = {'id': 7, 'coupon_code': '', 'coupon_redeemed': 0,
                          'razorpay_order_id': 'order_A'}
            return [{'id': 7}]
        if 'UPDATE registrations SET' in sql:
            self.prior['razorpay_order_id'] = 'order_B'
            return [{'id': 7}]
        return []

    def order(self):
        return self.client.post('/api/webinar/create-order/', {
            'event_id': 'a-workshop', 'event_title': 'A Workshop',
            'event_type': 'workshop', 'name': 'Maya', 'email': 'maya@example.com',
            'terms_accepted': True,
        }, format='json', secure=True)

    def test_two_attempts_reuse_one_registration_and_keep_order_history(self):
        self.assertEqual(self.order().status_code, 200)
        self.assertEqual(self.order().status_code, 200)
        self.assertEqual(sum('INSERT INTO registrations' in sql for sql in self.writes), 1)
        self.assertEqual(sum('UPDATE registrations SET' in sql for sql in self.writes), 1)
        self.assertEqual([call.args[3] for call in self.schedule.call_args_list],
                         ['order_A', 'order_B'])
        self.assertEqual([call.args[3] for call in self.record.call_args_list],
                         ['order_A', 'order_A', 'order_B'])

    def test_failed_prior_lookup_never_creates_another_order(self):
        self.enterContext(patch.object(turso_client, 'execute',
                                       side_effect=turso_client.TursoError('temporary store error')))
        self.assertEqual(self.order().status_code, 503)
        self.create.assert_not_called()
