"""The finance record, mirrored into a Google Sheet.

A CSV download answers a question once. A sheet stays answerable: it can be
opened on a phone, shared with whoever is doing the books, and pivoted without
anybody re-exporting anything.

This reuses `config.google_sheets` — the same OAuth credentials and the same
create/share/write calls the Forms integration has been using — so there is no
second Google setup to keep alive, and no service account to leak.

One sheet for the whole of Finance, remembered in Settings, rewritten on every
sync. A full rewrite rather than an append, for the same reason the forms sync
does it: appending assumes a row never changes, and a request's status, paid
date and payment details all change after it is first written.
"""
import logging

from accounts_app.models import Setting

logger = logging.getLogger(__name__)

SETTING_ID = 'finance_sheet_id'
SETTING_URL = 'finance_sheet_url'
SHEET_TITLE = 'Tiesverse Finance — payments'

# The same 27 columns the CSV download writes, in the same order, so the two
# never disagree about what "the finance record" means.
COLUMNS = [
    ('Request', lambda r: r.title),
    ('Description', lambda r: r.description),
    ('Category', lambda r: _category(r)),
    ('Status', lambda r: r.status),
    ('Raised by', lambda r: getattr(r.requested_by, 'candidate_name', '') or ''),
    ('Raised on', lambda r: _date(r.raised_on)),
    ('Needed by', lambda r: _date(r.needed_by)),
    ('Approved on', lambda r: _date(r.approved_on)),
    ('Decided by', lambda r: r.decided_by_name),
    ('Decision note', lambda r: r.decision_note),
    ('Paid on', lambda r: _date(r.paid_on)),
    ('Amount', lambda r: _num(r.amount)),
    ('Currency', lambda r: r.currency),
    ('Amount in INR', lambda r: _num(r.amount_inr)),
    ('Approved amount', lambda r: _num(r.approved_amount)),
    ('FX rate', lambda r: _num(r.fx_rate)),
    ('FX date', lambda r: _date(r.fx_date)),
    ('Payment method', lambda r: r.payment_method),
    ('Paid by', lambda r: r.paid_by_name),
    ('Card', lambda r: r.card_label),
    ('Card last 4', lambda r: r.card_last4),
    ('UPI ID', lambda r: r.upi_id),
    ('UPI reference', lambda r: r.upi_reference),
    ('Invoice no', lambda r: r.invoice_no),
    ('Invoice label', lambda r: r.invoice_label),
    ('Invoice link', lambda r: r.invoice_url),
    ('Linked asset', lambda r: getattr(r.linked_asset, 'name', '') or ''),
]


def _date(v):
    """YYYY-MM-DD, which a spreadsheet can sort. Handles date and datetime."""
    if not v:
        return ''
    return str(v)[:10]


def _num(v):
    """Unformatted, so the column sums. A ₹ or a comma makes it text."""
    return '' if v is None or v == '' else str(v)


def _category(r):
    """What 'other' actually was, rather than the bare word."""
    if getattr(r, 'custom_category', None):
        return r.custom_category.name
    if r.category == 'other' and r.category_other:
        return r.category_other
    return str(r.category or '').replace('_', ' ')


def clean_url(sheet_id):
    """The plain link to a sheet, and deliberately nothing else.

    Google hands back a URL carrying `?ouid=` (and sometimes `/u/1/`), which
    pins the link to one particular signed-in account slot in whoever's browser
    created it. Opened by anybody else — or by the same person signed into a
    different account first — that link answers "Sorry, unable to open the file
    at this time", which reads as a permission problem and is not one.

    The bare /d/<id>/edit form resolves against whichever account the reader is
    actually using.
    """
    return f'https://docs.google.com/spreadsheets/d/{sheet_id}/edit'


def get_link():
    """The sheet this workspace is connected to, or None."""
    sid = Setting.objects.filter(key=SETTING_ID).values_list('value', flat=True).first()
    if not sid:
        return None
    # The stored URL is ignored on purpose: older rows hold an account-pinned
    # one, and the id is all a correct link needs.
    return {'id': sid, 'url': clean_url(sid)}


def set_link(sheet_id, url=''):
    Setting.objects.update_or_create(key=SETTING_ID, defaults={'value': sheet_id})
    Setting.objects.update_or_create(key=SETTING_URL,
                                     defaults={'value': clean_url(sheet_id)})


def clear_link():
    Setting.objects.filter(key__in=[SETTING_ID, SETTING_URL]).delete()


def rows_for_sheet():
    """Every request, newest first — the same set the page lists."""
    from .models import PurchaseRequest
    qs = (PurchaseRequest.objects
          .select_related('requested_by', 'custom_category', 'linked_asset')
          .order_by('-raised_on', '-id'))
    return [[str(get(r)) for _label, get in COLUMNS] for r in qs]


def sync():
    """Rewrite the connected sheet. Returns the number of rows written.

    Raises SheetsError when Google refuses, so the caller can show the operator
    what actually went wrong rather than a bare failure.
    """
    from config import google_sheets

    link = get_link()
    if not link:
        raise google_sheets.SheetsError('No sheet is connected yet.')
    header = [label for label, _get in COLUMNS]
    return google_sheets.write_rows(link['id'], header, rows_for_sheet())


def connect(share_with='', existing_url=''):
    """Connect a sheet — an existing one by URL, or a new one — and fill it.

    Returns {'url', 'id', 'rows', 'created'}.
    """
    from config import google_sheets

    if not google_sheets.is_configured():
        raise google_sheets.SheetsError('Google is not configured on the server.')

    existing = google_sheets.sheet_id_from_url(existing_url or '')
    created = False
    if existing:
        sheet = {'id': existing, 'url': clean_url(existing)}
    else:
        made = google_sheets.create_spreadsheet(SHEET_TITLE)
        # Never keep the URL Google returns: it carries ?ouid=. See clean_url.
        sheet = {'id': made['id'], 'url': clean_url(made['id'])}
        created = True
        if (share_with or '').strip():
            # Best effort: a sheet that cannot be shared is still a working
            # sheet for whoever owns the Google account.
            google_sheets.share_with(sheet['id'], share_with.strip())

    set_link(sheet['id'])
    rows = google_sheets.write_rows(
        sheet['id'], [label for label, _g in COLUMNS], rows_for_sheet())
    return {'url': sheet['url'], 'id': sheet['id'], 'rows': rows, 'created': created}


def sync_quietly():
    """Best-effort sync used after a payment changes.

    Never raises: recording a payment must not fail because Google was slow or
    the sheet was moved to somebody's bin.
    """
    try:
        if not get_link():
            return 0
        return sync()
    except Exception as exc:  # noqa: BLE001
        logger.warning('finance sheet sync failed: %s', exc)
        return 0
