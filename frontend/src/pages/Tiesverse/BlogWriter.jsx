import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
    ArrowLeft, Bold, Eye, EyeOff, Heading2, Heading3, Image as ImageIcon, Italic, Link2,
    List, ListOrdered, Pilcrow, Quote, Upload,
} from 'lucide-react';
import { getBlogPost, updateBlogPost, uploadImage } from '../../apiClient';

/**
 * The blog writer: one page that reads like WordPress.
 *
 * A big title, a standfirst, and one flowing article area with a toolbar —
 * headings, bold, italic, lists, quote, link, image. No blocks to add or
 * arrange. The document is still SAVED as blocks (the format the website's
 * reader, the crawler pages and the IWT site all render), converted from the
 * editor's HTML on every save and back into HTML on load, so nothing
 * downstream had to change to get a friendlier editor.
 *
 * Saves itself: a second and a half after the last keystroke, and again on
 * Publish. The status line says when.
 */

const SITE = 'https://www.tiesverse.com';
const IWT_TAG = 'iwt';

/** Address from a title: lowercase words joined by hyphens, cut at a word before 80 characters. */
const autoSlug = (t) => {
    let s = String(t || '').toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
        .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
    if (s.length > 80) s = s.slice(0, 80).replace(/-[^-]*$/, '');
    return s;
};

// ── inline markers ↔ HTML ──────────────────────────────────────────────────
// Stored text uses **bold**, *italic* and [text](url); the editor uses tags.
const escapeHtml = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
function markersToHtml(text) {
    const parts = String(text || '').split(/(\[[^\]]+\]\(https?:\/\/[^)\s]+\)|\*\*[^*]+\*\*|\*[^*]+\*)/g).filter(Boolean);
    return parts.map((part) => {
        const link = part.match(/^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/);
        if (link) return `<a href="${escapeHtml(link[2])}">${escapeHtml(link[1])}</a>`;
        if (/^\*\*[^*]+\*\*$/.test(part)) return `<strong>${escapeHtml(part.slice(2, -2))}</strong>`;
        if (/^\*[^*]+\*$/.test(part)) return `<em>${escapeHtml(part.slice(1, -1))}</em>`;
        return escapeHtml(part);
    }).join('');
}
function nodeToMarkers(node) {
    let out = '';
    node.childNodes.forEach((n) => {
        if (n.nodeType === Node.TEXT_NODE) { out += n.textContent; return; }
        if (n.nodeType !== Node.ELEMENT_NODE) return;
        const tag = n.tagName.toLowerCase();
        const inner = nodeToMarkers(n).trim();
        if (tag === 'br') out += ' ';
        else if (!inner) out += '';
        else if (tag === 'strong' || tag === 'b') out += `**${inner}**`;
        else if (tag === 'em' || tag === 'i') out += `*${inner}*`;
        else if (tag === 'a' && /^https?:\/\//i.test(n.getAttribute('href') || '')) out += `[${inner}](${n.getAttribute('href')})`;
        else out += nodeToMarkers(n);
    });
    return out.replace(/\s+/g, ' ');
}

// ── blocks ↔ editor HTML ───────────────────────────────────────────────────
function blocksToHtml(blocks) {
    return (blocks || []).map((b) => {
        switch (b.type) {
            case 'h2': return `<h2>${markersToHtml(b.text)}</h2>`;
            case 'h3': return `<h3>${markersToHtml(b.text)}</h3>`;
            case 'quote': case 'pull': return `<blockquote>${markersToHtml(b.text)}</blockquote>`;
            case 'ul': case 'ol': return `<${b.type}>${(b.items || []).map((i) => `<li>${markersToHtml(i)}</li>`).join('')}</${b.type}>`;
            case 'img': return `<figure contenteditable="false"><img src="${escapeHtml(b.src)}" alt=""><figcaption contenteditable="true">${escapeHtml(b.caption || '')}</figcaption></figure>`;
            case 'table': return `<table contenteditable="false">${(b.rows || []).map((r, i) => `<tr>${r.map((c) => (i === 0 ? `<th>${escapeHtml(c)}</th>` : `<td>${escapeHtml(c)}</td>`)).join('')}</tr>`).join('')}</table>`;
            case 'ref': return `<p><em>Reference:</em> ${markersToHtml(b.text)}</p>`;
            default: return `<p>${markersToHtml(b.text)}</p>`;   // p, lead
        }
    }).join('');
}
function htmlToBlocks(root) {
    const out = [];
    const push = (b) => { if (b) out.push(b); };
    root.childNodes.forEach((n) => {
        if (n.nodeType === Node.TEXT_NODE) { const t = n.textContent.trim(); if (t) push({ type: 'p', text: t }); return; }
        if (n.nodeType !== Node.ELEMENT_NODE) return;
        const tag = n.tagName.toLowerCase();
        if (tag === 'h1' || tag === 'h2') { const t = nodeToMarkers(n).trim(); if (t) push({ type: 'h2', text: t }); }
        else if (tag === 'h3' || tag === 'h4') { const t = nodeToMarkers(n).trim(); if (t) push({ type: 'h3', text: t }); }
        else if (tag === 'blockquote') { const t = nodeToMarkers(n).trim(); if (t) push({ type: 'quote', text: t }); }
        else if (tag === 'ul' || tag === 'ol') {
            const items = [...n.querySelectorAll(':scope > li')].map((li) => nodeToMarkers(li).trim()).filter(Boolean);
            if (items.length) push({ type: tag, items });
        } else if (tag === 'figure' || tag === 'img') {
            const img = tag === 'img' ? n : n.querySelector('img');
            const cap = tag === 'figure' ? (n.querySelector('figcaption')?.textContent || '').trim() : '';
            if (img?.getAttribute('src')) push({ type: 'img', src: img.getAttribute('src'), caption: cap });
        } else if (tag === 'table') {
            const rows = [...n.querySelectorAll('tr')].map((tr) => [...tr.children].map((c) => c.textContent.trim()));
            if (rows.length) push({ type: 'table', rows });
        } else if (tag === 'div' && n.querySelector('h2,h3,ul,ol,blockquote,figure,table,p')) {
            out.push(...htmlToBlocks(n));   // a wrapper the browser inserted; descend
        } else {
            const t = nodeToMarkers(n).trim();
            if (t) push({ type: 'p', text: t });
        }
    });
    return out;
}

// ── paste sanitiser: keep structure, drop styling ──────────────────────────
const KEEP = new Set(['p', 'h2', 'h3', 'strong', 'b', 'em', 'i', 'ul', 'ol', 'li', 'blockquote', 'a', 'br']);
function sanitise(html) {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const walk = (node) => {
        [...node.childNodes].forEach((n) => {
            if (n.nodeType !== Node.ELEMENT_NODE) return;
            walk(n);
            const tag = n.tagName.toLowerCase();
            if (tag === 'h1' || tag === 'h4' || tag === 'h5' || tag === 'h6') {
                const h = doc.createElement(tag === 'h1' ? 'h2' : 'h3'); h.innerHTML = n.innerHTML; n.replaceWith(h); return;
            }
            if (!KEEP.has(tag)) { n.replaceWith(...n.childNodes); return; }
            [...n.attributes].forEach((a) => { if (!(tag === 'a' && a.name === 'href')) n.removeAttribute(a.name); });
            if (tag === 'a' && !/^https?:\/\//i.test(n.getAttribute('href') || '')) n.replaceWith(...n.childNodes);
        });
    };
    walk(doc.body);
    return doc.body.innerHTML;
}

const wc = (blocks) => blocks.reduce((n, b) => n + String(b.text || (b.items || []).join(' ')).split(/\s+/).filter(Boolean).length, 0);

export default function BlogWriter({ postId, onBack }) {
    const [post, setPost] = useState(null);
    const [title, setTitle] = useState('');
    const [dek, setDek] = useState('');
    const [meta, setMeta] = useState({ cover_url: '', tags: '', iwt: false, slug: '', seo_title: '', seo_description: '', author_name: '', author_role: '' });
    const [status, setStatus] = useState('draft');
    const [words, setWords] = useState(0);
    const [saveState, setSaveState] = useState('');      // '', 'Saving…', 'Saved 12:03', 'Could not save'
    const [uploading, setUploading] = useState(false);
    const [toast, setToast] = useState('');
    const editorRef = useRef(null);
    const dirty = useRef(false);
    const timer = useRef(null);
    const fileRef = useRef(null);
    // The saved body as HTML, and whether it has been placed into the editor.
    // The editor is only mounted once the post has loaded, so this cannot be
    // done inside the fetch callback; it happens in the effect below.
    const loadedHtml = useRef('');
    const hydrated = useRef(false);
    // Once the writer has typed in the address box, the title stops driving it.
    const slugTouched = useRef(false);

    const flash = (m) => { setToast(m); window.setTimeout(() => setToast(''), 3000); };

    useEffect(() => {
        getBlogPost(postId).then((res) => {
            if (res?.error) return flash(res.error);
            setPost(res);
            setTitle(res.title || ''); setDek(res.dek || ''); setStatus(res.status || 'draft');
            setMeta({
                cover_url: res.cover_url || '', tags: (res.tags || []).filter((t) => t !== IWT_TAG).join(', '),
                iwt: (res.tags || []).includes(IWT_TAG), slug: res.slug || '', seo_title: res.seo_title || '',
                seo_description: res.seo_description || '', author_name: res.author_name || '', author_role: res.author_role || '',
            });
            loadedHtml.current = blocksToHtml(res.blocks || []) || '<p></p>';
            hydrated.current = false;
            setWords(wc(res.blocks || []));
        });
    }, [postId]);

    // A draft's address follows its title until the writer edits the address
    // by hand. A live address never changes on its own.
    useEffect(() => {
        if (!post || status === 'published' || slugTouched.current) return;
        const s = autoSlug(title);
        if (s) setMeta((m) => (m.slug === s ? m : { ...m, slug: s }));
    }, [post, title, status]);

    // Place the saved body into the editor once it exists on screen.
    useEffect(() => {
        if (!post || !editorRef.current || hydrated.current) return;
        editorRef.current.innerHTML = loadedHtml.current;
        hydrated.current = true;
    }, [post]);

    const collect = useCallback(() => {
        const tags = meta.tags.split(',').map((t) => t.trim().toLowerCase()).filter(Boolean).concat(meta.iwt ? [IWT_TAG] : []);
        const body = {
            title, dek, tags, cover_url: meta.cover_url, seo_title: meta.seo_title,
            seo_description: meta.seo_description, author_name: meta.author_name, author_role: meta.author_role,
        };
        // Never send the body until the saved one is in the editor: a save
        // fired before that would replace the article with an empty box.
        if (hydrated.current && editorRef.current) body.blocks = htmlToBlocks(editorRef.current);
        if (meta.slug) body.slug = meta.slug;
        return body;
    }, [title, dek, meta, status]);

    const save = useCallback(async (extra = {}) => {
        setSaveState('Saving…');
        const res = await updateBlogPost(postId, { ...collect(), ...extra });
        if (res?.error) { setSaveState('Could not save'); flash(res.error); return null; }
        dirty.current = false;
        setSaveState('Saved ' + new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
        if (res.slug) setMeta((m) => ({ ...m, slug: res.slug }));
        if (res.status) setStatus(res.status);
        return res;
    }, [postId, collect]);

    // Autosave: 1.5s after the last change.
    const touch = useCallback(() => {
        dirty.current = true;
        setSaveState('Unsaved changes');
        if (editorRef.current) setWords(wc(htmlToBlocks(editorRef.current)));
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => save(), 1500);
    }, [save]);
    useEffect(() => () => window.clearTimeout(timer.current), []);
    useEffect(() => {
        const warn = (e) => { if (dirty.current) { e.preventDefault(); e.returnValue = ''; } };
        window.addEventListener('beforeunload', warn);
        return () => window.removeEventListener('beforeunload', warn);
    }, []);

    // Toolbar commands act on the current selection inside the editor.
    const cmd = (name, arg = null) => { editorRef.current?.focus(); document.execCommand(name, false, arg); touch(); };
    const block = (tag) => cmd('formatBlock', tag);
    const link = () => {
        const sel = window.getSelection();
        if (!sel || sel.isCollapsed) return flash('Select the words to link first.');
        const url = window.prompt('Link to (https://…):');
        if (url && /^https?:\/\//i.test(url)) cmd('createLink', url);
        else if (url) flash('The link must start with https://');
    };
    const insertImage = async (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        setUploading(true);
        const res = await uploadImage(file);
        setUploading(false);
        // The upload endpoint re-encodes to WebP and answers { secure_url, public_id, format }.
        const url = res?.secure_url || res?.url;
        if (!url) return flash(res?.error || 'Upload failed.');
        editorRef.current?.focus();
        document.execCommand('insertHTML', false,
            `<figure contenteditable="false"><img src="${escapeHtml(url)}" alt=""><figcaption contenteditable="true">Caption (optional)</figcaption></figure><p></p>`);
        touch();
        e.target.value = '';
    };
    const uploadCover = async (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        setUploading(true);
        const res = await uploadImage(file);
        setUploading(false);
        const url = res?.secure_url || res?.url;   // WebP, from Cloudinary
        if (url) { setMeta((m) => ({ ...m, cover_url: url })); touch(); } else flash(res?.error || 'Upload failed.');
    };
    const onPaste = (e) => {
        e.preventDefault();
        const html = e.clipboardData.getData('text/html');
        const text = e.clipboardData.getData('text/plain');
        if (html) document.execCommand('insertHTML', false, sanitise(html));
        else document.execCommand('insertText', false, text);
        touch();
    };
    const onKey = (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
    };

    const publish = async () => {
        if (!title.trim()) return flash('Give the post a title first.');
        if (!window.confirm('Publish now? It goes live on tiesverse.com/blog within two minutes.')) return;
        const res = await save({ status: 'published' });
        if (res) flash('Published.');
    };
    const unpublish = async () => {
        const res = await save({ status: 'draft' });
        if (res) flash('Taken down — it is a draft again.');
    };

    const setM = (k) => (e) => { setMeta((m) => ({ ...m, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })); touch(); };
    const live = status === 'published';
    const readMin = useMemo(() => Math.max(1, Math.round(words / 200)), [words]);

    if (!post) return <p style={{ color: 'var(--text-muted)', fontSize: 13 }}>Opening the post…</p>;

    return (
        <div className="bw">
            {toast && <div className="bw-toast">{toast}</div>}
            <div className="bw-top">
                <button className="bw-btn" onClick={() => { if (dirty.current && !window.confirm('Unsaved changes will be lost. Leave anyway?')) return; onBack(); }}><ArrowLeft size={15} /> All posts</button>
                <span className="bw-status">{saveState}{words ? ` · ${words} words · ${readMin} min read` : ''}</span>
                <span className={`bw-pill ${live ? 'is-live' : ''}`}>{live ? 'Live' : 'Draft'}</span>
                {live && <a className="bw-btn" href={`${SITE}/blog/${meta.slug}`} target="_blank" rel="noreferrer">View</a>}
                <button className="bw-btn" onClick={() => save()}>Save</button>
                {live
                    ? <button className="bw-btn" onClick={unpublish}><EyeOff size={14} /> Unpublish</button>
                    : <button className="bw-btn bw-primary" onClick={publish}><Eye size={14} /> Publish</button>}
            </div>

            <div className="bw-body">
                <div className="bw-doc">
                    <input className="bw-title" value={title} onChange={(e) => { setTitle(e.target.value); touch(); }} placeholder="Add a title" />
                    <textarea className="bw-dek" rows={2} value={dek} onChange={(e) => { setDek(e.target.value); touch(); }} placeholder="A one-line standfirst under the title (optional)" />

                    <div className="bw-toolbar" role="toolbar" aria-label="Formatting">
                        <button title="Paragraph" onClick={() => block('p')}><Pilcrow size={15} /></button>
                        <button title="Heading" onClick={() => block('h2')}><Heading2 size={15} /></button>
                        <button title="Sub-heading" onClick={() => block('h3')}><Heading3 size={15} /></button>
                        <i />
                        <button title="Bold (Ctrl+B)" onClick={() => cmd('bold')}><Bold size={15} /></button>
                        <button title="Italic (Ctrl+I)" onClick={() => cmd('italic')}><Italic size={15} /></button>
                        <button title="Link" onClick={link}><Link2 size={15} /></button>
                        <i />
                        <button title="Bulleted list" onClick={() => cmd('insertUnorderedList')}><List size={15} /></button>
                        <button title="Numbered list" onClick={() => cmd('insertOrderedList')}><ListOrdered size={15} /></button>
                        <button title="Quote" onClick={() => block('blockquote')}><Quote size={15} /></button>
                        <i />
                        <button title="Insert image" onClick={() => fileRef.current?.click()} disabled={uploading}><ImageIcon size={15} /> {uploading ? 'Uploading…' : ''}</button>
                        <input ref={fileRef} type="file" accept="image/*" hidden onChange={insertImage} />
                    </div>

                    <div
                        ref={editorRef}
                        className="bw-editor"
                        contentEditable
                        suppressContentEditableWarning
                        spellCheck
                        data-placeholder="Start writing…"
                        onInput={touch}
                        onPaste={onPaste}
                        onKeyDown={onKey}
                    />
                </div>

                <aside className="bw-side">
                    <h3>Cover image</h3>
                    {meta.cover_url && <img className="bw-cover" src={meta.cover_url} alt="" />}
                    <label className="bw-btn bw-upload"><Upload size={14} /> {uploading ? 'Uploading…' : (meta.cover_url ? 'Replace' : 'Upload')}<input type="file" accept="image/*" hidden onChange={uploadCover} /></label>
                    <input className="bw-in" value={meta.cover_url} onChange={setM('cover_url')} placeholder="…or paste an image URL" />

                    <h3>Tags</h3>
                    <input className="bw-in" value={meta.tags} onChange={setM('tags')} placeholder="geopolitics, water, treaty" />
                    <label className="bw-check"><input type="checkbox" checked={meta.iwt} onChange={setM('iwt')} /> Publish on the IWT Dialogue site</label>
                    <p className="bw-hint">{meta.iwt ? 'This post will appear only at iwtdialogue.tiesverse.com/blog, not on tiesverse.com.' : 'This post will appear on tiesverse.com/blog.'}</p>

                    <h3>Author</h3>
                    <input className="bw-in" value={meta.author_name} onChange={setM('author_name')} placeholder="Name" />
                    <input className="bw-in" value={meta.author_role} onChange={setM('author_role')} placeholder="Role" />

                    <h3>Address</h3>
                    <input className="bw-in" value={meta.slug} onChange={(e) => { slugTouched.current = true; setM('slug')(e); }} />
                    <p className="bw-hint">
                        {`${meta.iwt ? 'iwtdialogue.tiesverse.com' : 'tiesverse.com'}/blog/${meta.slug || '…'}`}
                        {live ? ' · Changing it moves the post; the old address keeps redirecting here.' : ' · Follows the title until you edit it.'}
                    </p>

                    <h3>Search (optional)</h3>
                    <input className="bw-in" value={meta.seo_title} onChange={setM('seo_title')} placeholder={title || 'Search title'} maxLength={200} />
                    <textarea className="bw-in" rows={3} value={meta.seo_description} onChange={setM('seo_description')} placeholder={dek || 'Search description'} maxLength={320} />
                </aside>
            </div>
            <style>{css}</style>
        </div>
    );
}

const css = `
.bw{max-width:1180px}
.bw-toast{position:fixed;top:16px;right:16px;z-index:50;background:var(--text-main);color:#fff;padding:10px 16px;border-radius:10px;font-size:13px;font-weight:600}
.bw-top{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:16px}
.bw-status{flex:1;font-size:12.5px;color:var(--text-muted)}
.bw-pill{padding:3px 10px;border-radius:20px;font-size:11px;font-weight:700;background:#f3f4f6;color:#4b5563}
.bw-pill.is-live{background:#dcfce7;color:#166534}
.bw-btn{display:inline-flex;align-items:center;gap:6px;padding:8px 14px;border-radius:9px;border:1px solid var(--outline-variant);background:var(--surface);color:var(--text-main);font-weight:700;font-size:13px;cursor:pointer;text-decoration:none}
.bw-primary{background:var(--primary,#fe7a00);border-color:transparent;color:#fff}
.bw-body{display:grid;grid-template-columns:minmax(0,1fr) 280px;gap:22px;align-items:start}
@media(max-width:900px){.bw-body{grid-template-columns:1fr}}
.bw-doc{background:var(--surface);border:1px solid var(--outline-variant);border-radius:14px;padding:28px 34px 40px}
.bw-title{width:100%;border:0;outline:0;background:transparent;font-size:34px;font-weight:800;line-height:1.15;color:var(--text-main);margin-bottom:6px;font-family:inherit}
.bw-title::placeholder,.bw-dek::placeholder{color:#b8bcc4}
.bw-dek{width:100%;border:0;outline:0;background:transparent;resize:none;font-size:17px;line-height:1.45;color:var(--text-muted);font-family:inherit;margin-bottom:14px}
.bw-toolbar{position:sticky;top:0;z-index:2;display:flex;flex-wrap:wrap;gap:2px;align-items:center;padding:6px;margin:0 -8px 14px;border:1px solid var(--outline-variant);border-radius:10px;background:var(--surface-container-low)}
.bw-toolbar button{display:inline-flex;align-items:center;gap:6px;height:32px;padding:0 9px;border:0;border-radius:7px;background:transparent;color:var(--text-main);cursor:pointer;font-size:12px;font-weight:600}
.bw-toolbar button:hover{background:var(--surface)}
.bw-toolbar i{width:1px;height:20px;background:var(--outline-variant);margin:0 4px}
.bw-editor{min-height:420px;outline:0;font-size:17px;line-height:1.7;color:var(--text-main)}
.bw-editor:empty:before,.bw-editor > p:only-child:empty:before{content:attr(data-placeholder);color:#b8bcc4}
.bw-editor h2{font-size:26px;font-weight:800;line-height:1.25;margin:28px 0 10px}
.bw-editor h3{font-size:20px;font-weight:700;line-height:1.3;margin:22px 0 8px}
.bw-editor p{margin:0 0 14px}
.bw-editor blockquote{margin:18px 0;padding:6px 0 6px 18px;border-left:4px solid var(--primary,#fe7a00);font-size:19px;font-style:italic;color:var(--text-main)}
.bw-editor ul,.bw-editor ol{margin:0 0 14px;padding-left:26px}
.bw-editor li{margin:4px 0}
.bw-editor a{color:var(--primary,#fe7a00);text-decoration:underline}
.bw-editor figure{margin:18px 0;text-align:center}
.bw-editor figure img{max-width:100%;height:auto;border-radius:10px}
.bw-editor figcaption{font-size:13px;color:var(--text-muted);margin-top:6px;outline:0}
.bw-editor table{border-collapse:collapse;width:100%;font-size:14px;margin:0 0 14px}
.bw-editor th,.bw-editor td{border:1px solid var(--outline-variant);padding:6px 8px;text-align:left}
.bw-side{background:var(--surface-container-low);border:1px solid var(--outline-variant);border-radius:14px;padding:16px;position:sticky;top:16px}
.bw-side h3{font-size:12px;font-weight:800;text-transform:uppercase;letter-spacing:.08em;color:var(--text-muted);margin:14px 0 8px}
.bw-side h3:first-child{margin-top:0}
.bw-in{width:100%;box-sizing:border-box;padding:8px 11px;border-radius:8px;border:1px solid var(--outline-variant);background:var(--surface);color:var(--text-main);font-size:13.5px;font-family:inherit;outline:0;margin-bottom:8px}
.bw-in:disabled{opacity:.6}
.bw-cover{width:100%;height:auto;border-radius:10px;margin-bottom:8px;display:block}
.bw-upload{width:100%;box-sizing:border-box;justify-content:center;margin-bottom:8px}
.bw-check{display:flex;align-items:center;gap:8px;font-size:13px;font-weight:600;color:var(--text-main)}
.bw-hint{font-size:11.5px;color:var(--text-muted);margin:-2px 0 6px}
`;
