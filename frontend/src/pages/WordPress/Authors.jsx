import { useCallback, useContext, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, Edit2, ExternalLink, Loader2, Plus, RefreshCw, Search, Users, X } from 'lucide-react';
import { AuthContext } from '../../context/AuthContext';
import { getWordPressAuthors, manageWordPressAuthor } from './wpApi';
import './Authors.css';

export default function Authors() {
  const { user } = useContext(AuthContext);
  const [directory, setDirectory] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(null);
  const [editing, setEditing] = useState(null);
  const load = useCallback(async () => {
    try { const { data } = await getWordPressAuthors(); setDirectory(data); }
    catch (e) { setError(e.message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => {
    let active = true;
    getWordPressAuthors().then(({ data }) => { if (active) setDirectory(data); })
      .catch((e) => { if (active) setError(e.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  const refresh = () => { setLoading(true); setError(''); void load(); };

  const create = async (member) => {
    if (!window.confirm(`Create a WordPress contributor profile for ${member.email}?`)) return;
    setBusy(member.user_id);
    setError('');
    setNotice('');
    try {
      const { data } = await manageWordPressAuthor({ action: 'ensure', user_id: member.user_id, create_missing: true });
      setNotice(data.created ? `Author profile created for ${data.author.name}.` : `Connected to ${data.author.name}.`);
      await load();
    } catch (e) { setError(e.message); }
    finally { setBusy(null); }
  };
  const rename = async (event) => {
    event.preventDefault();
    setBusy(editing.user_id);
    setError('');
    setNotice('');
    try {
      await manageWordPressAuthor({ action: 'rename', user_id: editing.user_id, name: editing.name });
      setEditing(null);
      setNotice('Public author name updated.');
      await load();
    } catch (e) { setError(e.message); }
    finally { setBusy(null); }
  };
  const members = (directory?.members || []).filter((member) =>
    `${member.name} ${member.username} ${member.email} ${member.author?.name || ''}`.toLowerCase().includes(query.trim().toLowerCase()));

  return <div className="wp-authors">
    <header className="wp-authors-header">
      <h1><Users size={21} /> Authors</h1>
      <div className="wp-authors-actions">
        {user?.is_superuser && <Link className="btn" to="/accounts/users"><Plus size={15} /> Portal users</Link>}
        <button className="btn" onClick={refresh} disabled={loading || busy !== null} title="Refresh authors" aria-label="Refresh authors"><RefreshCw size={16} /></button>
      </div>
    </header>
    {error && <div className="wp-authors-alert" role="alert">{error}</div>}
    {notice && <div className="wp-authors-notice" role="status">{notice}</div>}
    <label className="wp-authors-search"><Search size={16} /><input aria-label="Search authors" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search name or email" /></label>
    {loading ? <div className="wp-authors-empty"><Loader2 size={18} className="ma-spin" /> Loading authors...</div>
      : directory && <div className="wp-authors-list">
        {members.length === 0 && <div className="wp-authors-empty">No authors found.</div>}
        {members.map((member) => <div className="wp-author-row" key={member.user_id}>
          <div className="wp-author-identity"><strong>{member.name}</strong><span>{member.email || 'Email required'}</span><small>@{member.username}</small></div>
          <div className="wp-author-credit">{member.author
            ? <><span className="wp-author-connected"><Check size={14} /> Connected</span><strong>{member.author.name}</strong><small>WordPress #{member.author.id}</small></>
            : <><span className="wp-author-missing">Not connected</span><small>{member.problem}</small></>}</div>
          <div className="wp-author-actions">
            {member.author?.link && <a className="btn" href={member.author.link} target="_blank" rel="noreferrer" aria-label={`View ${member.author.name}'s author page`} title="View author page"><ExternalLink size={15} /></a>}
            {directory.can_manage && (member.author
              ? <button className="btn" disabled={busy !== null} onClick={() => setEditing({ user_id: member.user_id, name: member.author.name })} title="Edit public author name" aria-label={`Edit ${member.author.name}'s public name`}><Edit2 size={15} /></button>
              : <button className="btn" disabled={busy !== null || !member.email || !member.problem.startsWith('No WordPress author')} onClick={() => create(member)}>{busy === member.user_id ? <Loader2 size={15} className="ma-spin" /> : <Plus size={15} />} Create author</button>)}
          </div>
        </div>)}
      </div>}
    {editing && <div className="wp-author-modal-backdrop" onClick={() => busy === null && setEditing(null)}>
      <form className="wp-author-modal" onSubmit={rename} role="dialog" aria-modal="true" aria-labelledby="wp-author-title" onClick={(event) => event.stopPropagation()}>
        <header><h2 id="wp-author-title">Public author name</h2><button className="btn" type="button" title="Close" aria-label="Close" disabled={busy !== null} onClick={() => setEditing(null)}><X size={18} /></button></header>
        {error && <div className="wp-authors-alert" role="alert">{error}</div>}
        <label>Name<input autoFocus required maxLength={250} value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.target.value })} /></label>
        <footer><button className="btn" type="button" disabled={busy !== null} onClick={() => setEditing(null)}>Cancel</button><button className="btn btn-primary" disabled={busy !== null || !editing.name.trim()}>{busy !== null ? <Loader2 size={15} className="ma-spin" /> : <Check size={15} />} Save name</button></footer>
      </form>
    </div>}
  </div>;
}
