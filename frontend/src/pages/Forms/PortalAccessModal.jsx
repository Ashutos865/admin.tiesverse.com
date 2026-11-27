import { useCallback, useEffect, useState } from 'react';
import { addPortalAccess, getPortalAccess, removePortalAccess, updatePortalAccess } from '../../apiClient';

/* "Portal access" — who may sign in at forms.tiesverse.com.
   Two key kinds live here: portal-wide keys (this list) and single-form
   shares (managed on each form, or by owners inside the portal); the
   share-only emails are listed read-only at the bottom for visibility. */
export default function PortalAccessModal({ onClose }) {
  const [data, setData] = useState({ keys: [], share_only_emails: [] });
  const [email, setEmail] = useState('');
  const [canCreate, setCanCreate] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');

  const load = useCallback(async () => {
    const r = await getPortalAccess();
    if (!r?.error) setData(r);
  }, []);
  useEffect(() => { load(); }, [load]);

  const say = (t) => { setMsg(t); setTimeout(() => setMsg(''), 3500); };

  const invite = async () => {
    setBusy(true);
    const r = await addPortalAccess(email.trim(), canCreate);
    setBusy(false);
    if (r?.error) { say(r.error); return; }
    setEmail(''); load();
    say('Invited — they can sign in at forms.tiesverse.com now.');
  };

  return (
    <div style={S.overlay} onClick={onClose}>
      <div style={S.modal} onClick={e => e.stopPropagation()}>
        <h3 style={{ margin: '0 0 4px' }}>Portal access — forms.tiesverse.com</h3>
        <p style={S.sub}>Invited emails can sign in (Google or TIES login) and build
          their own forms. Removing a key locks them out on their next request.</p>

        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <input style={S.input} placeholder="email@example.com" value={email}
                 onChange={e => setEmail(e.target.value)} />
          <label style={S.check}>
            <input type="checkbox" checked={canCreate} onChange={e => setCanCreate(e.target.checked)} />
            can create forms
          </label>
          <button style={S.primary} disabled={busy || !email.includes('@')} onClick={invite}>
            Invite
          </button>
        </div>
        {msg && <div style={S.toast}>{msg}</div>}

        <table style={S.table}>
          <thead><tr>
            <th style={S.th}>Email</th><th style={S.th}>Create</th>
            <th style={S.th}>Active</th><th style={S.th}>Forms</th>
            <th style={S.th}>Invited by</th><th style={S.th}></th>
          </tr></thead>
          <tbody>
            {data.keys.map(k => (
              <tr key={k.id}>
                <td style={S.td}>{k.email}</td>
                <td style={S.td}>
                  <input type="checkbox" checked={k.can_create}
                         onChange={async e => { await updatePortalAccess(k.id, { can_create: e.target.checked }); load(); }} />
                </td>
                <td style={S.td}>
                  <input type="checkbox" checked={k.is_active}
                         onChange={async e => { await updatePortalAccess(k.id, { is_active: e.target.checked }); load(); }} />
                </td>
                <td style={S.td}>{k.forms_owned}</td>
                <td style={{ ...S.td, color: '#9ca3af' }}>{k.granted_by || '—'}</td>
                <td style={S.td}>
                  <button style={S.danger}
                          onClick={async () => { if (window.confirm(`Remove ${k.email}'s key?`)) { await removePortalAccess(k.id); load(); } }}>
                    Remove
                  </button>
                </td>
              </tr>
            ))}
            {data.keys.length === 0 && (
              <tr><td style={S.td} colSpan={6}>No portal keys yet.</td></tr>
            )}
          </tbody>
        </table>

        {data.share_only_emails.length > 0 && (
          <p style={S.shareOnly}>
            Signed in through a single-form share only (no portal-wide key):{' '}
            {data.share_only_emails.join(', ')}
          </p>
        )}

        <button style={S.ghost} onClick={onClose}>Close</button>
      </div>
    </div>
  );
}

const S = {
  overlay: { position: 'fixed', inset: 0, background: 'rgba(0,0,0,.4)',
             display: 'grid', placeItems: 'center', zIndex: 60 },
  modal: { width: 'min(680px, 94vw)', maxHeight: '86vh', overflowY: 'auto',
           background: 'var(--surface, #fff)', borderRadius: 16, padding: 22 },
  sub: { color: 'var(--text-muted, #6b7280)', fontSize: 13.5, marginTop: 0 },
  input: { flex: 1, minWidth: 200, padding: '9px 12px', borderRadius: 10,
           border: '1px solid var(--outline-variant, #d7dbe2)' },
  check: { display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13,
           color: 'var(--text-main, #374151)', whiteSpace: 'nowrap' },
  primary: { padding: '9px 16px', borderRadius: 10, border: 'none',
             background: '#fe7a00', color: '#fff', fontWeight: 700, cursor: 'pointer' },
  ghost: { marginTop: 14, padding: '8px 14px', borderRadius: 10,
           border: '1px solid var(--outline-variant, #d7dbe2)',
           background: 'transparent', cursor: 'pointer', color: 'var(--text-main, #374151)' },
  danger: { background: 'none', border: 'none', color: '#dc2626',
            fontWeight: 600, fontSize: 13, cursor: 'pointer' },
  table: { width: '100%', borderCollapse: 'collapse', marginTop: 14, fontSize: 13.5 },
  th: { textAlign: 'left', padding: '7px 8px', fontSize: 11.5, textTransform: 'uppercase',
        letterSpacing: '.05em', color: 'var(--text-muted, #9ca3af)',
        borderBottom: '1px solid var(--outline-variant, #e5e7eb)' },
  td: { padding: '8px', borderBottom: '1px solid var(--outline-variant, #f3f4f6)',
        color: 'var(--text-main, #111827)' },
  toast: { background: '#0d0d0d', color: '#fff', borderRadius: 8,
           padding: '8px 12px', fontSize: 13, marginTop: 10 },
  shareOnly: { color: 'var(--text-muted, #9ca3af)', fontSize: 12.5, marginTop: 12 },
};
