import { Check, Plus, Settings2, Unplug, X } from 'lucide-react';

export default function SocialConnections({
  connections, appDraft, setAppDraft, routeDraft, setRouteDraft, busy,
  saveApp, connect, addRoute, manageRoute, removeRoute, disconnect,
}) {
  const accounts = connections.accounts || [];
  const routes = connections.routes || [];
  const sources = accounts.filter((account) => account.provider === 'instagram' && account.connected);
  const destinations = accounts.filter((account) => account.provider === 'youtube' && account.connected);

  return <div className="social-manage">
    {!connections.encryption_ready && <div className="social-notice">Server encryption key is not configured. Ask the server administrator to set SOCIAL_TOKEN_ENCRYPTION_KEY.</div>}

    <section className="social-manage-section" aria-labelledby="social-accounts-heading">
      <div className="social-section-head">
        <h2 id="social-accounts-heading">Connected accounts</h2>
        <div className="social-actions">
          <button type="button" className="social-button" disabled={busy || !connections.apps?.instagram?.configured || !connections.encryption_ready} onClick={() => connect('instagram')}><Plus size={16} /> Instagram</button>
          <button type="button" className="social-button" disabled={busy || !connections.apps?.youtube?.configured || !connections.encryption_ready} onClick={() => connect('youtube')}><Plus size={16} /> YouTube</button>
        </div>
      </div>
      {accounts.length === 0 ? <p className="social-muted">No accounts connected.</p> :
        <div className="social-account-list">{accounts.map((account) => <div className="social-account-row" key={account.id}>
          <div><strong>{account.display_name}</strong><small>{account.provider === 'youtube' ? 'YouTube channel' : 'Instagram'} · {account.provider_id}</small></div>
          <span className={`social-state ${account.connected && (!account.expires_at || new Date(account.expires_at) > new Date()) ? 'ready' : ''}`}>
            {!account.connected ? 'Disconnected' : account.expires_at && new Date(account.expires_at) <= new Date() ? 'Expired' : 'Connected'}
          </span>
          {account.connected && <button type="button" className="social-icon-button" title={`Disconnect ${account.display_name}`} aria-label={`Disconnect ${account.display_name}`} disabled={busy} onClick={() => disconnect(account)}><Unplug size={16} /></button>}
        </div>)}</div>}
    </section>

    <section className="social-manage-section" aria-labelledby="social-routes-heading">
      <div className="social-section-head"><h2 id="social-routes-heading">Publishing routes</h2></div>
      <div className="social-route-form">
        <label>Instagram source<select value={routeDraft.source_id} onChange={(event) => setRouteDraft((current) => ({ ...current, source_id: event.target.value }))}>
          <option value="">Select account</option>{sources.map((account) => <option key={account.id} value={account.id}>{account.display_name}</option>)}
        </select></label>
        <label>YouTube destination<select value={routeDraft.destination_id} onChange={(event) => setRouteDraft((current) => ({ ...current, destination_id: event.target.value }))}>
          <option value="">Select channel</option>{destinations.map((account) => <option key={account.id} value={account.id}>{account.display_name}</option>)}
        </select></label>
        <button type="button" className="social-button" disabled={busy || !routeDraft.source_id || !routeDraft.destination_id} onClick={addRoute}><Plus size={16} /> Add route</button>
      </div>
      {routes.length === 0 ? <p className="social-muted">No routes yet.</p> :
        <div className="social-route-list">{routes.map((route) => <div className="social-route-row" key={route.id}>
          <div><strong>{route.source_name} <span aria-hidden="true">→</span> {route.destination_name}</strong><small>{route.publication_count} posts · {route.enabled ? 'New posts only' : 'Paused'}</small></div>
          <label className="social-switch"><input type="checkbox" checked={route.enabled} disabled={busy} onChange={(event) => manageRoute(route.id, event.target.checked)} /> <span>{route.enabled ? 'On' : 'Off'}</span></label>
          {!route.publication_count && <button type="button" className="social-icon-button" title="Remove route" aria-label={`Remove route from ${route.source_name} to ${route.destination_name}`} disabled={busy} onClick={() => removeRoute(route.id)}><X size={16} /></button>}
        </div>)}</div>}
    </section>

    <details className="social-manage-section social-app-settings"><summary><Settings2 size={17} /> OAuth app settings</summary>
      <div className="social-app-grid">{['instagram', 'youtube'].map((provider) => <form key={provider} className="social-app-form" onSubmit={(event) => { event.preventDefault(); saveApp(provider); }}>
        <h3>{provider === 'youtube' ? 'Google / YouTube' : 'Meta / Instagram'}</h3>
        <span className={`social-state ${connections.apps?.[provider]?.configured ? 'ready' : ''}`}>{connections.apps?.[provider]?.configured ? 'Configured' : 'Not configured'}</span>
        <label>Client ID<input autoComplete="off" value={appDraft[provider].client_id} onChange={(event) => setAppDraft((current) => ({ ...current, [provider]: { ...current[provider], client_id: event.target.value } }))} /></label>
        <label>Client secret<input type="password" autoComplete="new-password" value={appDraft[provider].client_secret} onChange={(event) => setAppDraft((current) => ({ ...current, [provider]: { ...current[provider], client_secret: event.target.value } }))} /></label>
        <label>Authorized redirect URI<input readOnly value={connections.apps?.[provider]?.callback_url || ''} onFocus={(event) => event.target.select()} /></label>
        <button type="submit" className="social-button" disabled={busy || !connections.encryption_ready || !appDraft[provider].client_id || !appDraft[provider].client_secret}><Check size={16} /> Save app</button>
      </form>)}</div>
    </details>
  </div>;
}
