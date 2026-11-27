"""Finance business logic: the request lifecycle, audit trail and reporting.

The lifecycle is deliberately explicit about dates, because "when was this
raised?" and "when was it approved?" are the two questions an audit asks first:

    raised_on ──► approved_on ──► paid_on
    (advisory)    (finance)       (finance)

Approval is also the moment the exchange rate is frozen onto the row, so a
figure can always be explained: this amount, at this rate, on this date.
"""
from datetime import date

from django.utils import timezone

from . import currency
from .models import CYCLE_PER_YEAR, FinanceAuditLog, PurchaseRequest, Subscription


def actor_name(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 'system'
    return (user.get_full_name() or user.username or 'system')


def log(user, action, object_type, object_id=None, detail=''):
    """Record who did what. Never raises — an audit failure must not roll back
    the action it was describing."""
    try:
        return FinanceAuditLog.objects.create(
            actor_admin=user if (user and user.is_authenticated) else None,
            actor_name=actor_name(user),
            action=action, object_type=object_type,
            object_id=object_id, detail=detail[:2000],
        )
    except Exception:  # noqa: BLE001
        return None


def _valuation_date(obj):
    """Which date's exchange rate a row should be valued at.

    Normally today. But a back-dated request — something bought in January and
    only recorded now — must use January's rate, or the figure is wrong by
    however much the currency has moved since. Never uses a future date.
    """
    when = getattr(obj, 'raised_on', None) or date.today()
    return min(when, date.today())


def create_request(obj, user):
    """Stamp the raising date and freeze nothing yet — the rate is taken at
    approval, not at request time, because the asked-for figure is only a
    proposal.

    `raised_on` may be back-dated by the requester to when the spend actually
    happened; it is clamped to today, since a request cannot be raised in the
    future.
    """
    today = date.today()
    if not obj.raised_on:
        obj.raised_on = today
    elif obj.raised_on > today:
        obj.raised_on = today
    obj.save()
    back = ' (back-dated)' if obj.raised_on < today else ''
    log(user, 'created', 'request', obj.id,
        f'Raised “{obj.title}” for {obj.currency} {obj.amount} on {obj.raised_on}{back}.')
    return obj


def approve_request(obj, user, *, approved_amount=None, note='', on=None):
    """Approve, and freeze the INR value at that moment.

    `approved_amount` may differ from what was asked for — Finance sanctions the
    real number. The rate used is the one for the approval date, stored on the
    row so the figure never moves afterwards.

    For a back-dated request the rate is taken from when it was actually raised,
    not today: recording a January purchase in August should value it at
    January's rate, otherwise the books are wrong by however much the currency
    has moved since.
    """
    when = on or _valuation_date(obj)
    obj.status = 'approved'
    obj.approved_amount = (approved_amount if approved_amount is not None else obj.amount)
    obj.approved_on = when
    obj.decided_at = timezone.now()
    obj.decided_by_admin = user if (user and user.is_authenticated) else None
    obj.decided_by_name = actor_name(user)
    obj.decision_note = note or ''

    currency.freeze_inr(obj, amount=obj.approved_amount, on=when, force=True)
    obj.save()

    rate_txt = (f'@ {obj.fx_rate} on {obj.fx_date}' if obj.fx_rate else 'no rate available')
    log(user, 'approved', 'request', obj.id,
        f'Approved {obj.currency} {obj.approved_amount} '
        f'(₹{obj.amount_inr if obj.amount_inr is not None else "—"} {rate_txt}) on {when}.')
    return obj


def reject_request(obj, user, note=''):
    obj.status = 'rejected'
    obj.decided_at = timezone.now()
    obj.approved_on = None
    obj.decided_by_admin = user if (user and user.is_authenticated) else None
    obj.decided_by_name = actor_name(user)
    obj.decision_note = note or ''
    obj.save()
    log(user, 'rejected', 'request', obj.id, f'Rejected. {note}'.strip())
    return obj


# The payment details that can be recorded and later corrected. Kept in one
# place so mark_paid and update_payment cannot drift apart.
PAYMENT_FIELDS = (
    'invoice_url', 'invoice_no', 'invoice_label',
    'payment_method', 'paid_by_name',
    'card_last4', 'card_label', 'upi_id', 'upi_reference',
)


def clean_payment_fields(data):
    """Validate and normalise whatever payment details were supplied.

    Returns (values, error). Only keys actually present are returned, so a
    form that sends three fields cannot blank the other six.
    """
    out = {}
    for f in PAYMENT_FIELDS:
        if f not in data:
            continue
        out[f] = str(data.get(f) or '').strip()

    method = out.get('payment_method')
    if method:
        valid = {m for m, _ in PurchaseRequest.PAYMENT_METHODS if m}
        if method not in valid:
            return None, f'{method} is not a payment method we record.'

    last4 = out.get('card_last4')
    if last4:
        # Four digits and nothing else. A pasted full card number lands here,
        # and refusing it plainly is better than silently keeping the first
        # four digits of somebody's card.
        if not (last4.isdigit() and len(last4) == 4):
            return None, ('Enter only the last four digits of the card. '
                          'Never the full number.')

    url = out.get('invoice_url')
    if url and not (url.startswith('http://') or url.startswith('https://')):
        return None, 'The invoice link should start with http:// or https://'
    return out, None


def update_payment(obj, user, data):
    """Correct the payment details of a request, after the fact.

    Payment details are usually known later than the payment, so they must be
    correctable. Every change is written to the audit log with its old and new
    value, so correctable does not mean untraceable.
    """
    values, err = clean_payment_fields(data)
    if err:
        raise ValueError(err)

    changed = []
    for f, v in values.items():
        before = getattr(obj, f, '') or ''
        if str(before) != v:
            setattr(obj, f, v)
            changed.append(f'{f}: "{before}" → "{v}"')

    if 'paid_on' in data and data.get('paid_on'):
        before = obj.paid_on
        obj.paid_on = data['paid_on']
        if str(before) != str(obj.paid_on):
            changed.append(f'paid_on: "{before}" → "{obj.paid_on}"')

    if not changed:
        return obj
    obj.save()
    log(user, 'updated', 'request', obj.id,
        'Payment details changed. ' + '; '.join(changed))
    return obj


def mark_paid(obj, user, *, paid_on=None, invoice_url='', invoice_no='', extra=None):
    """Record payment. Approval must have happened first — paying something
    nobody approved would leave a hole in the trail.

    `extra` carries the optional payment details (method, who paid, card or
    UPI). All of them may be absent: recording a payment must never be blocked
    on a detail nobody has yet, and they can be filled in later.
    """
    if obj.status not in ('approved', 'purchased'):
        raise ValueError('Only an approved request can be marked paid.')

    values, err = clean_payment_fields(extra or {})
    if err:
        raise ValueError(err)

    obj.status = 'paid'
    obj.paid_on = paid_on or date.today()
    if invoice_url:
        obj.invoice_url = invoice_url
    if invoice_no:
        obj.invoice_no = invoice_no
    for f, v in (values or {}).items():
        if v:                      # never blank something already recorded
            setattr(obj, f, v)
    # A row approved while the rate feed was down can be valued now.
    if obj.amount_inr is None:
        currency.freeze_inr(obj, amount=obj.approved_amount or obj.amount,
                            on=obj.approved_on or obj.paid_on, force=True)
    obj.save()
    log(user, 'paid', 'request', obj.id,
        f'Paid on {obj.paid_on}. Invoice {obj.invoice_no or obj.invoice_url or "—"}.')
    return obj


def save_money_row(obj, user, object_type, *, on=None):
    """Assets and subscriptions have no approval step, so their INR value is
    frozen at the purchase/start date when first saved."""
    when = on or getattr(obj, 'purchase_date', None) or getattr(obj, 'started_on', None) or date.today()
    currency.freeze_inr(obj, on=when)
    obj.save()
    log(user, 'created' if obj._state.adding else 'updated', object_type, obj.id,
        f'{obj.currency} {obj.amount} → ₹{obj.amount_inr if obj.amount_inr is not None else "—"}')
    return obj


# ── reporting ──────────────────────────────────────────────────────────────

def spend_summary(year=None):
    """Money out, in INR, for a year — the numbers the calendar shows.

    Rows whose rate could not be resolved are counted separately rather than
    folded in as zero, so a total is never quietly wrong.
    """
    year = year or date.today().year

    paid = PurchaseRequest.objects.filter(status='paid', paid_on__year=year)
    approved = PurchaseRequest.objects.filter(
        status__in=['approved', 'purchased'], approved_on__year=year)

    def total(qs):
        rows = [r.amount_inr for r in qs if r.amount_inr is not None]
        return sum(rows) if rows else 0

    def unpriced(qs):
        return qs.filter(amount_inr__isnull=True).count()

    months = []
    for m in range(1, 13):
        m_paid = paid.filter(paid_on__month=m)
        months.append({
            'month': m,
            'paid_inr': float(total(m_paid)),
            'count': m_paid.count(),
        })

    subs = Subscription.objects.filter(is_active=True)
    sub_year = sum((s.amount_inr or 0) * CYCLE_PER_YEAR.get(s.cycle, 0) for s in subs)

    return {
        'year': year,
        'paid_inr': float(total(paid)),
        'approved_pending_payment_inr': float(total(approved)),
        'subscriptions_yearly_inr': float(sub_year),
        'total_committed_inr': float(total(paid) + sub_year),
        'months': months,
        'unpriced_rows': unpriced(paid) + unpriced(approved),
        'pending_count': PurchaseRequest.objects.filter(status='pending').count(),
    }
