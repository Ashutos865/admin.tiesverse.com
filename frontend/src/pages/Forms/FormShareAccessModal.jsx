import { useCallback, useEffect, useState } from 'react';
import { KeyRound, X, Trash2 } from 'lucide-react';
import { getFormPortalShares, addFormPortalShare, removeFormPortalShare } from '../../apiClient';

/* Who can open THIS form on forms.tiesverse.com.
 *
 * Distinct from "Portal access", which decides who may sign in to the portal
 * at all. That one existed; this one did not, so an existing form could not be
 * handed to anyone — the API was there the whole time with nothing calling it.
 *
 * A share also grants portal sign-in for that address, so inviting someone to
 * one form is enough on its own; they do not also need a portal key.
 */
export default function FormShareAccessModal({ form, onClose }) {
  const [shares, setShares] = useState([]);
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const load = useCallback(async () => {
    const res = await getFormPortalShares(form.id).catch(() => null);
    setShares(Array.isArray(res?.shares) ? res.shares : []);
  }, [form.id]);

  useEffect(() => { load(); }, [load]);

  const add = async () => {
    const clean = email.trim().toLowerCase();
    if (!clean.includes('@')) { setErr('Enter a valid email address.'); return; }
    setBusy(true); setErr(''); setMsg('');
    const res = await addFormPortalShare(form.id, clean).catch(() => ({ error: 'Failed' }));
    setBusy(false);
    if (res?.error) { setErr(res.error); return; }
    setEmail('');
    setMsg(`${clean} can now open this form at forms.tiesverse.com.`);
    setShares(Array.isArray(res?.shares) ? res.shares : shares);
  };

  const remove = async (addr) => {
    if (!window.confirm(`Remove ${addr}'s access to this form?`)) return;
    setBusy(true); setErr(''); setMsg('');
    const res = await removeFormPortalShare(form.id, addr).catch(() => ({ error: 'Failed' }));
    setBusy(false);
    if (res?.error) { setErr(res.error); return; }
    setShares(Array.isArray(res?.shares) ? res.shares : shares.filter(s => s.email !== addr));
  };

  return (
    <div style={S.backdrop} onClick={onClose}>
      <div style={S.card} onClick={(e) => e.stopPropagation()}>
        <div style={S.head}>
          <div>
            <h3 style={S.title}><KeyRound size={16} style={{ verticalAlign: -3, marginRight: 7 }} />
              Who can open this form
            </h3>
            <p style={S.sub}>{form.title}</p>
          </div>
          <button style={S.x} onClick={onClose} aria-label="Close"><X size={17} /></button>
        </div>

        <p style={S.note}>
          They sign in at forms.tiesverse.com with this address and see this form only.
          Access here is enough on its own — no separate portal key is needed.
        </p>

        <div style={S.row}>
          <input
            style={S.input}
            type="email"
            value={email}
            placeholder="name@example.com"
            onChange={(e) => setEmail(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') add(); }}
          />
          <button style={S.add} disabled={busy} onClick={add}>
            {busy ? 'Adding…' : 'Give access'}
          </button>
        </div>

        {err && <p style={S.err}>{err}</p>}
        {msg && <p style={S.ok}>{msg}</p>}

        <div style={S.list}>
          {shares.length === 0 ? (
            <p style={S.empty}>Nobody has been given access to this form yet.</p>
          ) : shares.map((sh) => (
            <div key={sh.email} style={S.item}>
              <div style={{ minWidth: 0 }}>
                <div style={S.itemMail}>{sh.email}</div>
                {sh.added_by && <div style={S.itemBy}>added by {sh.added_by}</div>}
              </div>
              <button style={S.del} title="Remove access" onClick={() => remove(sh.email)}>
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

const S = {
  backdrop: { position: 'fixed', inset: 0, background: 'rgba(15,23,42,.45)', zIndex: 90,
              display: 'grid', placeItems: 'center', padding: 20 },
  card: { width: '100%', maxWidth: 480, background: 'var(--surface-container-lowest,#fff)',
          borderRadius: 16, padding: 22, boxShadow: '0 24px 60px -20px rgba(0,0,0,.45)' },
  head: { display: 'flex', alignItems: 'flex-start', gap: 12, marginBottom: 4 },
  title: { margin: 0, fontSize: 16, color: 'var(--text-main)' },
  sub: { margin: '4px 0 0', fontSize: 13, color: 'var(--text-muted)',
         overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  x: { marginLeft: 'auto', border: 0, background: 'none', cursor: 'pointer',
       color: 'var(--text-muted)', padding: 4, lineHeight: 0 },
  note: { margin: '10px 0 16px', fontSize: 12.5, lineHeight: 1.55, color: 'var(--text-muted)' },
  row: { display: 'flex', gap: 8 },
  input: { flex: 1, minWidth: 0, padding: '10px 12px', fontSize: 14, fontFamily: 'inherit',
           border: '1px solid var(--outline-variant)', borderRadius: 9,
           background: 'var(--surface-container-lowest)', color: 'var(--text-main)' },
  add: { padding: '10px 16px', border: 0, borderRadius: 9, background: 'var(--primary)',
         color: '#fff', fontSize: 13.5, fontWeight: 700, fontFamily: 'inherit', cursor: 'pointer',
         whiteSpace: 'nowrap' },
  err: { margin: '10px 0 0', fontSize: 12.5, color: '#b4472e', fontWeight: 600 },
  ok: { margin: '10px 0 0', fontSize: 12.5, color: '#067a50', fontWeight: 600 },
  list: { marginTop: 16, display: 'flex', flexDirection: 'column', gap: 6 },
  empty: { margin: 0, fontSize: 13, color: 'var(--text-muted)', textAlign: 'center', padding: '14px 0' },
  item: { display: 'flex', alignItems: 'center', gap: 10, padding: '9px 12px',
          border: '1px solid var(--outline-variant)', borderRadius: 10 },
  itemMail: { fontSize: 13.5, fontWeight: 600, color: 'var(--text-main)',
              overflow: 'hidden', textOverflow: 'ellipsis' },
  itemBy: { fontSize: 11, color: 'var(--text-muted)', marginTop: 2 },
  del: { marginLeft: 'auto', border: '1px solid var(--outline-variant)', borderRadius: 7,
         background: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '5px 8px',
         lineHeight: 0 },
};
