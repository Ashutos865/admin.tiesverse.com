"""Dispatch only recovery jobs scheduled by a new paid checkout or retry."""
import datetime as dt
import logging
import re
import secrets
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils.text import slugify

from tiesverse_app.models import EventRegistration
from webinar_app import razorpay_client, turso_client
from webinar_app.ses_email import send_payment_reminder
from webinar_app.views import _hosted_registration_closed, _same_session_family, _parse_coupon_datetime

logger = logging.getLogger(__name__)


def _code(name):
    first = re.sub(r'[^A-Z0-9]', '', slugify(str(name or '').split(' ')[0]).upper())[:12] or 'GUEST'
    return f'{first}-{secrets.token_hex(4).upper()}'


def _marketing_suppression_reason(email):
    try:
        from accounts_app.models import MailContact
        return ('Suppressed' if MailContact.objects.filter(email__iexact=email)
                .exclude(status=MailContact.ACTIVE).exists() else '')
    except Exception as exc:  # noqa: BLE001
        logger.warning('Payment recovery suppression check unavailable: %s', exc)
        return 'Suppression unavailable'


def _finish(job, status, *, error='', code=''):
    turso_client.execute(
        "UPDATE payment_recovery SET status=:status,error=:error,"
        "coupon_code=CASE WHEN :code='' THEN coupon_code ELSE :code END,"
        "sent_at=CASE WHEN :status='sent' THEN :now ELSE sent_at END "
        "WHERE id=:id AND status='claimed'",
        {'status': status, 'error': error[:300], 'code': code,
         'now': dt.datetime.now(dt.timezone.utc).isoformat(), 'id': job['id']},
    )


def _retry(job, reason):
    count = int(job.get('retry_count') or 0) + 1
    if count >= 3:
        _finish(job, 'failed', error=reason)
        return
    due = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10 * count)
    turso_client.execute(
        "UPDATE payment_recovery SET status='scheduled',due_at=:due,retry_count=:count,error=:error "
        "WHERE id=:id AND status='claimed'",
        {'due': due.isoformat(), 'count': count, 'error': reason[:300], 'id': job['id']},
    )


def _existing_coupon(row, event, now):
    code = str(row.get('coupon_code') or '').strip()
    found = turso_client.execute('SELECT * FROM coupons WHERE upper(code)=upper(:code) LIMIT 1',
                                 {'code': code}) or []
    if not found:
        return None
    coupon = found[0]
    event_id = str(row.get('event_id') or '')
    if (str(coupon.get('active') or '0') != '1' or
            str(coupon.get('event_id') or '').lower() != event_id.lower() or
            not _same_session_family(coupon.get('event_type'), event.kind) or
            str(coupon.get('recipient_email') or '').strip().lower() not in ('', str(row.get('email') or '').lower())):
        return None
    starts = _parse_coupon_datetime(coupon.get('starts_at'))
    expires = _parse_coupon_datetime(coupon.get('expires_at'))
    if (starts and now < starts) or (expires and now >= expires):
        return None
    cap = coupon.get('max_redemptions')
    if cap not in (None, '') and int(coupon.get('redeemed_count') or 0) >= int(cap) \
            and str(row.get('coupon_redeemed') or '0') != '1':
        return None
    discount = Decimal(str(row.get('discount_amount') or 0)) / 100
    if discount <= 0:
        return None
    return code, discount


def _process(job, now):
    claimed = turso_client.execute(
        "UPDATE payment_recovery SET status='claimed',claimed_at=:now "
        "WHERE id=:id AND status='scheduled' AND due_at<=:now RETURNING id",
        {'id': job['id'], 'now': now.isoformat()},
    )
    if not claimed:
        return False
    rows = turso_client.execute('SELECT * FROM registrations WHERE id=:id LIMIT 1',
                                {'id': job['registration_id']}) or []
    row = rows[0] if rows else None
    if (not row or row.get('payment_status') not in ('pending', 'failed') or
            str(row.get('event_id')) != str(job.get('event_id')) or
            str(row.get('email') or '').lower() != str(job.get('recipient_email') or '').lower() or
            str(row.get('razorpay_order_id') or '') != str(job.get('razorpay_order_id') or '')):
        _finish(job, 'cancelled', error='Registration is no longer the scheduled unpaid attempt')
        return False
    event = (EventRegistration.objects.using('turso_db')
             .filter(kind__in=['webinar', 'workshop'], status='upcoming', price__gt=0,
                     title__iexact=row.get('event_title') or '').first())
    if not event or slugify(event.title) != row.get('event_id') or _hosted_registration_closed(event):
        _finish(job, 'cancelled', error='Event is closed or unavailable')
        return False
    email = str(row.get('email') or '').strip().lower()
    if turso_client.execute(
        "SELECT id FROM registrations WHERE event_id=:event AND lower(email)=:email "
        "AND payment_status IN ('paid','free','refunded','partially_refunded') LIMIT 1",
        {'event': job['event_id'], 'email': email}):
        _finish(job, 'cancelled', error='Registration settled')
        return False
    orders = turso_client.execute(
        'SELECT order_id FROM registration_payment_orders WHERE registration_id=:id',
        {'id': job['registration_id']}) or []
    order_ids = {str(item.get('order_id') or '') for item in orders}
    order_ids.add(str(row.get('razorpay_order_id') or ''))
    try:
        if not order_ids or '' in order_ids:
            raise RuntimeError('Order history incomplete')
        for order_id in order_ids:
            payments = razorpay_client.order_payments(order_id)
            if any(item.get('status') in ('captured', 'authorized') for item in payments):
                _finish(job, 'cancelled', error='Payment found at Razorpay')
                return False
    except Exception as exc:  # noqa: BLE001
        _retry(job, f'Could not verify Razorpay: {exc}')
        return False
    if _marketing_suppression_reason(email):
        _finish(job, 'cancelled', error='Recipient suppressed')
        return False
    existing = str(row.get('coupon_code') or '').strip()
    if existing:
        offer = _existing_coupon(row, event, now)
        if not offer:
            _finish(job, 'cancelled', error='Existing coupon is no longer valid')
            return False
        code, discount = offer
    else:
        if not event.recovery_discount_inr:
            _finish(job, 'cancelled', error='No recovery discount configured')
            return False
        code = str(job.get('coupon_code') or '').strip() or _code(row.get('name'))
        discount = Decimal(event.recovery_discount_inr)
        if not job.get('coupon_code'):
            try:
                turso_client.execute(
                    "INSERT INTO coupons (code,event_id,event_title,event_type,discount_type,discount_value,"
                    "max_redemptions,redeemed_count,active,created_at,updated_at,recipient_email) "
                    "VALUES (:code,:event,:title,:kind,'fixed',:discount,1,0,1,:now,:now,:email)",
                    {'code': code, 'event': job['event_id'], 'title': event.title,
                     'kind': event.kind, 'discount': discount, 'now': now.isoformat(), 'email': email},
                )
                turso_client.execute('UPDATE payment_recovery SET coupon_code=:code WHERE id=:id AND status=:status',
                                     {'code': code, 'id': job['id'], 'status': 'claimed'})
            except Exception as exc:  # noqa: BLE001
                _retry(job, f'Could not create recovery coupon: {exc}')
                return False
    # A retry or payment can cancel/reschedule while Razorpay is being queried.
    current = turso_client.execute('SELECT status,attempts FROM payment_recovery WHERE id=:id LIMIT 1',
                                   {'id': job['id']}) or []
    if not current or current[0]['status'] != 'claimed' or int(current[0]['attempts']) != int(job['attempts']):
        return False
    if send_payment_reminder(email, row.get('name') or '', event.title,
                             f'https://tiesverse.com/{"workshops" if event.kind == "workshop" else "webinars"}/{slugify(event.title)}',
                             discount_amount=discount, coupon_code=code, marketing=True,
                             event_type=event.kind):
        _finish(job, 'sent', code=code)
        return True
    _retry(job, 'Mail send failed')
    return False


class Command(BaseCommand):
    help = 'Send due two-hour payment follow-ups scheduled by individual paid checkouts.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **opts):
        if not turso_client.is_configured() or not razorpay_client.is_configured():
            self.stdout.write('Payment recovery unavailable: Turso or Razorpay is not configured.')
            return
        turso_client.setup_tables()
        now = dt.datetime.now(dt.timezone.utc)
        jobs = turso_client.execute(
            "SELECT * FROM payment_recovery WHERE status='scheduled' AND due_at<=:now "
            "ORDER BY due_at,id LIMIT 50", {'now': now.isoformat()}) or []
        if opts['dry_run']:
            self.stdout.write(f'Due payment recovery jobs: {len(jobs)}')
            return
        sent = 0
        for job in jobs:
            try:
                sent += int(_process(job, now))
            except Exception as exc:  # noqa: BLE001
                logger.exception('Payment recovery job %s failed', job.get('id'))
                try:
                    _retry(job, str(exc))
                except Exception:  # noqa: BLE001
                    logger.exception('Could not reschedule payment recovery job %s', job.get('id'))
        self.stdout.write(f'Payment recovery due: {len(jobs)}, sent: {sent}')
