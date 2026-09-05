import { useCallback, useEffect, useRef, useState } from 'react';
import { Mail, Send } from 'lucide-react';
import { announcePreview, announceSend } from '../apiClient';

/**
 * Tell subscribers about ONE published item.
 *
 * Two presses, in the order that keeps a mistake cheap: "Test mail" sends a
 * single copy to whoever is signed in so the email can be read before anybody
 * else sees it, then "Broadcast" asks for confirmation and sends it to the
 * list. Nothing goes out automatically, so an item is announced only when
 * somebody here decides it should be.
 *
 * kind: blog | research | media | tech | article    itemRef: slug or id
 *
 * `itemRef`, not `ref`: React reserves `ref` and it would never reach here.
 */
export default function AnnounceButtons({ kind, itemRef, testTo = '', compact = false }) {
  const [busy, setBusy] = useState('');
  const [note, setNote] = useState('');
  const [progress, setProgress] = useState(null);
  const [stats, setStats] = useState(null);
  const timer = useRef(null);

  // The "Plain edition" switch, ON by default. Plain sends the
  // Primary-friendly version: a short note from a named person with one bare
  // link - no picture, no buttons, no open or click tracking - and a
  // title-only subject. Off sends the designed edition with its counters.
  // Both choices are remembered in this browser.
  const remembered = (key, fallback) => {
    try { const v = window.localStorage.getItem(key); return v === null ? fallback : v; } catch { return fallback; }
  };
  // Three editions. "light" is the default: the designed look - picture,
  // buttons, styled unsubscribe bar - with everything the reader never sees
  // removed (open pixel, counting redirects, utm_ tags, list headers,
  // separate Reply-To), a title-only subject and a chosen sender.
  // "designed" is the original with open/click counts; "plain" is a
  // text-only note from a person, the strongest case for the Primary tab.
  const MODES = [
    ['light', 'Designed, no tracking'],
    ['designed', 'Designed + open/click counts'],
    ['plain', 'Plain text note'],
  ];
  const [mode, setMode] = useState(() => {
    const m = remembered('announce.mode', '');
    if (m) return m;
    return remembered('announce.plain', '') === '1' ? 'plain' : 'light';   // older switch
  });
  const [fromName, setFromName] = useState(() => remembered('announce.from', ''));
  // The address the plain edition is sent from. Gmail learns per sender, and
  // mail@tiesverse.com carries a long promotional-tab history; a person's own
  // mailbox on the domain does not. Must be on tiesverse.com (the server
  // refuses anything else and falls back to the default), and it is also
  // where replies land, so it should be a mailbox somebody reads.
  const [fromEmail, setFromEmail] = useState(() => remembered('announce.from_email', ''));
  const remember = (key, value) => { try { window.localStorage.setItem(key, value); } catch { /* private mode */ } };
  const editionArgs = () => ({ mode, from_name: fromName.trim(), from_email: fromEmail.trim() });
  const modeLabel = (MODES.find(([k]) => k === mode) || MODES[0])[1];

  const say = (m) => { setNote(m); window.setTimeout(() => setNote(''), 6000); };

  // While a send is in flight the row shows how far it has got. The worker
  // does the sending on the server, so this is only a window onto it: closing
  // the page stops the watching, never the send.
  const check = useCallback(async () => {
    const res = await announcePreview({ kind, ref: itemRef });
    if (res?.error) return null;
    setProgress(res.progress || null);
    setStats(res.engagement || null);
    return res.progress || null;
  }, [kind, itemRef]);

  useEffect(() => { check(); }, [check]);

  useEffect(() => {
    const live = progress && (progress.status === 'queued' || progress.status === 'running');
    window.clearTimeout(timer.current);
    if (live) timer.current = window.setTimeout(check, 5000);
    return () => window.clearTimeout(timer.current);
  }, [progress, check]);

  const test = async () => {
    const to = testTo || window.prompt('Send the test copy to which address?', '');
    if (!to) return;
    setBusy('test');
    const res = await announceSend({ kind, ref: itemRef, test_to: to.trim(), ...editionArgs() });
    setBusy('');
    if (res?.error) return say(res.error);
    say(res?.sent ? `${modeLabel} - test sent to ${res.to}. It would reach ${res.would_reach} subscriber${res.would_reach === 1 ? '' : 's'}.`
                  : 'The test could not be sent.');
  };

  const broadcast = async () => {
    setBusy('peek');
    const peek = await announcePreview({ kind, ref: itemRef });
    setBusy('');
    if (peek?.error) return say(peek.error);
    const n = peek?.to_send ?? 0;
    if (!n) return say(peek?.already_sent ? 'Every subscriber has already had this one.' : 'No subscribers yet.');
    const who = fromName.trim() ? ` from ${fromName.trim()}` : '';
    const edition = mode === 'designed'
      ? 'Designed edition, with the open/click counters'
      : mode === 'plain'
        ? `Plain text note${who}, no picture or buttons, no open/click counts`
        : `Designed edition${who}, no tracking (no open/click counts)`;
    if (!window.confirm(`Email "${peek.item?.title || 'this item'}" to ${n} subscriber${n === 1 ? '' : 's'}?\n\n${edition}.\n\nThis cannot be unsent.`)) return;
    setBusy('send');
    const res = await announceSend({ kind, ref: itemRef, ...editionArgs() });
    setBusy('');
    if (res?.error) return say(res.error);
    say(res.message || `Sending to ${res.total} people in the background.`);
    check();
  };

  const btn = {
    display: 'inline-flex', alignItems: 'center', gap: 6,
    height: compact ? 28 : 32, padding: compact ? '0 9px' : '0 12px',
    border: '1px solid var(--outline-variant)', borderRadius: 8, background: 'var(--surface)',
    color: 'var(--text-main)', font: 'inherit', fontSize: compact ? 11.5 : 12.5, fontWeight: 700,
    cursor: 'pointer', whiteSpace: 'nowrap',
  };

  const bar = () => {
    if (!progress || !progress.total) return null;
    const done = (progress.sent || 0) + (progress.failed || 0) + (progress.skipped || 0);
    const pct = Math.min(100, Math.round((done / progress.total) * 100));
    const live = progress.status === 'queued' || progress.status === 'running';
    const label = progress.status === 'done'
      ? `Sent to ${(progress.sent || 0).toLocaleString()} of ${progress.total.toLocaleString()}`
      : progress.status === 'queued'
        ? `Queued: 0 / ${progress.total.toLocaleString()}`
        : progress.status === 'running'
          ? `Sending ${done.toLocaleString()} / ${progress.total.toLocaleString()}`
          : `${progress.status}: ${done.toLocaleString()} / ${progress.total.toLocaleString()}`;
    return (
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}
            title={progress.failed ? `${progress.failed} could not be delivered` : ''}>
        <span style={{ width: 78, height: 6, borderRadius: 4, background: 'var(--outline-variant)', overflow: 'hidden' }}>
          <span style={{ display: 'block', width: `${pct}%`, height: '100%',
                         background: live ? 'var(--primary, #fe7a00)' : '#16a34a',
                         transition: 'width .4s ease' }} />
        </span>
        <span style={{ fontSize: 11.5, fontWeight: 700, color: live ? 'var(--primary, #fe7a00)' : 'var(--text-muted)' }}>
          {label}
        </span>
        {progress.failed > 0 && (
          <span style={{ fontSize: 11, color: '#b91c1c', fontWeight: 700 }}>{progress.failed} failed</span>
        )}
      </span>
    );
  };

  // What the send achieved, once it has finished. Percentages are of the
  // number actually delivered, which is the only honest denominator.
  const results = () => {
    if (!stats || !stats.sent) return null;
    if (progress && (progress.status === 'queued' || progress.status === 'running')) return null;
    const chip = (label, value, extra) => (
      <span style={{ display: 'inline-flex', alignItems: 'baseline', gap: 4 }}>
        <strong style={{ fontSize: 12, color: 'var(--text-main)' }}>{value}</strong>
        <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>{label}{extra}</span>
      </span>
    );
    return (
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10, flexWrap: 'wrap',
                     padding: '3px 10px', borderRadius: 20, background: 'var(--surface-container-low)' }}
            title={Object.entries(stats.clicks_by_placement || {})
              .map(([k, v]) => `${k}: ${v}`).join(', ') || 'No clicks recorded yet'}>
        {chip('sent', stats.sent.toLocaleString(), '')}
        {chip('opened', stats.opens.toLocaleString(), ` (${stats.open_rate}%)`)}
        {chip('clicked', stats.clicks.toLocaleString(), ` (${stats.click_rate}%)`)}
      </span>
    );
  };

  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
      {/* Which edition goes out. Plain is the default because the aim is the
          Primary tab: the designed edition's picture, buttons and counters
          are exactly what Gmail files under Promotions. */}
      <select value={mode} disabled={!!busy}
              onChange={(e) => { setMode(e.target.value); remember('announce.mode', e.target.value); }}
              title={'Designed, no tracking: the picture, buttons and unsubscribe bar, with the open pixel, counting redirects, utm_ tags, list headers and separate Reply-To removed, a title-only subject and a chosen sender. No open/click counts.\n' +
                     'Designed + counts: the original, with everything above included.\n' +
                     'Plain text note: a text-only note from a person - the strongest case for the Primary tab.'}
              style={{ height: compact ? 28 : 32, padding: '0 8px', border: '1px solid var(--outline-variant)',
                       borderRadius: 8, background: 'var(--surface)', color: 'var(--text-main)',
                       font: 'inherit', fontSize: compact ? 11.5 : 12.5, fontWeight: 700 }}>
        {MODES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
      </select>
      {mode !== 'designed' && (
        <>
          <input type="text" value={fromName} placeholder="From name (e.g. the editor)" disabled={!!busy}
                 onChange={(e) => { setFromName(e.target.value); remember('announce.from', e.target.value); }}
                 title="Sent as this person. Leave blank to send as Tiesverse."
                 style={{ height: compact ? 28 : 32, padding: '0 9px', border: '1px solid var(--outline-variant)',
                          borderRadius: 8, background: 'var(--surface)', color: 'var(--text-main)',
                          font: 'inherit', fontSize: compact ? 11.5 : 12.5, width: 170 }} />
          <input type="email" value={fromEmail} placeholder="From address @tiesverse.com" disabled={!!busy}
                 onChange={(e) => { setFromEmail(e.target.value); remember('announce.from_email', e.target.value); }}
                 title="Must be on tiesverse.com; replies land here, so use a mailbox somebody reads. Blank = mail@tiesverse.com, which Gmail already knows as a newsletter sender."
                 style={{ height: compact ? 28 : 32, padding: '0 9px', border: '1px solid var(--outline-variant)',
                          borderRadius: 8, background: 'var(--surface)', color: 'var(--text-main)',
                          font: 'inherit', fontSize: compact ? 11.5 : 12.5, width: 210 }} />
        </>
      )}
      <button type="button" style={btn} onClick={test} disabled={!!busy}
              title="Send one copy to an address so you can read it first">
        <Mail size={13} /> {busy === 'test' ? 'Sending…' : 'Test mail'}
      </button>
      <button type="button" style={{ ...btn, color: 'var(--primary, #fe7a00)' }} onClick={broadcast} disabled={!!busy}
              title="Email this item to every newsletter subscriber">
        <Send size={13} /> {busy === 'send' ? 'Sending…' : busy === 'peek' ? 'Checking…' : 'Broadcast'}
      </button>
      {bar()}
      {results()}
      {note && <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>{note}</span>}
    </span>
  );
}
