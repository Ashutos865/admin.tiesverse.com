import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import * as api from './portalApi';

/* My forms: owned + shared-with-me, create, share keys, fill links. */
export default function PortalDashboard() {
  const nav = useNavigate();
  const [meInfo, setMeInfo] = useState({ email: '', can_create: false });
  const [data, setData] = useState({ owned: [], shared: [] });
  const [loading, setLoading] = useState(true);
  const [sharing, setSharing] = useState(null);     // form being shared
  const [shares, setShares] = useState([]);
  const [shareEmail, setShareEmail] = useState('');
  const [msg, setMsg] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    const [m, f] = await Promise.all([api.me(), api.listForms()]);
    if (m._auth) { api.setToken(''); nav('/login'); return; }
    setMeInfo(m); setData({ owned: f.owned || [], shared: f.shared || [] });
    setLoading(false);
  }, [nav]);
  useEffect(() => { load(); }, [load]);

  const say = (t) => { setMsg(t); setTimeout(() => setMsg(''), 4000); };

  const create = async () => {
    const r = await api.createForm({ title: 'Untitled form' });
    if (r.id) nav(`/forms/${r.id}/edit`);
    else say(r.error || 'Could not create the form.');
  };

  const del = async (f) => {
    if (!window.confirm(`Delete "${f.title}" and all its responses? This cannot be undone.`)) return;
    const r = await api.deleteForm(f.id);
    r.ok ? load() : say(r.error || 'Could not delete.');
  };

  const openShares = async (f) => {
    setSharing(f); setShareEmail('');
    const r = await api.listShares(f.id);
    setShares(r.shares || []);
  };
  const addShare = async () => {
    const r = await api.addShare(sharing.id, shareEmail.trim());
    if (r.ok) { setShareEmail(''); openShares(sharing); say('Key sent — they can sign in now.'); }
    else say(r.error || 'Could not share.');
  };

  const fillLink = (f) => f.is_published && f.visibility === 'public' && f.token
    ? `${window.location.origin}/#/f/${f.token}` : null;

  const copy = (t) => { navigator.clipboard?.writeText(t); say('Link copied.'); };

  const Card = ({ f, owned }) => (
    <article style={S.card}>
      <div style={{ minWidth: 0 }}>
        <strong style={S.title}>{f.title || 'Untitled'}</strong>
        <div style={S.meta}>
          {f.response_count ?? 0} response{(f.response_count ?? 0) === 1 ? '' : 's'}
          {f.is_published ? ' · published' : ' · draft'}
          {!owned && ' · shared with you'}
        </div>
      </div>
      <div style={S.actions}>
        <button style={S.act} onClick={() => nav(`/forms/${f.id}/edit`)}>Edit</button>
        <button style={S.act} onClick={() => nav(`/forms/${f.id}/results`)}>Results</button>
        {fillLink(f) && <button style={S.act} onClick={() => copy(fillLink(f))}>Copy link</button>}
        {owned && <button style={S.act} onClick={() => openShares(f)}>Share</button>}
        {owned && <button style={{ ...S.act, color: '#dc2626' }} onClick={() => del(f)}>Delete</button>}
      </div>
    </article>
  );

  if (loading) return <div style={S.center}>Loading your forms…</div>;

  return (
    <div style={S.page}>
      <header style={S.head}>
        <div>
          <div style={S.brand}>.ties<span style={{ color: '#fe7a00' }}>verse</span> · Forms</div>
          <div style={S.who}>{meInfo.email}</div>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          {meInfo.can_create && <button style={S.primary} onClick={create}>+ New form</button>}
          <button style={S.ghost} onClick={() => { api.setToken(''); nav('/login'); }}>Sign out</button>
        </div>
      </header>

      {msg && <div style={S.toast}>{msg}</div>}

      {data.owned.length > 0 && <h3 style={S.h3}>My forms</h3>}
      {data.owned.map(f => <Card key={f.id} f={f} owned />)}
      {data.shared.length > 0 && <h3 style={S.h3}>Shared with me</h3>}
      {data.shared.map(f => <Card key={f.id} f={f} />)}
      {data.owned.length === 0 && data.shared.length === 0 && (
        <div style={S.center}>
          {meInfo.can_create
            ? 'No forms yet — create your first one.'
            : 'Nothing here yet. When someone shares a form with your email, it appears here.'}
        </div>
      )}

      {sharing && (
        <div style={S.overlay} onClick={() => setSharing(null)}>
          <div style={S.modal} onClick={e => e.stopPropagation()}>
            <h3 style={{ marginTop: 0 }}>Share “{sharing.title}”</h3>
            <p style={S.meta}>The person signs in with this email (Google or TIES login)
              and can edit the form and see its responses.</p>
            <div style={{ display: 'flex', gap: 8 }}>
              <input style={S.input} placeholder="email@example.com" value={shareEmail}
                     onChange={e => setShareEmail(e.target.value)} />
              <button style={S.primary} disabled={!shareEmail.includes('@')} onClick={addShare}>Add</button>
            </div>
            <ul style={{ listStyle: 'none', padding: 0, marginTop: 14 }}>
              {shares.map(s => (
                <li key={s.email} style={S.shareRow}>
                  <span>{s.email}</span>
                  <button style={{ ...S.act, color: '#dc2626' }}
                    onClick={async () => { await api.removeShare(sharing.id, s.email); openShares(sharing); }}>
                    Remove
                  </button>
                </li>
              ))}
              {shares.length === 0 && <li style={S.meta}>Not shared with anyone yet.</li>}
            </ul>
            <button style={S.ghost} onClick={() => setSharing(null)}>Close</button>
          </div>
        </div>
      )}
    </div>
  );
}

const S = {
  page: { maxWidth: 780, margin: '0 auto', padding: '26px 16px 60px' },
  head: { display: 'flex', justifyContent: 'space-between', alignItems: 'center',
          gap: 12, flexWrap: 'wrap', marginBottom: 18 },
  brand: { fontWeight: 800, fontSize: 16 },
  who: { color: '#6b7280', fontSize: 13 },
  h3: { margin: '20px 0 8px', fontSize: 13, textTransform: 'uppercase',
        letterSpacing: '.06em', color: '#9ca3af' },
  card: { display: 'flex', justifyContent: 'space-between', alignItems: 'center',
          gap: 12, flexWrap: 'wrap', border: '1px solid #e5e7eb', background: '#fff',
          borderRadius: 14, padding: '14px 16px', margin: '8px 0' },
  title: { fontSize: 15.5 },
  meta: { color: '#6b7280', fontSize: 12.5, marginTop: 2 },
  actions: { display: 'flex', gap: 4, flexWrap: 'wrap' },
  act: { background: 'none', border: 'none', color: '#0d0d0d', fontWeight: 600,
         fontSize: 13, cursor: 'pointer', padding: '6px 8px' },
  primary: { padding: '9px 16px', borderRadius: 10, border: 'none', background: '#fe7a00',
             color: '#fff', fontWeight: 700, cursor: 'pointer' },
  ghost: { padding: '9px 14px', borderRadius: 10, border: '1px solid #d7dbe2',
           background: '#fff', fontWeight: 600, cursor: 'pointer' },
  center: { padding: 60, textAlign: 'center', color: '#9ca3af' },
  toast: { background: '#0d0d0d', color: '#fff', borderRadius: 10, padding: '10px 14px',
           fontSize: 13.5, margin: '10px 0' },
  overlay: { position: 'fixed', inset: 0, background: 'rgba(0,0,0,.35)',
             display: 'grid', placeItems: 'center', zIndex: 50 },
  modal: { width: 'min(440px, 92vw)', background: '#fff', borderRadius: 16, padding: 22 },
  input: { flex: 1, padding: '10px 12px', borderRadius: 10, border: '1px solid #d7dbe2' },
  shareRow: { display: 'flex', justifyContent: 'space-between', alignItems: 'center',
              padding: '7px 0', borderBottom: '1px solid #f3f4f6', fontSize: 14 },
};
