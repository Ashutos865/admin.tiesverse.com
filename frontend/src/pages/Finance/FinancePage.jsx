import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Wallet, Repeat, ReceiptText, TrendingUp, Plus, RefreshCw, X,
  Loader2, Check, Ban, IndianRupee, Search, AlertTriangle, ExternalLink, Trash2,
  Tags, Users, UserPlus, UserMinus, Pencil, Upload, Eye, Download,
} from 'lucide-react';
import {
  getFinanceBoard, createSubscription, updateSubscription, deleteSubscription,
  createFinanceRequest, approveFinanceRequest, rejectFinanceRequest,
  payFinanceRequest, updateFinancePayment, uploadFinanceInvoice,
  fetchFinanceInvoiceUrl, getFinanceSummary,
  createFinanceCategory, updateFinanceCategory, deleteFinanceCategory,
  getFinanceTeam, setFinanceTeam,
  getFinanceSheet, connectFinanceSheet, syncFinanceSheet, disconnectFinanceSheet,
} from '../../apiClient';

/* Finance — the confidential half of the portal.

   Reached only by advisory, the Finance department and superadmins; the sidebar
   link does not exist for anyone else and the API returns 403 regardless.

   Amounts are entered in whatever currency they were bought in and reported in
   INR, using the rate frozen at approval — so a total does not drift as rates
   move. Rows whose rate could not be resolved are shown separately rather than
   folded in as zero. */

const wrap = { padding: '24px 28px', maxWidth: 1400 };
const card = {
  border: '1px solid var(--outline-variant)', borderRadius: 12,
  background: 'var(--surface-container-lowest)',
};
const btn = {
  display: 'inline-flex', alignItems: 'center', gap: 6, padding: '8px 13px',
  borderRadius: 8, border: '1px solid var(--outline-variant)',
  background: 'var(--surface-container-low)', color: 'var(--text-main)',
  fontSize: 13, fontWeight: 700, cursor: 'pointer',
};
const btnPrimary = { ...btn, background: 'var(--primary)', color: '#fff', border: 'none' };
/* An upload that did not finish. Said plainly and in place, because the person
   can still paste a link and carry on — it is a setback, not a dead end. */
const uploadWarn = {
  fontSize: 12.5, color: '#b45309', background: 'rgba(245,158,11,0.10)',
  border: '1px solid rgba(245,158,11,0.35)', borderRadius: 8,
  padding: '8px 10px', marginBottom: 13, lineHeight: 1.5,
};
const input = {
  width: '100%', padding: '9px 11px', borderRadius: 8, fontSize: 13,
  border: '1px solid var(--outline-variant)', background: 'var(--surface-container-lowest)',
  color: 'var(--text-main)', outline: 'none',
};
const label = {
  display: 'block', fontSize: 10.5, fontWeight: 800, textTransform: 'uppercase',
  letterSpacing: '.05em', color: 'var(--text-muted)', marginBottom: 5,
};
const th = {
  textAlign: 'left', padding: '10px 12px', fontSize: 11, fontWeight: 800,
  textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-muted)',
  borderBottom: '1px solid var(--outline-variant)', whiteSpace: 'nowrap',
};
const td = { padding: '11px 12px', fontSize: 13, borderBottom: '1px solid var(--surface-container-low)' };

const STATUS_COLOR = {
  pending: '#b45309', approved: '#2563eb', rejected: '#b91c1c',
  purchased: '#7c3aed', paid: '#067a50', cancelled: '#7c7267',
};

/* ₹ with Indian digit grouping (1,20,000 not 120,000). */
const inr = (v) => (v === null || v === undefined || v === '')
  ? '—'
  : `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
const fmtDate = (v) => (v ? new Date(v).toLocaleDateString('en-IN',
  { day: '2-digit', month: 'short', year: '2-digit' }) : '—');

/* Show what "Other" actually was, rather than the bare word. */
const catLabel = (r) => r.custom_category_name
  || ((r.category === 'other' && r.category_other) ? r.category_other
      : String(r.category || '').replace(/_/g, ' '));

/* Every request as a spreadsheet.
 *
 * The board answers "what is pending"; a spreadsheet answers the questions a
 * board never can — totals per vendor, what a card was used for across a year,
 * what is approved but still unpaid. So this exports the FULL payment record,
 * not the seven columns the table has room for.
 *
 * CSV rather than a real .xlsx: Google Sheets imports it directly (File →
 * Import, or just drag it in), Excel opens it, and it needs no library.
 */
const CSV_COLUMNS = [
  ['Request', (r) => r.title],
  ['Description', (r) => r.description],
  ['Category', (r) => catLabel(r)],
  ['Status', (r) => r.status],
  ['Raised by', (r) => r.requested_by_name],
  ['Raised on', (r) => isoDate(r.raised_on)],
  ['Needed by', (r) => isoDate(r.needed_by)],
  ['Approved on', (r) => isoDate(r.approved_on)],
  ['Decided by', (r) => r.decided_by_name],
  ['Decision note', (r) => r.decision_note],
  ['Paid on', (r) => isoDate(r.paid_on)],
  ['Amount', (r) => numOrBlank(r.amount)],
  ['Currency', (r) => r.currency],
  ['Amount in INR', (r) => numOrBlank(r.amount_inr)],
  ['Approved amount', (r) => numOrBlank(r.approved_amount)],
  ['FX rate', (r) => numOrBlank(r.fx_rate)],
  ['FX date', (r) => isoDate(r.fx_date)],
  ['Payment method', (r) => r.payment_method],
  ['Paid by', (r) => r.paid_by_name],
  ['Card', (r) => r.card_label],
  ['Card last 4', (r) => r.card_last4],
  ['UPI ID', (r) => r.upi_id],
  ['UPI reference', (r) => r.upi_reference],
  ['Invoice no', (r) => r.invoice_no],
  ['Invoice label', (r) => r.invoice_label],
  ['Invoice link', (r) => r.invoice_url],
  ['Linked asset', (r) => r.linked_asset_name],
];

/* Dates go out as YYYY-MM-DD, not the screen's "26 Aug 26".
   A spreadsheet can sort and filter the first and cannot the second. */
const isoDate = (v) => (v ? String(v).slice(0, 10) : '');

/* Numbers unformatted, so a column can actually be summed. No ₹, no commas —
   those turn a number into text the moment it lands in a cell. */
const numOrBlank = (v) => (v === null || v === undefined || v === '' ? '' : String(v));

function toCsv(rows) {
  const esc = (v) => {
    const s = String(v ?? '');
    // A field containing a comma, a quote or a newline must be quoted, and an
    // inner quote doubled — otherwise one description with a comma in it
    // silently shifts every later column on that row.
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const head = CSV_COLUMNS.map(([label]) => esc(label)).join(',');
  const body = rows.map((r) => CSV_COLUMNS.map(([, get]) => esc(get(r))).join(','));
  return [head, ...body].join('\r\n');
}

function downloadRequestsCsv(rows, { filtered }) {
  // The BOM matters: without it Excel reads UTF-8 as its own local codepage and
  // a name with an accent, or a ₹, arrives mangled. Sheets ignores it.
  const blob = new Blob(['﻿' + toCsv(rows)], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  const stamp = new Date().toISOString().slice(0, 10);
  a.download = `tiesverse-finance-${filtered ? 'filtered-' : ''}${stamp}.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  // Freeing it immediately can cancel the download in some browsers.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* The same record, living in a Google Sheet.
 *
 * A download answers a question once. A sheet stays answerable — it opens on a
 * phone, it can be shared with whoever is doing the books, and it can be
 * pivoted without anybody exporting anything again. It rewrites itself whenever
 * a payment is recorded, so it does not quietly go stale.
 *
 * Finance only: sending the full payment record — card last four, UPI ids,
 * invoice links — out to a Google account is their call, not advisory's.
 */
function SheetButton({ canDecide, flash }) {
  const [state, setState] = useState(null);   // {configured, connected, url}
  const [busy, setBusy] = useState('');
  const [asking, setAsking] = useState(false);
  const [email, setEmail] = useState('');

  useEffect(() => {
    if (!canDecide) return;
    let alive = true;
    getFinanceSheet()
      .then((r) => { if (alive && r && !r.error) setState(r); })
      .catch(() => {});
    return () => { alive = false; };
  }, [canDecide]);

  if (!canDecide || !state) return null;
  // Nothing to offer if the server has no Google credentials at all — better a
  // missing button than one that always fails.
  if (!state.configured) return null;

  const connect = async () => {
    setBusy('connect');
    const res = await connectFinanceSheet(email.trim() ? { share_with: email.trim() } : {});
    setBusy('');
    if (res?.error) { flash('error', res.error); return; }
    setState({ ...state, connected: true, url: res.url });
    setAsking(false);
    flash('ok', `Sheet created with ${res.rows} rows.`);
    window.open(res.url, '_blank', 'noopener');
  };

  const resync = async () => {
    setBusy('sync');
    const res = await syncFinanceSheet();
    setBusy('');
    if (res?.error) { flash('error', res.error); return; }
    flash('ok', `Sheet updated — ${res.rows} rows.`);
  };

  const disconnect = async () => {
    if (!window.confirm('Stop updating this sheet?\n\nThe spreadsheet itself is not deleted — it just stops receiving new data.')) return;
    setBusy('off');
    const res = await disconnectFinanceSheet();
    setBusy('');
    if (res?.error) { flash('error', res.error); return; }
    setState({ ...state, connected: false, url: '' });
    flash('ok', 'Disconnected. The sheet is still in your Drive.');
  };

  if (state.connected) {
    return (
      <>
        <a href={state.url} target="_blank" rel="noreferrer"
           style={{ ...btn, textDecoration: 'none' }}
           title="Open the connected Google Sheet">
          <ExternalLink size={14} /> Google Sheet
        </a>
        <button style={btn} onClick={resync} disabled={busy === 'sync'}
          title="Rewrite the sheet with the current data">
          {busy === 'sync' ? <Loader2 size={14} className="fin-spin" /> : <RefreshCw size={14} />}
          {busy === 'sync' ? 'Updating…' : 'Update sheet'}
        </button>
        <button style={{ ...btn, color: 'var(--text-muted)' }} onClick={disconnect}
          disabled={busy === 'off'} title="Stop updating this sheet">
          <X size={14} />
        </button>
      </>
    );
  }

  if (asking) {
    return (
      <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
        <input style={{ ...input, width: 210 }} value={email} type="email"
          placeholder="Share with (email, optional)"
          onChange={(e) => setEmail(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') connect(); }} />
        <button style={{ ...btn, background: 'var(--primary)', color: '#fff', border: 'none' }}
          onClick={connect} disabled={busy === 'connect'}>
          {busy === 'connect' ? <Loader2 size={14} className="fin-spin" /> : <Check size={14} />}
          {busy === 'connect' ? 'Creating…' : 'Create sheet'}
        </button>
        <button style={btn} onClick={() => setAsking(false)} disabled={busy === 'connect'}>Cancel</button>
      </div>
    );
  }

  return (
    <button style={btn} onClick={() => setAsking(true)}
      title="Create a Google Sheet that stays up to date">
      <ExternalLink size={14} /> Connect Google Sheet
    </button>
  );
}

function Pill({ text, color }) {
  const c = color || STATUS_COLOR[text] || '#7c7267';
  return (
    <span style={{
      fontSize: 11, fontWeight: 800, padding: '3px 9px', borderRadius: 20,
      whiteSpace: 'nowrap', color: c,
      background: `color-mix(in srgb, ${c} 13%, transparent)`,
    }}>{String(text).replace(/_/g, ' ')}</span>
  );
}

/* ── filtering by date ──────────────────────────────────────────────────────
   A purchase carries three dates — when it was raised, approved and paid — so
   a filter has to say which one it means, or the answer is ambiguous. Paid is
   the default: "what went out in August" is the question actually asked of a
   finance page.

   Months are offered as whole months because that is how spending is reviewed
   and reported, with an exact from/to underneath for the times it isn't. */
const DATE_FIELDS = [
  ['paid_on', 'Paid'],
  ['raised_on', 'Raised'],
  ['approved_on', 'Approved'],
];
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
  'August', 'September', 'October', 'November', 'December'];

/* A row's date as YYYY-MM-DD, or '' when it has none. Comparing the stored
   string directly avoids new Date() shifting a date across a day boundary in
   the browser's timezone — a payment on the 1st must not read as the 31st. */
const dateKey = (row, field) => String(row?.[field] || '').slice(0, 10);

/** Rows whose chosen date falls in the window. Rows with no such date are
 *  excluded whenever a window is set: a request never paid is not an answer to
 *  "what was paid in August". */
function filterByDate(rows, { field, from, to }) {
  if (!from && !to) return rows || [];
  return (rows || []).filter((r) => {
    const d = dateKey(r, field);
    if (!d) return false;
    if (from && d < from) return false;
    if (to && d > to) return false;
    return true;
  });
}

/** Last day of a month, so a range covers it whole. */
const monthEnd = (year, month) => new Date(Date.UTC(year, month + 1, 0))
  .toISOString().slice(0, 10);

function DateFilter({ value, onChange, years }) {
  const { field, from, to } = value;
  const set = (patch) => onChange({ ...value, ...patch });
  const active = Boolean(from || to);

  /* Which month is currently selected, if the range happens to be exactly one
     whole month. Keeps the dropdowns in step with a range typed by hand. */
  const y = from ? Number(from.slice(0, 4)) : null;
  const m = from ? Number(from.slice(5, 7)) - 1 : null;
  const isWholeMonth = Boolean(
    from && to && y && to === monthEnd(y, m)
    && from === `${from.slice(0, 4)}-${from.slice(5, 7)}-01`,
  );

  const pickMonth = (year, month) => {
    if (year === '' || month === '') return;
    const yy = Number(year);
    const mm = Number(month);
    set({ from: `${yy}-${String(mm + 1).padStart(2, '0')}-01`, to: monthEnd(yy, mm) });
  };

  return (
    <div style={{ display: 'flex', gap: 7, alignItems: 'center', flexWrap: 'wrap' }}>
      <select
        style={{ ...input, width: 'auto', padding: '8px 9px', fontWeight: 700 }}
        value={field} onChange={(e) => set({ field: e.target.value })}
        title="Which date to filter on"
      >
        {DATE_FIELDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
      </select>

      <select
        style={{ ...input, width: 'auto', padding: '8px 9px' }}
        value={isWholeMonth ? m : ''}
        onChange={(e) => pickMonth(isWholeMonth ? y : (years[0] || new Date().getFullYear()), e.target.value)}
      >
        <option value="">Any month</option>
        {MONTHS.map((name, i) => <option key={name} value={i}>{name}</option>)}
      </select>

      <select
        style={{ ...input, width: 'auto', padding: '8px 9px' }}
        value={isWholeMonth ? y : (y || '')}
        onChange={(e) => {
          const yy = e.target.value;
          if (!yy) { set({ from: '', to: '' }); return; }
          // A year on its own means the whole year; with a month, that month.
          if (isWholeMonth) pickMonth(yy, m);
          else set({ from: `${yy}-01-01`, to: `${yy}-12-31` });
        }}
      >
        <option value="">Any year</option>
        {years.map((yr) => <option key={yr} value={yr}>{yr}</option>)}
      </select>

      <input type="date" style={{ ...input, width: 'auto', padding: '8px 9px' }}
        value={from} max={to || undefined} title="From"
        onChange={(e) => set({ from: e.target.value })} />
      <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>to</span>
      <input type="date" style={{ ...input, width: 'auto', padding: '8px 9px' }}
        value={to} min={from || undefined} title="To"
        onChange={(e) => set({ to: e.target.value })} />

      {active && (
        <button style={{ ...btn, padding: '7px 10px' }} onClick={() => set({ from: '', to: '' })}
          title="Clear the date filter">
          <X size={13} /> Clear
        </button>
      )}
    </div>
  );
}

function Stat({ label: l, value, sub, accent }) {
  return (
    <div style={{ ...card, padding: 16, flex: 1, minWidth: 175 }}>
      <div style={{ fontSize: 11, fontWeight: 800, textTransform: 'uppercase',
                    letterSpacing: '.05em', color: 'var(--text-muted)', marginBottom: 7 }}>{l}</div>
      <div style={{ fontSize: 24, fontWeight: 900, fontFamily: "'Google Sans', sans-serif",
                    color: accent || 'var(--text-main)' }}>{value}</div>
      {sub && <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 3 }}>{sub}</div>}
    </div>
  );
}

export default function FinancePage() {
  const [tab, setTab] = useState('requests');
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState(null);
  const [modal, setModal] = useState(null);   // {kind, row}
  const [search, setSearch] = useState('');
  /* Which date, and the window on it. Paid by default: "what went out last
     month" is the question a finance page is usually opened to answer. */
  const [dateRange, setDateRange] = useState({ field: 'paid_on', from: '', to: '' });

  const flash = (type, text) => { setMsg({ type, text }); setTimeout(() => setMsg(null), 4500); };

  const load = useCallback(async () => {
    setLoading(true);
    const res = await getFinanceBoard();
    if (res && !res.error) setData(res);
    else flash('error', res?.error || 'Could not load Finance.');
    setLoading(false);
  }, []);
  useEffect(() => { load(); }, [load]);

  const canRaise = data?.can_raise;
  const canDecide = data?.can_decide;
  const choices = data?.choices || {};
  const summary = data?.summary || {};

  /* Text first, then the date window. Both narrow the same list, so searching
     within a month works the way anyone would expect it to. */
  const filtered = (rows, keys, dateable = true) => {
    const q = search.trim().toLowerCase();
    let out = rows || [];
    if (q) out = out.filter((r) => keys.some((k) => String(r[k] || '').toLowerCase().includes(q)));
    if (dateable) out = filterByDate(out, dateRange);
    return out;
  };

  /* The years actually present in the data, newest first — so the dropdown
     offers what exists rather than an arbitrary span of years. */
  const years = useMemo(() => {
    const seen = new Set();
    for (const r of data?.requests || []) {
      for (const [f] of DATE_FIELDS) {
        const d = dateKey(r, f);
        if (d) seen.add(Number(d.slice(0, 4)));
      }
    }
    if (summary.year) seen.add(Number(summary.year));
    seen.add(new Date().getFullYear());
    return [...seen].sort((a, b) => b - a);
  }, [data, summary.year]);

  const act = async (fn, okMsg) => {
    const res = await fn();
    if (res && !res.error) { flash('ok', okMsg); load(); return true; }
    flash('error', res?.error || 'That did not work.');
    return false;
  };

  const tabs = [
    ['requests', 'Requests', ReceiptText, (data?.requests || []).filter((r) => r.status === 'pending').length],
    ['subscriptions', 'Subscriptions', Repeat, (data?.subscriptions || []).length],
    ['spend', 'Spend', TrendingUp, 0],
    // Only the people who can actually change these see the tabs at all.
    ...(canDecide ? [['categories', 'Categories', Tags, 0]] : []),
    ...(data?.is_superadmin ? [['team', 'Finance team', Users, 0]] : []),
  ];

  return (
    <div style={wrap}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 6, flexWrap: 'wrap' }}>
        <Wallet size={22} style={{ color: 'var(--primary)' }} />
        <div>
          <div style={{ fontSize: 20, fontWeight: 900, color: 'var(--text-main)' }}>Finance</div>
          <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
            Spending, subscriptions and approvals — visible to advisory and finance only
          </div>
        </div>
        <div style={{ flex: 1 }} />
        <button style={btn} onClick={load} disabled={loading}>
          <RefreshCw size={14} className={loading ? 'fin-spin' : ''} />
        </button>
        {canRaise && (
          <button style={btnPrimary} onClick={() => setModal({ kind: 'request' })}>
            <Plus size={15} /> Raise request
          </button>
        )}
      </div>

      <div style={{ display: 'flex', gap: 10, margin: '16px 0', flexWrap: 'wrap' }}>
        <Stat label="Paid this year" value={inr(summary.paid_inr)} accent="#067a50"
          sub={`${summary.year || ''}`} />
        <Stat label="Approved, unpaid" value={inr(summary.approved_pending_payment_inr)} accent="#2563eb" />
        <Stat label="Subscriptions / yr" value={inr(summary.subscriptions_yearly_inr)} accent="#7c3aed" />
        <Stat label="Awaiting decision" value={summary.pending_count ?? 0} accent="#b45309"
          sub={summary.unpriced_rows ? `${summary.unpriced_rows} without a rate` : ''} />
      </div>

      {msg && (
        <div style={{
          padding: '9px 13px', borderRadius: 8, marginBottom: 14, fontSize: 13, fontWeight: 600,
          background: msg.type === 'error' ? 'rgba(185,28,28,.1)' : 'rgba(6,122,80,.1)',
          color: msg.type === 'error' ? '#b91c1c' : '#067a50',
        }}>{msg.text}</div>
      )}

      <div style={{ display: 'flex', gap: 8, marginBottom: 14, alignItems: 'center', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', gap: 3, background: 'var(--surface-container-low)',
                      padding: 3, borderRadius: 9 }}>
          {tabs.map(([k, l, I, n]) => (
            <button key={k} onClick={() => setTab(k)} style={{
              display: 'inline-flex', alignItems: 'center', gap: 6, padding: '7px 13px',
              borderRadius: 7, border: 'none', cursor: 'pointer', fontSize: 12.5, fontWeight: 700,
              background: tab === k ? 'var(--surface-container-lowest)' : 'transparent',
              color: tab === k ? 'var(--text-main)' : 'var(--text-muted)',
            }}>
              <I size={14} /> {l}
              {n > 0 && <span style={{ fontSize: 10.5, fontWeight: 800, padding: '1px 6px',
                borderRadius: 20, background: 'var(--primary)', color: '#fff' }}>{n}</span>}
            </button>
          ))}
        </div>
        {!['spend', 'categories', 'team'].includes(tab) && (
          <div style={{ position: 'relative', flex: 1, minWidth: 190, maxWidth: 300 }}>
            <Search size={14} style={{ position: 'absolute', left: 10, top: 10, color: 'var(--text-muted)' }} />
            <input style={{ ...input, paddingLeft: 31 }} value={search} placeholder="Search…"
              onChange={(e) => setSearch(e.target.value)} />
          </div>
        )}
        <div style={{ flex: 1 }} />
        {tab === 'subscriptions' && canRaise && (
          <button style={btn} onClick={() => setModal({ kind: 'subscription' })}><Plus size={14} /> Add subscription</button>
        )}
      </div>

      {tab === 'requests' && (
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap',
                      marginBottom: 12 }}>
          <DateFilter value={dateRange} onChange={setDateRange} years={years} />
          {(dateRange.from || dateRange.to) && (
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              {filtered(data?.requests, ['title', 'description']).length} of {(data?.requests || []).length}
            </span>
          )}
          <div style={{ flex: 1 }} />
          <SheetButton canDecide={canDecide} flash={flash} />
          {/* Exports what is on screen, filters and all — so "the September
              card spend" is a filter away rather than a spreadsheet to prune
              afterwards. The label says which, so nobody sends the finance
              team a filtered file thinking it was everything. */}
          {(() => {
            const rows = filtered(data?.requests, ['title', 'description']);
            const isFiltered = Boolean(dateRange.from || dateRange.to || search.trim());
            return (
              <button
                style={{ ...btn, opacity: rows.length ? 1 : 0.5,
                         cursor: rows.length ? 'pointer' : 'not-allowed' }}
                disabled={!rows.length}
                title={rows.length
                  ? 'Download as CSV — opens in Google Sheets or Excel'
                  : 'Nothing to download'}
                onClick={() => downloadRequestsCsv(rows, { filtered: isFiltered })}>
                <Download size={14} />
                {isFiltered ? `Download these ${rows.length}` : 'Download all'}
              </button>
            );
          })()}
        </div>
      )}

      {loading && !data ? (
        <div style={{ ...card, padding: 50, textAlign: 'center', color: 'var(--text-muted)' }}>
          <Loader2 size={22} className="fin-spin" /> Loading…
        </div>
      ) : tab === 'requests' ? (
        <RequestTable rows={filtered(data?.requests, ['title', 'description'])}
          canDecide={canDecide} onOpen={(r) => setModal({ kind: 'decide', row: r })}
          filtering={Boolean(dateRange.from || dateRange.to || search.trim())} />
      ) : tab === 'subscriptions' ? (
        <SubTable rows={filtered(data?.subscriptions, ['name', 'vendor'], false)}
          onDelete={(id) => window.confirm('Delete this subscription?')
            && act(() => deleteSubscription(id), 'Subscription deleted.')} />
      ) : tab === 'categories' ? (
        <CategoriesTab rows={data?.custom_categories || []} onChanged={load} flash={flash} />
      ) : tab === 'team' ? (
        <TeamTab flash={flash} onChanged={load} />
      ) : (
        <SpendView summary={summary} />
      )}

      {modal && (
        <Modal
          modal={modal} choices={choices} members={data?.members || []}
          customCategories={data?.custom_categories || []} canManageCategories={canDecide}
          canDecide={canDecide}
          onClose={() => setModal(null)}
          onSaved={(text) => { setModal(null); flash('ok', text); load(); }}
          onError={(e) => flash('error', e)}
        />
      )}

      <style>{`.fin-spin{animation:finspin 1s linear infinite}@keyframes finspin{to{transform:rotate(360deg)}}`}</style>
    </div>
  );
}

/* ── tables ────────────────────────────────────────────────────────────── */
function Empty({ children }) {
  return <div style={{ ...card, padding: 46, textAlign: 'center', color: 'var(--text-muted)' }}>{children}</div>;
}

function RequestTable({ rows, canDecide, onOpen, filtering }) {
  if (!rows.length) {
    return <Empty>{filtering
      ? 'Nothing matches that. Try a wider date range, or clear the filter.'
      : 'No requests yet.'}</Empty>;
  }
  return (
    <div style={{ ...card, overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 950 }}>
        <thead><tr>
          <th style={th}>Request</th><th style={th}>Raised by</th><th style={th}>Raised</th>
          <th style={th}>Approved</th><th style={th}>Paid</th>
          <th style={th}>Amount</th><th style={th}>In ₹</th><th style={th}>Status</th><th style={th} />
        </tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td style={{ ...td, fontWeight: 700, color: 'var(--text-main)', maxWidth: 260 }}>
                {r.title}
                <div style={{ fontSize: 11.5, fontWeight: 400, color: 'var(--text-muted)' }}>{catLabel(r)}</div>
              </td>
              <td style={{ ...td, color: 'var(--text-muted)' }}>{r.requested_by_name || '—'}</td>
              <td style={{ ...td, color: 'var(--text-muted)' }}>{fmtDate(r.raised_on)}</td>
              <td style={{ ...td, color: 'var(--text-muted)' }}>{fmtDate(r.approved_on)}</td>
              <td style={{ ...td, color: 'var(--text-muted)' }}>{fmtDate(r.paid_on)}</td>
              <td style={td}>{r.currency} {Number(r.approved_amount ?? r.amount).toLocaleString('en-IN')}</td>
              <td style={{ ...td, fontWeight: 700 }}>
                {inr(r.amount_inr)}
                {r.fx_missing && (
                  <span title="No exchange rate available — excluded from totals"
                    style={{ marginLeft: 5, color: '#b45309' }}><AlertTriangle size={12} /></span>
                )}
              </td>
              <td style={td}><Pill text={r.status} /></td>
              <td style={td}>
                <button style={{ ...btn, padding: '4px 10px', fontSize: 12 }} onClick={() => onOpen(r)}>
                  {canDecide && r.status === 'pending' ? 'Decide' : 'View'}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SubTable({ rows, onDelete }) {
  if (!rows.length) return <Empty>No subscriptions recorded yet.</Empty>;
  return (
    <div style={{ ...card, overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 900 }}>
        <thead><tr>
          <th style={th}>Subscription</th><th style={th}>Plan</th><th style={th}>Cycle</th>
          <th style={th}>Owner</th><th style={th}>Renews</th>
          <th style={th}>Cost</th><th style={th}>Per year ₹</th><th style={th} />
        </tr></thead>
        <tbody>
          {rows.map((s) => (
            <tr key={s.id}>
              <td style={{ ...td, fontWeight: 700, color: 'var(--text-main)' }}>{s.name}
                {s.vendor && <div style={{ fontSize: 11.5, fontWeight: 400, color: 'var(--text-muted)' }}>{s.vendor}</div>}
              </td>
              <td style={{ ...td, color: 'var(--text-muted)' }}>{s.plan || '—'}</td>
              <td style={td}><Pill text={s.cycle} color="#7c3aed" /></td>
              <td style={{ ...td, color: 'var(--text-muted)' }}>{s.owner_name || '—'}</td>
              <td style={{ ...td, color: 'var(--text-muted)' }}>{fmtDate(s.renews_on)}</td>
              <td style={td}>{s.currency} {Number(s.amount).toLocaleString('en-IN')}</td>
              <td style={{ ...td, fontWeight: 700 }}>{inr(s.yearly_inr)}</td>
              <td style={td}>
                <button style={{ ...btn, padding: 5, color: '#b91c1c' }} onClick={() => onDelete(s.id)}>
                  <Trash2 size={13} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SpendView({ summary }) {
  const months = summary.months || [];
  const peak = Math.max(1, ...months.map((m) => m.paid_inr || 0));
  const NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return (
    <div style={{ ...card, padding: 20 }}>
      <div style={{ fontSize: 14, fontWeight: 800, marginBottom: 4 }}>
        Spend by month · {summary.year}
      </div>
      <div style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 20 }}>
        Paid requests only, converted to ₹ at the rate held when each was approved.
      </div>
      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 8, height: 190 }}>
        {months.map((m) => (
          <div key={m.month} style={{ flex: 1, display: 'flex', flexDirection: 'column',
                                      alignItems: 'center', gap: 6 }}>
            <div style={{ fontSize: 10.5, color: 'var(--text-muted)', fontWeight: 700 }}>
              {m.paid_inr ? inr(m.paid_inr) : ''}
            </div>
            <div title={`${NAMES[m.month - 1]}: ${inr(m.paid_inr)} · ${m.count} item(s)`}
              style={{
                width: '100%', borderRadius: '6px 6px 0 0', minHeight: 3,
                height: `${Math.round((m.paid_inr / peak) * 130)}px`,
                background: m.paid_inr
                  ? 'linear-gradient(180deg, var(--primary), color-mix(in srgb, var(--primary) 55%, transparent))'
                  : 'var(--surface-container-low)',
              }} />
            <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>{NAMES[m.month - 1]}</div>
          </div>
        ))}
      </div>
      <div style={{ display: 'flex', gap: 24, marginTop: 22, paddingTop: 16,
                    borderTop: '1px solid var(--outline-variant)', flexWrap: 'wrap' }}>
        <div><div style={{ ...label, marginBottom: 3 }}>Paid</div>
          <div style={{ fontSize: 18, fontWeight: 900 }}>{inr(summary.paid_inr)}</div></div>
        <div><div style={{ ...label, marginBottom: 3 }}>Subscriptions / year</div>
          <div style={{ fontSize: 18, fontWeight: 900 }}>{inr(summary.subscriptions_yearly_inr)}</div></div>
        <div><div style={{ ...label, marginBottom: 3 }}>Total committed</div>
          <div style={{ fontSize: 18, fontWeight: 900, color: 'var(--primary)' }}>
            {inr(summary.total_committed_inr)}</div></div>
        {summary.unpriced_rows > 0 && (
          <div><div style={{ ...label, marginBottom: 3, color: '#b45309' }}>Excluded</div>
            <div style={{ fontSize: 13, color: '#b45309' }}>
              {summary.unpriced_rows} row(s) had no exchange rate</div></div>
        )}
      </div>
    </div>
  );
}

/* ── modals ────────────────────────────────────────────────────────────── */
function Modal({ modal, choices, members, customCategories, canDecide, canManageCategories, onClose, onSaved, onError }) {
  const { kind, row } = modal;
  const [f, setF] = useState(() => ({
    currency: 'INR', category: 'other', cycle: 'monthly', amount: '', ...(row || {}),
  }));
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const pickable = useMemo(
    () => (customCategories || []).filter((c) => c.is_active || c.id === f.custom_category),
    [customCategories, f.custom_category]);

  const save = async () => {
    setBusy(true);
    let res;
    if (kind === 'request') res = await createFinanceRequest(f);
    else if (kind === 'subscription') res = await createSubscription(f);
    setBusy(false);
    if (res && !res.error) onSaved(kind === 'request' ? 'Request raised.' : 'Saved.');
    else onError(res?.error || 'Could not save.');
  };

  const decide = async (fn, text) => {
    setBusy(true);
    const res = await fn();
    setBusy(false);
    if (res && !res.error) onSaved(text);
    else onError(res?.error || 'That did not work.');
  };

  const title = { request: 'Raise a purchase request',
                  subscription: 'Add a subscription', decide: row?.title }[kind];

  return (
    <div style={{ position: 'fixed', inset: 0, background: 'rgba(20,12,0,.4)', zIndex: 200,
                  display: 'grid', placeItems: 'center', padding: 20 }}
      onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div style={{ ...card, width: '100%', maxWidth: 560, maxHeight: '90vh',
                    overflowY: 'auto', padding: 22 }}
        onMouseDown={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', marginBottom: 18 }}>
          <div style={{ fontSize: 17, fontWeight: 800 }}>{title}</div>
          <div style={{ flex: 1 }} />
          <button style={{ ...btn, padding: 6 }} onClick={onClose} disabled={busy}><X size={15} /></button>
        </div>

        {kind === 'decide' ? (
          <DecidePanel row={row} canDecide={canDecide} busy={busy} decide={decide} />
        ) : (
          <>
            <div style={{ marginBottom: 13 }}>
              <label style={label}>{kind === 'request' ? 'What is needed' : 'Name'}</label>
              <input style={input} value={f.title || f.name || ''} autoFocus
                onChange={(e) => setF({ ...f, [kind === 'request' ? 'title' : 'name']: e.target.value })} />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 13 }}>
              <div>
                <label style={label}>Amount</label>
                <input style={input} type="number" min="0" step="0.01" value={f.amount}
                  onChange={set('amount')} placeholder="0" />
              </div>
              <div>
                <label style={label}>Currency</label>
                <select style={input} value={f.currency} onChange={set('currency')}>
                  {(choices.currencies || []).map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                </select>
              </div>
            </div>
            {f.currency !== 'INR' && (
              <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: -6, marginBottom: 13 }}>
                Converted to ₹ at approval, using that day's rate — the figure is then fixed.
              </div>
            )}

            {kind !== 'subscription' && (
              <div style={{ marginBottom: 13 }}>
                <label style={label}>Category</label>
                {/* Only the categories Finance has defined. The old built-in
                    list was equipment language — Laptop, Monitor, Camera — which
                    stopped making sense once assets left this page. Everything
                    stores as 'other' plus either a category or a note, so no
                    existing row needed rewriting. */}
                <select style={input} value={f.custom_category ? `c${f.custom_category}` : ''}
                  onChange={(e) => {
                    const v = e.target.value;
                    setF({
                      ...f, category: 'other',
                      custom_category: v ? Number(v.slice(1)) : null,
                      // Switching to a real category clears the free text, so a
                      // stale note cannot linger behind the chosen name.
                      category_other: v ? '' : (f.category_other || ''),
                    });
                  }}>
                  <option value="">— something else —</option>
                  {/* A switched-off category still has to appear if this row
                      already uses it, or editing would silently drop it. */}
                  {pickable.map((c) => <option key={c.id} value={`c${c.id}`}>{c.name}</option>)}
                </select>
                {!f.custom_category && (
                  <div style={{ marginTop: 8 }}>
                    <input style={input} value={f.category_other || ''}
                      onChange={set('category_other')}
                      placeholder="What is it? e.g. Printer ink, Domain renewal, Event banner" />
                    <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 4 }}>
                      {canManageCategories
                        ? 'Required — or add it under Categories to reuse it later.'
                        : 'Required — so the ledger still makes sense months from now.'}
                    </div>
                  </div>
                )}
              </div>
            )}

            {kind === 'request' && (
              <div style={{ marginBottom: 13 }}>
                <label style={label}>Date raised</label>
                <input style={input} type="date" max={new Date().toISOString().slice(0, 10)}
                  value={f.raised_on || new Date().toISOString().slice(0, 10)}
                  onChange={set('raised_on')} />
                <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 4 }}>
                  Back-date it if the spend already happened — a foreign amount is then
                  converted at that day's rate, not today's.
                </div>
              </div>
            )}

            {kind === 'subscription' && (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 13 }}>
                <div>
                  <label style={label}>Billing cycle</label>
                  <select style={input} value={f.cycle} onChange={set('cycle')}>
                    {(choices.cycles || []).map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                  </select>
                </div>
                <div>
                  <label style={label}>Renews on</label>
                  <input style={input} type="date" value={f.renews_on || ''} onChange={set('renews_on')} />
                </div>
              </div>
            )}

            {kind === 'request' && (
              <div style={{ marginBottom: 13 }}>
                <label style={label}>Why it is needed</label>
                <textarea style={{ ...input, minHeight: 80, resize: 'vertical' }}
                  value={f.justification || ''} onChange={set('justification')} />
              </div>
            )}

            {kind === 'subscription' && (
              <div style={{ marginBottom: 13 }}>
                <label style={label}>Owner</label>
                <select style={input} value={f.owner || ''}
                  onChange={(e) => setF({ ...f, owner: e.target.value || null })}>
                  <option value="">— nobody —</option>
                  {members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                </select>
              </div>
            )}

            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 18 }}>
              <button style={btn} onClick={onClose} disabled={busy}>Cancel</button>
              <button style={btnPrimary} onClick={save} disabled={busy || !(f.title || f.name) || !f.amount
                  || (kind !== 'subscription' && !f.custom_category && !(f.category_other || '').trim())}>
                {busy ? <><Loader2 size={14} className="fin-spin" /> Saving…</> : 'Save'}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/* The invoice and payment fields, shared by "Mark paid" and the later edit.
   One component on purpose: two copies of the same form is how the two slowly
   stop agreeing about what a card field means.

   Everything here is optional. A payment gets recorded the moment it happens,
   and the details nobody has yet are filled in afterwards. */
function PaymentFields({ f, set, busy, onUpload, uploading }) {
  return (
    <>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 13 }}>
        <div><label style={label}>Invoice number</label>
          <input style={input} value={f.invoice_no} disabled={busy}
            onChange={(e) => set('invoice_no', e.target.value)} /></div>
        <div><label style={label}>Paid on</label>
          <input style={input} type="date" value={f.paid_on} disabled={busy}
            onChange={(e) => set('paid_on', e.target.value)} /></div>
      </div>

      {/* Upload straight into the Tiesverse Drive, or paste a link that is
          already there. Uploading fills the link in, so the two are the same
          field in the end — one is just less work. */}
      <div style={{ marginBottom: 13 }}>
        <label style={label}>Invoice</label>
        {onUpload && (
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 8, flexWrap: 'wrap' }}>
            <label style={{ ...btn, cursor: uploading ? 'default' : 'pointer', opacity: uploading ? 0.6 : 1 }}>
              {uploading
                ? <><Loader2 size={14} className="fin-spin" /> Uploading…</>
                : <><Upload size={14} /> Upload to Drive</>}
              <input
                type="file" hidden disabled={busy || uploading}
                accept="application/pdf,image/jpeg,image/png,image/webp,image/heic"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = '';       // same file twice in a row still fires
                  if (file) onUpload(file);
                }}
              />
            </label>
            {f.invoice_drive_id
              ? <span style={{ fontSize: 12.5, color: '#067a50', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  <Check size={13} /> In Drive
                </span>
              : <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                  PDF or photo, up to 15MB
                </span>}
          </div>
        )}
        <input style={input} type="url" value={f.invoice_url} disabled={busy || uploading}
          placeholder="…or paste a Drive link"
          onChange={(e) => set('invoice_url', e.target.value)} />
      </div>

      <div style={{ marginBottom: 13 }}>
        <label style={label}>What the link is</label>
        <input style={input} value={f.invoice_label} disabled={busy}
          placeholder="e.g. Canva annual invoice"
          onChange={(e) => set('invoice_label', e.target.value)} />
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 13 }}>
        <div><label style={label}>Paid by</label>
          <select style={input} value={f.payment_method} disabled={busy}
            onChange={(e) => set('payment_method', e.target.value)}>
            <option value="">Not stated</option>
            <option value="upi">UPI</option>
            <option value="card">Card</option>
            <option value="bank">Bank transfer</option>
            <option value="cash">Cash</option>
            <option value="other">Other</option>
          </select></div>
        <div><label style={label}>Who paid</label>
          <input style={input} value={f.paid_by_name} disabled={busy}
            placeholder="Name of the person"
            onChange={(e) => set('paid_by_name', e.target.value)} /></div>
      </div>

      {/* Card and UPI boxes appear only for the method chosen: asking for a
          card number on a cash payment is noise. */}
      {f.payment_method === 'card' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 13 }}>
          <div><label style={label}>Card, last 4 digits</label>
            <input style={input} value={f.card_last4} disabled={busy}
              inputMode="numeric" maxLength={4} placeholder="4242"
              onChange={(e) => set('card_last4', e.target.value.replace(/\D/g, '').slice(0, 4))} />
            <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 4 }}>
              Only the last four. Never the full number.
            </div></div>
          <div><label style={label}>Which card</label>
            <input style={input} value={f.card_label} disabled={busy}
              placeholder="e.g. HDFC corporate"
              onChange={(e) => set('card_label', e.target.value)} /></div>
        </div>
      )}

      {f.payment_method === 'upi' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 13 }}>
          <div><label style={label}>UPI id</label>
            <input style={input} value={f.upi_id} disabled={busy}
              autoCapitalize="none" spellCheck="false" placeholder="name@bank"
              onChange={(e) => set('upi_id', e.target.value)} /></div>
          <div><label style={label}>Transaction reference</label>
            <input style={input} value={f.upi_reference} disabled={busy}
              onChange={(e) => set('upi_reference', e.target.value)} /></div>
        </div>
      )}
    </>
  );
}

/** Blank form values, or the ones already recorded on a row. */
const paymentValues = (row) => ({
  invoice_no: row?.invoice_no || '',
  invoice_url: row?.invoice_url || '',
  invoice_label: row?.invoice_label || '',
  invoice_drive_id: row?.invoice_drive_id || '',
  paid_on: (row?.paid_on || '').slice(0, 10),
  payment_method: row?.payment_method || '',
  paid_by_name: row?.paid_by_name || '',
  card_last4: row?.card_last4 || '',
  card_label: row?.card_label || '',
  upi_id: row?.upi_id || '',
  upi_reference: row?.upi_reference || '',
});

/* What was recorded, in plain words, for a request already paid. */
function PaymentSummary({ row }) {
  const METHODS = {
    upi: 'UPI', card: 'Card', bank: 'Bank transfer', cash: 'Cash', other: 'Other',
  };
  const bits = [];
  if (row.payment_method) bits.push(METHODS[row.payment_method] || row.payment_method);
  if (row.paid_by_name) bits.push(`by ${row.paid_by_name}`);
  if (row.payment_method === 'card' && row.card_last4) {
    bits.push(`•••• ${row.card_last4}${row.card_label ? ` (${row.card_label})` : ''}`);
  }
  if (row.payment_method === 'upi' && row.upi_id) bits.push(row.upi_id);

  return (
    <div style={{ ...card, padding: 12, marginBottom: 16, background: 'var(--surface-container-low)' }}>
      <div style={{ ...label, marginBottom: 4 }}>Payment</div>
      <div style={{ fontSize: 13, lineHeight: 1.7 }}>
        <div>{bits.length ? bits.join(' · ') : <span style={{ color: 'var(--text-muted)' }}>Method not stated</span>}</div>
        {row.upi_reference && (
          <div style={{ color: 'var(--text-muted)' }}>Ref {row.upi_reference}</div>
        )}
        {row.invoice_url || row.invoice_drive_id ? (
          <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
            {/* Uploaded files are shown by the server, which fetches them with
                the organisation's own credentials — the invoice is never shared
                publicly in Drive. A pasted link just opens where it points. */}
            {row.invoice_drive_id && (
              <button
                style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer',
                         color: '#2563eb', fontSize: 13, fontWeight: 700,
                         display: 'inline-flex', alignItems: 'center', gap: 4 }}
                onClick={async () => {
                  // The endpoint needs the JWT in a header, so the file is
                  // fetched and opened from a blob rather than linked to.
                  const url = await fetchFinanceInvoiceUrl(row.id);
                  if (url) window.open(url, '_blank', 'noopener');
                }}>
                <Eye size={13} /> View invoice
              </button>
            )}
            {row.invoice_url && (
              <a href={row.invoice_url} target="_blank" rel="noreferrer"
                style={{ color: 'var(--text-muted)', textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <ExternalLink size={12} /> {row.invoice_label || 'Open in Drive'}
              </a>
            )}
          </div>
        ) : <div style={{ color: 'var(--text-muted)' }}>No invoice yet</div>}
      </div>
    </div>
  );
}

function DecidePanel({ row, canDecide, busy, decide }) {
  const [amount, setAmount] = useState(row.amount);
  const [note, setNote] = useState('');
  const [pay, setPay] = useState(() => paymentValues(row));
  const [editingPayment, setEditingPayment] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const setPayField = (k, v) => setPay((s) => ({ ...s, [k]: v }));

  /* Send the file to Drive and take the link it comes back with.
     The request must already exist for the file to be attached to it, which is
     true here — this panel only ever opens on a saved row. */
  const upload = async (file) => {
    setUploading(true);
    setUploadError('');
    try {
      const saved = await uploadFinanceInvoice(row.id, file);
      setPay((s) => ({
        ...s,
        invoice_url: saved.invoice_url || s.invoice_url,
        invoice_drive_id: saved.invoice_drive_id || '',
        invoice_label: s.invoice_label || saved.invoice_label || '',
      }));
    } catch (e) {
      setUploadError(e?.message || 'The upload did not finish.');
    } finally {
      setUploading(false);
    }
  };

  return (
    <>
      <div style={{ fontSize: 13, color: 'var(--text-muted)', lineHeight: 1.7, marginBottom: 16 }}>
        <div>Raised by <b style={{ color: 'var(--text-main)' }}>{row.requested_by_name || '—'}</b> on {fmtDate(row.raised_on)}</div>
        <div>Asking <b style={{ color: 'var(--text-main)' }}>{row.currency} {Number(row.amount).toLocaleString('en-IN')}</b></div>
        {row.approved_on && <div>Approved {fmtDate(row.approved_on)} · {inr(row.amount_inr)}</div>}
        {row.paid_on && <div>Paid {fmtDate(row.paid_on)} {row.invoice_no && `· ${row.invoice_no}`}</div>}
        <div style={{ marginTop: 6 }}><Pill text={row.status} /></div>
      </div>

      {row.justification && (
        <div style={{ ...card, padding: 12, marginBottom: 16, background: 'var(--surface-container-low)' }}>
          <div style={{ ...label, marginBottom: 4 }}>Justification</div>
          <div style={{ fontSize: 13 }}>{row.justification}</div>
        </div>
      )}

      {canDecide && row.status === 'pending' && (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 13 }}>
            <div><label style={label}>Approve amount ({row.currency})</label>
              <input style={input} type="number" value={amount} onChange={(e) => setAmount(e.target.value)} /></div>
          </div>
          <div style={{ marginBottom: 13 }}>
            <label style={label}>Note</label>
            <input style={input} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <button style={{ ...btn, color: '#b91c1c' }} disabled={busy}
              onClick={() => decide(() => rejectFinanceRequest(row.id, { note }), 'Request rejected.')}>
              <Ban size={14} /> Reject
            </button>
            <button style={btnPrimary} disabled={busy}
              onClick={() => decide(() => approveFinanceRequest(row.id, { approved_amount: amount, note }), 'Approved.')}>
              <Check size={14} /> Approve
            </button>
          </div>
        </>
      )}

      {canDecide && ['approved', 'purchased'].includes(row.status) && (
        <>
          <PaymentFields f={pay} set={setPayField} busy={busy} onUpload={upload} uploading={uploading} />
          {uploadError && <div style={uploadWarn}>{uploadError}</div>}
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <button style={btnPrimary} disabled={busy || uploading}
              onClick={() => decide(() => payFinanceRequest(row.id, pay), 'Marked paid.')}>
              <IndianRupee size={14} /> Mark paid
            </button>
          </div>
        </>
      )}

      {/* Already paid: show what was recorded, and let Finance correct it.
          Details arrive late, so a record that cannot be completed afterwards
          simply stays wrong. Every change is written to the audit log. */}
      {row.status === 'paid' && !editingPayment && (
        <>
          <PaymentSummary row={row} />
          {canDecide && (
            <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
              <button style={btn} disabled={busy}
                onClick={() => { setPay(paymentValues(row)); setEditingPayment(true); }}>
                <Pencil size={14} /> Edit payment details
              </button>
            </div>
          )}
        </>
      )}

      {row.status === 'paid' && canDecide && editingPayment && (
        <>
          <PaymentFields f={pay} set={setPayField} busy={busy} onUpload={upload} uploading={uploading} />
          {uploadError && <div style={uploadWarn}>{uploadError}</div>}
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <button style={btn} disabled={busy || uploading} onClick={() => setEditingPayment(false)}>Cancel</button>
            <button style={btnPrimary} disabled={busy || uploading}
              onClick={() => {
                setEditingPayment(false);
                decide(() => updateFinancePayment(row.id, pay), 'Payment details saved.');
              }}>
              <Check size={14} /> Save details
            </button>
          </div>
        </>
      )}

      {!canDecide && (
        <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
          Only the Finance department can approve or reject a request.
        </div>
      )}
    </>
  );
}

/* ── Categories ────────────────────────────────────────────────────────────
   The built-in category list cannot cover everything a growing team spends on,
   so Finance defines its own. Deleting one that is already in use is refused by
   the API rather than silently orphaning rows, and the count is shown here so
   nobody is surprised by that. */
function CategoriesTab({ rows, onChanged, flash }) {
  const [name, setName] = useState('');
  const [desc, setDesc] = useState('');
  const [busy, setBusy] = useState(false);

  const add = async () => {
    const n = name.trim();
    if (!n) return;
    setBusy(true);
    const res = await createFinanceCategory({ name: n, description: desc.trim() });
    setBusy(false);
    if (res && !res.error) { setName(''); setDesc(''); flash('ok', `“${n}” added.`); onChanged(); }
    else flash('error', res?.error || 'Could not add that category.');
  };

  const remove = async (c) => {
    if (c.in_use) {
      flash('error', `“${c.name}” is used by ${c.in_use} row${c.in_use === 1 ? '' : 's'} — `
        + 'turn it off instead of deleting it.');
      return;
    }
    if (!window.confirm(`Delete “${c.name}”?`)) return;
    const res = await deleteFinanceCategory(c.id);
    if (res && !res.error) { flash('ok', 'Category deleted.'); onChanged(); }
    else flash('error', res?.error || 'Could not delete that.');
  };

  const toggle = async (c) => {
    const res = await updateFinanceCategory(c.id, { is_active: !c.is_active });
    if (res && !res.error) { flash('ok', c.is_active ? 'Hidden from the picker.' : 'Back in the picker.'); onChanged(); }
    else flash('error', res?.error || 'Could not update that.');
  };

  return (
    <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'flex-start' }}>
      <div style={{ ...card, padding: 16, width: 300, flexShrink: 0 }}>
        <div style={{ fontSize: 13.5, fontWeight: 800, marginBottom: 12, color: 'var(--text-main)' }}>
          New category
        </div>
        <label style={label}>Name</label>
        <input style={{ ...input, marginBottom: 11 }} value={name} placeholder="e.g. Travel"
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && add()} />
        <label style={label}>Description <span style={{ fontWeight: 500, textTransform: 'none' }}>(optional)</span></label>
        <input style={{ ...input, marginBottom: 13 }} value={desc} placeholder="Flights, trains, cabs"
          onChange={(e) => setDesc(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && add()} />
        <button style={{ ...btnPrimary, width: '100%', justifyContent: 'center' }}
          onClick={add} disabled={busy || !name.trim()}>
          {busy ? <Loader2 size={14} className="fin-spin" /> : <Plus size={15} />} Add category
        </button>
        <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 10, lineHeight: 1.5 }}>
          These appear in the category dropdown alongside the built-in ones, for
          requests.
        </div>
      </div>

      <div style={{ ...card, flex: 1, minWidth: 340, overflow: 'hidden' }}>
        {(rows || []).length === 0 ? (
          <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
            No categories of your own yet — the built-in list is all that shows in the picker.
          </div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead><tr>
              <th style={th}>Category</th><th style={th}>Used by</th>
              <th style={th}>In picker</th><th style={th} />
            </tr></thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.id} style={{ opacity: c.is_active ? 1 : 0.55 }}>
                  <td style={td}>
                    <div style={{ fontWeight: 700, color: 'var(--text-main)' }}>{c.name}</div>
                    {c.description && (
                      <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>{c.description}</div>
                    )}
                  </td>
                  <td style={{ ...td, color: 'var(--text-muted)' }}>
                    {c.in_use ? `${c.in_use} row${c.in_use === 1 ? '' : 's'}` : '—'}
                  </td>
                  <td style={td}>
                    <button style={{ ...btn, padding: '5px 10px', fontSize: 12 }} onClick={() => toggle(c)}>
                      {c.is_active ? 'Shown' : 'Hidden'}
                    </button>
                  </td>
                  <td style={{ ...td, textAlign: 'right' }}>
                    <button title={c.in_use ? 'In use — cannot delete' : 'Delete'}
                      style={{ ...btn, padding: '5px 8px', color: c.in_use ? 'var(--text-muted)' : '#b91c1c' }}
                      onClick={() => remove(c)}>
                      <Trash2 size={13} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

/* ── Finance team ──────────────────────────────────────────────────────────
   Superadmin only. Finance is a restricted department: it does not appear in
   the HR department dropdown at all, so this screen is the only way in or out
   of it. Adding someone here gives them approval rights and sight of every
   amount, which is why the confirmation is explicit. */
function TeamTab({ flash, onChanged }) {
  const [state, setState] = useState(null);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState('');
  const [busyId, setBusyId] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    const res = await getFinanceTeam();
    if (res && !res.error) setState(res);
    else flash('error', res?.error || 'Could not load the Finance team.');
    setLoading(false);
  }, [flash]);
  useEffect(() => { load(); }, [load]);

  const change = async (m, action) => {
    const msg = action === 'add'
      ? `Give ${m.candidate_name} Finance access?\n\nThey will see every amount in the `
        + 'system and be able to approve and reject spending.'
      : `Remove ${m.candidate_name} from Finance?\n\nThey will immediately lose sight of all amounts.`;
    if (!window.confirm(msg)) return;
    setBusyId(m.id);
    const res = await setFinanceTeam(m.id, action);
    setBusyId(null);
    if (res && !res.error) {
      flash('ok', action === 'add' ? `${m.candidate_name} added to Finance.`
                                   : `${m.candidate_name} removed from Finance.`);
      load(); onChanged();
    } else flash('error', res?.error || 'That did not work.');
  };

  if (loading && !state) {
    return (
      <div style={{ ...card, padding: 50, textAlign: 'center', color: 'var(--text-muted)' }}>
        <Loader2 size={22} className="fin-spin" /> Loading…
      </div>
    );
  }

  const term = q.trim().toLowerCase();
  const candidates = (state?.candidates || []).filter(
    (m) => !term || `${m.candidate_name} ${m.candidate_email} ${m.crew_id || ''}`.toLowerCase().includes(term));

  const Row = ({ m, action }) => (
    <div style={{
      display: 'flex', alignItems: 'center', gap: 10, padding: '10px 13px',
      borderBottom: '1px solid var(--surface-container-low)',
    }}>
      <div style={{
        width: 30, height: 30, borderRadius: '50%', flexShrink: 0,
        background: 'var(--surface-container-low)', display: 'grid', placeItems: 'center',
        fontSize: 12, fontWeight: 800, color: 'var(--text-muted)', overflow: 'hidden',
      }}>
        {m.avatar_url
          ? <img src={m.avatar_url} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
          : (m.candidate_name || '?').charAt(0).toUpperCase()}
      </div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-main)',
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {m.candidate_name}
        </div>
        <div style={{ fontSize: 11.5, color: 'var(--text-muted)',
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {m.crew_id ? `${m.crew_id} · ` : ''}{m.candidate_email}
        </div>
      </div>
      <button style={{ ...btn, padding: '6px 11px', fontSize: 12,
                       ...(action === 'add' ? {} : { color: '#b91c1c' }) }}
        disabled={busyId === m.id} onClick={() => change(m, action)}>
        {busyId === m.id ? <Loader2 size={13} className="fin-spin" />
          : action === 'add' ? <UserPlus size={13} /> : <UserMinus size={13} />}
        {action === 'add' ? 'Add' : 'Remove'}
      </button>
    </div>
  );

  return (
    <div>
      <div style={{
        display: 'flex', gap: 9, alignItems: 'flex-start', padding: '11px 13px', marginBottom: 14,
        borderRadius: 10, background: 'rgba(180,83,9,.08)', color: '#b45309', fontSize: 12.5,
      }}>
        <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
        <div>
          Finance is a hidden department — it does not appear in the HR department list, and
          only you can change who is in it. Members here approve spending and see every amount.
        </div>
      </div>

      <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'flex-start' }}>
        <div style={{ ...card, flex: 1, minWidth: 300, overflow: 'hidden' }}>
          <div style={{ padding: '11px 13px', borderBottom: '1px solid var(--outline-variant)',
                        fontSize: 12.5, fontWeight: 800, color: 'var(--text-main)' }}>
            In Finance ({(state?.members || []).length})
          </div>
          {(state?.members || []).length === 0 ? (
            <div style={{ padding: 34, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
              Nobody yet. Until someone is added, only you can approve spending.
            </div>
          ) : state.members.map((m) => <Row key={m.id} m={m} action="remove" />)}
        </div>

        <div style={{ ...card, flex: 1, minWidth: 300, overflow: 'hidden' }}>
          <div style={{ padding: '9px 13px', borderBottom: '1px solid var(--outline-variant)' }}>
            <div style={{ position: 'relative' }}>
              <Search size={14} style={{ position: 'absolute', left: 10, top: 10, color: 'var(--text-muted)' }} />
              <input style={{ ...input, paddingLeft: 31 }} value={q} placeholder="Search everyone else…"
                onChange={(e) => setQ(e.target.value)} />
            </div>
          </div>
          <div style={{ maxHeight: 420, overflowY: 'auto' }}>
            {candidates.length === 0 ? (
              <div style={{ padding: 34, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
                {term ? 'Nobody matches that.' : 'No other active members.'}
              </div>
            ) : candidates.map((m) => <Row key={m.id} m={m} action="add" />)}
          </div>
        </div>
      </div>
    </div>
  );
}
