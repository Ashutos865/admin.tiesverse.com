import { useState, useEffect, useCallback, useContext, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { wpGet, wpCreate, wpUpdate, wpDelete, wpUploadMedia, getWordPressAuthors, qs, stripHtml } from './wpApi';
import { Plus, Search, Edit2, Trash2, ExternalLink, Loader2, X, Save, Send, Image as ImageIcon, Eye, Code2, Type, Maximize2, Minimize2, Sparkles, Upload, Users } from 'lucide-react';
import RichTextEditor from './RichTextEditor.jsx';
import { useMe } from '../../context/MeContext';
import { AuthContext } from '../../context/AuthContext';
import { getArticleAccess, setArticleAccess } from '../../apiClient';
import { articleDraftFields, articleRecoveryKey, canAutoSaveDraft, clearArticleRecovery, readArticleRecovery, writeArticleRecovery } from './articleDraft';

// One-click starting layouts so writers don't face a blank page.
const TEMPLATES = {
  interview: '<h2>Introduction</h2><p>Set the scene — who is this and why does it matter?</p><h3>The conversation</h3><p><strong>Q:</strong> Your question…</p><p><strong>A:</strong> Their answer…</p><h3>Key takeaways</h3><ul><li>First takeaway</li><li>Second takeaway</li></ul>',
  report: '<h2>Summary</h2><p>The one-paragraph version.</p><h2>Background</h2><p>Context and why this report exists.</p><h2>Findings</h2><ul><li>Finding one</li><li>Finding two</li></ul><h2>Conclusion</h2><p>What it all means.</p>',
  news: '<p><strong>[City] —</strong> The lead paragraph with the key facts: who, what, when, where.</p><h3>What happened</h3><p>Details…</p><h3>Why it matters</h3><p>The significance…</p>',
};

const field = { width: '100%', padding: '10px 12px', borderRadius: 8, background: 'var(--surface-container-low)', border: '1px solid var(--outline-variant)', color: 'var(--text-main)', fontSize: 14, boxSizing: 'border-box', fontFamily: 'inherit', outline: 'none' };
const btn = (bg, fg) => ({ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '9px 14px', borderRadius: 8, border: bg ? 'none' : '1px solid var(--outline-variant)', background: bg || 'var(--surface-container-low)', color: fg || 'var(--text-main)', cursor: 'pointer', fontSize: 13.5, fontWeight: 600 });
const STATUS_STYLE = { publish: ['#dcfce7', '#166534'], draft: ['#fef3c7', '#92400e'], pending: ['#dbeafe', '#1e40af'], future: ['#ede9fe', '#5b21b6'], private: ['#f3f4f6', '#374151'] };

async function buildPostBody(form, type, status, authorId) {
  const autoExcerpt = (form.excerpt || '').trim() || stripHtml(form.content || '').replace(/\s+/g, ' ').trim().slice(0, 220);
  const body = { title: form.title, content: form.content, excerpt: autoExcerpt, status };
  if (authorId) body.author = authorId;
  if (type === 'posts') {
    body.categories = form.categories || [];
    const names = (form._tagNames || '').split(',').map(s => s.trim()).filter(Boolean);
    const ids = [];
    for (const name of names) {
      const { data: found } = await wpGet(`/tags${qs({ search: name, per_page: 1 })}`);
      if (found?.[0] && found[0].name.toLowerCase() === name.toLowerCase()) ids.push(found[0].id);
      else { const { data: created } = await wpCreate('/tags', { name }); if (created?.id) ids.push(created.id); }
    }
    body.tags = ids;
  }
  if (form.featured_media !== undefined) body.featured_media = form.featured_media || 0;
  return body;
}

// This module handles both Posts and Pages (WordPress treats them almost identically).
export default function Posts({ type = 'posts', label = 'Posts' }) {
  const { canManageArticles } = useMe();
  const canManageAccess = canManageArticles && type === 'posts';   // lead/admin/granter, Posts page
  const [items, setItems] = useState([]);
  const [cats, setCats] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const [editing, setEditing] = useState(null);   // the post object being edited (or {} for new)
  const [manageAccess, setManageAccess] = useState(false);
  const [toast, setToast] = useState(null);
  const [params, setParams] = useSearchParams();

  const showToast = (m, err) => { setToast({ m, err }); setTimeout(() => setToast(null), 3000); };

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await wpGet(`/${type}${qs({ per_page: 100, status: status || 'publish,draft,pending,future,private', search, orderby: 'modified', _embed: 1 })}`);
      setItems(data || []);
    } catch (e) { showToast(e.message, true); }
    setLoading(false);
  }, [type, status, search]);

  useEffect(() => {
    const timer = window.setTimeout(load, 0);
    return () => window.clearTimeout(timer);
  }, [load]);
  useEffect(() => { if (type === 'posts') wpGet(`/categories${qs({ per_page: 100 })}`).then(r => setCats(r.data || [])).catch(() => {}); }, [type]);

  // deep-link ?edit=<id>
  useEffect(() => {
    const id = params.get('edit');
    if (id && !editing) wpGet(`/${type}/${id}${qs({ context: 'edit' })}`).then(r => setEditing(r.data)).catch(() => {});
  }, [params]); // eslint-disable-line

  const openNew = () => setEditing({ title: '', content: '', status: 'draft', excerpt: '', categories: [], tags: [], _tagNames: '' });
  const openEdit = async (it) => {
    try {
      const { data } = await wpGet(`/${type}/${it.id}${qs({ context: 'edit' })}`);
      let tagNames = '';
      if (type === 'posts' && data.tags?.length) {
        const { data: t } = await wpGet(`/tags${qs({ include: data.tags.join(','), per_page: 100 })}`);
        tagNames = (t || []).map(x => x.name).join(', ');
      }
      setEditing({ ...data, _authorName: it._embedded?.author?.[0]?.name, title: data.title?.raw ?? stripHtml(data.title?.rendered), content: data.content?.raw ?? data.content?.rendered ?? '', excerpt: data.excerpt?.raw ?? '', _tagNames: tagNames });
    } catch (e) { showToast(e.message, true); }
  };
  const closeEdit = () => { setEditing(null); if (params.get('edit')) { params.delete('edit'); setParams(params, { replace: true }); } };

  const remove = async (it) => {
    if (!window.confirm(`Move "${stripHtml(it.title?.rendered) || 'this item'}" to Trash?`)) return;
    try { await wpDelete(`/${type}/${it.id}${qs({ force: false })}`); showToast('Moved to Trash.'); load(); }
    catch (e) { showToast(e.message, true); }
  };

  return (
    <div style={{ padding: '26px 24px' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 18, flexWrap: 'wrap' }}>
        <h1 style={{ margin: 0, fontSize: 21, color: 'var(--text-main)' }}>{label}</h1>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <Link to="/wordpress/users" style={{ ...btn(), textDecoration: 'none' }}><Users size={15} /> Authors</Link>
          {canManageAccess && (
            <button onClick={() => setManageAccess(true)} style={btn()}><Users size={15} /> Manage access</button>
          )}
          <button onClick={openNew} style={btn('var(--primary)', '#fff')}><Plus size={15} /> New {label.replace(/s$/, '')}</button>
        </div>
      </div>

      <div style={{ display: 'flex', gap: 10, marginBottom: 14, flexWrap: 'wrap' }}>
        <div style={{ position: 'relative', flex: '1 1 240px' }}>
          <Search size={15} style={{ position: 'absolute', left: 11, top: 11, color: 'var(--text-muted)' }} />
          <input value={search} onChange={e => setSearch(e.target.value)} placeholder={`Search ${label.toLowerCase()}…`} style={{ ...field, paddingLeft: 34 }} />
        </div>
        <select value={status} onChange={e => setStatus(e.target.value)} style={{ ...field, width: 'auto', cursor: 'pointer' }}>
          <option value="">All statuses</option>
          <option value="publish">Published</option>
          <option value="draft">Draft</option>
          <option value="pending">Pending</option>
          <option value="future">Scheduled</option>
          <option value="private">Private</option>
        </select>
      </div>

      {loading ? (
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: 'var(--text-muted)', padding: 24 }}><Loader2 size={18} className="ma-spin" /> Loading…</div>
      ) : items.length === 0 ? (
        <p style={{ color: 'var(--text-muted)', padding: 20 }}>No {label.toLowerCase()} found.</p>
      ) : (
        <div style={{ border: '1px solid var(--outline-variant)', borderRadius: 10, overflow: 'hidden' }}>
          {items.map((it, i) => {
            const [bg, fg] = STATUS_STYLE[it.status] || STATUS_STYLE.private;
            return (
              <div key={it.id} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '12px 14px', borderTop: i ? '1px solid var(--outline-variant)' : 'none', background: 'var(--surface-container-low)' }}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 600, color: 'var(--text-main)', fontSize: 14, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{stripHtml(it.title?.rendered) || '(no title)'}</div>
                  <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 3 }}>By {it._embedded?.author?.[0]?.name || `Author #${it.author}`}</div>
                  <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>{new Date(it.modified).toLocaleDateString()} · <span style={{ padding: '1px 7px', borderRadius: 999, background: bg, color: fg }}>{it.status}</span></div>
                </div>
                <a href={it.link} target="_blank" rel="noreferrer" title="View" style={btn()}><Eye size={14} /></a>
                <button onClick={() => openEdit(it)} title="Edit" style={btn()}><Edit2 size={14} /></button>
                <button onClick={() => remove(it)} title="Trash" style={{ ...btn(), color: '#dc2626' }}><Trash2 size={14} /></button>
              </div>
            );
          })}
        </div>
      )}

      {editing && <Editor key={`${type}:${editing.id || 'new'}`} type={type} label={label} post={editing} cats={cats} onClose={closeEdit} onSaved={(msg) => { showToast(msg); load(); }} onDraftCreated={load} />}
      {manageAccess && <ManageAccessModal onClose={() => setManageAccess(false)} showToast={showToast} />}
      {toast && <div style={{ position: 'fixed', bottom: 22, left: '50%', transform: 'translateX(-50%)', background: toast.err ? '#dc2626' : '#16a34a', color: '#fff', padding: '10px 18px', borderRadius: 10, fontSize: 13.5, zIndex: 1000, boxShadow: '0 8px 24px rgba(0,0,0,.2)' }}>{toast.m}</div>}
    </div>
  );
}

// A single labelled on/off switch used in the manage-access modal.
function AccessToggle({ label, on, busy, onClick }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3, flex: 'none', width: 88 }}>
      <span style={{ fontSize: 10.5, color: on ? '#166534' : 'var(--text-muted)', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '.02em' }}>{label}</span>
      <button onClick={onClick} disabled={busy}
        title={on ? `Turn off ${label.toLowerCase()}` : `Turn on ${label.toLowerCase()}`}
        style={{ width: 44, height: 24, borderRadius: 999, border: 'none', cursor: busy ? 'wait' : 'pointer', position: 'relative', background: on ? 'var(--primary)' : 'var(--outline-variant)', transition: 'background .15s', opacity: busy ? 0.6 : 1 }}>
        <span style={{ position: 'absolute', top: 2, left: on ? 22 : 2, width: 20, height: 20, borderRadius: '50%', background: '#fff', transition: 'left .15s', boxShadow: '0 1px 3px rgba(0,0,0,.3)' }} />
      </button>
    </div>
  );
}

// Content lead / admin: grant or revoke PUBLISH rights for Content-team writers,
// and (superuser only) the power to grant access to others — straight from the
// Articles page. Writers are draft-only until granted here.
function ManageAccessModal({ onClose, showToast }) {
  const [rows, setRows] = useState(null);
  const [canEditGrant, setCanEditGrant] = useState(false);
  const [saving, setSaving] = useState('');
  const [q, setQ] = useState('');

  useEffect(() => {
    getArticleAccess()
      .then((r) => { setRows(r?.members || []); setCanEditGrant(Boolean(r?.can_edit_grant)); })
      .catch((e) => { showToast(e?.message || 'Could not load access list.', true); setRows([]); });
  }, []); // eslint-disable-line

  // Flip one permission (`can_publish` or `can_grant`) for a member.
  const toggle = async (row, key) => {
    const next = !row[key];
    setSaving(row.user_id + key);
    try {
      await setArticleAccess({ user_id: row.user_id, member_id: row.member_id, [key]: next });
      setRows((list) => list.map((r) => (r.user_id === row.user_id ? { ...r, [key]: next } : r)));
      const what = key === 'can_grant' ? 'grant access to others' : 'publish';
      showToast(next ? `${row.name} can now ${what}.` : `Removed “${what}” from ${row.name}.`);
    } catch (e) {
      showToast(e?.message || 'Update failed.', true);
    }
    setSaving('');
  };

  const filtered = (rows || []).filter((r) =>
    `${r.name} ${r.email}`.toLowerCase().includes(q.trim().toLowerCase()));

  return (
    <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.5)', zIndex: 950, display: 'grid', placeItems: 'center', padding: 16 }} onClick={onClose}>
      <div onClick={(e) => e.stopPropagation()} style={{ background: 'var(--surface)', borderRadius: 14, width: '100%', maxWidth: 560, maxHeight: '82vh', display: 'flex', flexDirection: 'column', border: '1px solid var(--outline-variant)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '16px 20px', borderBottom: '1px solid var(--outline-variant)' }}>
          <div>
            <h3 style={{ margin: 0, fontSize: 16, color: 'var(--text-main)' }}>Manage publishing access</h3>
            <p style={{ margin: '4px 0 0', fontSize: 12.5, color: 'var(--text-muted)' }}>Content writers can save drafts. Turn on <b>Publish</b> for people you trust to publish directly{canEditGrant ? ', and ' : '.'}{canEditGrant ? <><b>Grant access</b> to let someone manage access for others.</> : ''}</p>
          </div>
          <button onClick={onClose} style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}><X size={18} /></button>
        </div>
        <div style={{ padding: '12px 20px 0' }}>
          <div style={{ position: 'relative' }}>
            <Search size={15} style={{ position: 'absolute', left: 11, top: 11, color: 'var(--text-muted)' }} />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search content team…" style={{ ...field, paddingLeft: 34 }} />
          </div>
        </div>
        <div style={{ padding: 16, overflowY: 'auto' }}>
          {rows === null ? (
            <div style={{ color: 'var(--text-muted)', padding: 20, textAlign: 'center' }}><Loader2 size={18} className="ma-spin" /></div>
          ) : filtered.length === 0 ? (
            <div style={{ color: 'var(--text-muted)', padding: 24, textAlign: 'center', fontSize: 13.5 }}>{q ? 'No one matches your search.' : 'No content-team members with a login account yet.'}</div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {filtered.map((r) => (
                <div key={r.user_id} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 12px', borderRadius: 10, border: '1px solid var(--outline-variant)', background: 'var(--surface-container-low)' }}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontWeight: 600, fontSize: 13.5, color: 'var(--text-main)' }}>{r.name}</div>
                    <div style={{ fontSize: 12, color: 'var(--text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.email}</div>
                  </div>
                  <AccessToggle label="Publish" on={r.can_publish} busy={saving === r.user_id + 'can_publish'} onClick={() => toggle(r, 'can_publish')} />
                  {canEditGrant && (
                    <AccessToggle label="Grant access" on={r.can_grant} busy={saving === r.user_id + 'can_grant'} onClick={() => toggle(r, 'can_grant')} />
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Editor({ type, label, post, cats, onClose, onSaved, onDraftCreated }) {
  const { articleAccess } = useMe();
  const { user } = useContext(AuthContext);
  const userId = user?.user_id;
  const draftOnly = articleAccess === 'draft';   // content writer: no publishing
  const [f, setF] = useState(post);
  const formRef = useRef(post);
  const draftIdRef = useRef(post.id || null);
  const revisionRef = useRef(0);
  const syncedRevisionRef = useRef(0);
  const inFlightRef = useRef(null);
  const manualSaveRef = useRef(false);
  const mountedRef = useRef(true);
  const authorChoiceRef = useRef('');
  const [recovery, setRecovery] = useState(() => {
    try { return readArticleRecovery(window.localStorage, articleRecoveryKey(userId, type, post.id)); }
    catch { return null; }
  });
  const [autoStatus, setAutoStatus] = useState('');
  const [localSaved, setLocalSaved] = useState(true);
  const [saving, setSaving] = useState(false);
  const [mode, setMode] = useState('visual');   // 'visual' | 'html'
  const [picker, setPicker] = useState(false);
  const [full, setFull] = useState(false);      // distraction-free full screen
  const [newCat, setNewCat] = useState('');
  const [localCats, setLocalCats] = useState(cats);
  const [featuredUrl, setFeaturedUrl] = useState(post._featuredUrl || '');
  const [authors, setAuthors] = useState(null);
  const [authorError, setAuthorError] = useState('');
  const [authorChoice, setAuthorChoice] = useState('');
  const [authorQuery, setAuthorQuery] = useState('');
  const storage = () => { try { return window.localStorage; } catch { return null; } };
  const recoveryKey = (id = post.id) => articleRecoveryKey(userId, type, id);
  const persist = (next, choice = authorChoiceRef.current) => {
    if (type !== 'posts' || !userId) return;
    const ok = writeArticleRecovery(storage(), recoveryKey(draftIdRef.current), next, draftIdRef.current, choice);
    setLocalSaved(ok);
    setAutoStatus(ok ? 'Saved on this device' : 'Local recovery unavailable');
  };
  const set = (k, v) => {
    const next = { ...formRef.current, [k]: v };
    formRef.current = next;
    setF(next);
    if (type === 'posts') { revisionRef.current += 1; persist(next); }
  };
  const changeAuthorChoice = (choice) => {
    authorChoiceRef.current = choice;
    setAuthorChoice(choice);
    if (type === 'posts') { revisionRef.current += 1; persist(formRef.current, choice); }
  };
  const isNew = !post.id;
  const ownMember = authors?.members?.find((member) => member.user_id === authors.me_user_id);
  const ownAuthor = ownMember?.author;
  const canSelectAuthor = type === 'posts' && authors?.can_select_author === true;
  const selectableAuthors = canSelectAuthor ? authors.selectable_authors || [] : [];
  const selectedAuthorId = Number(authorChoice);
  const matchingAuthors = selectableAuthors.filter((author) =>
    (author.name || '').toLocaleLowerCase().includes(authorQuery.trim().toLocaleLowerCase()));
  const selectedAuthor = selectableAuthors.find((author) => author.id === selectedAuthorId);
  const visibleAuthors = selectedAuthor && !matchingAuthors.some((author) => author.id === selectedAuthorId)
    ? [selectedAuthor, ...matchingAuthors] : matchingAuthors;
  const hasAuthorOverride = canSelectAuthor && authorChoice !== '';
  const validAuthorOverride = hasAuthorOverride && Number.isInteger(selectedAuthorId) && selectedAuthorId > 0
    && selectableAuthors.some((author) => author.id === selectedAuthorId);
  const ownStatus = ownMember?.problem_status;
  const validOwnAuthor = Number.isInteger(ownAuthor?.id) && ownAuthor.id > 0;
  const ownConnected = validOwnAuthor && (ownStatus === null || ownStatus === undefined);
  const ownProblem = authors && !ownConnected
    ? ownMember?.problem || 'Author directory could not verify your account.' : '';
  const ownIdentityProblem = ownStatus === 409;
  const blockingAuthorError = authorError || (ownProblem && !ownIdentityProblem ? ownProblem : '');
  const authorSaveBlocked = hasAuthorOverride ? !validAuthorOverride || Boolean(blockingAuthorError)
    : isNew && (!ownConnected || Boolean(authorError));
  const displayedAuthorError = blockingAuthorError || (hasAuthorOverride && !validAuthorOverride
    ? 'Choose an available WordPress author.'
    : isNew && !ownConnected && !hasAuthorOverride ? ownProblem : '');
  const creditedName = isNew ? ownConnected ? ownAuthor.name || '' : '' : post._authorName || post._embedded?.author?.[0]?.name
    || selectableAuthors.find((author) => author.id === post.author)?.name
    || authors?.members?.find((member) => member.author?.id === post.author)?.author?.name
    || `Author #${post.author}`;
  const defaultAuthorLabel = isNew
    ? ownConnected ? `Automatic: ${creditedName}` : 'Automatic: No connected author'
    : `Keep: ${creditedName}`;
  useEffect(() => {
    let active = true;
    getWordPressAuthors().then(({ data }) => {
      if (!active) return;
      setAuthors(data);
    }).catch((error) => { if (active) setAuthorError(error.message || 'Could not load WordPress authors.'); });
    return () => { active = false; };
  }, [post.id]);

  useEffect(() => {
    const fm = post.featured_media || post._embedded?.['wp:featuredmedia']?.[0]?.id;
    if (fm) wpGet(`/media/${fm}${qs({ _fields: 'source_url' })}`).then(r => setFeaturedUrl(r.data?.source_url || '')).catch(() => {});
  }, []); // eslint-disable-line

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => {
    if (type !== 'posts' || !userId || recovery || !canAutoSaveDraft(post)) return;
    const timer = window.setInterval(async () => {
      if (manualSaveRef.current || inFlightRef.current || authorSaveBlocked ||
          revisionRef.current <= syncedRevisionRef.current) return;
      const snapshot = articleDraftFields(formRef.current);
      if (!draftIdRef.current && !snapshot.title.trim() && !stripHtml(snapshot.content).trim() && !snapshot.excerpt.trim()) return;
      const revision = revisionRef.current;
      const task = (async () => {
        if (mountedRef.current) setAutoStatus('Saving draft...');
        const authorId = validAuthorOverride ? Number(authorChoiceRef.current) : null;
        const body = await buildPostBody(snapshot, type, 'draft', authorId);
        const oldId = draftIdRef.current;
        const { data } = oldId ? await wpUpdate(`/${type}/${oldId}`, body) : await wpCreate(`/${type}`, body);
        if (!oldId) {
          if (!data?.id) throw new Error('WordPress did not return a draft ID.');
          draftIdRef.current = data.id;
          const saved = readArticleRecovery(storage(), recoveryKey(null));
          if (saved) writeArticleRecovery(storage(), recoveryKey(data.id), saved.form, data.id, saved.authorChoice);
          clearArticleRecovery(storage(), recoveryKey(null));
          onDraftCreated();
        }
        syncedRevisionRef.current = revision;
        if (revisionRef.current === revision) {
          clearArticleRecovery(storage(), recoveryKey(draftIdRef.current));
          if (mountedRef.current) setAutoStatus('Draft saved to WordPress');
        } else {
          persist(formRef.current);
        }
      })();
      inFlightRef.current = task;
      try { await task; }
      catch (error) {
        if (mountedRef.current) setAutoStatus(localSaved ? 'Saved on this device; WordPress is unavailable' : 'Draft could not be saved');
        console.error('Article autosave failed:', error);
      } finally { if (inFlightRef.current === task) inFlightRef.current = null; }
    }, 4000);
    return () => window.clearInterval(timer);
  }, [type, userId, recovery, post, authorSaveBlocked, validAuthorOverride, localSaved]); // eslint-disable-line

  useEffect(() => {
    if (type !== 'posts') return;
    const warn = (event) => {
      if (revisionRef.current > syncedRevisionRef.current && !localSaved) {
        event.preventDefault();
        event.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [type, localSaved]);

  const restore = () => {
    const next = { ...post, ...recovery.form };
    formRef.current = next;
    setF(next);
    if (next.featured_media !== post.featured_media) {
      setFeaturedUrl('');
      if (next.featured_media) wpGet(`/media/${next.featured_media}${qs({ _fields: 'source_url' })}`)
        .then(({ data }) => setFeaturedUrl(data?.source_url || '')).catch(() => {});
    }
    draftIdRef.current = recovery.postId || post.id || null;
    authorChoiceRef.current = recovery.authorChoice || '';
    setAuthorChoice(authorChoiceRef.current);
    revisionRef.current += 1;
    setAutoStatus('Recovered on this device');
    setRecovery(null);
  };
  const discardRecovery = () => {
    clearArticleRecovery(storage(), recoveryKey());
    setRecovery(null);
  };
  const closeEditor = () => {
    if (type === 'posts' && revisionRef.current > syncedRevisionRef.current && !localSaved &&
        !window.confirm('This draft could not be saved on this device. Close and lose your latest changes?')) return;
    onClose();
  };

  const save = async (publish) => {
    if (saving) return;
    if (authorSaveBlocked) {
      alert(displayedAuthorError || 'Wait for your credited author to load.');
      return;
    }
    manualSaveRef.current = true;
    setSaving(true);
    try {
      if (inFlightRef.current) await inFlightRef.current.catch(() => {});
      const body = await buildPostBody(formRef.current, type, publish === true ? 'publish' : 'draft',
        validAuthorOverride ? Number(authorChoiceRef.current) : null);
      const id = draftIdRef.current;
      if (id) await wpUpdate(`/${type}/${id}`, body);
      else await wpCreate(`/${type}`, body);
      if (type === 'posts') {
        clearArticleRecovery(storage(), recoveryKey(null));
        clearArticleRecovery(storage(), recoveryKey(draftIdRef.current));
      }
      syncedRevisionRef.current = revisionRef.current;
      onSaved(id || !isNew ? 'Saved.' : `${label.replace(/s$/, '')} created.`);
      onClose();
    } catch (e) { alert(e.message); }
    finally { manualSaveRef.current = false; setSaving(false); }
  };

  return (
    <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.45)', zIndex: 900, display: 'flex', justifyContent: 'center', overflowY: 'auto', padding: full ? 0 : '24px 16px' }} onClick={closeEditor}>
      <div onClick={e => e.stopPropagation()} style={{ background: 'var(--surface)', borderRadius: full ? 0 : 14, width: '100%', maxWidth: full ? '100%' : 860, height: full ? '100%' : 'fit-content', maxHeight: full ? '100%' : 'calc(100vh - 48px)', display: 'flex', flexDirection: 'column', border: '1px solid var(--outline-variant)' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 20px', borderBottom: '1px solid var(--outline-variant)' }}>
          <h2 style={{ margin: 0, fontSize: 16, color: 'var(--text-main)' }}>{isNew ? `New ${label.replace(/s$/, '')}` : `Edit ${label.replace(/s$/, '')}`}</h2>
          <div style={{ display: 'flex', gap: 6 }}>
            <button onClick={() => setFull(v => !v)} title={full ? 'Exit full screen' : 'Full screen'} style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}>{full ? <Minimize2 size={18} /> : <Maximize2 size={18} />}</button>
            <button onClick={closeEditor} title="Close editor" style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}><X size={20} /></button>
          </div>
        </div>

        {recovery && <div role="alert" style={{ padding: '12px 20px', background: '#fff7e8', borderBottom: '1px solid var(--outline-variant)', color: 'var(--text-main)', display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', fontSize: 13 }}>
          <span style={{ flex: 1 }}>Unsaved changes from this device were found. Restore them?</span>
          <button onClick={restore} style={btn('var(--primary)', '#fff')}>Restore</button>
          <button onClick={discardRecovery} style={btn()}>Discard</button>
        </div>}

        <div inert={recovery ? true : undefined} style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 14, flex: 1, overflowY: 'auto', minHeight: 0 }}>
          <input value={f.title} onChange={e => set('title', e.target.value)} placeholder="Title" style={{ ...field, fontSize: 18, fontWeight: 700 }} />
          <div style={{ minWidth: 0 }}>
            <label htmlFor="wp-post-author" style={{ fontSize: 12.5, color: 'var(--text-muted)', fontWeight: 600, display: 'block', marginBottom: 6 }}>Credited author</label>
            {canSelectAuthor ? (
              <div style={{ display: 'grid', gap: 8 }}>
                <div style={{ position: 'relative' }}>
                  <Search size={15} aria-hidden="true" style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', color: 'var(--text-muted)', pointerEvents: 'none' }} />
                  <input type="search" aria-label="Search credited authors" value={authorQuery}
                    onChange={(e) => setAuthorQuery(e.target.value)} placeholder="Search authors by name" disabled={saving}
                    style={{ ...field, paddingLeft: 36 }} />
                </div>
                <select id="wp-post-author" value={authorChoice} onChange={(e) => { changeAuthorChoice(e.target.value); setAuthorQuery(''); }} disabled={saving}
                  aria-invalid={Boolean(displayedAuthorError)} aria-describedby={displayedAuthorError ? 'wp-post-author-error' : undefined}
                  style={{ ...field, minWidth: 0, maxWidth: '100%', textOverflow: 'ellipsis', cursor: saving ? 'wait' : 'pointer' }}>
                  <option value="">{defaultAuthorLabel}</option>
                  {visibleAuthors.map((author) => (
                    <option key={author.id} value={author.id}>{author.name || `Author #${author.id}`}</option>
                  ))}
                </select>
                {authorQuery.trim() && matchingAuthors.length === 0 &&
                  <span role="status" style={{ fontSize: 12, color: 'var(--text-muted)' }}>No authors match your search.</span>}
              </div>
            ) : (
              <input id="wp-post-author" style={field} value={creditedName} readOnly placeholder={authorError ? 'Author unavailable' : authors ? 'No connected author' : 'Loading author...'} />
            )}
            {displayedAuthorError && <p id="wp-post-author-error" role="alert" style={{ fontSize: 12.5, color: '#b91c1c', marginTop: 6 }}>{displayedAuthorError}</p>}
          </div>

          {isNew && !((f.content || '').trim()) && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span style={{ fontSize: 12.5, color: 'var(--text-muted)', display: 'inline-flex', alignItems: 'center', gap: 5 }}><Sparkles size={14} /> Start from a template:</span>
              {[['interview', 'Interview'], ['report', 'Report'], ['news', 'News']].map(([k, lbl]) => (
                <button key={k} onClick={() => set('content', TEMPLATES[k])} style={{ ...btn(), padding: '5px 11px', fontSize: 12.5 }}>{lbl}</button>
              ))}
            </div>
          )}

          {type === 'pages' && post.id && (
            <a href={`https://ties.tiesverse.com/wp-admin/post.php?post=${post.id}&action=elementor`} target="_blank" rel="noreferrer" style={{ ...btn(), alignSelf: 'flex-start', color: '#a855f7' }}><ExternalLink size={14} /> Edit layout in Elementor</a>
          )}

          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <label style={{ fontSize: 12.5, color: 'var(--text-muted)', fontWeight: 600 }}>Content</label>
              <div style={{ display: 'inline-flex', border: '1px solid var(--outline-variant)', borderRadius: 8, overflow: 'hidden' }}>
                <button onClick={() => setMode('visual')} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '5px 11px', border: 'none', cursor: 'pointer', fontSize: 12, fontWeight: 600, background: mode === 'visual' ? 'var(--primary)' : 'transparent', color: mode === 'visual' ? '#fff' : 'var(--text-muted)' }}><Type size={13} /> Visual</button>
                <button onClick={() => setMode('html')} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '5px 11px', border: 'none', cursor: 'pointer', fontSize: 12, fontWeight: 600, background: mode === 'html' ? 'var(--primary)' : 'transparent', color: mode === 'html' ? '#fff' : 'var(--text-muted)' }}><Code2 size={13} /> HTML</button>
              </div>
            </div>
            {mode === 'visual'
              ? <RichTextEditor value={f.content} onChange={(html) => set('content', html)} />
              : <textarea value={f.content} onChange={e => set('content', e.target.value)} rows={14} placeholder="Raw HTML…" style={{ ...field, fontFamily: 'ui-monospace, monospace', fontSize: 13, resize: 'vertical' }} />}
            <p style={{ fontSize: 11.5, color: 'var(--text-muted)', margin: '6px 2px 0' }}>Write normally — use the toolbar for headings, lists, links and images. No HTML needed.</p>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
            <div>
              <label style={{ fontSize: 12.5, color: 'var(--text-muted)', fontWeight: 600, display: 'block', marginBottom: 6 }}>Status</label>
              {draftOnly ? (
                <select value="draft" disabled style={{ ...field, cursor: 'not-allowed', opacity: 0.7 }}>
                  <option value="draft">Draft (a lead reviews &amp; publishes)</option>
                </select>
              ) : (
                <select value={f.status} onChange={e => set('status', e.target.value)} style={{ ...field, cursor: 'pointer' }}>
                  <option value="draft">Draft</option><option value="publish">Published</option>
                  <option value="pending">Pending review</option><option value="private">Private</option>
                </select>
              )}
            </div>
            <div>
              <label style={{ fontSize: 12.5, color: 'var(--text-muted)', fontWeight: 600, display: 'block', marginBottom: 6 }}>Featured image</label>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                {featuredUrl ? <img src={featuredUrl} alt="" style={{ width: 42, height: 42, borderRadius: 6, objectFit: 'cover', border: '1px solid var(--outline-variant)' }} /> : <div style={{ width: 42, height: 42, borderRadius: 6, background: 'var(--surface-container-low)', border: '1px dashed var(--outline-variant)', display: 'grid', placeItems: 'center', color: 'var(--text-muted)' }}><ImageIcon size={16} /></div>}
                <button onClick={() => setPicker(true)} style={btn()}>Choose</button>
                {featuredUrl && <button onClick={() => { set('featured_media', 0); setFeaturedUrl(''); }} style={{ ...btn(), color: '#dc2626' }}>Remove</button>}
              </div>
            </div>
          </div>

          {type === 'posts' && (
            <>
              <div>
                <label style={{ fontSize: 12.5, color: 'var(--text-muted)', fontWeight: 600, display: 'block', marginBottom: 6 }}>Categories — tap to select</label>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, maxHeight: 130, overflowY: 'auto', padding: 4 }}>
                  {localCats.map(c => {
                    const on = (f.categories || []).includes(c.id);
                    return <button key={c.id} onClick={() => set('categories', on ? f.categories.filter(x => x !== c.id) : [...(f.categories || []), c.id])} style={{ ...btn(on ? 'var(--primary)' : '', on ? '#fff' : ''), padding: '5px 11px', fontSize: 12.5 }}>{c.name}</button>;
                  })}
                </div>
                <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
                  <input value={newCat} onChange={e => setNewCat(e.target.value)} onKeyDown={async e => {
                    if (e.key === 'Enter' && newCat.trim()) {
                      const name = newCat.trim();
                      try { const { data } = await wpCreate('/categories', { name }); if (data?.id) { setLocalCats(cs => [...cs, data]); set('categories', [...(f.categories || []), data.id]); } } catch (err) { alert(err.message); }
                      setNewCat('');
                    }
                  }} placeholder="+ New category (Enter to add)" style={{ ...field, fontSize: 12.5, padding: '7px 10px' }} />
                </div>
              </div>
              <TagChips value={f._tagNames || ''} onChange={v => set('_tagNames', v)} />
            </>
          )}

          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <label style={{ fontSize: 12.5, color: 'var(--text-muted)', fontWeight: 600 }}>Excerpt (short summary)</label>
              <button onClick={() => set('excerpt', stripHtml(f.content || '').replace(/\s+/g, ' ').trim().slice(0, 220))} style={{ fontSize: 12, color: 'var(--primary)', background: 'none', border: 'none', cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 4 }}><Sparkles size={12} /> Auto from content</button>
            </div>
            <textarea value={f.excerpt} onChange={e => set('excerpt', e.target.value)} rows={2} placeholder="Leave blank to auto-generate from the content." style={{ ...field, resize: 'vertical' }} />
          </div>
        </div>

        <div inert={recovery ? true : undefined} style={{ display: 'flex', gap: 10, padding: '14px 20px', borderTop: '1px solid var(--outline-variant)', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap' }}>
          <span role="status" style={{ fontSize: 12, color: autoStatus.includes('unavailable') || autoStatus.includes('could not') ? '#b91c1c' : 'var(--text-muted)' }}>
            {type === 'posts' ? autoStatus || (canAutoSaveDraft(post) ? 'Draft saves automatically as you write' : 'Changes stay on this device until you update') : ''}
          </span>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', justifyContent: 'flex-end', minWidth: 0, maxWidth: '100%' }}>
            <button onClick={closeEditor} style={{ ...btn(), flexShrink: 0, whiteSpace: 'nowrap' }}>Close</button>
            <button onClick={() => save(false)} disabled={saving || authorSaveBlocked} style={{ ...btn(draftOnly ? 'var(--primary)' : '', draftOnly ? '#fff' : ''), flexShrink: 0, whiteSpace: 'nowrap' }}>{saving ? <Loader2 size={14} className="ma-spin" /> : <Save size={14} />} Save draft</button>
            {!draftOnly && (
              <button onClick={() => save(true)} disabled={saving || authorSaveBlocked} style={{ ...btn('var(--primary)', '#fff'), flexShrink: 0, whiteSpace: 'nowrap' }}>{saving ? <Loader2 size={14} className="ma-spin" /> : <Send size={14} />} {f.status === 'publish' ? 'Update' : 'Publish'}</button>
            )}
          </div>
        </div>
      </div>

      {picker && <MediaPicker onClose={() => setPicker(false)} onPick={(m) => { set('featured_media', m.id); setFeaturedUrl(m.source_url); setPicker(false); }} />}
    </div>
  );
}

function TagChips({ value, onChange }) {
  const [input, setInput] = useState('');
  const tags = (value || '').split(',').map(s => s.trim()).filter(Boolean);
  const add = (t) => { const name = t.trim(); if (name && !tags.includes(name)) onChange([...tags, name].join(', ')); setInput(''); };
  const remove = (t) => onChange(tags.filter(x => x !== t).join(', '));
  return (
    <div>
      <label style={{ fontSize: 12.5, color: 'var(--text-muted)', fontWeight: 600, display: 'block', marginBottom: 6 }}>Tags</label>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center', padding: '6px 8px', border: '1px solid var(--outline-variant)', borderRadius: 8, background: 'var(--surface-container-low)' }}>
        {tags.map(t => (
          <span key={t} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12.5, background: 'var(--surface)', border: '1px solid var(--outline-variant)', borderRadius: 14, padding: '3px 6px 3px 10px' }}>
            {t}<button onClick={() => remove(t)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)', display: 'inline-flex', padding: 0 }}><X size={12} /></button>
          </span>
        ))}
        <input value={input} onChange={e => setInput(e.target.value)} onKeyDown={e => { if ((e.key === 'Enter' || e.key === ',') && input.trim()) { e.preventDefault(); add(input); } else if (e.key === 'Backspace' && !input && tags.length) { remove(tags[tags.length - 1]); } }} placeholder={tags.length ? '' : 'Type a tag, press Enter'} style={{ flex: 1, minWidth: 120, border: 'none', outline: 'none', background: 'transparent', color: 'var(--text-main)', fontSize: 13.5, padding: '4px 2px' }} />
      </div>
    </div>
  );
}

function MediaPicker({ onClose, onPick }) {
  const [media, setMedia] = useState([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [uploadErr, setUploadErr] = useState('');
  const [removingId, setRemovingId] = useState(null);
  // Delete an image from the WordPress media library (content writers get the
  // server's refusal as a message; leads and admins may delete).
  const remove = async (m) => {
    if (!window.confirm('Delete this image from the media library? Posts already using it will lose it.')) return;
    setUploadErr('');
    setRemovingId(m.id);
    try {
      await wpDelete(`/media/${m.id}?force=true`);
      setMedia(list => list.filter(x => x.id !== m.id));
    } catch (e) {
      setUploadErr(e?.message || 'Could not delete this image.');
    }
    setRemovingId(null);
  };
  useEffect(() => { wpGet(`/media${qs({ per_page: 40, media_type: 'image', _fields: 'id,source_url,alt_text,title' })}`).then(r => setMedia(r.data || [])).finally(() => setLoading(false)); }, []);

  // Upload a file from the user's computer, then select it as the featured image.
  const upload = async (file) => {
    if (!file) return;
    setUploadErr('');
    setUploading(true);
    try {
      const res = await wpUploadMedia(file);
      const m = res.data || res;
      if (m?.id && m?.source_url) {
        setMedia(list => [m, ...list]);   // show it at the top of the library too
        onPick(m);                        // and select it immediately
      } else {
        setUploadErr('Upload failed — please try again.');
      }
    } catch (e) {
      setUploadErr(e?.message || 'Upload failed.');
    }
    setUploading(false);
  };

  return (
    <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.5)', zIndex: 950, display: 'grid', placeItems: 'center', padding: 16 }} onClick={onClose}>
      <div onClick={e => e.stopPropagation()} style={{ background: 'var(--surface)', borderRadius: 12, width: '100%', maxWidth: 720, maxHeight: '80vh', display: 'flex', flexDirection: 'column', border: '1px solid var(--outline-variant)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '14px 18px', borderBottom: '1px solid var(--outline-variant)' }}>
          <h3 style={{ margin: 0, fontSize: 15, color: 'var(--text-main)' }}>Choose an image</h3>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <label style={{ ...btn('var(--primary)', '#fff'), cursor: uploading ? 'wait' : 'pointer', margin: 0 }}>
              {uploading ? <Loader2 size={14} className="ma-spin" /> : <Upload size={14} />} {uploading ? 'Uploading…' : 'Upload from computer'}
              <input type="file" accept="image/*" style={{ display: 'none' }} disabled={uploading}
                onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ''; }} />
            </label>
            <button onClick={onClose} style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}><X size={18} /></button>
          </div>
        </div>
        {uploadErr && <div style={{ padding: '8px 18px', color: '#dc2626', fontSize: 12.5 }}>{uploadErr}</div>}
        <div style={{ padding: 14, overflowY: 'auto' }}>
          {loading ? <div style={{ color: 'var(--text-muted)', padding: 20, textAlign: 'center' }}><Loader2 size={18} className="ma-spin" /></div> : (
            media.length === 0 ? (
              <div style={{ color: 'var(--text-muted)', padding: 24, textAlign: 'center', fontSize: 13.5 }}>No images yet — use “Upload from computer” above to add one.</div>
            ) : (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(100px, 1fr))', gap: 8 }}>
                {media.map(m => (
                  <div key={m.id} style={{ position: 'relative', opacity: removingId === m.id ? 0.5 : 1 }}>
                    <button onClick={() => onPick(m)} title={m.title?.rendered || ''} style={{ padding: 0, width: '100%', border: '1px solid var(--outline-variant)', borderRadius: 8, overflow: 'hidden', cursor: 'pointer', aspectRatio: '1', background: 'var(--surface-container-low)' }}><img src={m.source_url} alt={m.alt_text} style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} /></button>
                    {/* Delete from the media library — the picker had no way to clear a
                        wrong or duplicate upload, so mistakes piled up in the grid. */}
                    <button type="button" title="Delete this image from the library" disabled={removingId === m.id} onClick={(e) => { e.stopPropagation(); remove(m); }}
                      style={{ position: 'absolute', top: 6, right: 6, width: 26, height: 26, borderRadius: 7, border: 'none', background: 'rgba(0,0,0,.55)', color: '#fff', display: 'grid', placeItems: 'center', cursor: 'pointer' }}>
                      <Trash2 size={13} />
                    </button>
                  </div>
                ))}
              </div>
            )
          )}
        </div>
      </div>
    </div>
  );
}
