import { useCallback, useEffect, useMemo, useState } from 'react';
import { Search, ShieldCheck, Eye, Loader2, Crown } from 'lucide-react';
import { getCareerAccessGrants, getCareerMyAccess, setCareerAccess } from '../../apiClient';

/**
 * Who can do what in the Career Portal — the twin of the Webinar portal's
 * Portal Access page. A superadmin (or the Career / Recruitment lead) hands
 * out capabilities per person; HR, Admin and Advisory roles already hold
 * everything. Each switch maps to what the server enforces
 * (career_app/career_access.py), and the menu follows on the next sign-in.
 */

const card = {
  background: 'var(--surface-container-low)', border: '1px solid var(--outline-variant)',
  borderRadius: 12, padding: 18, marginBottom: 16,
};
const chip = (on) => ({
  padding: '5px 12px', borderRadius: 20,
  border: `1px solid ${on ? 'var(--primary, #fe7a00)' : 'var(--outline-variant)'}`,
  background: on ? 'var(--primary, #fe7a00)' : 'transparent',
  color: on ? '#fff' : 'var(--text-muted)',
  fontSize: 12, fontWeight: 600, cursor: 'pointer', whiteSpace: 'nowrap',
});
const input = {
  width: '100%', boxSizing: 'border-box', padding: '9px 12px 9px 34px', borderRadius: 8,
  border: '1px solid var(--outline-variant)', background: 'var(--surface)',
  color: 'var(--text-main)', fontSize: 14, fontFamily: 'inherit', outline: 'none',
};
const SHORT = { view: 'View', manage_positions: 'Positions', manage_applications: 'Applications', manage_offers: 'Offer letters', manage_form_gates: 'Form gates', manage_onboarding: 'Onboarding' };

export default function CareerPortalAccess() {
  const [loading, setLoading] = useState(true);
  const [allowed, setAllowed] = useState(true);
  const [caps, setCaps] = useState([]);
  const [members, setMembers] = useState([]);
  const [query, setQuery] = useState('');
  const [savingId, setSavingId] = useState(null);
  const [toast, setToast] = useState('');
  const [onlyWithAccess, setOnlyWithAccess] = useState(false);

  const flash = (m) => { setToast(m); window.setTimeout(() => setToast(''), 3000); };

  const load = useCallback(async () => {
    setLoading(true);
    const mine = await getCareerMyAccess();
    if (!mine?.can_grant) { setAllowed(false); setLoading(false); return; }
    const res = await getCareerAccessGrants();
    setCaps(res?.all_capabilities || []);
    setMembers(Array.isArray(res?.members) ? res.members : []);
    setLoading(false);
  }, []);
  useEffect(() => { load(); }, [load]);

  const toggle = async (member, key) => {
    const has = member.capabilities.includes(key);
    let next = has ? member.capabilities.filter((c) => c !== key) : [...member.capabilities, key];
    // Turning off "View" while other switches are on makes no sense: every
    // capability implies viewing. Turning anything on turns View on.
    if (key === 'view' && has && next.length) next = [];
    if (key !== 'view' && !has && !next.includes('view')) next = ['view', ...next];
    setSavingId(member.id);
    const res = await setCareerAccess(member.id, next);
    setSavingId(null);
    if (res?.error) return flash(res.error);
    setMembers((list) => list.map((m) => (m.id === member.id ? { ...m, capabilities: res.capabilities || next } : m)));
    flash(`${member.name}: ${next.length ? next.map((c) => SHORT[c] || c).join(', ') : 'no access'}. They see it on their next sign-in.`);
  };

  const revoke = async (member) => {
    if (!window.confirm(`Remove all Career Portal access for ${member.name}?`)) return;
    setSavingId(member.id);
    const res = await setCareerAccess(member.id, []);
    setSavingId(null);
    if (res?.error) return flash(res.error);
    setMembers((list) => list.map((m) => (m.id === member.id ? { ...m, capabilities: [] } : m)));
    flash(`${member.name} no longer has Career Portal access.`);
  };

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return members.filter((m) => {
      if (onlyWithAccess && !m.capabilities.length && !m.implied && !m.in_portal_dept) return false;
      if (!q) return true;
      return (`${m.name} ${m.email} ${(m.departments || []).join(' ')} ${m.role}`).toLowerCase().includes(q);
    });
  }, [members, query, onlyWithAccess]);

  if (loading) {
    return <div style={{ padding: 32, color: 'var(--text-muted)' }}><Loader2 size={16} style={{ verticalAlign: -3 }} /> Loading access…</div>;
  }

  if (!allowed) {
    return (
      <div style={{ maxWidth: 620, margin: '40px auto', padding: '0 20px' }}>
        <div style={card}>
          <h2 style={{ fontSize: 16, fontWeight: 800, margin: '0 0 6px', color: 'var(--text-main)' }}>Not available</h2>
          <p style={{ fontSize: 13.5, color: 'var(--text-muted)', margin: 0, lineHeight: 1.6 }}>
            Only a superadmin or the Career lead can manage who has access here. Ask one of them if you need permissions changed.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div style={{ maxWidth: 1000, margin: '0 auto', padding: '24px 20px 80px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
        <ShieldCheck size={22} />
        <h1 style={{ fontSize: 20, fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>Career Portal Access</h1>
      </div>
      <p style={{ fontSize: 13, color: 'var(--text-muted)', margin: '0 0 18px', lineHeight: 1.6, maxWidth: 760 }}>
        Switch on what a person may do here: <strong>View</strong> shows the Career Portal read-only; the other switches let them change positions,
        applications, offer letters, form gates or onboarding. HR, Admin and Advisory roles already have everything.
        A change shows in their menu the next time they sign in.
      </p>

      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 14, flexWrap: 'wrap' }}>
        <div style={{ position: 'relative', flex: 1, minWidth: 240 }}>
          <Search size={15} style={{ position: 'absolute', left: 11, top: 11, color: 'var(--text-muted)' }} />
          <input style={input} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by name, email, department or role…" />
        </div>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 7, fontSize: 13, color: 'var(--text-muted)', cursor: 'pointer' }}>
          <input type="checkbox" checked={onlyWithAccess} onChange={(e) => setOnlyWithAccess(e.target.checked)} />
          Only people with access
        </label>
      </div>

      {shown.length === 0 && (
        <div style={card}><p style={{ margin: 0, fontSize: 13.5, color: 'var(--text-muted)' }}>No members match that search.</p></div>
      )}

      {shown.map((m) => {
        const granted = m.capabilities.length;
        return (
          <div key={m.id} style={{ ...card, opacity: savingId === m.id ? 0.6 : 1 }}>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
              <strong style={{ fontSize: 14.5, color: 'var(--text-main)' }}>{m.name}</strong>
              {m.email && <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>{m.email}</span>}
              {m.implied && (
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, fontWeight: 700, color: 'var(--text-muted)' }} title="HR / Admin / Advisory / Career lead: full access by role">
                  <Crown size={12} /> FULL ACCESS BY ROLE
                </span>
              )}
              {!m.implied && m.in_portal_dept && (
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, fontWeight: 700, color: 'var(--text-muted)' }}>
                  <Eye size={12} /> VIEW BY DEPARTMENT
                </span>
              )}
              {granted > 0 && (
                <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--primary, #fe7a00)' }}>{granted} GRANTED</span>
              )}
              <span style={{ marginLeft: 'auto', fontSize: 11.5, color: 'var(--text-muted)' }}>
                {m.role ? `${m.role} · ` : ''}{(m.departments || []).join(' · ') || 'No department'}
              </span>
            </div>
            {m.implied ? (
              <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-muted)' }}>Nothing to grant — this role already opens the whole Career Portal.</p>
            ) : (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                {caps.map((c) => {
                  const on = m.capabilities.includes(c.key);
                  return (
                    <button key={c.key} type="button" style={chip(on)} disabled={savingId === m.id} title={c.label} onClick={() => toggle(m, c.key)}>
                      {on ? '✓ ' : ''}{SHORT[c.key] || c.label}
                    </button>
                  );
                })}
                {granted > 0 && (
                  <button type="button" onClick={() => revoke(m)} disabled={savingId === m.id} style={{ ...chip(false), color: '#dc2626', borderColor: '#dc2626' }}>
                    Remove all
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}

      {toast && (
        <div style={{ position: 'fixed', bottom: 24, left: '50%', transform: 'translateX(-50%)', background: 'var(--text-main)', color: 'var(--surface)', padding: '11px 20px', borderRadius: 10, fontSize: 13.5, fontWeight: 600, zIndex: 60, boxShadow: '0 8px 24px rgba(0,0,0,0.25)' }}>
          {toast}
        </div>
      )}
    </div>
  );
}
