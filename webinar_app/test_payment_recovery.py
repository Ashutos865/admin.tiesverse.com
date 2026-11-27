"""Payment recovery is queued on checkout and rechecks payment before sending."""
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from webinar_app.event_email import sender_for_kind
from webinar_app.management.commands.send_payment_recovery import _code, _process
from webinar_app.payment_recovery_jobs import schedule
from webinar_app.views import _evaluate_coupon
from webinar_app.ses_email import send_registration_confirmation, send_payment_reminder


class PaymentRecoveryTests(SimpleTestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.event = SimpleNamespace(title='A Workshop', kind='workshop',
                                     recovery_discount_inr=30)
        self.row = {'id': 7, 'event_id': 'a-workshop', 'event_title': 'A Workshop',
                    'email': 'maya@example.com', 'name': 'Maya Rao',
                    'payment_status': 'pending', 'razorpay_order_id': 'order_123',
                    'coupon_code': '', 'discount_amount': 0}
        self.job = {'id': 9, 'registration_id': 7, 'event_id': 'a-workshop',
                    'recipient_email': 'maya@example.com', 'razorpay_order_id': 'order_123',
                    'coupon_code': '', 'attempts': 1, 'retry_count': 0}

    def test_checkout_schedules_exactly_two_hours_later(self):
        with patch('webinar_app.payment_recovery_jobs.turso_client.execute') as execute:
            schedule(7, 'a-workshop', 'MAYA@example.com', 'order_123', now=self.now)
        sql, params = execute.call_args.args
        self.assertIn('ON CONFLICT', sql)
        self.assertEqual(params['email'], 'maya@example.com')
        self.assertEqual(datetime.fromisoformat(params['due']) - self.now,
                         __import__('datetime').timedelta(hours=2))

    def run_job(self, *, settled=False, captured=False, existing_coupon=False):
        queries = []
        if existing_coupon:
            self.row.update(coupon_code='MAYA-OLD', discount_amount=2000)

        def execute(sql, params=None):
            queries.append((sql, params))
            if 'UPDATE payment_recovery SET status=\'claimed\'' in sql:
                return [{'id': 9}]
            if 'SELECT * FROM registrations WHERE id=' in sql:
                return [self.row]
            if "payment_status IN ('paid','free'" in sql:
                return [{'id': 7}] if settled else []
            if 'FROM registration_payment_orders' in sql:
                return [{'order_id': 'order_123'}]
            if 'SELECT * FROM coupons' in sql:
                return [{'code': 'MAYA-OLD', 'active': 1, 'event_id': 'a-workshop',
                         'event_type': 'workshop', 'recipient_email': 'maya@example.com'}]
            if 'SELECT status,attempts FROM payment_recovery' in sql:
                return [{'status': 'claimed', 'attempts': 1}]
            return []

        with (patch('webinar_app.management.commands.send_payment_recovery.turso_client.execute', side_effect=execute),
              patch('webinar_app.management.commands.send_payment_recovery.EventRegistration.objects') as events,
              patch('webinar_app.management.commands.send_payment_recovery._hosted_registration_closed', return_value=False),
              patch('webinar_app.management.commands.send_payment_recovery._marketing_suppression_reason', return_value=''),
              patch('webinar_app.management.commands.send_payment_recovery.razorpay_client.order_payments',
                    return_value=[{'status': 'captured'}] if captured else []),
              patch('webinar_app.management.commands.send_payment_recovery.send_payment_reminder', return_value=True) as send):
            events.using.return_value.filter.return_value.first.return_value = self.event
            result = _process(self.job, self.now)
        return result, queries, send

    def test_new_coupon_is_personal_and_workshop_sender_is_selected(self):
        result, queries, send = self.run_job()
        self.assertTrue(result)
        send.assert_called_once()
        self.assertEqual(send.call_args.kwargs['event_type'], 'workshop')
        self.assertEqual(send.call_args.kwargs['discount_amount'], Decimal('30'))
        coupon = next(params for sql, params in queries if 'INSERT INTO coupons' in sql)
        self.assertEqual(coupon['email'], 'maya@example.com')
        self.assertRegex(coupon['code'], r'^MAYA-[0-9A-F]{8}$')

    def test_existing_coupon_is_reused_without_creating_another(self):
        result, queries, send = self.run_job(existing_coupon=True)
        self.assertTrue(result)
        self.assertEqual(send.call_args.kwargs['coupon_code'], 'MAYA-OLD')
        self.assertEqual(send.call_args.kwargs['discount_amount'], Decimal('20'))
        self.assertFalse(any('INSERT INTO coupons' in sql for sql, _ in queries))

    def test_settled_or_captured_payment_never_sends(self):
        for options in ({'settled': True}, {'captured': True}):
            result, queries, send = self.run_job(**options)
            self.assertFalse(result)
            send.assert_not_called()
            self.assertFalse(any('INSERT INTO coupons' in sql for sql, _ in queries))

    def test_sender_aliases_and_personal_code(self):
        self.assertIn('noreply-webinar@mail.tiesverse.com', sender_for_kind('webinar'))
        self.assertIn('noreply-workshop@mail.tiesverse.com', sender_for_kind('workshop'))
        self.assertIn('noreply-events@mail.tiesverse.com', sender_for_kind('event'))
        self.assertRegex(_code('Maya Rao'), r'^MAYA-[0-9A-F]{8}$')

    def test_personal_code_cannot_be_used_by_another_email(self):
        coupon = {'id': 1, 'code': 'MAYA-OLD', 'event_id': 'a-workshop',
                  'event_type': 'workshop', 'active': 1, 'recipient_email': 'maya@example.com',
                  'discount_type': 'fixed', 'discount_value': 20, 'redeemed_count': 0}
        with patch('webinar_app.views._coupon_by_code', return_value=coupon):
            found, err = _evaluate_coupon('MAYA-OLD', 'a-workshop', 'A Workshop', 'workshop',
                                          Decimal('199'), 'other@example.com')
        self.assertIsNone(found)
        self.assertIn('only for the email', err)

    @override_settings(AWS_SES_ACCESS_KEY_ID='test', AWS_SES_SECRET_ACCESS_KEY='test')
    def test_workshop_confirmation_and_recovery_use_sender_and_art(self):
        with (patch('boto3.client') as client,
              patch('webinar_app.views._find_event_registration', return_value=None)):
            self.assertTrue(send_registration_confirmation('maya@example.invalid', 'Maya',
                                                           'A Workshop', 'workshop'))
            self.assertTrue(send_payment_reminder('maya@example.invalid', 'Maya',
                                                  'A Workshop', 'https://tiesverse.com/workshops/a-workshop',
                                                  event_type='workshop'))
        payloads = [call.kwargs for call in client.return_value.send_email.call_args_list]
        self.assertEqual(len(payloads), 2)
        self.assertTrue(all('noreply-workshop@mail.tiesverse.com' in p['Source'] for p in payloads))
        self.assertTrue(all('share-card/a-workshop.jpg' in p['Message']['Body']['Html']['Data']
                            for p in payloads))
