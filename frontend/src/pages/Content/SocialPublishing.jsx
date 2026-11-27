import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, ChevronLeft, ChevronRight, ExternalLink, Link2, RefreshCw, RotateCcw, Settings2, SkipForward, Sparkles, Video } from 'lucide-react';
import { API_URL, addPublicSocialAccount, createSocialRoute, deleteSocialRoute, disconnectSocialAccount, getSocialConnections, getSocialQueue, saveSocialApp, socialItemAction, startSocialOAuth, syncSocialQueue, updateSocialRoute } from '../../apiClient';
import SocialConnections from './SocialConnections';
import SocialAutomationSettings from './SocialAutomationSettings';
import { localDateTime, localTimeZone, utcDateTime } from './socialDates';
import './SocialPublishing.css';

const views = [
  ['review', 'Needs review'],
  ['approved', 'Approved'],
  ['processing', 'Processing'],
  ['uploaded_private', 'Uploaded'],
  ['uploaded_unlisted', 'Unlisted'],
  ['published', 'Published'],
  ['failed', 'Needs attention'],
  ['skipped', 'Skipped'],
];

const dateLabel = (value) => value
  ? new Date(value).toLocaleString([], { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
  : '';

export default function SocialPublishing() {
  const [data, setData] = useState({ connection: null, items: [], counts: {}, status: 'review', page: 1, pages: 1 });
  const [selectedId, setSelectedId] = useState(null);
  const [view, setView] = useState('review');
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [draft, setDraft] = useState({});
  const [section, setSection] = useState('queue');
  const [connections, setConnections] = useState({ apps: {}, accounts: [], routes: [] });
  const [appDraft, setAppDraft] = useState({ instagram: { client_id: '', client_secret: '' }, youtube: { client_id: '', client_secret: '' } });
  const [routeDraft, setRouteDraft] = useState({ source_id: '', destination_id: '' });
  const popupRef = useRef(null);
  const loadSequence = useRef(0);

  const load = useCallback(async (quiet = false) => {
    const sequence = ++loadSequence.current;
    if (!quiet) setLoading(true);
    try {
      const result = await getSocialQueue(view, page);
      if (sequence !== loadSequence.current) return;
      if (result?.error) setNotice(result.error);
      else setData(result);
    } catch {
      if (sequence === loadSequence.current) setNotice('Could not load social publishing.');
    } finally {
      if (sequence === loadSequence.current) setLoading(false);
    }
  }, [view, page]);

  const loadConnections = useCallback(async () => {
    try {
      const result = await getSocialConnections();
      if (result?.error) setNotice(result.error);
      else setConnections(result);
    } catch {
      setNotice('Could not load connected accounts.');
    }
  }, []);

  useEffect(() => {
    const sequence = ++loadSequence.current;
    getSocialQueue(view, page).then((result) => {
      if (sequence !== loadSequence.current) return;
      if (result?.error) setNotice(result.error);
      else setData(result);
    }).catch(() => {
      if (sequence === loadSequence.current) setNotice('Could not load social publishing.');
    }).finally(() => {
      if (sequence === loadSequence.current) setLoading(false);
    });
    return () => { if (sequence === loadSequence.current) loadSequence.current += 1; };
  }, [view, page]);
  useEffect(() => {
    let active = true;
    getSocialConnections().then((result) => {
      if (!active) return;
      if (result?.error) setNotice(result.error);
      else setConnections(result);
    }).catch(() => { if (active) setNotice('Could not load connected accounts.'); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    const timer = setInterval(() => { load(true); loadConnections(); }, 30000);
    return () => clearInterval(timer);
  }, [load, loadConnections]);
  useEffect(() => {
    const onMessage = (event) => {
      if (event.origin !== new URL(API_URL).origin || event.source !== popupRef.current || event.data?.type !== 'tiesverse-social-oauth') return;
      setNotice(event.data.message);
      loadConnections();
      load(true);
      popupRef.current = null;
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [load, loadConnections]);

  const counts = data.counts || {};
  const visible = data.status === view && data.page === page ? data.items : [];
  const selected = visible.find((item) => item.id === selectedId) || visible[0] || null;
  const form = draft.id === selected?.id ? draft : {
    id: selected?.id, title: selected?.youtube_title || '',
    description: selected?.youtube_description || '',
    privacy: selected?.youtube_privacy || 'private',
    madeForKids: selected?.made_for_kids || false,
    rights: false, keepAudio: selected?.keep_original_audio || false,
    audioRights: false, existingId: '',
    tags: (selected?.youtube_tags || []).join(', '), firstComment: selected?.first_comment || '',
    mediaSummary: selected?.media_summary || '', scheduledFor: localDateTime(selected?.scheduled_for),
  };
  const updateForm = (values) => setDraft({ ...form, ...values });

  const act = async (action, payload = {}) => {
    if (!selected || busy) return;
    setBusy(true);
    setNotice('');
    try {
      const result = await socialItemAction(selected.id, action, payload);
      if (result?.error) setNotice(result.error);
      else {
        setDraft({});
        const nextView = action === 'approve' ? 'approved'
          : action === 'retry' ? result.status
            : action === 'resolve' ? 'uploaded_private' : view;
        setSelectedId(null);
        if (nextView !== view || page !== 1) { setView(nextView); setPage(1); }
        else await load(true);
      }
    } catch {
      setNotice('The action did not complete.');
    } finally {
      setBusy(false);
    }
  };

  const sync = async () => {
    setBusy(true);
    setNotice('');
    try {
      const result = await syncSocialQueue();
      setNotice(result?.error || (result.queued ? 'Instagram check queued for the worker.' : `${result.discovered} new posts added.`));
      if (!result?.error) await load(true);
    } catch {
      setNotice('Instagram sync failed.');
    } finally {
      setBusy(false);
    }
  };

  const saveApp = async (provider) => {
    if (connections.apps?.[provider]?.configured && !window.confirm('Replacing this OAuth app disconnects its accounts and pauses their routes. Continue?')) return;
    setBusy(true);
    try {
      const result = await saveSocialApp(provider, appDraft[provider]);
      setNotice(result?.error || `${provider === 'youtube' ? 'Google' : 'Meta'} app saved.${result?.reconnect_required ? ' Reconnect its accounts.' : ''}`);
      if (!result?.error) {
        setAppDraft((current) => ({ ...current, [provider]: { client_id: '', client_secret: '' } }));
        await loadConnections();
      }
    } catch { setNotice('Could not save OAuth app.'); }
    finally { setBusy(false); }
  };

  const connect = async (provider, options = {}) => {
    const popup = window.open('', 'tiesverse-social-oauth', 'width=540,height=740');
    if (!popup) { setNotice('Allow pop-ups for the admin site to connect an account.'); return; }
    popupRef.current = popup;
    popup.document.title = 'Connecting account';
    setBusy(true);
    try {
      const result = await startSocialOAuth(provider, options);
      if (result?.error) { popup.close(); setNotice(result.error); }
      else popup.location.replace(result.authorization_url);
    } catch {
      popup.close();
      setNotice('Could not start account connection.');
    } finally { setBusy(false); }
  };

  const addPublicAccount = async (profile) => {
    setBusy(true);
    try {
      const result = await addPublicSocialAccount(profile);
      setNotice(result?.error || 'Public source added.');
      if (result?.error) return false;
      await loadConnections();
      return true;
    } catch { setNotice('Could not add this Instagram source.'); return false; }
    finally { setBusy(false); }
  };

  const saveRoute = async (id, values) => {
    setBusy(true);
    try {
      const result = await updateSocialRoute(id, values);
      setNotice(result?.error || 'Route settings saved.');
      if (result?.error) return false;
      await loadConnections();
      await load(true);
      return true;
    } catch { setNotice('Could not save route settings.'); return false; }
    finally { setBusy(false); }
  };

  const manageRoute = async (id, enabled) => {
    setBusy(true);
    try {
      const result = await updateSocialRoute(id, { enabled });
      setNotice(result?.error || (enabled ? 'Route enabled for new posts.' : 'Route paused; pending posts skipped.'));
      if (!result?.error) { await loadConnections(); await load(true); }
    } catch { setNotice('Could not update route.'); }
    finally { setBusy(false); }
  };

  const addRoute = async () => {
    setBusy(true);
    try {
      const result = await createSocialRoute({ source_id: routeDraft.source_id, destination_id: routeDraft.destination_id });
      setNotice(result?.error || 'Route added. Enable it when ready.');
      if (!result?.error) { setRouteDraft({ source_id: '', destination_id: '' }); await loadConnections(); }
    } catch { setNotice('Could not create route.'); }
    finally { setBusy(false); }
  };

  const removeRoute = async (id) => {
    if (!window.confirm('Remove this unused route?')) return;
    setBusy(true);
    try {
      const result = await deleteSocialRoute(id);
      setNotice(result?.error || 'Route removed.');
      if (!result?.error) await loadConnections();
    } catch { setNotice('Could not remove route.'); }
    finally { setBusy(false); }
  };

  const disconnect = async (account) => {
    if (!window.confirm(`Disconnect ${account.display_name} and pause its routes?`)) return;
    setBusy(true);
    try {
      const result = await disconnectSocialAccount(account.id);
      setNotice(result?.error || `${account.display_name} disconnected.`);
      if (!result?.error) { await loadConnections(); await load(true); }
    } catch { setNotice('Could not disconnect account.'); }
    finally { setBusy(false); }
  };

  const connection = data.connection || {};
  return (
    <main className="social-page">
      <header className="social-head">
        <div>
          <div className="social-kicker">CONTENT</div>
          <h1>Social publishing</h1>
          <p>Instagram to YouTube</p>
        </div>
        <div className="social-head-actions">
          <button type="button" className="social-icon-button" onClick={() => { load(); loadConnections(); }} title="Refresh" aria-label="Refresh" disabled={busy}>
            <RefreshCw size={18} />
          </button>
          {section === 'queue' && <button type="button" className="social-button primary" onClick={sync} disabled={busy || !connection.enabled || !connection.active_routes}>
            <RefreshCw size={16} /> Sync Instagram
          </button>}
        </div>
      </header>

      <div className="social-connections" aria-label="Connection status">
        <span><span className={`social-dot ${connection.instagram_ready ? 'ready' : ''}`} /> Instagram {connections.accounts.filter((a) => a.provider === 'instagram' && a.connected).length} connected</span>
        <span><span className={`social-dot ${connection.youtube_ready ? 'ready' : ''}`} /> YouTube {connections.accounts.filter((a) => a.provider === 'youtube' && a.connected).length} connected</span>
        <span><Link2 size={13} /> {connection.active_routes || 0} active routes</span>
        <span><span className={`social-dot ${connection.enabled ? 'ready' : ''}`} /> Automation {connection.enabled ? 'enabled' : 'off'}</span>
        <span>{connection.monthly_uploads ?? 0}/{connection.monthly_limit ?? 20} uploads this month</span>
        <span className="social-privacy">Public uploads {connection.public_allowed ? 'available' : 'locked'}</span>
      </div>

      {notice && <div className="social-notice" role="status">{notice}</div>}

      <nav className="social-main-tabs" aria-label="Social publishing sections">
        <button type="button" className={section === 'queue' ? 'active' : ''} onClick={() => setSection('queue')}><Video size={16} /> Review queue</button>
        <button type="button" className={section === 'connections' ? 'active' : ''} onClick={() => setSection('connections')}><Link2 size={16} /> Connections & routes</button>
        <button type="button" className={section === 'settings' ? 'active' : ''} onClick={() => setSection('settings')}><Settings2 size={16} /> Automation</button>
      </nav>

      {section === 'settings' ? <SocialAutomationSettings onSaved={() => load(true)} setNotice={setNotice} /> : section === 'connections' ? <SocialConnections
        connections={connections} appDraft={appDraft} setAppDraft={setAppDraft}
        routeDraft={routeDraft} setRouteDraft={setRouteDraft} busy={busy}
        saveApp={saveApp} connect={connect} addRoute={addRoute}
        manageRoute={manageRoute} removeRoute={removeRoute} disconnect={disconnect}
        addPublicAccount={addPublicAccount} saveRoute={saveRoute} publicAllowed={connection.public_allowed}
      /> : <>

      <nav className="social-tabs" aria-label="Publication status">
        {views.map(([key, label]) => (
          <button key={key} type="button" className={view === key ? 'active' : ''} onClick={() => { setView(key); setPage(1); setSelectedId(null); }}>
            {label} <span>{counts[key] || 0}</span>
          </button>
        ))}
      </nav>

      <div className="social-pagination">
        <span>Page {page} of {data.status === view ? data.pages : 1}</span>
        <button type="button" className="social-icon-button" title="Previous page" aria-label="Previous page" disabled={page <= 1 || loading} onClick={() => { setPage(page - 1); setSelectedId(null); }}><ChevronLeft size={16} /></button>
        <button type="button" className="social-icon-button" title="Next page" aria-label="Next page" disabled={page >= data.pages || loading || data.status !== view} onClick={() => { setPage(page + 1); setSelectedId(null); }}><ChevronRight size={16} /></button>
      </div>

      <div className="social-workspace">
        <div className="social-list" aria-label="Instagram posts">
          {loading && <div className="social-empty">Loading posts...</div>}
          {!loading && !visible.length && <div className="social-empty">No posts in this status.</div>}
          {visible.map((item) => (
            <button key={item.id} type="button" className={`social-list-item ${selected?.id === item.id ? 'selected' : ''}`}
              onClick={() => setSelectedId(item.id)}>
              <span className="social-list-icon"><Video size={17} /></span>
              <span className="social-list-copy">
                <strong>{item.youtube_title}</strong>
                <small>{item.instagram_account_name} → {item.youtube_channel_name}</small>
                <small>{item.media_type.replaceAll('_', ' ')} · {dateLabel(item.source_timestamp || item.created_at)}</small>
              </span>
            </button>
          ))}
        </div>

        <section className="social-detail" aria-label="Selected publication">
          {!selected ? <div className="social-empty">Select a post to view its details.</div> : <>
            <div className="social-detail-top">
              <div>
                <div className="social-kicker">{selected.media_type.replaceAll('_', ' ')}</div>
                <h2>{selected.youtube_title}</h2>
                <span className="social-meta">{selected.instagram_account_name} → {selected.youtube_channel_name} · Posted {dateLabel(selected.source_timestamp || selected.created_at)} · {selected.status.replaceAll('_', ' ')}</span>
              </div>
              {selected.instagram_url && <a href={selected.instagram_url} target="_blank" rel="noopener noreferrer" className="social-source-link">
                View on Instagram <ExternalLink size={15} />
              </a>}
            </div>

            {selected.instagram_caption && <div className="social-source-copy"><div className="social-label">Instagram caption</div><p>{selected.instagram_caption}</p></div>}

            {!selected.route_enabled && !selected.upload_started && <div className="social-notice">This route is paused. Enable the connection before approving this post.</div>}

            {selected.metadata_required && <div className="social-metadata-state"><span className={`social-state ${selected.metadata_status === 'ready' ? 'ready' : ''}`}>Metadata: {selected.metadata_status.replaceAll('_', ' ')}</span>{selected.metadata_error && <p>{selected.metadata_error}</p>}</div>}
            {selected.scheduled_for && <p className="social-meta">Upload due: {dateLabel(selected.effective_due_at || selected.scheduled_for)}</p>}

            {(selected.status === 'review' || (selected.status === 'failed' && !selected.upload_started)) && <div className="social-form">
              <label className="social-label" htmlFor="social-visual-summary">What the media shows</label>
              <textarea id="social-visual-summary" value={form.mediaSummary} maxLength={2000} rows={2} onChange={(event) => updateForm({ mediaSummary: event.target.value })} />
              <button type="button" className="social-button" disabled={busy || selected.metadata_status === 'processing' || !connection.enabled} onClick={() => act('generate', { media_summary: form.mediaSummary })}><Sparkles size={16} />Generate metadata</button>
              <label className="social-label" htmlFor="social-title">YouTube title</label>
              <input id="social-title" value={form.title} maxLength={100} onChange={(event) => updateForm({ title: event.target.value })} />
              {selected.alternate_titles?.length > 0 && <div className="social-alternates">{selected.alternate_titles.map((title) => <button type="button" key={title} onClick={() => updateForm({ title })}>{title}</button>)}</div>}
              <label className="social-label" htmlFor="social-description">Description</label>
              <textarea id="social-description" value={form.description} maxLength={5000} rows={5} onChange={(event) => updateForm({ description: event.target.value })} />
              <label className="social-label" htmlFor="social-tags">Tags, comma separated</label>
              <textarea id="social-tags" rows={2} value={form.tags} onChange={(event) => updateForm({ tags: event.target.value })} />
              <label className="social-label" htmlFor="social-comment">First comment draft</label>
              <textarea id="social-comment" rows={2} maxLength={1000} value={form.firstComment} onChange={(event) => updateForm({ firstComment: event.target.value })} />
              <label className="social-label" htmlFor="social-upload-at">Upload at, {localTimeZone}</label>
              <input id="social-upload-at" type="datetime-local" value={form.scheduledFor} onChange={(event) => updateForm({ scheduledFor: event.target.value })} />
              <label className="social-label" htmlFor="social-privacy">YouTube visibility</label>
              <select id="social-privacy" value={form.privacy} onChange={(event) => updateForm({ privacy: event.target.value })}>
                <option value="private">Private</option>
                <option value="unlisted">Unlisted</option>
                <option value="public" disabled={!connection.public_allowed}>Public</option>
              </select>
              <label className="social-check"><input type="checkbox" checked={form.madeForKids} onChange={(event) => updateForm({ madeForKids: event.target.checked })} /> Made for kids</label>
              <label className="social-check"><input type="checkbox" checked={form.rights} onChange={(event) => updateForm({ rights: event.target.checked })} /> I confirm the photo/video and YouTube publishing rights</label>
              {selected.media_type === 'VIDEO' && <label className="social-check"><input type="checkbox" checked={form.keepAudio} onChange={(event) => updateForm({ keepAudio: event.target.checked, audioRights: false })} /> Keep original audio</label>}
              {form.keepAudio && <label className="social-check"><input type="checkbox" checked={form.audioRights} onChange={(event) => updateForm({ audioRights: event.target.checked })} /> I confirm the audio is licensed for YouTube</label>}
              <div className="social-actions">
                <button type="button" className="social-button primary" disabled={busy || !selected.route_enabled || !form.rights || !form.title.trim() || (form.keepAudio && !form.audioRights) || (selected.metadata_required && selected.metadata_status !== 'ready')}
                  onClick={() => act('approve', { title: form.title, description: form.description, youtube_privacy: form.privacy, made_for_kids: form.madeForKids, rights_confirmed: form.rights, keep_original_audio: form.keepAudio, audio_rights_confirmed: form.audioRights, tags: form.tags.split(',').map((tag) => tag.trim()).filter(Boolean), first_comment: form.firstComment, media_summary: form.mediaSummary, scheduled_for: utcDateTime(form.scheduledFor) })}>
                  <Check size={16} /> Approve {form.privacy} upload
                </button>
                <button type="button" className="social-button" disabled={busy} onClick={() => act('skip')}><SkipForward size={16} /> Skip</button>
              </div>
            </div>}

            {selected.status === 'approved' && <>
              <label className="social-field">Upload at, {localTimeZone}<input type="datetime-local" value={form.scheduledFor} onChange={(event) => updateForm({ scheduledFor: event.target.value })} /></label>
              <div className="social-actions"><button type="button" className="social-button" disabled={busy || !form.scheduledFor} onClick={() => act('reschedule', { scheduled_for: utcDateTime(form.scheduledFor) })}><Check size={16} />Save time</button><span className="social-meta">Queued for {selected.youtube_privacy} upload</span><button type="button" className="social-button" disabled={busy} onClick={() => act('skip')}><SkipForward size={16} /> Skip</button></div>
            </>}
            {selected.status === 'processing' && <div className="social-meta">Rendering or uploading privately...</div>}
            {selected.status === 'failed' && <div className="social-failure"><strong>Needs attention</strong><p>{selected.error}</p>
              {selected.upload_started ? <div className="social-resolve"><input aria-label="Existing YouTube video ID" placeholder="YouTube video ID from Studio" value={form.existingId} onChange={(event) => updateForm({ existingId: event.target.value })} />
                <button type="button" className="social-button" disabled={busy || !/^[A-Za-z0-9_-]{11}$/.test(form.existingId)} onClick={() => act('resolve', { youtube_video_id: form.existingId })}><Check size={16} /> Mark found</button></div>
                : <button type="button" className="social-button" disabled={busy} onClick={() => act('retry')}><RotateCcw size={16} /> Retry</button>}
            </div>}
            {selected.youtube_url && <a href={selected.youtube_url} target="_blank" rel="noopener noreferrer" className="social-source-link">View YouTube video <ExternalLink size={15} /></a>}
            {selected.comment_error && <p className="social-meta">{selected.comment_error}</p>}
          </>}
        </section>
      </div>
      </>}
    </main>
  );
}
