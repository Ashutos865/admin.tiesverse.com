import { useCallback, useEffect, useMemo, useState } from 'react';
import { Search, ShieldCheck, Loader2, Crown, Users } from 'lucide-react';
import { getContentAccessGrants, getContentMyAccess, setContentAccess } from '../../apiClient';

/**
 * Who can do what on the Content Calendar — the twin of the Career and Webinar
 * Portal Access pages. A superadmin (or the Content lead) hands out
 * capabilities per person; leads, HR, Admin and Advisory already hold
 * everything by role.
 *
 * The problem this solves: being in the Content department let somebody open
 * the board but edit only the items they were personally assigned to. The only
 * way to widen that was to make them the department lead, which also handed
 * them publish rights on the live website. Each switch here maps to exactly
 * what the server enforces (content_app/content_access.py).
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

const SHORT = {
  edit_all: 'Edit any item',
  create: 'Create items',
  assign: 'Assign people',
  delete: 'Delete / archive',
  manage_categories: 'Categories',
};

function initials(name) {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return '?';
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
}

function Avatar({ name, url }) {
  const [broken, setBroken] = useState(false);
  const box = {
    width: 34, height: 34, borderRadius: '50%', flexShrink: 0,
    display: 'grid', placeItems: 'center', overflow: 'hidden',
    background: 'var(--surface-container-high, #eee)', color: 'var(--text-muted)',
    fontSize: 12, fontWeight: 700,
  };
  if (url && !broken) {
    return (
      <span style={box}>
        <img src={url} alt="" onError={() => setBroken(true)}
          style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
      </span>
    );
  }
  return <span style={box}>{initials(name)}</span>;
}

export default function ContentPortalAccess() {
  const [loading, setLoading] = useState(true);
  const [allowed, setAllowed] = useState(true);
  const [caps, setCaps] = useState([]);
  const [members, setMembers] = useState([]);
  const [query, setQuery] = useState('');
  const [savingId, setSavingId] = useState(null);
  const [toast, setToast] = useState('');
  const [onlyWithAccess, setOnlyWithAccess] = useState(false);

  const flash = (m) => { setToast(m); window.setTimeout(() => setToast(''), 3500); };

  const load = useCallback(async () => {
    setLoading(true);
    const mine = await getContentMyAccess();
    if (!mine?.can_grant) { setAllowed(false); setLoading(false); return; }
    const res = await getContentAccessGrants();
    setCaps(res?.all_capabilities || []);
    setMembers(Array.isArray(res?.members) ? res.members : []);
    setLoading(false);
  }, []);
  useEffect(() => { load(); }, [load]);

  const toggle = async (member, key) => {
    const has = member.capabilities.includes(key);
    let next = has ? member.capabilities.filter((c) => c !== key) : [...member.capabilities, key];
    // Creating or assigning without being able to edit is not a state worth
    // having, so turning either on turns "Edit any item" on with it.
    if (!has && (key === 'create' || key === 'assign') && !next.includes('edit_all')) {
      next = ['edit_all', ...next];
    }
    setSavingId(member.id);
    const res = await setContentAccess(member.id, next);
    setSavingId(null);
    if (res?.error) return flash(res.error);
    setMembers((list) => list.map((m) => (
      m.id === member.id ? { ...m, capabilities: res.capabilities || next } : m)));
    flash(`${member.name}: ${next.length
      ? next.map((c) => SHORT[c] || c).join(', ')
      : 'back to their own items only'}. They see it on their next sign-in.`);
  };

  const revoke = async (member) => {
    if (!window.confirm(
      `Remove all granted Content Calendar access for ${member.name}?\n\n`
      + 'They keep whatever their department already gives them — for a Content '
      + 'member that is editing the items they are assigned to.')) return;
    setSavingId(member.id);
    const res = await setContentAccess(member.id, []);
    setSavingId(null);
    if (res?.error) return flash(res.error);
    setMembers((list) => list.map((m) => (m.id === member.id ? { ...m, capabilities: [] } : m)));
    flash(`${member.name} is back to their own items only.`);
  };

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return members.filter((m) => {
      if (onlyWithAccess && !m.capabilities.length && !m.implied) return false;
      if (!q) return true;
      return (`${m.name} ${m.email} ${(m.departments || []).join(' ')} ${m.role} ${m.crew_id}`)
        .toLowerCase().includes(q);
    });
  }, [members, query, onlyWithAccess]);

  const grantedCount = members.filter((m) => m.capabilities.length).length;

  if (loading) {
    return (
      <div style={{ padding: 32, color: 'var(--text-muted)' }}>
        <Loader2 size={16} style={{ verticalAlign: -3 }} /> Loading access…
      </div>
    );
  }

  if (!allowed) {
    return (
      <div style={{ maxWidth: 620, margin: '40px auto', padding: '0 20px' }}>
        <div style={card}>
          <h2 style={{ fontSize: 16, fontWeight: 800, margin: '0 0 6px', color: 'var(--text-main)' }}>Not available</h2>
          <p style={{ fontSize: 13.5, color: 'var(--text-muted)', margin: 0, lineHeight: 1.6 }}>
            Only a superadmin or the Content lead can manage who may edit the
            Content Calendar. Ask one of them if you need access changed.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div style={{ maxWidth: 1000, margin: '0 auto', padding: '24px 20px 80px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
        <ShieldCheck size={22} />
        <h1 style={{ fontSize: 20, fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
          Content Calendar Access
        </h1>
      </div>
      <p style={{ fontSize: 13, color: 'var(--text-muted)', margin: '0 0 18px', lineHeight: 1.6, maxWidth: 780 }}>
        Everyone in the Content department can already open the board and edit
        the items they are assigned to. Switch on <strong>Edit any item</strong> to
        let somebody work on the whole board, and the rest to let them create,
        assign people, or archive and delete. Content leads, HR, Admin and
        Advisory already have everything.
        A change shows up for them the next time they sign in.
      </p>

      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 14, flexWrap: 'wrap' }}>
        <div style={{ position: 'relative', flex: 1, minWidth: 240 }}>
          <Search size={15} style={{ position: 'absolute', left: 11, top: 11, color: 'var(--text-muted)' }} />
          <input style={input} value={query} onChange={(e) => setQuery(e.target.value)}
            placeholder="Search by name, email, Crew ID, department or role…" />
        </div>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 7, fontSize: 13, color: 'var(--text-muted)', cursor: 'pointer' }}>
          <input type="checkbox" checked={onlyWithAccess} onChange={(e) => setOnlyWithAccess(e.target.checked)} />
          Only people with extra access
        </label>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5, color: 'var(--text-muted)' }}>
          <Users size={14} /> {members.length} people · {grantedCount} granted
        </span>
      </div>

      {shown.length === 0 && (
        <div style={card}>
          <p style={{ margin: 0, fontSize: 13.5, color: 'var(--text-muted)' }}>No one matches that search.</p>
        </div>
      )}

      {shown.map((m) => {
        const granted = m.capabilities.length;
        return (
          <div key={m.id} style={{ ...card, opacity: savingId === m.id ? 0.6 : 1 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
              <Avatar name={m.name} url={m.avatar_url} />
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' }}>
                <strong style={{ fontSize: 14.5, color: 'var(--text-main)' }}>{m.name}</strong>
                {m.email && <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>{m.email}</span>}
                {m.implied && (
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, fontWeight: 700, color: 'var(--text-muted)' }}
                    title="Content lead / HR / Admin / Advisory: full access by role">
                    <Crown size={12} /> FULL ACCESS BY ROLE
                  </span>
                )}
                {granted > 0 && (
                  <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--primary, #fe7a00)' }}>{granted} GRANTED</span>
                )}
                {!m.has_login && (
                  <span style={{ fontSize: 11, fontWeight: 700, color: '#dc2626' }}
                    title="This member has no login account yet, so a grant cannot take effect until one is created.">
                    NO LOGIN YET
                  </span>
                )}
              </div>
              <span style={{ marginLeft: 'auto', fontSize: 11.5, color: 'var(--text-muted)' }}>
                {m.role ? `${m.role} · ` : ''}{(m.departments || []).join(' · ') || 'No department'}
              </span>
            </div>
            {m.implied ? (
              <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-muted)' }}>
                Nothing to grant — this role already opens the whole board.
              </p>
            ) : (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                {caps.map((c) => {
                  const on = m.capabilities.includes(c.key);
                  return (
                    <button key={c.key} type="button" style={chip(on)} disabled={savingId === m.id}
                      title={c.label} onClick={() => toggle(m, c.key)}>
                      {on ? '✓ ' : ''}{SHORT[c.key] || c.label}
                    </button>
                  );
                })}
                {granted > 0 && (
                  <button type="button" onClick={() => revoke(m)} disabled={savingId === m.id}
                    style={{ ...chip(false), color: '#dc2626', borderColor: '#dc2626' }}>
                    Remove all
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}

      {toast && (
        <div style={{
          position: 'fixed', bottom: 22, left: '50%', transform: 'translateX(-50%)',
          background: 'var(--surface-container-high, #222)', color: 'var(--text-main, #fff)',
          border: '1px solid var(--outline-variant)', borderRadius: 10,
          padding: '11px 18px', fontSize: 13, maxWidth: '90vw', zIndex: 60,
          boxShadow: '0 6px 24px rgba(0,0,0,.2)',
        }}>{toast}</div>
      )}
    </div>
  );
}
