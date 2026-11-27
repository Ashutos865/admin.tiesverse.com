import { useCallback, useEffect, useState } from 'react';
import {
  ShieldCheck, RefreshCw, CheckCircle2, AlertTriangle, Loader2, FileCheck2,
} from 'lucide-react';
import {
  getCertificateSlots, setCertificateSlot, checkCertificateSlot,
} from '../../apiClient';

/* Certificate Automation — which design each automated document uses.
 *
 * Every document the system sends by itself is listed here: the offer letter,
 * the internship certificate, both letter-of-recommendation designs, and the
 * webinar default. Before this page, two of them carried their design in a
 * server environment variable — changing one meant a developer and a deploy —
 * and one had no design at all.
 *
 * Super Admin only. A certificate lands in somebody's permanent professional
 * record, so the set of people who decide what it looks like stays small.
 *
 * The Check button is the point of the page. It runs the same preflight a real
 * send runs and says plainly whether a design would render, would print a
 * blank, or carries no certificate number and so could never be verified. A
 * design that fails cannot be saved.
 */

const wrap = { padding: '24px 28px', maxWidth: 1100 };
const card = {
  border: '1px solid var(--outline-variant)', borderRadius: 12,
  background: 'var(--surface-container-lowest)', padding: 18, marginBottom: 14,
};
const btn = {
  display: 'inline-flex', alignItems: 'center', gap: 6, padding: '8px 13px',
  borderRadius: 8, border: '1px solid var(--outline-variant)',
  background: 'var(--surface-container-low)', color: 'var(--text-main)',
  fontSize: 13, fontWeight: 700, cursor: 'pointer',
};
const btnPrimary = { ...btn, background: 'var(--primary)', color: '#fff', border: 'none' };
const label = {
  display: 'block', fontSize: 10.5, fontWeight: 800, textTransform: 'uppercase',
  letterSpacing: '.05em', color: 'var(--text-muted)', marginBottom: 5,
};
const select = {
  width: '100%', padding: '9px 11px', borderRadius: 8, fontSize: 13,
  border: '1px solid var(--outline-variant)',
  background: 'var(--surface-container-lowest)', color: 'var(--text-main)',
};
const noteOk = {
  fontSize: 12.5, color: '#0f7b4f', background: 'rgba(15,123,79,.08)',
  border: '1px solid rgba(15,123,79,.25)', borderRadius: 8,
  padding: '8px 10px', marginTop: 10, lineHeight: 1.5,
};
const noteBad = {
  fontSize: 12.5, color: '#8c1d18', background: 'rgba(179,38,30,.07)',
  border: '1px solid rgba(179,38,30,.25)', borderRadius: 8,
  padding: '8px 10px', marginTop: 10, lineHeight: 1.5,
};

const AREA_LABEL = { hr: 'HR', webinar: 'Webinar portal' };

function Slot({ slot, templates, onSaved, flash }) {
  const [choice, setChoice] = useState(slot.template_id || '');
  const [busy, setBusy] = useState('');
  const [check, setCheck] = useState(null);

  useEffect(() => { setChoice(slot.template_id || ''); }, [slot.template_id]);

  const runCheck = async () => {
    setBusy('check'); setCheck(null);
    const res = await checkCertificateSlot(slot.key, { template_id: choice });
    setBusy('');
    if (res?.error) { flash('error', res.error); return; }
    setCheck(res);
  };

  const save = async () => {
    setBusy('save');
    const name = (templates.find((t) => t.id === choice) || {}).name || '';
    const res = await setCertificateSlot(slot.key, { template_id: choice, template_name: name });
    setBusy('');
    if (res?.error) {
      // The design was refused, with the reason. Nothing was saved.
      setCheck(res.check || { ok: false, note: res.error });
      flash('error', res.error);
      return;
    }
    setCheck(res.check || null);
    flash('ok', res.message || 'Saved.');
    onSaved();
  };

  const dirty = (choice || '') !== (slot.template_id || '');
  const state = check || (slot.last_check_ok === null ? null
    : { ok: slot.last_check_ok, note: slot.last_check_note });

  return (
    <div style={card}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' }}>
        <strong style={{ fontSize: 15 }}>{slot.label}</strong>
        {slot.template_id
          ? <span style={{ fontSize: 11.5, fontWeight: 700, color: '#0f7b4f' }}>in use</span>
          : <span style={{ fontSize: 11.5, fontWeight: 700, color: '#b45309' }}>no design chosen</span>}
      </div>
      <p style={{ fontSize: 12.5, color: 'var(--text-muted)', margin: '4px 0 12px', lineHeight: 1.5 }}>
        {slot.description}
      </p>

      <label style={label}>Certificate design</label>
      <select style={select} value={choice} onChange={(e) => { setChoice(e.target.value); setCheck(null); }}>
        <option value="">— none, this automation is off —</option>
        {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
      </select>

      <div style={{ display: 'flex', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
        <button style={btn} onClick={runCheck} disabled={!choice || busy}>
          {busy === 'check'
            ? <><Loader2 size={14} className="fin-spin" /> Checking…</>
            : <><FileCheck2 size={14} /> Check this design</>}
        </button>
        <button style={btnPrimary} onClick={save} disabled={busy || !dirty}>
          {busy === 'save' ? 'Saving…' : 'Save'}
        </button>
        {slot.last_checked_at && !check && (
          <span style={{ fontSize: 11.5, color: 'var(--text-muted)', alignSelf: 'center' }}>
            last checked {new Date(slot.last_checked_at).toLocaleString('en-IN')}
          </span>
        )}
      </div>

      {state && (
        <div style={state.ok ? noteOk : noteBad}>
          <strong style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 3 }}>
            {state.ok ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
            {state.ok ? 'This design would send correctly' : 'This design cannot be used'}
          </strong>
          {state.note}
        </div>
      )}
    </div>
  );
}

export default function CertificateAutomation() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState(null);

  const flash = (type, text) => { setMsg({ type, text }); setTimeout(() => setMsg(null), 5000); };

  const load = useCallback(async () => {
    setLoading(true);
    const res = await getCertificateSlots();
    if (res && !res.error) setData(res);
    else flash('error', res?.error || 'Could not load certificate automation.');
    setLoading(false);
  }, []);
  useEffect(() => { load(); }, [load]);

  const slots = data?.slots || [];
  const templates = data?.templates || [];
  const areas = [...new Set(slots.map((s) => s.area))];

  return (
    <div style={wrap}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 6, flexWrap: 'wrap' }}>
        <ShieldCheck size={22} style={{ color: 'var(--primary)' }} />
        <div>
          <div style={{ fontSize: 20, fontWeight: 900 }}>Certificate automation</div>
          <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
            Which design each automatic document uses — Super Admin only
          </div>
        </div>
        <div style={{ flex: 1 }} />
        <button style={btn} onClick={load} disabled={loading}>
          <RefreshCw size={14} className={loading ? 'fin-spin' : ''} />
        </button>
      </div>

      {msg && (
        <div style={msg.type === 'ok' ? noteOk : noteBad}>{msg.text}</div>
      )}
      {data?.templates_error && (
        <div style={noteBad}>{data.templates_error}</div>
      )}

      <p style={{ fontSize: 13, color: 'var(--text-muted)', lineHeight: 1.6, margin: '14px 0 18px', maxWidth: 700 }}>
        Every document the system sends on its own is listed here. Check a design
        before saving it: the check runs exactly what a real send runs, so a
        design that would print a blank field, or that carries no certificate
        number and could never be verified, is caught here rather than in
        somebody’s permanent record.
      </p>

      {loading && !data ? (
        <div style={{ ...card, textAlign: 'center', color: 'var(--text-muted)' }}>
          <Loader2 size={20} className="fin-spin" /> Loading…
        </div>
      ) : areas.map((area) => (
        <section key={area} style={{ marginBottom: 22 }}>
          <h2 style={{ fontSize: 12, fontWeight: 800, textTransform: 'uppercase',
                       letterSpacing: '.06em', color: 'var(--text-muted)', margin: '0 0 10px' }}>
            {AREA_LABEL[area] || area}
          </h2>
          {slots.filter((s) => s.area === area).map((s) => (
            <Slot key={s.key} slot={s} templates={templates} onSaved={load} flash={flash} />
          ))}
        </section>
      ))}
    </div>
  );
}
