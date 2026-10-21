import { useEffect, useMemo, useRef, useState } from 'react';
import { Bell, Send, Users, Clock, AlertTriangle, Check, Upload, Volume2 } from 'lucide-react';
import {
  getPushRecipients, getPushBroadcasts, sendPushBroadcast,
  getNotificationTones, uploadNotificationTone, fetchNotificationTone,
} from '../../apiClient';

/* Sending a notification to people's phones, by hand.
 *
 * Superadmin only. The sidebar hides it from everybody else and the server
 * refuses them as well — hiding a button is not security.
 *
 * The one thing this screen must get right: a notification cannot be recalled.
 * So it never sends on a single click. It says how many phones will receive it,
 * in words, and waits for a second, deliberate confirmation.
 */

// Android trims beyond roughly these. The counters warn before the server does.
const MAX_TITLE = 65;
const MAX_BODY = 240;
const MAX_TONE_BYTES = 512 * 1024;

export default function PushNotifications() {
  const [people, setPeople] = useState(null);
  const [totals, setTotals] = useState({ withApp: 0, members: 0 });
  const [history, setHistory] = useState([]);
  const [chosen, setChosen] = useState(new Set());
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const [denied, setDenied] = useState(false);
  const [tone, setTone] = useState(null);
  const [toneHistory, setToneHistory] = useState([]);
  const [toneUrl, setToneUrl] = useState(null);
  const [toneBusy, setToneBusy] = useState(false);
  const [toneMsg, setToneMsg] = useState(null);
  const toneInput = useRef(null);
  const toneObjectUrl = useRef(null);

  const loadTone = async () => {
    const result = await getNotificationTones();
    if (result?.error) return;
    setTone(result.current || null);
    setToneHistory(result.tones || []);
    const nextUrl = await fetchNotificationTone();
    if (toneObjectUrl.current) URL.revokeObjectURL(toneObjectUrl.current);
    toneObjectUrl.current = nextUrl;
    setToneUrl(nextUrl);
  };

  const load = async () => {
    const r = await getPushRecipients();
    if (r?.error) { setDenied(true); setPeople([]); return; }
    setPeople(r.people || []);
    setTotals({ withApp: r.total_with_app || 0, members: r.total_members || 0 });
    const h = await getPushBroadcasts();
    if (!h?.error) setHistory(h.sent || []);
    await loadTone();
  };

  useEffect(() => {
    load();
    return () => {
      if (toneObjectUrl.current) URL.revokeObjectURL(toneObjectUrl.current);
    };
  }, []);

  const phonesChosen = useMemo(
    () => (people || []).filter((p) => chosen.has(p.member_id))
      .reduce((n, p) => n + p.devices, 0),
    [people, chosen],
  );

  const toggle = (id) => setChosen((s) => {
    const next = new Set(s);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  const allChosen = people?.length > 0 && chosen.size === people.length;
  const toggleAll = () => setChosen(allChosen ? new Set() : new Set((people || []).map((p) => p.member_id)));

  const ready = title.trim() && body.trim() && chosen.size > 0
    && title.length <= MAX_TITLE && body.length <= MAX_BODY;

  const send = async () => {
    setBusy(true);
    setMsg(null);
    const r = await sendPushBroadcast({
      title: title.trim(),
      body: body.trim(),
      member_ids: [...chosen],
    });
    setBusy(false);
    setConfirming(false);
    if (r?.error) { setMsg({ type: 'error', text: r.error }); return; }
    setMsg({
      type: 'ok',
      text: `Sent to ${r.reached} of ${r.targeted} phone${r.targeted === 1 ? '' : 's'}.`,
    });
    setTitle(''); setBody(''); setChosen(new Set());
    load();
  };

  const changeTone = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (file.size > MAX_TONE_BYTES) {
      setToneMsg({ type: 'error', text: 'Choose an MP3, OGG, or WAV under 512 KB.' });
      return;
    }
    setToneBusy(true);
    setToneMsg(null);
    const result = await uploadNotificationTone(file);
    setToneBusy(false);
    if (result?.error) {
      setToneMsg({ type: 'error', text: result.error });
      return;
    }
    setToneMsg({ type: 'ok', text: 'Sound updated. Phones will download it automatically.' });
    await loadTone();
  };

  const card = {
    background: 'var(--surface)', border: '1px solid var(--border)',
    borderRadius: 12, padding: 18,
  };
  const input = {
    width: '100%', padding: '10px 12px', borderRadius: 8, fontSize: 14,
    border: '1px solid var(--border)', background: 'var(--bg)', color: 'var(--text)',
  };
  const label = {
    display: 'block', fontSize: 12, fontWeight: 700, marginBottom: 6,
    color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '.04em',
  };

  if (denied) {
    return (
      <div style={{ ...card, maxWidth: 520, margin: '40px auto', textAlign: 'center' }}>
        <AlertTriangle size={22} style={{ color: 'var(--primary)' }} />
        <h2 style={{ fontSize: 17, margin: '10px 0 6px' }}>Only a superadmin can send notifications</h2>
        <p style={{ color: 'var(--text-muted)', fontSize: 14, margin: 0 }}>
          Ask a founder if something needs to go out to the team&apos;s phones.
        </p>
      </div>
    );
  }

  return (
    <div style={{ maxWidth: 1100, margin: '0 auto', padding: '0 4px 40px' }}>
      <header style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
        <Bell size={20} style={{ color: 'var(--primary)' }} />
        <h1 style={{ fontSize: 20, margin: 0 }}>Send a notification</h1>
      </header>
      <p style={{ color: 'var(--text-muted)', fontSize: 13.5, margin: '0 0 20px' }}>
        Goes straight to the phones of the people you choose. It cannot be recalled
        once sent, and only reaches people who have the app installed.
      </p>

      {msg && (
        <div style={{
          padding: '10px 14px', borderRadius: 8, marginBottom: 16, fontSize: 13.5, fontWeight: 600,
          background: msg.type === 'error' ? 'rgba(185,28,28,.1)' : 'rgba(6,122,80,.1)',
          color: msg.type === 'error' ? '#b91c1c' : '#067a50',
        }}>{msg.text}</div>
      )}

      <section style={{ ...card, marginBottom: 18 }} aria-labelledby="notification-sound-heading">
        <div style={{ display: 'flex', gap: 16, alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap' }}>
          <div style={{ minWidth: 220, flex: 1 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Volume2 size={18} style={{ color: 'var(--primary)' }} />
              <h2 id="notification-sound-heading" style={{ fontSize: 16, margin: 0 }}>Notification sound</h2>
            </div>
            <p style={{ color: 'var(--text-muted)', fontSize: 13, margin: '5px 0 0' }}>
              {tone ? `${tone.filename} · ${Math.max(1, Math.round((tone.size_bytes || 0) / 1024))} KB${tone.built_in ? ' · app default' : ` · version ${tone.version}`}` : 'Loading the active sound…'}
            </p>
          </div>
          {toneUrl && <audio controls preload="metadata" src={toneUrl} style={{ height: 38, maxWidth: '100%' }} />}
          <input ref={toneInput} type="file" accept="audio/mpeg,audio/mp3,audio/ogg,audio/wav" hidden onChange={changeTone} />
          <button
            type="button" onClick={() => toneInput.current?.click()} disabled={toneBusy}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 8, padding: '10px 16px', borderRadius: 9,
              border: '1px solid var(--border)', background: 'var(--bg)', color: 'var(--text)',
              fontSize: 13.5, fontWeight: 700, cursor: toneBusy ? 'wait' : 'pointer' }}
          >
            <Upload size={15} /> {toneBusy ? 'Uploading…' : 'Replace sound'}
          </button>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: 12, margin: '10px 0 0' }}>
          MP3, OGG, or WAV, up to 512 KB. The app checks for a new version at sign-in, resume, and notification delivery.
          {toneHistory.length > 0 && ` ${toneHistory.length} uploaded version${toneHistory.length === 1 ? '' : 's'} kept in history.`}
        </p>
        {toneMsg && <p role="status" style={{ margin: '8px 0 0', fontSize: 12.5, fontWeight: 600,
          color: toneMsg.type === 'error' ? '#b91c1c' : '#067a50' }}>{toneMsg.text}</p>}
      </section>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) minmax(0,340px)', gap: 18, alignItems: 'start' }}>
        {/* ── what it says ───────────────────────────────────────────── */}
        <div style={card}>
          <label style={label}>Title</label>
          <input
            style={input} value={title} maxLength={MAX_TITLE + 20}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Shown in bold on the lock screen"
          />
          <p style={{
            fontSize: 11.5, margin: '5px 0 16px',
            color: title.length > MAX_TITLE ? '#b91c1c' : 'var(--text-muted)',
          }}>
            {title.length}/{MAX_TITLE}
            {title.length > MAX_TITLE && ' — too long, Android will cut it'}
          </p>

          <label style={label}>Message</label>
          <textarea
            style={{ ...input, minHeight: 96, resize: 'vertical', lineHeight: 1.5 }}
            value={body} maxLength={MAX_BODY + 60}
            onChange={(e) => setBody(e.target.value)}
            placeholder="The line underneath. Keep it short — a phone shows about two lines."
          />
          <p style={{
            fontSize: 11.5, margin: '5px 0 16px',
            color: body.length > MAX_BODY ? '#b91c1c' : 'var(--text-muted)',
          }}>
            {body.length}/{MAX_BODY}
            {body.length > MAX_BODY && ' — too long, Android will cut it'}
          </p>

          {/* What it will look like. Cheap to build, and it stops most
              mistakes before they reach anybody's phone. */}
          {(title || body) && (
            <>
              <label style={label}>How it will look</label>
              <div style={{
                border: '1px solid var(--border)', borderRadius: 10, padding: '11px 13px',
                background: 'var(--bg)', marginBottom: 18,
              }}>
                <div style={{ fontSize: 11, color: 'var(--text-muted)', marginBottom: 3 }}>.ties · now</div>
                <div style={{ fontSize: 14, fontWeight: 700, lineHeight: 1.3 }}>
                  {title.slice(0, MAX_TITLE) || 'Title'}
                </div>
                <div style={{
                  fontSize: 13, color: 'var(--text-muted)', lineHeight: 1.4,
                  display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden',
                }}>
                  {body.slice(0, MAX_BODY) || 'Message'}
                </div>
              </div>
            </>
          )}

          {!confirming ? (
            <button
              onClick={() => setConfirming(true)}
              disabled={!ready}
              style={{
                display: 'inline-flex', alignItems: 'center', gap: 8,
                padding: '10px 18px', borderRadius: 9, border: 'none', fontSize: 14, fontWeight: 700,
                background: ready ? 'var(--primary)' : 'var(--border)',
                color: ready ? '#fff' : 'var(--text-muted)',
                cursor: ready ? 'pointer' : 'not-allowed',
              }}
            >
              <Send size={15} /> Send
            </button>
          ) : (
            <div style={{
              border: '1px solid rgba(185,28,28,.35)', borderRadius: 10, padding: 14,
              background: 'rgba(185,28,28,.06)',
            }}>
              <p style={{ margin: '0 0 12px', fontSize: 13.5, fontWeight: 600 }}>
                This will go to {phonesChosen} phone{phonesChosen === 1 ? '' : 's'},
                belonging to {chosen.size} {chosen.size === 1 ? 'person' : 'people'}.
                It cannot be recalled.
              </p>
              <div style={{ display: 'flex', gap: 8 }}>
                <button
                  onClick={() => setConfirming(false)} disabled={busy}
                  style={{ padding: '9px 16px', borderRadius: 8, fontSize: 13.5, fontWeight: 600,
                    border: '1px solid var(--border)', background: 'var(--bg)', color: 'var(--text)', cursor: 'pointer' }}
                >
                  Cancel
                </button>
                <button
                  onClick={send} disabled={busy}
                  style={{ padding: '9px 16px', borderRadius: 8, fontSize: 13.5, fontWeight: 700,
                    border: 'none', background: '#b91c1c', color: '#fff', cursor: 'pointer' }}
                >
                  {busy ? 'Sending…' : 'Yes, send it'}
                </button>
              </div>
            </div>
          )}
        </div>

        {/* ── who it goes to ─────────────────────────────────────────── */}
        <div style={card}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 4 }}>
            <label style={{ ...label, marginBottom: 0 }}>
              <Users size={12} style={{ verticalAlign: -1, marginRight: 5 }} />
              Who it goes to
            </label>
            {people?.length > 0 && (
              <button
                onClick={toggleAll}
                style={{ background: 'none', border: 'none', color: 'var(--primary)',
                  fontSize: 12.5, fontWeight: 700, cursor: 'pointer', padding: 0 }}
              >
                {allChosen ? 'Clear' : 'Everyone'}
              </button>
            )}
          </div>
          <p style={{ fontSize: 12, color: 'var(--text-muted)', margin: '0 0 12px' }}>
            {totals.withApp} of {totals.members} have the app.
          </p>

          {people === null && <p style={{ color: 'var(--text-muted)', fontSize: 13 }}>Loading…</p>}
          {people?.length === 0 && (
            <p style={{ color: 'var(--text-muted)', fontSize: 13 }}>
              Nobody has installed the app yet, so there is nowhere to send.
            </p>
          )}

          <div style={{ maxHeight: 380, overflowY: 'auto', margin: '0 -4px' }}>
            {(people || []).map((p) => (
              <label
                key={p.member_id}
                style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '9px 4px',
                  borderBottom: '1px solid var(--border)', cursor: 'pointer', fontSize: 13.5 }}
              >
                <input
                  type="checkbox" checked={chosen.has(p.member_id)}
                  onChange={() => toggle(p.member_id)}
                  style={{ width: 16, height: 16, accentColor: 'var(--primary)' }}
                />
                <span style={{ flex: 1, minWidth: 0 }}>
                  <span style={{ display: 'block', fontWeight: 600 }}>{p.name}</span>
                  <span style={{ display: 'block', fontSize: 11.5, color: 'var(--text-muted)' }}>
                    {p.devices > 1 ? `${p.devices} phones` : (p.device_names[0] || 'phone')}
                  </span>
                </span>
              </label>
            ))}
          </div>
        </div>
      </div>

      {/* ── what has been sent ───────────────────────────────────────── */}
      {history.length > 0 && (
        <div style={{ ...card, marginTop: 18 }}>
          <label style={label}>
            <Clock size={12} style={{ verticalAlign: -1, marginRight: 5 }} />
            Already sent
          </label>
          {history.map((h) => (
            <div key={h.id} style={{ padding: '11px 0', borderBottom: '1px solid var(--border)' }}>
              <div style={{ display: 'flex', gap: 10, alignItems: 'baseline', flexWrap: 'wrap' }}>
                <strong style={{ fontSize: 13.5 }}>{h.title}</strong>
                <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                  {new Date(h.at).toLocaleString('en-IN', {
                    day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}
                  {' · '}{h.by}
                </span>
                <span style={{ fontSize: 11.5, marginLeft: 'auto',
                  color: h.reached === h.targeted ? '#067a50' : '#b45309' }}>
                  <Check size={11} style={{ verticalAlign: -1 }} /> {h.reached}/{h.targeted} phones
                </span>
              </div>
              <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--text-muted)' }}>{h.body}</p>
              {h.recipients?.length > 0 && (
                <p style={{ margin: '4px 0 0', fontSize: 11.5, color: 'var(--text-muted)' }}>
                  {h.recipients.join(', ')}
                </p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
