import { useEffect, useMemo, useState } from 'react';
import { Search, ShieldCheck } from 'lucide-react';
import { getArticleAccess, setArticleAccess } from '../../apiClient';

const sections = [
  ['Articles', ['view_own', 'view_all', 'create_draft', 'edit_own', 'edit_all', 'publish_own', 'publish_all', 'delete_own', 'delete_all', 'credit_any', 'send_subscribers']],
  ['Site areas', ['highlights', 'ads', 'pages', 'media', 'taxonomies', 'comments', 'authors', 'navigation', 'blog_menu']],
];

export default function PortalAccess() {
  const [rows, setRows] = useState([]);
  const [labels, setLabels] = useState({});
  const [selected, setSelected] = useState(null);
  const [query, setQuery] = useState('');
  const [draft, setDraft] = useState([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');

  useEffect(() => {
    getArticleAccess().then(data => {
      setRows(data.members || []);
      setLabels(data.capability_labels || {});
    }).catch(error => setMessage(error.message));
  }, []);

  const filtered = useMemo(() => rows.filter(row =>
    `${row.name} ${row.email}`.toLowerCase().includes(query.toLowerCase().trim())), [rows, query]);

  const choose = row => {
    setSelected(row.user_id);
    setDraft(row.explicit_capabilities || row.capabilities || []);
    setMessage('');
  };
  const current = rows.find(row => row.user_id === selected);
  const toggle = key => setDraft(previous => previous.includes(key)
    ? previous.filter(item => item !== key) : [...previous, key]);
  const save = async () => {
    if (!current || current.inherited) return;
    setBusy(true);
    setMessage('');
    try {
      const response = await setArticleAccess({ user_id: current.user_id, member_id: current.member_id, capabilities: draft });
      setRows(previous => previous.map(row => row.user_id === current.user_id
        ? { ...row, capabilities: response.capabilities, explicit_capabilities: response.explicit_capabilities } : row));
      setMessage(`Saved access for ${current.name}.`);
    } catch (error) { setMessage(error.message); }
    setBusy(false);
  };

  return <main className="article-access-page">
    <header className="article-access-heading">
      <div><span className="article-access-eyebrow">ARTICLES & REPORTS</span><h1>Portal access</h1><p>Choose what each active staff member can view, edit, publish and manage.</p></div>
      <ShieldCheck size={24} aria-hidden="true" />
    </header>
    <div className="article-access-layout">
      <aside className="article-access-people">
        <label className="article-access-search"><Search size={17} aria-hidden="true" /><input value={query} onChange={event => setQuery(event.target.value)} placeholder="Search name or email" /></label>
        <div className="article-access-list">{filtered.map(row => <button key={row.user_id} type="button" className={selected === row.user_id ? 'selected' : ''} onClick={() => choose(row)}>
          <strong>{row.name}</strong><span>{row.email}</span>{row.inherited && <small>Inherited access</small>}
        </button>)}</div>
      </aside>
      <section className="article-access-details">
        {current ? <>
          <div className="article-access-person"><div><h2>{current.name}</h2><p>{current.email}</p></div><span>{current.inherited ? 'Inherited from role' : 'Custom access'}</span></div>
          {current.inherited && <p className="article-access-note">This person has automatic access through their superuser or Content lead role. Change their role to change inherited access.</p>}
          {sections.map(([title, keys]) => <fieldset key={title} disabled={current.inherited || busy}><legend>{title}</legend><div className="article-access-options">{keys.map(key => <label key={key}><input type="checkbox" checked={draft.includes(key)} onChange={() => toggle(key)} /><span>{labels[key] || key}</span></label>)}</div></fieldset>)}
          {!current.inherited && <div className="article-access-actions"><p>Changes take effect on the next request.</p><button type="button" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save access'}</button></div>}
        </> : <div className="article-access-empty">Select a staff member to review their access.</div>}
        {message && <p role="status" className="article-access-message">{message}</p>}
      </section>
    </div>
    <style>{`
      .article-access-page{padding:28px 32px;color:var(--text-main)}
      .article-access-heading{display:flex;justify-content:space-between;align-items:center;margin-bottom:24px}
      .article-access-eyebrow{font-size:11px;font-weight:800;letter-spacing:.09em;color:var(--primary)}
      .article-access-heading h1{font-size:26px;margin:7px 0 4px}.article-access-heading p,.article-access-person p{color:var(--text-muted);margin:0;font-size:13px}
      .article-access-layout{display:grid;grid-template-columns:minmax(240px,310px) minmax(0,1fr);border:1px solid var(--outline-variant);border-radius:12px;overflow:hidden;background:var(--surface)}
      .article-access-people{border-right:1px solid var(--outline-variant);min-height:65vh}.article-access-search{display:flex;align-items:center;gap:8px;margin:16px;border:1px solid var(--outline-variant);border-radius:8px;padding:10px 12px;background:var(--surface-container-low)}
      .article-access-search input{width:100%;border:0;outline:0;background:transparent;color:var(--text-main);font:inherit;font-size:13px}
      .article-access-list{max-height:65vh;overflow:auto}.article-access-list button{display:grid;width:100%;padding:12px 17px;text-align:left;border:0;border-top:1px solid var(--outline-variant);background:transparent;color:var(--text-main);cursor:pointer}
      .article-access-list button.selected{background:var(--surface-container-low)}.article-access-list button strong{font-size:13px}.article-access-list button span,.article-access-list button small{font-size:11px;color:var(--text-muted);margin-top:3px}
      .article-access-details{padding:26px 32px;min-width:0}.article-access-person{display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid var(--outline-variant);padding-bottom:18px}.article-access-person h2{font-size:19px;margin:0 0 4px}.article-access-person>span{font-size:11px;color:var(--text-muted)}
      .article-access-details fieldset{border:0;border-bottom:1px solid var(--outline-variant);padding:20px 0;margin:0}.article-access-details legend{font-weight:700;font-size:13px;padding-top:18px}.article-access-options{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px 20px}.article-access-options label{display:flex;align-items:center;gap:8px;font-size:13px;cursor:pointer}.article-access-options input{accent-color:var(--primary)}
      .article-access-note{padding:10px 13px;border-radius:7px;background:var(--surface-container-low);font-size:12px}.article-access-actions{display:flex;justify-content:space-between;align-items:center;gap:12px;padding-top:22px}.article-access-actions p{color:var(--text-muted);font-size:12px}.article-access-actions button{background:var(--primary);color:#fff;border:0;border-radius:8px;padding:10px 17px;font-weight:700;cursor:pointer}.article-access-message{font-size:12px;color:var(--primary)}.article-access-empty{color:var(--text-muted);font-size:14px;padding:60px 0;text-align:center}
      @media(max-width:750px){.article-access-page{padding:20px 14px}.article-access-layout{grid-template-columns:1fr}.article-access-people{min-height:0;border-right:0;border-bottom:1px solid var(--outline-variant)}.article-access-list{max-height:190px}.article-access-details{padding:20px}}
    `}</style>
  </main>;
}
