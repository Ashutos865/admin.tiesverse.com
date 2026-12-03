import { useEffect, useState } from 'react';
import { Flag, Plus, Save, Trash2, ExternalLink } from 'lucide-react';
import { usePermissions } from '../../context/PermissionContext';
import {
  getRoadmapItems, createRoadmapItem, updateRoadmapItem, deleteRoadmapItem,
  getRoadmapSettings, updateRoadmapSettings,
  importRoadmapExport,
} from '../../apiClient';
import './Roadmap.css';

const empty = {
  title: '', description: '', kind: 'Feature', status: 'Ideas', priority: 'Medium',
  target_date: '', image_url: '', link_url: '', is_published: false,
};
const choices = {
  kind: ['Feature', 'Product'],
  status: ['Ideas', 'Planned', 'In progress', 'Launched'],
  priority: ['Low', 'Medium', 'High'],
};

export default function Roadmap() {
  const { isSuperuser, hasAnyPermission } = usePermissions();
  const canAdd = isSuperuser || hasAnyPermission(['add_roadmapitem']);
  const canChange = isSuperuser || hasAnyPermission(['change_roadmapitem']);
  const canDelete = isSuperuser || hasAnyPermission(['delete_roadmapitem']);
  const [items, setItems] = useState([]);
  const [cover, setCover] = useState('');
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState('');

  async function load() {
    try {
      const [list, settings] = await Promise.all([getRoadmapItems(), getRoadmapSettings()]);
      if (list?.error) setNotice(list.error);
      else setItems(Array.isArray(list) ? list : list?.results || []);
      if (settings && !settings.error) setCover(settings.cover_url || '');
    } catch {
      setNotice('Could not load the roadmap. Check the admin API connection.');
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { load(); }, []);

  async function saveItem(event) {
    event.preventDefault();
    if (!editing || busy) return;
    setBusy(true);
    setNotice('');
    const payload = { ...editing, target_date: editing.target_date || null };
    const result = editing.id
      ? await updateRoadmapItem(editing.id, payload)
      : await createRoadmapItem(payload);
    setBusy(false);
    if (result?.error || !result?.id) return setNotice(result?.error || 'Could not save this item.');
    setEditing(null);
    setNotice('Roadmap item saved.');
    await load();
  }

  async function removeItem() {
    if (!editing?.id || !window.confirm('Delete this roadmap item permanently?')) return;
    setBusy(true);
    const result = await deleteRoadmapItem(editing.id);
    setBusy(false);
    if (result?.error) return setNotice(result.error);
    setEditing(null);
    setNotice('Roadmap item deleted.');
    await load();
  }

  async function saveCover(event) {
    event.preventDefault();
    setBusy(true);
    const result = await updateRoadmapSettings({ cover_url: cover.trim() });
    setBusy(false);
    setNotice(result?.error || 'Roadmap cover saved.');
  }

  async function importExport(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setBusy(true);
    try {
      const rows = JSON.parse(await file.text());
      const result = await importRoadmapExport(rows);
      if (result?.error) throw new Error(result.error);
      setNotice(`${result.imported} items imported as drafts; ${result.already_present} already present. Review each before publishing.`);
      await load();
    } catch (error) {
      setNotice(error.message || 'Could not import the roadmap export.');
    } finally {
      setBusy(false);
    }
  }

  return <main className="roadmap-admin">
    <header className="roadmap-admin-header">
      <div><span className="roadmap-admin-kicker"><Flag size={15} /> TIES / Product roadmap</span>
        <h1>What’s next</h1>
        <p>Plan privately, then publish individual products and features to the timeline.</p>
      </div>
      {canAdd && <div className="roadmap-admin-actions"><label className="roadmap-import">Import existing JSON<input type="file" accept="application/json,.json" onChange={importExport} disabled={busy} /></label><button className="roadmap-primary" onClick={() => { setNotice(''); setEditing({ ...empty }); }}><Plus size={17} /> Add item</button></div>}
    </header>

    {notice && <p className="roadmap-notice" role="status">{notice}</p>}

    {canChange && <form className="roadmap-cover-form" onSubmit={saveCover}>
      <label htmlFor="roadmap-cover">Timeline cover URL</label>
      <div><input id="roadmap-cover" type="url" value={cover} onChange={e => setCover(e.target.value)}
        placeholder="https://… (leave empty for the existing TIES cover)" />
        <button disabled={busy}><Save size={16} /> Save cover</button></div>
      <small>Use a published image URL from the media library. The timeline picks up the change on its next refresh.</small>
    </form>}

    <section className="roadmap-admin-list">
      <div className="roadmap-admin-list-header"><h2>Roadmap items</h2><span>{items.length} total · {items.filter(i => i.is_published).length} published</span></div>
      {loading ? <p>Loading roadmap…</p> : !items.length ? <p className="roadmap-empty">No items yet. Add a product or feature to begin.</p> :
        <div className="roadmap-admin-grid">{items.map(item => <article key={item.id} className="roadmap-admin-card">
          <div className="roadmap-card-top"><span>{item.kind}</span><span className={item.is_published ? 'roadmap-published' : 'roadmap-draft'}>{item.is_published ? 'Published' : 'Draft'}</span></div>
          <h3>{item.title}</h3><p>{item.description || 'No description yet.'}</p>
          <div className="roadmap-card-meta">{item.status} · {item.priority} priority · {item.target_date || 'No date'}</div>
          <div className="roadmap-card-actions">
            {(canChange || canDelete) && <button onClick={() => { setNotice(''); setEditing({ ...item }); }}>Edit</button>}
            {item.link_url && <a href={item.link_url} target="_blank" rel="noopener noreferrer"><ExternalLink size={14} /> Open link</a>}
          </div>
        </article>)}</div>}
    </section>

    {editing && <div className="roadmap-modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget && !busy) setEditing(null); }}>
      <form className="roadmap-modal" onSubmit={saveItem}>
        <header><h2>{editing.id ? 'Edit roadmap item' : 'Add roadmap item'}</h2><button type="button" onClick={() => setEditing(null)} aria-label="Close">×</button></header>
        <label>Title <input required maxLength={120} value={editing.title} onChange={e => setEditing({ ...editing, title: e.target.value })} /></label>
        <label>Description <textarea maxLength={4000} rows={5} value={editing.description} onChange={e => setEditing({ ...editing, description: e.target.value })} /></label>
        <div className="roadmap-field-grid">
          {Object.entries(choices).map(([field, values]) => <label key={field}>{field[0].toUpperCase() + field.slice(1)}
            <select value={editing[field]} onChange={e => setEditing({ ...editing, [field]: e.target.value })}>{values.map(value => <option key={value}>{value}</option>)}</select>
          </label>)}
          <label>Target date <input type="date" value={editing.target_date || ''} onChange={e => setEditing({ ...editing, target_date: e.target.value })} /></label>
        </div>
        <label>Image URL <input type="url" value={editing.image_url || ''} onChange={e => setEditing({ ...editing, image_url: e.target.value })} placeholder="Optional" /></label>
        <label>Product or detail URL <input type="url" value={editing.link_url || ''} onChange={e => setEditing({ ...editing, link_url: e.target.value })} placeholder="Optional" /></label>
        <label className="roadmap-publish-toggle"><input type="checkbox" checked={!!editing.is_published} onChange={e => setEditing({ ...editing, is_published: e.target.checked })} /> Publish on the roadmap</label>
        <p className="roadmap-publish-help">Drafts stay in admin. Published items appear on the separate timeline.</p>
        <footer>{editing.id && canDelete && <button type="button" className="roadmap-delete" onClick={removeItem} disabled={busy}><Trash2 size={15} /> Delete</button>}
          <button type="button" onClick={() => setEditing(null)} disabled={busy}>Cancel</button>
          <button className="roadmap-primary" disabled={busy || !(editing.id ? canChange : canAdd)}><Save size={15} /> {busy ? 'Saving…' : 'Save item'}</button>
        </footer>
      </form>
    </div>}
  </main>;
}
