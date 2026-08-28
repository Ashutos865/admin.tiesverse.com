import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import * as api from './portalApi';

const GOOGLE_CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID || '';

/* Two doors, one identity: Google sign-in, or TIES admin credentials.
   Either way the email must hold a key — a portal-wide invitation or at
   least one form shared to it. */
export default function PortalLogin() {
  const nav = useNavigate();
  const gRef = useRef(null);
  const [err, setErr] = useState('');
  const [u, setU] = useState('');
  const [p, setP] = useState('');
  const [busy, setBusy] = useState(false);

  const land = (res) => {
    if (res.token) { api.setToken(res.token); nav('/'); }
    else setErr(res.error || 'Sign-in failed.');
  };

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID) return;
    const t = setInterval(() => {
      if (window.google?.accounts?.id && gRef.current) {
        clearInterval(t);
        window.google.accounts.id.initialize({
          client_id: GOOGLE_CLIENT_ID,
          callback: async (resp) => land(await api.loginGoogle(resp.credential)),
        });
        window.google.accounts.id.renderButton(gRef.current,
          { theme: 'outline', size: 'large', width: 280 });
      }
    }, 200);
    return () => clearInterval(t);
  }, []);

  const creds = async (e) => {
    e.preventDefault();
    setBusy(true); setErr('');
    land(await api.loginAdmin(u, p));
    setBusy(false);
  };

  return (
    <div style={S.page}>
      <div style={S.card}>
        <div style={S.brand}>.ties<span style={{ color: '#fe7a00' }}>verse</span></div>
        <h1 style={S.h1}>TIES Forms</h1>
        <p style={S.sub}>Sign in with an invited email to build and manage forms.</p>

        {GOOGLE_CLIENT_ID
          ? <div ref={gRef} style={{ display: 'flex', justifyContent: 'center', margin: '18px 0' }} />
          : <p style={S.note}>Google sign-in is being configured — use TIES credentials below.</p>}

        <div style={S.divider}><span>or with TIES credentials</span></div>

        <form onSubmit={creds}>
          <input style={S.input} placeholder="Username or email" value={u}
                 onChange={e => setU(e.target.value)} autoComplete="username" />
          <input style={S.input} placeholder="Password" type="password" value={p}
                 onChange={e => setP(e.target.value)} autoComplete="current-password" />
          <button style={S.btn} disabled={busy || !u || !p}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>

        {err && <p style={S.err}>{err}</p>}
        <p style={S.foot}>No access? Ask a TIES admin to invite your email,
          or to share a form with you.</p>
      </div>
    </div>
  );
}

const S = {
  page: { minHeight: '100vh', display: 'grid', placeItems: 'center',
          background: 'linear-gradient(160deg,#fff7f0,#f7f8fa)', padding: 16 },
  card: { width: 'min(400px, 94vw)', background: '#fff', borderRadius: 18,
          padding: '30px 28px', boxShadow: '0 18px 60px rgba(40,20,0,.10)',
          border: '1px solid #f0e8df', textAlign: 'center' },
  brand: { fontWeight: 800, fontSize: 15, letterSpacing: '.02em', color: '#0d0d0d' },
  h1: { margin: '10px 0 4px', fontSize: 26, color: '#111827' },
  sub: { color: '#6b7280', fontSize: 14, margin: 0 },
  divider: { display: 'flex', alignItems: 'center', gap: 10, color: '#9ca3af',
             fontSize: 12, margin: '16px 0' },
  input: { width: '100%', boxSizing: 'border-box', padding: '11px 13px', margin: '5px 0',
           borderRadius: 10, border: '1px solid #d7dbe2', fontSize: 14,
           background: '#fff', color: '#111827' },
  btn: { width: '100%', padding: '11px 0', marginTop: 8, borderRadius: 10, border: 'none',
         background: '#fe7a00', color: '#fff', fontWeight: 700, fontSize: 15, cursor: 'pointer' },
  err: { color: '#dc2626', fontSize: 13.5, marginTop: 12 },
  note: { color: '#9ca3af', fontSize: 13 },
  foot: { color: '#9ca3af', fontSize: 12.5, marginTop: 16 },
};
