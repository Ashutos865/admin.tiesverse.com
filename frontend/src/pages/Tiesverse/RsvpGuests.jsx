import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { QrCode, Search, RefreshCw, Download, X, Check, Users, DoorOpen, Camera } from 'lucide-react';
import { getRsvpGuests, rsvpCheckIn, API_URL } from '../../apiClient';

/* The guest list for an RSVP store, and the door.
 *
 * One page does both jobs on purpose: on the day, whoever is on the door wants
 * the list and the scanner in the same place, on one phone, without switching
 * between screens while somebody waits in front of them.
 */

const STORE = 'brics-dialogue-rsvp';

const fmt = (iso) => {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('en-IN', {
    day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit',
  });
};

export default function RsvpGuests() {
  const [data, setData] = useState(null);
  const [q, setQ] = useState('');
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');
  const [scanning, setScanning] = useState(false);
  const [scanned, setScanned] = useState(null);   // the guest a scan resolved to
  const [showQr, setShowQr] = useState(null);     // a row whose pass is on screen

  const load = useCallback(async () => {
    setLoading(true);
    const res = await getRsvpGuests(STORE, q)
      .catch(() => ({ error: 'Could not load the guest list.' }));
    if (res?.error) setErr(res.error); else { setErr(''); setData(res); }
    setLoading(false);
  }, [q]);

  useEffect(() => { const t = setTimeout(load, q ? 300 : 0); return () => clearTimeout(t); }, [load, q]);

  const rows = data?.rows || [];

  /* Export what is on screen, not everything: if somebody has searched, the
     file should match the list they are looking at. */
  const exportCsv = () => {
    const cols = ['full_name', 'designation', 'organisation', 'email', 'mobile',
                  'linkedin', 'plus_one', 'plus_one_email', 'arrived_at', 'arrived_by'];
    const head = ['Name', 'Designation', 'Organisation', 'Email', 'Mobile',
                  'LinkedIn', 'Plus one', 'Plus one email', 'Arrived at', 'Admitted by'];
    const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const csv = [head.map(esc).join(','), ...rows.map((r) => cols.map((c) => esc(r[c])).join(','))].join('\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' }));
    a.download = `rsvp-guests-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const checkIn = async (pass, admit) => {
    const res = await rsvpCheckIn(pass, admit)
      .catch(() => ({ error: 'Could not reach the server.' }));
    if (res?.error || res?.ok === false) { setScanned({ error: res.error || 'This pass is not valid.' }); return; }
    setScanned(res);
    if (admit) load();
  };

  return (
    <div style={wrap}>
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
        <div>
          <h1 style={h1}>Guest list</h1>
          <p style={sub}>{data?.name || 'RSVP'}</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button style={btn} onClick={load} disabled={loading}>
            <RefreshCw size={15} /> Refresh
          </button>
          <button style={btn} onClick={exportCsv} disabled={!rows.length}>
            <Download size={15} /> Export
          </button>
          <button style={{ ...btn, ...btnDark }} onClick={() => { setScanning(true); setScanned(null); }}>
            <Camera size={15} /> Scan a pass
          </button>
        </div>
      </div>

      <div style={stats}>
        <Stat icon={<Users size={16} />} label="RSVPs" value={data?.total ?? '—'} />
        <Stat icon={<Users size={16} />} label="Plus ones" value={data?.plus_ones ?? '—'} />
        <Stat icon={<Users size={16} />} label="Seats expected" value={data?.expected ?? '—'} />
        <Stat icon={<DoorOpen size={16} />} label="Arrived" value={data?.arrived ?? '—'} accent />
      </div>

      <div style={{ position: 'relative', margin: '18px 0 14px' }}>
        <Search size={15} style={{ position: 'absolute', left: 12, top: 12, color: 'var(--text-muted)' }} />
        <input
          value={q} onChange={(e) => setQ(e.target.value)}
          placeholder="Search a name, organisation or email"
          style={{ ...input, paddingLeft: 34 }}
        />
      </div>

      {err && <div style={errBox}>{err}</div>}

      {loading && !data ? <p style={{ color: 'var(--text-muted)' }}>Loading…</p> : (
        <div style={card}>
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 880 }}>
              <thead>
                <tr>
                  {['Guest', 'Organisation', 'Contact', 'Plus one', 'Arrived', ''].map((h) => (
                    <th key={h} style={th}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} style={{ borderTop: '1px solid var(--outline-variant)' }}>
                    <td style={td}>
                      <b style={{ display: 'block' }}>{r.full_name}</b>
                      <span style={muted}>{r.designation}</span>
                    </td>
                    <td style={td}>{r.organisation}</td>
                    <td style={td}>
                      <span style={{ display: 'block' }}>{r.email}</span>
                      <span style={muted}>{r.mobile}</span>
                    </td>
                    <td style={td}>
                      {r.plus_one ? (
                        <>
                          <span style={{ display: 'block' }}>{r.plus_one}</span>
                          <span style={muted}>{r.plus_one_email}</span>
                        </>
                      ) : <span style={muted}>—</span>}
                    </td>
                    <td style={td}>
                      {r.arrived_at
                        ? <span style={pill}><Check size={12} /> {fmt(r.arrived_at)}</span>
                        : <span style={muted}>Not yet</span>}
                    </td>
                    <td style={{ ...td, textAlign: 'right' }}>
                      <button style={iconBtn} title="Show this guest's pass"
                              onClick={() => setShowQr(r)}>
                        <QrCode size={16} />
                      </button>
                    </td>
                  </tr>
                ))}
                {!rows.length && (
                  <tr><td colSpan={6} style={{ ...td, color: 'var(--text-muted)', textAlign: 'center', padding: 30 }}>
                    {q ? 'Nobody matches that search.' : 'No RSVPs yet.'}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {showQr && (
        <Modal onClose={() => setShowQr(null)} title={showQr.full_name}>
          <img
            src={`${API_URL}/api/public/rsvp-pass.png?p=${encodeURIComponent(showQr.pass)}&size=8`}
            alt="Entry pass" width={280} height={280}
            style={{ display: 'block', margin: '0 auto 14px', borderRadius: 10 }}
          />
          <p style={{ textAlign: 'center', color: 'var(--text-muted)', fontSize: 13, margin: 0 }}>
            The same pass that was emailed to {showQr.email}.
          </p>
        </Modal>
      )}

      {scanning && (
        <Modal onClose={() => { setScanning(false); setScanned(null); }} title="Scan a pass">
          <Scanner onCode={(code) => checkIn(code, false)} />
          {scanned && (
            <div style={{ marginTop: 14 }}>
              {scanned.error ? <div style={errBox}>{scanned.error}</div> : (
                <div style={{ ...card, padding: 16 }}>
                  <b style={{ fontSize: 17, display: 'block' }}>{scanned.name}</b>
                  <span style={muted}>{scanned.designation}{scanned.organisation ? ` · ${scanned.organisation}` : ''}</span>
                  {scanned.plus_one && (
                    <p style={{ margin: '10px 0 0', fontSize: 13.5 }}>
                      Plus one: <b>{scanned.plus_one}</b>
                    </p>
                  )}
                  {scanned.already_arrived ? (
                    <p style={{ margin: '12px 0 0', color: '#b45309', fontWeight: 600, fontSize: 13.5 }}>
                      Already admitted at {fmt(scanned.arrived_at)}.
                    </p>
                  ) : (
                    <button style={{ ...btn, ...btnDark, width: '100%', marginTop: 14, justifyContent: 'center' }}
                            onClick={() => checkIn(scanned.pass || lastCodeRef.current, true)}>
                      <Check size={15} /> Admit
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </Modal>
      )}
    </div>
  );
}

/* The camera, or a typed code.
 *
 * BarcodeDetector is built into Chrome on Android, which is what a phone at a
 * door is most likely to be. Where it is missing (iOS Safari, Firefox) the box
 * below still works, and a USB scanner types into it like a keyboard. */
const lastCodeRef = { current: '' };

function Scanner({ onCode }) {
  const video = useRef(null);
  const [supported, setSupported] = useState(true);
  const [typed, setTyped] = useState('');

  useEffect(() => {
    if (!('BarcodeDetector' in window)) { setSupported(false); return undefined; }
    let stream, raf, stop = false;
    const det = new window.BarcodeDetector({ formats: ['qr_code'] });
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
        if (video.current) { video.current.srcObject = stream; await video.current.play(); }
        const tick = async () => {
          if (stop) return;
          try {
            const codes = await det.detect(video.current);
            if (codes.length) { lastCodeRef.current = codes[0].rawValue; onCode(codes[0].rawValue); stop = true; }
          } catch { /* a frame that cannot be read is not an error worth showing */ }
          if (!stop) raf = requestAnimationFrame(tick);
        };
        raf = requestAnimationFrame(tick);
      } catch { setSupported(false); }
    })();
    return () => {
      stop = true;
      if (raf) cancelAnimationFrame(raf);
      if (stream) stream.getTracks().forEach((t) => t.stop());
    };
  }, [onCode]);

  return (
    <div>
      {supported && (
        <video ref={video} playsInline muted
               style={{ width: '100%', borderRadius: 12, background: '#000', aspectRatio: '4/3', objectFit: 'cover' }} />
      )}
      <p style={{ color: 'var(--text-muted)', fontSize: 12.5, margin: supported ? '10px 0 8px' : '0 0 8px' }}>
        {supported ? 'Point the camera at the guest\'s QR, or paste the pass below.'
                   : 'This browser cannot use the camera. Scan with a handheld reader, or paste the pass.'}
      </p>
      <div style={{ display: 'flex', gap: 8 }}>
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Paste a pass"
               style={{ ...input, flex: 1 }}
               onKeyDown={(e) => { if (e.key === 'Enter' && typed.trim()) { lastCodeRef.current = typed.trim(); onCode(typed.trim()); } }} />
        <button style={{ ...btn, ...btnDark }} disabled={!typed.trim()}
                onClick={() => { lastCodeRef.current = typed.trim(); onCode(typed.trim()); }}>
          Check
        </button>
      </div>
    </div>
  );
}

function Modal({ title, children, onClose }) {
  useEffect(() => {
    const esc = (e) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', esc);
    return () => document.removeEventListener('keydown', esc);
  }, [onClose]);
  return (
    <div style={overlay} onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div style={{ ...card, width: 'min(460px, 100%)', padding: 20, maxHeight: '90vh', overflowY: 'auto' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
          <b style={{ fontSize: 16 }}>{title}</b>
          <button style={iconBtn} onClick={onClose}><X size={16} /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

function Stat({ icon, label, value, accent }) {
  return (
    <div style={{ ...card, padding: '14px 16px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 7, color: 'var(--text-muted)', fontSize: 12 }}>
        {icon} {label}
      </div>
      <b style={{ fontSize: 26, display: 'block', marginTop: 4, color: accent ? 'var(--primary)' : 'inherit' }}>
        {value}
      </b>
    </div>
  );
}

const wrap = { padding: '26px 30px', maxWidth: 1280, margin: '0 auto' };
const h1 = { fontSize: 24, fontWeight: 700, margin: 0 };
const sub = { color: 'var(--text-muted)', fontSize: 13, margin: '4px 0 0' };
const card = { background: 'var(--surface-container-lowest)', border: '1px solid var(--outline-variant)', borderRadius: 12 };
const stats = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 12, marginTop: 18 };
const btn = { display: 'inline-flex', alignItems: 'center', gap: 7, padding: '9px 14px', borderRadius: 9,
  border: '1px solid var(--outline-variant)', background: 'var(--surface-container-lowest)',
  fontSize: 13, fontWeight: 600, cursor: 'pointer', color: 'inherit' };
const btnDark = { background: 'var(--primary)', color: '#fff', border: 'none' };
const iconBtn = { ...btn, padding: 8 };
const input = { width: '100%', padding: '10px 12px', borderRadius: 9, fontSize: 14,
  border: '1px solid var(--outline-variant)', background: 'var(--surface-container-lowest)', color: 'inherit' };
const th = { textAlign: 'left', fontSize: 11, letterSpacing: '.08em', textTransform: 'uppercase',
  color: 'var(--text-muted)', padding: '12px 14px', fontWeight: 700, whiteSpace: 'nowrap' };
const td = { padding: '12px 14px', fontSize: 13.5, verticalAlign: 'top' };
const muted = { color: 'var(--text-muted)', fontSize: 12.5 };
const pill = { display: 'inline-flex', alignItems: 'center', gap: 5, padding: '3px 9px', borderRadius: 20,
  background: '#d1fae5', color: '#065f46', fontSize: 12, fontWeight: 700 };
const errBox = { padding: '11px 14px', borderRadius: 9, background: '#fee2e2', color: '#991b1b',
  fontSize: 13.5, margin: '0 0 14px' };
const overlay = { position: 'fixed', inset: 0, zIndex: 200, display: 'grid', placeItems: 'center',
  padding: 18, background: 'rgba(0,0,0,.5)' };
