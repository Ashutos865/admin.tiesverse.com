import { useCallback, useEffect, useState } from 'react';
import { BookOpen, Eye, EyeOff, FileText, Link2, Pencil, Plus, Trash2, UserPlus } from 'lucide-react';
import {
    getBlogAccess, getBlogPosts, createBlogPost, updateBlogPost, deleteBlogPost,
    getBlogGrants, addBlogGrant, removeBlogGrant,
} from '../../apiClient';
import { useMe } from '../../context/MeContext';
import BlogWriter from './BlogWriter';

/**
 * Blogs — written here, published on tiesverse.com/blog.
 *
 * Who is allowed in is decided by the server (Advisory members, plus anyone a
 * superuser adds below); this page only shapes what those people see. A post
 * opens in the writer — one flowing document with a toolbar, WordPress-style —
 * and goes live the moment its author presses Publish: the people allowed to
 * write are the reviewers. A post tagged "iwt" belongs to the IWT Dialogue
 * site only: that site reads the feed filtered by the tag and tiesverse.com
 * reads it with the tag excluded.
 */

const SITE = 'https://www.tiesverse.com';
const IWT_TAG = 'iwt';

const card = { background: 'var(--surface-container-low)', border: '1px solid var(--outline-variant)', borderRadius: 12, padding: 18, marginBottom: 16 };
const h2 = { margin: '0 0 6px', fontSize: 16, fontWeight: 800, color: 'var(--text-main)' };
const hint = { margin: '0 0 12px', fontSize: 13, color: 'var(--text-muted)', lineHeight: 1.5 };
const input = { width: '100%', boxSizing: 'border-box', padding: '9px 12px', borderRadius: 8, border: '1px solid var(--outline-variant)', background: 'var(--surface)', color: 'var(--text-main)', fontSize: 14, fontFamily: 'inherit', outline: 'none' };
const btn = (bg, fg) => ({ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '8px 14px', borderRadius: 9, border: bg ? 'none' : '1px solid var(--outline-variant)', background: bg || 'transparent', color: fg || 'var(--text-main)', fontWeight: 700, fontSize: 13, cursor: 'pointer' });
const iconBtn = { display: 'inline-flex', alignItems: 'center', justifyContent: 'center', width: 32, height: 32, borderRadius: 8, border: '1px solid var(--outline-variant)', background: 'var(--surface)', color: 'var(--text-muted)', cursor: 'pointer' };
const pill = (on) => ({ padding: '2px 9px', borderRadius: 20, fontSize: 11, fontWeight: 700, background: on ? '#dcfce7' : '#f3f4f6', color: on ? '#166534' : '#4b5563' });

export default function Blogs() {
    const { isSuperuser } = useMe();
    const [access, setAccess] = useState(null);      // null = loading
    const [posts, setPosts] = useState(null);
    const [toast, setToast] = useState('');
    const [editingId, setEditingId] = useState(null);

    const flash = (m) => { setToast(m); window.setTimeout(() => setToast(''), 3500); };

    const load = useCallback(async () => {
        const res = await getBlogPosts();
        if (res?.error) { setPosts([]); return; }
        setPosts(Array.isArray(res?.posts) ? res.posts : []);
    }, []);

    useEffect(() => { getBlogAccess().then((res) => setAccess(res?.access || 'none')); }, []);
    useEffect(() => { if (access && access !== 'none') load(); }, [access, load]);

    if (access === null) return <p style={hint}>Checking your access…</p>;
    if (access === 'none') {
        return (
            <div style={card}>
                <h2 style={h2}>Blogs</h2>
                <p style={{ ...hint, margin: 0 }}>Blogs are written by Advisory members. An admin can add you from this page if you should be writing here.</p>
            </div>
        );
    }

    if (editingId) return <BlogWriter postId={editingId} onBack={() => { setEditingId(null); load(); }} />;

    return (
        <div style={{ maxWidth: 980 }}>
            {toast && <div style={{ position: 'fixed', top: 16, right: 16, zIndex: 50, background: 'var(--text-main)', color: '#fff', padding: '10px 16px', borderRadius: 10, fontSize: 13, fontWeight: 600 }}>{toast}</div>}

            <h1 style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 22, fontWeight: 800, margin: '0 0 4px', color: 'var(--text-main)' }}>
                <BookOpen size={22} /> Blogs
            </h1>
            <p style={{ ...hint, marginBottom: 18 }}>
                Published posts appear at <a href={`${SITE}/blog`} target="_blank" rel="noreferrer">tiesverse.com/blog</a>.
                Tick “Publish on the IWT Dialogue site” in the writer and the post appears at iwtdialogue.tiesverse.com/blog instead — never on tiesverse.com.
                {access === 'granted' ? ' You see your own posts.' : ' You see every post.'}
            </p>

            <NewPost flash={flash} onCreated={(p) => { load(); setEditingId(p.id); }} />

            <div style={card}>
                <h2 style={h2}>Posts</h2>
                {posts === null && <p style={{ ...hint, margin: 0 }}>Loading…</p>}
                {Array.isArray(posts) && posts.length === 0 && <p style={{ ...hint, margin: 0 }}>Nothing written yet. Start one above.</p>}
                {Array.isArray(posts) && posts.map((p) => (
                    <PostRow key={p.id} p={p} flash={flash} reload={load} onEdit={() => setEditingId(p.id)} />
                ))}
            </div>

            {isSuperuser && <Grants flash={flash} />}
        </div>
    );
}

/** Start a post: a title, or a Google Doc to bring in as a starting draft. */
function NewPost({ flash, onCreated }) {
    const [title, setTitle] = useState('');
    const [url, setUrl] = useState('');
    const [busy, setBusy] = useState(false);

    const create = async () => {
        if (!title.trim() && !url.trim()) return flash('Give the post a title, or paste a Google Doc link.');
        setBusy(true);
        const res = await createBlogPost({ title: title.trim(), url: url.trim() });
        setBusy(false);
        if (res?.id) { setTitle(''); setUrl(''); onCreated(res); }
        else flash(res?.error || 'Could not create the post.');
    };

    return (
        <div style={card}>
            <h2 style={h2}>New post</h2>
            <p style={hint}>Type a title and start writing, or paste a Google Doc link (shared as “anyone with the link can view”) to bring in its text and images.</p>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 10 }}>
                <input style={input} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Title" onKeyDown={(e) => e.key === 'Enter' && create()} />
                <input style={input} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="Google Doc link (optional)" />
                <button style={btn('var(--primary, #fe7a00)', '#fff')} disabled={busy} onClick={create}>
                    {url.trim() ? <Link2 size={15} /> : <Plus size={15} />} {busy ? 'Opening…' : 'Start writing'}
                </button>
            </div>
        </div>
    );
}

function PostRow({ p, flash, reload, onEdit }) {
    const [busy, setBusy] = useState(false);
    const live = p.status === 'published';

    const setStatus = async (status) => {
        if (status === 'published' && !window.confirm(`Publish "${p.title}"? It goes live on tiesverse.com/blog within two minutes.`)) return;
        setBusy(true);
        const res = await updateBlogPost(p.id, { status });
        setBusy(false);
        if (res?.error) return flash(res.error);
        flash(status === 'published' ? 'Published.' : 'Taken down — it is a draft again.');
        reload();
    };

    const remove = async () => {
        if (!window.confirm(`Delete "${p.title}"?${live ? ' It is live — its page on the website goes away.' : ''}`)) return;
        const res = await deleteBlogPost(p.id);
        if (res?.error) flash(res.error); else { flash('Deleted.'); reload(); }
    };

    return (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, border: '1px solid var(--outline-variant)', borderRadius: 10, padding: '10px 12px', marginBottom: 8, background: 'var(--surface)' }}>
            <FileText size={16} style={{ flex: 'none', color: 'var(--text-muted)' }} />
            <div style={{ minWidth: 0, flex: 1, cursor: 'pointer' }} onClick={onEdit}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                    <span style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-main)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{p.title}</span>
                    <span style={pill(live)}>{live ? 'live' : 'draft'}</span>
                    {(p.tags || []).includes(IWT_TAG) && <span style={pill(false)}>IWT</span>}
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 2 }}>
                    {p.author_name}{p.date ? ` · ${p.date}` : ''}{p.read_minutes ? ` · ${p.read_minutes} min read` : ''}
                    {(p.tags || []).length ? ` · ${p.tags.join(', ')}` : ''}
                    {live && <> · <a href={`${SITE}/blog/${p.slug}`} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>view</a></>}
                </div>
            </div>
            <button style={iconBtn} title="Open in the writer" onClick={onEdit}><Pencil size={14} /></button>
            {live
                ? <button style={iconBtn} title="Take down (back to draft)" disabled={busy} onClick={() => setStatus('draft')}><EyeOff size={14} /></button>
                : <button style={{ ...iconBtn, color: '#166534', borderColor: '#bbf7d0' }} title="Publish" disabled={busy} onClick={() => setStatus('published')}><Eye size={14} /></button>}
            <button style={{ ...iconBtn, color: '#b91c1c' }} title="Delete" onClick={remove}><Trash2 size={14} /></button>
        </div>
    );
}

/** Superuser only: members outside Advisory who may write. */
function Grants({ flash }) {
    const [q, setQ] = useState('');
    const [data, setData] = useState({ grants: [], matches: [] });

    const load = useCallback(async (query = '') => {
        const res = await getBlogGrants(query);
        if (!res?.error) setData({ grants: res.grants || [], matches: res.matches || [] });
    }, []);
    useEffect(() => { load(); }, [load]);
    useEffect(() => {
        const t = setTimeout(() => load(q.trim()), 250);
        return () => clearTimeout(t);
    }, [q, load]);

    const grant = async (m) => {
        const res = await addBlogGrant(m.member_id);
        if (res?.error) return flash(res.error);
        flash(`${m.name} can now write blogs.`); setQ(''); load();
    };
    const revoke = async (g) => {
        if (!window.confirm(`Remove blog access for ${g.name}? Their existing posts stay.`)) return;
        const res = await removeBlogGrant(g.member_id);
        if (res?.error) return flash(res.error);
        flash('Access removed.'); load();
    };

    return (
        <div style={card}>
            <h2 style={h2}><UserPlus size={16} style={{ verticalAlign: -3 }} /> Who can write</h2>
            <p style={hint}>Advisory members always can. Add anyone else by name or email; they will see “Blogs” in their menu and can write and publish their own posts.</p>
            <input style={{ ...input, marginBottom: 10 }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search members by name or email…" />
            {data.matches.length > 0 && (
                <div style={{ marginBottom: 12 }}>
                    {data.matches.map((m) => (
                        <div key={m.member_id} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '6px 0', fontSize: 13 }}>
                            <span style={{ flex: 1 }}><strong>{m.name}</strong> <span style={{ color: 'var(--text-muted)' }}>{m.email}{m.role ? ` · ${m.role}` : ''}</span></span>
                            {m.is_advisory ? <span style={pill(true)}>Advisory</span>
                                : data.grants.some((g) => g.member_id === m.member_id) ? <span style={pill(true)}>has access</span>
                                : <button style={btn()} onClick={() => grant(m)}><Plus size={13} /> Add</button>}
                        </div>
                    ))}
                </div>
            )}
            {data.grants.length === 0 && <p style={{ ...hint, margin: 0 }}>No one added yet.</p>}
            {data.grants.map((g) => (
                <div key={g.member_id} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 0', borderTop: '1px solid var(--outline-variant)', fontSize: 13 }}>
                    <span style={{ flex: 1 }}><strong>{g.name}</strong> <span style={{ color: 'var(--text-muted)' }}>{g.email}</span></span>
                    <button style={{ ...iconBtn, color: '#b91c1c' }} title="Remove access" onClick={() => revoke(g)}><Trash2 size={14} /></button>
                </div>
            ))}
        </div>
    );
}
