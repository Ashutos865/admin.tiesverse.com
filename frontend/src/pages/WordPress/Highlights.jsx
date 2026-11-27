import { useCallback, useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, ExternalLink, Loader2, Plus, Search, Star, Trash2 } from 'lucide-react';
import { useMe } from '../../context/MeContext';
import { qs, stripHtml, wpGet, wpHighlightsGet, wpHighlightsSave } from './wpApi';
import './Highlights.css';

export default function Highlights() {
  const { canManageArticles, articleAccess } = useMe();
  const [config, setConfig] = useState(null);
  const [selected, setSelected] = useState([]);
  const [count, setCount] = useState(3);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(true);
  const [searching, setSearching] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const { data } = await wpHighlightsGet();
      setConfig(data);
      setCount(data.count);
      if (data.post_ids.length) {
        const { data: posts } = await wpGet(`/posts${qs({ include: data.post_ids.join(','), per_page: 12, status: 'publish', _fields: 'id,title,link,date' })}`);
        const byId = new Map(posts.map((post) => [post.id, post]));
        setSelected(data.post_ids.map((id) => byId.get(id) || { id, title: { rendered: `Unavailable article #${id}` }, unavailable: true }));
      } else setSelected([]);
    } catch (e) { setError(e.message); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => { void load(); }, 0);
    return () => window.clearTimeout(timer);
  }, [load]);
  useEffect(() => {
    if (!config) return undefined;
    let active = true;
    const timer = window.setTimeout(async () => {
      setSearching(true);
      try {
        const { data } = await wpGet(`/posts${qs({ search: query.trim(), status: 'publish', per_page: 20, orderby: 'date', order: 'desc', _fields: 'id,title,link,date' })}`);
        if (active) setResults(data || []);
      } catch (e) { if (active) setError(e.message); }
      finally { if (active) setSearching(false); }
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [query, config]);

  const add = (post) => {
    if (selected.length >= count || selected.some((item) => item.id === post.id)) return;
    setSelected((list) => [...list, post]);
    setNotice('');
  };
  const move = (index, direction) => {
    const target = index + direction;
    if (target < 0 || target >= selected.length) return;
    setSelected((list) => {
      const next = [...list];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  };
  const save = async () => {
    setError('');
    setNotice('');
    if (selected.length !== count || selected.some((item) => item.unavailable)) {
      setError(`Choose exactly ${count} available published article${count === 1 ? '' : 's'}.`);
      return;
    }
    setSaving(true);
    try {
      const { data } = await wpHighlightsSave({ count, post_ids: selected.map((item) => item.id), version: config.version });
      setConfig(data);
      setNotice('Homepage highlights saved. The live page may take a moment to refresh.');
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  };

  if (!canManageArticles || articleAccess !== 'full') return <main className="wp-highlights"><p>You do not have access to homepage highlights.</p></main>;
  return <main className="wp-highlights">
    <header className="wp-highlights__header">
      <div><h1><Star size={21} /> Homepage Highlights</h1><p>Choose the published articles and their display order.</p></div>
      <a href="https://ties.tiesverse.com/" target="_blank" rel="noreferrer"><ExternalLink size={15} /> View site</a>
    </header>
    {error && <div className="wp-highlights__error" role="alert">{error}</div>}
    {notice && <div className="wp-highlights__notice" role="status">{notice}</div>}
    {loading ? <p className="wp-highlights__loading"><Loader2 size={17} className="ma-spin" /> Loading highlights...</p> : <>
      {!config?.configured && <p className="wp-highlights__state">The current carousel is automatic. Your selection will replace it when you save.</p>}
      <label className="wp-highlights__count">Articles to display
        <input type="number" min="1" max="12" value={count} onChange={(e) => setCount(Math.min(12, Math.max(1, Number(e.target.value) || 1)))} />
      </label>
      <section aria-label="Selected highlights" className="wp-highlights__selected">
        <h2>Selected <span>{selected.length} / {count}</span></h2>
        {selected.length === 0 && <p className="wp-highlights__empty">No articles selected yet.</p>}
        {selected.map((post, index) => <div className="wp-highlights__row" key={post.id}>
          <span className="wp-highlights__number">{index + 1}</span>
          <span className="wp-highlights__title">{stripHtml(post.title?.rendered)}{post.unavailable && <small>Not published or removed</small>}</span>
          <div className="wp-highlights__row-actions">
            <button type="button" onClick={() => move(index, -1)} disabled={index === 0} title="Move up" aria-label={`Move ${stripHtml(post.title?.rendered)} up`}><ArrowUp size={16} /></button>
            <button type="button" onClick={() => move(index, 1)} disabled={index === selected.length - 1} title="Move down" aria-label={`Move ${stripHtml(post.title?.rendered)} down`}><ArrowDown size={16} /></button>
            <button type="button" onClick={() => setSelected((list) => list.filter((item) => item.id !== post.id))} title="Remove" aria-label={`Remove ${stripHtml(post.title?.rendered)}`}><Trash2 size={16} /></button>
          </div>
        </div>)}
      </section>
      <section aria-label="Find published articles" className="wp-highlights__find">
        <h2>Find articles</h2>
        <label className="wp-highlights__search"><Search size={17} /><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search titles" aria-label="Search published articles" /></label>
        <div className="wp-highlights__results">{searching ? <p className="wp-highlights__loading"><Loader2 size={16} className="ma-spin" /> Searching...</p> : results.map((post) => <div className="wp-highlights__result" key={post.id}>
          <span>{stripHtml(post.title?.rendered)}<small>{new Date(post.date).toLocaleDateString()}</small></span>
          <button type="button" onClick={() => add(post)} disabled={selected.length >= count || selected.some((item) => item.id === post.id)} title="Add to highlights"><Plus size={16} /> Add</button>
        </div>)}</div>
      </section>
      <div className="wp-highlights__footer"><button type="button" onClick={save} disabled={saving || selected.length !== count}>{saving ? <Loader2 size={16} className="ma-spin" /> : <Star size={16} />} Save highlights</button></div>
    </>}
  </main>;
}
