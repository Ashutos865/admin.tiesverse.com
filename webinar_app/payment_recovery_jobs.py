"""Durable, per-registration payment recovery jobs in the hosted checkout ledger."""
from datetime import datetime, timedelta, timezone

from . import turso_client


def _now():
    return datetime.now(timezone.utc)


def schedule(registration_id, event_id, email, order_id, *, now=None):
    """A new checkout or retry resets one person's two-hour due time."""
    now = now or _now()
    turso_client.execute(
        "INSERT INTO payment_recovery "
        "(event_id,recipient_email,registration_id,coupon_code,status,claimed_at,due_at,razorpay_order_id,attempts) "
        "VALUES (:event,:email,:registration,'','scheduled',:now,:due,:order_id,1) "
        "ON CONFLICT(event_id,recipient_email) DO UPDATE SET "
        "registration_id=excluded.registration_id,status='scheduled',claimed_at=excluded.claimed_at,"
        "due_at=excluded.due_at,razorpay_order_id=excluded.razorpay_order_id,"
        "attempts=payment_recovery.attempts+1,error=NULL "
        "WHERE payment_recovery.status NOT IN ('sent','cancelled')",
        {'event': event_id, 'email': email.lower(), 'registration': registration_id,
         'now': now.isoformat(), 'due': (now + timedelta(hours=2)).isoformat(),
         'order_id': order_id},
    )


def cancel(event_id, email):
    if event_id and email:
        turso_client.execute(
            "UPDATE payment_recovery SET status='cancelled' "
            "WHERE event_id=:event AND recipient_email=:email AND status IN ('scheduled','claimed','failed')",
            {'event': event_id, 'email': email.lower()},
        )


def record_order(registration_id, event_id, email, order_id, *, now=None):
    turso_client.execute(
        "INSERT OR IGNORE INTO registration_payment_orders "
        "(order_id,registration_id,event_id,recipient_email,created_at) "
        "VALUES (:order_id,:registration,:event,:email,:now)",
        {'order_id': order_id, 'registration': registration_id, 'event': event_id,
         'email': email.lower(), 'now': (now or _now()).isoformat()},
    )


def registration_for_order(order_id):
    """Resolve both the latest order and older orders after a retry."""
    links = turso_client.execute(
        'SELECT registration_id FROM registration_payment_orders WHERE order_id=:order_id LIMIT 1',
        {'order_id': order_id}) or []
    if links:
        rows = turso_client.execute('SELECT * FROM registrations WHERE id=:id LIMIT 1',
                                    {'id': links[0]['registration_id']}) or []
        return rows[0] if rows else None
    rows = turso_client.execute(
        'SELECT * FROM registrations WHERE razorpay_order_id=:order_id LIMIT 1',
        {'order_id': order_id}) or []
    return rows[0] if rows else None
