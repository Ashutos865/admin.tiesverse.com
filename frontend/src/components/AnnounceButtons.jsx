import { useState } from 'react';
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

  const say = (m) => { setNote(m); window.setTimeout(() => setNote(''), 6000); };

  const test = async () => {
    const to = testTo || window.prompt('Send the test copy to which address?', '');
    if (!to) return;
    setBusy('test');
    const res = await announceSend({ kind, ref: itemRef, test_to: to.trim() });
    setBusy('');
    if (res?.error) return say(res.error);
    say(res?.sent ? `Test sent to ${res.to}. It would reach ${res.would_reach} subscriber${res.would_reach === 1 ? '' : 's'}.`
                  : 'The test could not be sent.');
  };

  const broadcast = async () => {
    setBusy('peek');
    const peek = await announcePreview({ kind, ref: itemRef });
    setBusy('');
    if (peek?.error) return say(peek.error);
    const n = peek?.to_send ?? 0;
    if (!n) return say(peek?.already_sent ? 'Every subscriber has already had this one.' : 'No subscribers yet.');
    if (!window.confirm(`Email "${peek.item?.title || 'this item'}" to ${n} subscriber${n === 1 ? '' : 's'}?\n\nThis cannot be unsent.`)) return;
    setBusy('send');
    const res = await announceSend({ kind, ref: itemRef });
    setBusy('');
    if (res?.error) return say(res.error);
    say(`Sent to ${res.sent} subscriber${res.sent === 1 ? '' : 's'}${res.failed ? `, ${res.failed} failed` : ''}.`);
  };

  const btn = {
    display: 'inline-flex', alignItems: 'center', gap: 6,
    height: compact ? 28 : 32, padding: compact ? '0 9px' : '0 12px',
    border: '1px solid var(--outline-variant)', borderRadius: 8, background: 'var(--surface)',
    color: 'var(--text-main)', font: 'inherit', fontSize: compact ? 11.5 : 12.5, fontWeight: 700,
    cursor: 'pointer', whiteSpace: 'nowrap',
  };

  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
      <button type="button" style={btn} onClick={test} disabled={!!busy}
              title="Send one copy to an address so you can read it first">
        <Mail size={13} /> {busy === 'test' ? 'Sending…' : 'Test mail'}
      </button>
      <button type="button" style={{ ...btn, color: 'var(--primary, #fe7a00)' }} onClick={broadcast} disabled={!!busy}
              title="Email this item to every newsletter subscriber">
        <Send size={13} /> {busy === 'send' ? 'Sending…' : busy === 'peek' ? 'Checking…' : 'Broadcast'}
      </button>
      {note && <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>{note}</span>}
    </span>
  );
}
