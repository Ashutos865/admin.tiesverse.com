import { useState } from 'react';
import { Check, ExternalLink, FileSpreadsheet, Loader2, RefreshCw, X } from 'lucide-react';
import {
  connectContentSheet, disconnectContentSheet, syncContentSheet,
} from '../../apiClient';

const button = {
  display: 'inline-flex', alignItems: 'center', gap: 7, padding: '8px 12px',
  border: '1px solid var(--outline-variant)', borderRadius: 8,
  background: 'var(--surface-container-lowest)', color: 'var(--text-main)',
  fontSize: 13, fontWeight: 700, cursor: 'pointer',
};
const field = {
  padding: '9px 11px', border: '1px solid var(--outline-variant)',
  borderRadius: 7, background: 'var(--surface-container-lowest)',
  color: 'var(--text-main)', fontSize: 13, minWidth: 0, flex: '1 1 210px',
};

export default function ContentSheetPanel({ state, onChange, onClose }) {
  const [email, setEmail] = useState('');
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');

  const run = async (name, fn) => {
    setBusy(name);
    setMessage('');
    try {
      const result = await fn();
      if (result?.error) setMessage(result.error);
      return result;
    } catch (error) {
      setMessage(error.message || 'Could not reach the server.');
      return null;
    } finally {
      setBusy('');
    }
  };

  const connect = async () => {
    const result = await run('connect', () => connectContentSheet({
      share_with: email.trim(), sheet_url: url.trim(),
    }));
    if (result?.url && !result.error) {
      onChange({ ...state, connected: true, url: result.url });
      setMessage(result.shared === false
        ? `Connected ${result.rows} calendar items, but Google could not share the Sheet with ${email.trim()}. Check access in Google Drive.`
        : `Connected ${result.rows} calendar items.`);
    }
  };
  const sync = async () => {
    const result = await run('sync', syncContentSheet);
    if (!result) return;
    if (result.connected && !result.error) setMessage(`Updated ${result.rows} calendar items in the Sheet.`);
  };
  const disconnect = async () => {
    if (!window.confirm('Disconnect this Sheet? The spreadsheet will remain in Google Drive.')) return;
    const result = await run('disconnect', disconnectContentSheet);
    if (result && !result.error) {
      onChange({ ...state, connected: false, url: '' });
      setMessage('Sheet disconnected.');
    }
  };

  return (
    <section aria-label="Google Sheet connection" style={{
      borderTop: '1px solid var(--outline-variant)', borderBottom: '1px solid var(--outline-variant)',
      background: 'var(--surface-container-lowest)', padding: '14px 16px', marginBottom: 16,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 9, marginBottom: 12 }}>
        <FileSpreadsheet size={18} style={{ color: 'var(--primary)' }} />
        <strong style={{ fontSize: 14 }}>Google Sheet</strong>
        <span style={{ flex: 1 }} />
        <button type="button" onClick={onClose} title="Close Sheet settings" aria-label="Close Sheet settings"
          style={{ ...button, padding: 7 }}><X size={15} /></button>
      </div>
      {!state.configured ? (
        <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: 13 }}>
          Google Sheets access is not configured on the admin server yet.
        </p>
      ) : state.connected ? (
        <>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <a href={state.url} target="_blank" rel="noreferrer" style={{ ...button, textDecoration: 'none' }}>
              <ExternalLink size={15} /> Open Sheet
            </a>
            <button type="button" style={button} onClick={sync} disabled={!!busy}>
              {busy === 'sync' ? <Loader2 size={15} /> : <RefreshCw size={15} />} Sync now
            </button>
            <button type="button" style={button} onClick={disconnect} disabled={!!busy}>
              <X size={15} /> Disconnect
            </button>
          </div>
          <p style={{ margin: '10px 0 0', color: 'var(--text-muted)', fontSize: 12 }}>
            Calendar changes appear in this Sheet within five minutes. The calendar is the source of truth;
            changes made in the Sheet never update it. Sync now refreshes the Sheet immediately.
          </p>
        </>
      ) : (
        <>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <input type="email" aria-label="Share Sheet with" placeholder="Share with email (optional)"
              value={email} onChange={(e) => setEmail(e.target.value)} style={field} />
            <input type="url" aria-label="Existing Google Sheet URL" placeholder="Existing blank Sheet URL (optional)"
              value={url} onChange={(e) => setUrl(e.target.value)} style={field} />
            <button type="button" style={button} onClick={connect} disabled={!!busy}>
              {busy === 'connect' ? <Loader2 size={15} /> : <Check size={15} />} Connect Sheet
            </button>
          </div>
          <p style={{ margin: '9px 0 0', color: 'var(--text-muted)', fontSize: 12 }}>
            Leave the URL empty to create a Sheet in the connected Google account. Existing spreadsheets get a dedicated Content Calendar tab. Shared access is view-only.
          </p>
        </>
      )}
      {message && <p role="status" style={{ margin: '10px 0 0', fontSize: 13 }}>{message}</p>}
    </section>
  );
}
