import { useCallback, useEffect, useMemo, useState } from 'react';
import { Search, ShieldCheck, Eye, Loader2 } from 'lucide-react';
import { getWebinarAccessGrants, getWebinarMyAccess, setWebinarAccess } from '../../apiClient';

/**
 * Who can do what in each hosted-session portal.
 *
 * Admins, Advisory, and relevant team leads or co-leads manage their teams.
 * Webinar and Workshop members read their own portal and Events by default;
 * this page is for handing out the abilities that change things.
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

export default function PortalAccess({ portalKind = 'webinar' }) {
  const portalName = portalKind === 'workshop' ? 'Workshop' : portalKind === 'event' ? 'Event' : 'Webinar';
  const [loading, setLoading] = useState(true);
  const [allowed, setAllowed] = useState(true);
  const [caps, setCaps] = useState([]);          // [{key,label}]
  const [members, setMembers] = useState([]);
  const [query, setQuery] = useState('');
  const [savingId, setSavingId] = useState(null);
  const [toast, setToast] = useState('');
  const [onlyWithAccess, setOnlyWithAccess] = useState(false);

  const flash = (m) => { setToast(m); window.setTimeout(() => setToast(''), 3000); };

  const load = useCallback(async () => {
    setLoading(true);
    const mine = await getWebinarMyAccess(portalKind);
    if (!mine?.can_grant) { setAllowed(false); setLoading(false); return; }
    const res = await getWebinarAccessGrants(portalKind);
    setCaps(res?.all_capabilities || []);
    setMembers(Array.isArray(res?.members) ? res.members : []);
    setLoading(false);
  }, [portalKind]);
  useEffect(() => { load(); }, [load]);

  const toggle = async (member, key) => {
    const has = member.capabilities.includes(key);
    const next = has
      ? member.capabilities.filter((c) => c !== key)
      : [...member.capabilities, key];
    setSavingId(member.id);
    const res = await setWebinarAccess(member.id, next, portalKind);
    setSavingId(null);
    if (res?.error) return flash(res.error);
    setMembers((list) => list.map((m) => (m.id === member.id ? { ...m, capabilities: res.capabilities || next } : m)));
    flash(`${member.name}: ${next.length ? `${next.length} permission${next.length > 1 ? 's' : ''}` : member.in_portal_dept ? 'read-only' : 'no access'}`);
  };

  const revoke = async (member) => {
    if (!window.confirm(`Remove all granted permissions for ${member.name}? Team members keep read-only access.`)) return;
    setSavingId(member.id);
    const res = await setWebinarAccess(member.id, [], portalKind);
    setSavingId(null);
    if (res?.error) return flash(res.error);
    setMembers((list) => list.map((m) => (m.id === member.id ? { ...m, capabilities: [] } : m)));
    flash(`${member.name}: ${member.in_portal_dept ? 'read-only access' : 'access removed'}.`);
  };

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return members.filter((m) => {
      if (onlyWithAccess && !m.capabilities.length && !m.in_portal_dept && !m.automatic_access) return false;
      if (!q) return true;
      return (`${m.name} ${m.email} ${(m.departments || []).join(' ')}`).toLowerCase().includes(q);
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
            Superusers, Admins, Advisory, and the relevant team leads or co-leads manage access here.
            Ask one of them if you need permissions changed.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div style={{ maxWidth: 1000, margin: '0 auto', padding: '24px 20px 80px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
        <ShieldCheck size={22} />
        <h1 style={{ fontSize: 20, fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>Portal Access</h1>
      </div>
      <p style={{ fontSize: 13, color: 'var(--text-muted)', margin: '0 0 18px', lineHeight: 1.6, maxWidth: 720 }}>
        {portalKind === 'event' ? 'Webinar and Workshop team members can read Events by default.' :
          `Anyone in the ${portalName} department can read this portal by default.`}
        {' '}Grant View portal to someone in another team, then choose any action permissions they need.
        Leads and co-leads manage only their own teams.
      </p>

      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 14, flexWrap: 'wrap' }}>
        <div style={{ position: 'relative', flex: 1, minWidth: 240 }}>
          <Search size={15} style={{ position: 'absolute', left: 11, top: 11, color: 'var(--text-muted)' }} />
          <input style={input} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by name, email or department…" />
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
              {m.in_portal_dept && (
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, fontWeight: 700, color: 'var(--text-muted)' }}>
                  <Eye size={12} /> READ-ONLY BY DEPARTMENT
                </span>
              )}
              {m.automatic_access && (
                <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-main)' }}>
                  {m.automatic_access === 'role' ? 'FULL ACCESS BY ROLE' : 'FULL ACCESS AS LEAD / CO-LEAD'}
                </span>
              )}
              {granted > 0 && (
                <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--primary, #fe7a00)' }}>
                  {granted} GRANTED
                </span>
              )}
              <span style={{ marginLeft: 'auto', fontSize: 11.5, color: 'var(--text-muted)' }}>
                {(m.departments || []).join(' · ') || 'No department'}
              </span>
            </div>
            {m.automatic_access ? (
              <p style={{ margin: 0, fontSize: 12, color: 'var(--text-muted)' }}>
                This access follows their role or team leadership and cannot be removed here.
              </p>
            ) : <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
              {caps.filter((c) => c.key !== 'view' || !m.in_portal_dept).map((c) => {
                const viewIncluded = c.key === 'view' && m.capabilities.some((key) => key !== 'view');
                const on = m.capabilities.includes(c.key) || viewIncluded;
                return (
                  <button key={c.key} type="button" style={chip(on)} disabled={savingId === m.id || viewIncluded}
                    onClick={() => toggle(m, c.key)}>
                    {on ? '✓ ' : ''}{c.key === 'view' ? `View ${portalName.toLowerCase()} portal` : c.label}
                  </button>
                );
              })}
              {granted > 0 && (
                <button type="button" onClick={() => revoke(m)} disabled={savingId === m.id}
                  style={{ ...chip(false), color: '#dc2626', borderColor: '#dc2626' }}>
                  Remove all
                </button>
              )}
            </div>}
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
