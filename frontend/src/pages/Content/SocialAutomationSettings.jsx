import { useEffect, useState } from 'react';
import { Save, Settings2 } from 'lucide-react';
import { getSocialSettings, saveSocialSettings } from '../../apiClient';

export default function SocialAutomationSettings({ onSaved, setNotice }) {
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    getSocialSettings().then((result) => {
      if (!active) return;
      if (result?.error) setNotice(result.error);
      else setDraft({ ...result, ai_key: '', clear_ai_key: false });
    }).catch(() => setNotice('Could not load automation settings.'));
    return () => { active = false; };
  }, [setNotice]);
  const change = (values) => setDraft((current) => ({ ...current, ...values }));
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      const result = await saveSocialSettings({
        enabled: draft.enabled, sync_interval_minutes: Number(draft.sync_interval_minutes),
        monthly_upload_limit: Number(draft.monthly_upload_limit), ai_daily_limit: Number(draft.ai_daily_limit),
        ai_model: draft.ai_model, ai_key: draft.ai_key, clear_ai_key: draft.clear_ai_key,
        system_prompt: draft.system_prompt,
      });
      if (result?.error || result?.detail || !('enabled' in (result || {}))) {
        setNotice(result.error || result.detail || 'Check the settings values.');
      } else {
        setDraft({ ...result, ai_key: '', clear_ai_key: false });
        setNotice('Automation settings saved.');
        onSaved();
      }
    } catch { setNotice('Could not save automation settings.'); }
    finally { setBusy(false); }
  };
  if (!draft) return <div className="social-empty">Loading settings...</div>;
  return <form className="social-settings-form" onSubmit={save}>
    <section className="social-manage-section">
      <div className="social-section-head"><h2>Automation</h2>
        <label className="social-switch"><input type="checkbox" checked={draft.enabled} onChange={(event) => change({ enabled: event.target.checked })} />{draft.enabled ? 'On' : 'Off'}</label>
      </div>
      <div className="social-settings-grid">
        <label>Instagram check interval, minutes<input type="number" min="5" max="60" required value={draft.sync_interval_minutes} onChange={(event) => change({ sync_interval_minutes: event.target.value })} /></label>
        <label>Monthly upload cap<input type="number" min="0" max="1000" required value={draft.monthly_upload_limit} onChange={(event) => change({ monthly_upload_limit: event.target.value })} /></label>
        <label>Daily AI request cap<input type="number" min="1" max="100" required value={draft.ai_daily_limit} onChange={(event) => change({ ai_daily_limit: event.target.value })} /></label>
      </div>
      <p className="social-meta">Last check: {draft.last_discovery_at ? new Date(draft.last_discovery_at).toLocaleString() : 'Not run'}</p>
    </section>
    <section className="social-manage-section">
      <div className="social-section-head"><h2>OpenRouter metadata</h2><span className={`social-state ${draft.ai_configured ? 'ready' : ''}`}>{draft.ai_configured ? 'Key saved' : 'Key needed'}</span></div>
      <div className="social-settings-grid">
        <label>Free model<input required value={draft.ai_model} maxLength={200} placeholder="openrouter/free" onChange={(event) => change({ ai_model: event.target.value })} /></label>
        <label>API key<input type="password" autoComplete="new-password" maxLength={1000} value={draft.ai_key} onChange={(event) => change({ ai_key: event.target.value })} /></label>
      </div>
      {draft.ai_configured && <label className="social-check"><input type="checkbox" checked={draft.clear_ai_key} onChange={(event) => change({ clear_ai_key: event.target.checked })} />Remove saved key</label>}
      <details className="social-prompt-editor"><summary><Settings2 size={16} /> System prompt</summary>
        <label htmlFor="social-system-prompt">Metadata instructions</label>
        <textarea id="social-system-prompt" rows={14} maxLength={12000} value={draft.system_prompt} onChange={(event) => change({ system_prompt: event.target.value })} />
      </details>
    </section>
    <div className="social-actions"><button className="social-button primary" type="submit" disabled={busy}><Save size={16} />Save settings</button></div>
  </form>;
}
