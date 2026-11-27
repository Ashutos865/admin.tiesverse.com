import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { CalendarDays, CheckCircle2, Clock, RefreshCw, UserMinus, UserPlus } from 'lucide-react';
import { getTenure, tenureAction } from '../../apiClient';

/* Probation & internship terms. Every new member is on a 15-day probation
   from approval; interns also carry a term. Leads decide for their own team
   (confirm / extend / release), HR and founders for everyone. The nightly job
   mails the lead on day 10 and a week before an internship ends, and the
   founders when nobody decides. */

const fmt = (iso) => {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
};
const daysWord = (n) => (n == null ? '' : n > 0 ? `${n} day${n === 1 ? '' : 's'} left` : n === 0 ? 'ends today' : `${-n} day${n === -1 ? '' : 's'} overdue`);
const TERMS = [['1m', '1 month'], ['3m', '3 months'], ['6m', '6 months'], ['custom', 'Custom (days)']];

export default function TenurePage() {
  const [params] = useSearchParams();
  const highlight = Number(params.get('member') || 0);
  const [data, setData] = useState({ members: [], scope: '', founders: [] });
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(null);
  const [modal, setModal] = useState(null);      // {kind:'release'|'extend', member}
  const [reason, setReason] = useState('');
  const [term, setTerm] = useState('3m');
  const [termDays, setTermDays] = useState('');
  const [filter, setFilter] = useState('open');

  const load = useCallback(async () => {
    setLoading(true);
    const res = await getTenure();
    if (!res?.error) setData({ members: res.members || [], scope: res.scope || '', founders: res.founders || [] });
    setLoading(false);
  }, []);
  useEffect(() => { load(); }, [load]);

  const rows = useMemo(() => {
    const open = (m) => m.probation.status === 'on_probation' || ['active', 'ended_awaiting'].includes(m.internship.status);
    const list = data.members.filter((m) => (filter === 'open' ? open(m) : filter === 'closed' ? !open(m) : true));
    return list.sort((a, b) => (a.id === highlight ? -1 : b.id === highlight ? 1 : 0));
  }, [data.members, filter, highlight]);

  const act = async (member, action, extra = {}) => {
    setBusy(member.id);
    const res = await tenureAction(member.id, { action, ...extra });
    setBusy(null);
    if (res?.error) { alert(res.error); return; }
    setModal(null); setReason(''); setTerm('3m'); setTermDays('');
    setData((d) => ({ ...d, members: d.members.map((m) => (m.id === member.id ? res : m)) }));
  };

  const stat = (label, tone) => <span style={{ ...S.pill, ...(S[tone] || {}) }}>{label}</span>;
  const probationLabel = (p) => (p.status === 'on_probation' ? stat(`On probation · ${daysWord(p.days_left)}`, p.days_left != null && p.days_left <= 0 ? 'bad' : 'warn')
    : p.status === 'confirmed' ? stat('Confirmed', 'ok') : p.status === 'released' ? stat('Released', 'bad') : <span style={S.muted}>—</span>);
  const internLabel = (i) => (i.status === 'active' ? stat(`Internship · ${daysWord(i.days_left)}`, i.days_left != null && i.days_left <= 7 ? 'warn' : 'info')
    : i.status === 'ended_awaiting' ? stat('Term ended · awaiting decision', 'bad') : i.status === 'released' ? stat('Released', 'bad')
    : i.status === 'ended' ? stat('Ended', 'muted') : <span style={S.muted}>—</span>);

  return (
    <div style={S.page}>
      <header style={S.head}>
        <div>
          <h1 style={S.h1}><CalendarDays size={22} /> Probation &amp; Terms</h1>
          <p style={S.sub}>
            Every new member starts a 15-day probation at approval; interns also carry a term. Leads decide for their own team, HR for everyone.
            The lead is mailed on day 10 and a week before an internship ends; when nobody decides, the founders are.
            {data.scope === 'team' && ' You are seeing your own team.'}
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <select style={S.select} value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="open">Needs a decision / running</option>
            <option value="closed">Decided</option>
            <option value="all">All</option>
          </select>
          <button type="button" style={S.btn} onClick={load} disabled={loading}><RefreshCw size={14} /> Refresh</button>
        </div>
      </header>

      <div style={S.tableWrap}>
        {loading ? <p style={S.empty}>Loading…</p> : rows.length === 0 ? (
          <p style={S.empty}>{filter === 'open' ? 'Nobody is on probation or on an internship term right now. New approvals appear here automatically.' : 'Nothing here.'}</p>
        ) : (
          <table style={S.table}>
            <thead><tr><th style={S.th}>Member</th><th style={S.th}>Lead(s)</th><th style={S.th}>Probation</th><th style={S.th}>Internship</th><th style={S.th}>Notices</th><th style={S.th} /></tr></thead>
            <tbody>
              {rows.map((m) => {
                const p = m.probation, i = m.internship;
                const canConfirm = p.status === 'on_probation';
                const canExtend = m.role === 'intern' && ['active', 'ended_awaiting'].includes(i.status);
                const canRelease = m.member_status === 'verified' && (p.status === 'on_probation' || ['active', 'ended_awaiting'].includes(i.status));
                return (
                  <tr key={m.id} style={m.id === highlight ? S.rowHi : undefined}>
                    <td style={S.td}><strong>{m.name}</strong><br /><span style={S.muted}>{m.email}</span><br /><span style={S.muted}>{m.role_offered || m.role}{m.departments.length ? ` · ${m.departments.join(', ')}` : ''} · joined {fmt(m.joining_date)}</span></td>
                    <td style={S.td}>{m.leads.length ? m.leads.map((l) => <div key={l.email}>{l.name}<br /><span style={S.muted}>{l.email}</span></div>) : <span style={S.muted}>No lead — founders are asked</span>}</td>
                    <td style={S.td}>{probationLabel(p)}{p.ends_on && <><br /><span style={S.muted}>ends {fmt(p.ends_on)}</span></>}</td>
                    <td style={S.td}>{internLabel(i)}{i.ends_on && <><br /><span style={S.muted}>ends {fmt(i.ends_on)}</span></>}</td>
                    <td style={S.td}>
                      {p.lead_notified_at && <div style={S.muted}><Clock size={11} /> lead asked {fmt(p.lead_notified_at)} (probation)</div>}
                      {p.escalated_at && <div style={{ ...S.muted, color: '#b91c1c' }}>founders asked {fmt(p.escalated_at)}</div>}
                      {i.lead_notified_at && <div style={S.muted}><Clock size={11} /> lead asked {fmt(i.lead_notified_at)} (internship)</div>}
                      {i.escalated_at && <div style={{ ...S.muted, color: '#b91c1c' }}>founders asked {fmt(i.escalated_at)}</div>}
                    </td>
                    <td style={{ ...S.td, whiteSpace: 'nowrap' }}>
                      {canConfirm && <button type="button" style={{ ...S.btn, ...S.ok }} disabled={busy === m.id} onClick={() => act(m, 'confirm')}><CheckCircle2 size={14} /> Confirm</button>}{' '}
                      {canExtend && <button type="button" style={S.btn} disabled={busy === m.id} onClick={() => setModal({ kind: 'extend', member: m })}><UserPlus size={14} /> Extend</button>}{' '}
                      {canRelease && <button type="button" style={{ ...S.btn, ...S.danger }} disabled={busy === m.id} onClick={() => setModal({ kind: 'release', member: m })}><UserMinus size={14} /> Release</button>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {modal && (
        <div style={S.overlay} onClick={() => setModal(null)}>
          <div style={S.modal} onClick={(e) => e.stopPropagation()}>
            {modal.kind === 'release' ? (
              <>
                <h3 style={S.h3}>Release {modal.member.name}?</h3>
                <p style={S.p}>Their access ends <strong>today</strong>. The record and Crew ID are kept, exactly like the Offboarding page's "Remove a member".</p>
                <label style={S.lbl}>Reason (kept on the offboarding record)
                  <textarea style={S.input} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Did not meet expectations during probation" />
                </label>
                <div style={S.modalActions}>
                  <button type="button" style={S.btn} onClick={() => setModal(null)}>Cancel</button>
                  <button type="button" style={{ ...S.btn, ...S.danger }} disabled={busy === modal.member.id} onClick={() => act(modal.member, 'release', { reason })}>Release today</button>
                </div>
              </>
            ) : (
              <>
                <h3 style={S.h3}>Extend {modal.member.name}'s internship</h3>
                <p style={S.p}>Currently ends {fmt(modal.member.internship.ends_on)}. The extension is added from that date (or from today if it has already ended).</p>
                <label style={S.lbl}>Extend by
                  <select style={S.input} value={term} onChange={(e) => setTerm(e.target.value)}>{TERMS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                </label>
                {term === 'custom' && <label style={S.lbl}>Days<input type="number" min="1" max="730" style={S.input} value={termDays} onChange={(e) => setTermDays(e.target.value)} /></label>}
                <div style={S.modalActions}>
                  <button type="button" style={S.btn} onClick={() => setModal(null)}>Cancel</button>
                  <button type="button" style={{ ...S.btn, ...S.ok }} disabled={busy === modal.member.id || (term === 'custom' && !termDays)} onClick={() => act(modal.member, 'extend', { days: term === 'custom' ? termDays : term })}>Extend</button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

const S = {
  page: { display: 'grid', gap: 16, padding: '4px 0 40px' },
  head: { display: 'flex', justifyContent: 'space-between', gap: 16, alignItems: 'flex-start', flexWrap: 'wrap' },
  h1: { display: 'flex', alignItems: 'center', gap: 8, fontSize: 22, margin: '0 0 6px' },
  sub: { margin: 0, color: 'var(--text-muted, #6b6b80)', fontSize: 13.5, maxWidth: 720, lineHeight: 1.5 },
  select: { padding: '8px 10px', borderRadius: 9, border: '1px solid var(--outline-variant, #d7dbe2)', background: 'var(--surface, #fff)', fontSize: 12.5 },
  btn: { display: 'inline-flex', alignItems: 'center', gap: 6, padding: '7px 11px', borderRadius: 9, border: '1px solid var(--outline-variant, #d7dbe2)', background: 'var(--surface, #fff)', color: 'var(--text-main, #1a1a2e)', fontSize: 12.5, fontWeight: 600, cursor: 'pointer' },
  ok: { background: '#15803d', borderColor: '#15803d', color: '#fff' },
  danger: { background: '#b91c1c', borderColor: '#b91c1c', color: '#fff' },
  tableWrap: { overflowX: 'auto', background: 'var(--surface, #fff)', border: '1px solid var(--outline-variant, #e6e6ef)', borderRadius: 12 },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: 13 },
  th: { textAlign: 'left', fontSize: 11.5, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-muted, #6b6b80)', padding: '10px 12px', borderBottom: '1px solid var(--outline-variant, #e6e6ef)' },
  td: { padding: '10px 12px', borderBottom: '1px solid var(--outline-variant, #f0f0f5)', verticalAlign: 'top' },
  rowHi: { background: 'rgba(254,122,0,.07)' },
  muted: { color: 'var(--text-muted, #8a8aa0)', fontSize: 12 },
  pill: { display: 'inline-block', padding: '2px 8px', borderRadius: 999, fontSize: 11.5, fontWeight: 700, background: '#eef0f4', color: '#4a4a60' },
  warn: { background: 'rgba(217,119,6,.14)', color: '#b45309' },
  bad: { background: 'rgba(220,38,38,.12)', color: '#b91c1c' },
  info: { background: 'rgba(29,78,216,.1)', color: '#1d4ed8' },
  empty: { margin: 0, padding: 18, color: 'var(--text-muted, #6b6b80)', fontSize: 13.5 },
  overlay: { position: 'fixed', inset: 0, background: 'rgba(0,0,0,.35)', display: 'grid', placeItems: 'center', zIndex: 50 },
  modal: { background: 'var(--surface, #fff)', borderRadius: 14, padding: 22, width: 'min(480px, 92vw)', display: 'grid', gap: 12 },
  h3: { margin: 0, fontSize: 17 },
  p: { margin: 0, fontSize: 13.5, color: 'var(--text-muted, #6b6b80)', lineHeight: 1.5 },
  lbl: { display: 'grid', gap: 4, fontSize: 12.5, fontWeight: 600 },
  input: { padding: '8px 10px', borderRadius: 9, border: '1px solid var(--outline-variant, #d7dbe2)', font: 'inherit', fontSize: 13 },
  modalActions: { display: 'flex', justifyContent: 'flex-end', gap: 8 },
};
