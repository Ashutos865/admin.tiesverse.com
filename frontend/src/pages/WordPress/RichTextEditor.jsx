import { useRef, useEffect, useState } from 'react';
import {
  Bold, Italic, Underline, Heading2, Heading3, List, ListOrdered,
  Link2, Link2Off, Quote, Highlighter, Image as ImageIcon, Undo2, Redo2, Eraser, Loader2, Pilcrow,
  Strikethrough, Subscript, Superscript, Heading4, AlignLeft, AlignCenter, AlignRight, AlignJustify, Minus, Images, ArrowUp, ArrowDown, Clapperboard, FileVideo,
} from 'lucide-react';
import { wpUploadMedia } from './wpApi';

/**
 * Visual (WYSIWYG) editor for non-technical writers. Produces plain HTML that
 * WordPress stores directly — so no one has to hand-write tags. Bold/italic,
 * headings, lists, quotes, links, and inline image upload. A raw-HTML mode is
 * still available in the parent for technical users.
 */
// Strip messy formatting (Word/Docs/Sheets): keep meaningful tags, drop styles,
// classes, spans, mso junk — so pasted content stays clean.
function cleanHtml(html) {
  const root = document.createElement('div');
  root.innerHTML = html;
  root.querySelectorAll('style,script,meta,link,title').forEach((n) => n.remove());
  const allowed = new Set(['P', 'BR', 'B', 'STRONG', 'I', 'EM', 'U', 'S', 'STRIKE', 'DEL', 'SUB', 'SUP', 'H2', 'H3', 'H4', 'UL', 'OL', 'LI', 'A', 'BLOCKQUOTE', 'IMG', 'MARK', 'HR', 'FIGURE', 'FIGCAPTION', 'DIV', 'VIDEO', 'AUDIO']);
  const walk = (node) => {
    [...node.children].forEach((el) => {
      walk(el);
      [...el.attributes].forEach((a) => {
        const keep = (el.tagName === 'A' && a.name === 'href' && /^(https?:\/\/|mailto:|\/)/i.test(a.value))
          || (el.tagName === 'IMG' && (a.name === 'alt' || (a.name === 'src' && /^https?:\/\//i.test(a.value))))
          || (['VIDEO', 'AUDIO'].includes(el.tagName) && ((a.name === 'src' && /^https:\/\/ties\.tiesverse\.com\/wp-content\/uploads\//i.test(a.value))
            || (a.name === 'controls' || a.name === 'preload' && a.value === 'metadata')))
          || (a.name === 'class' && ((el.tagName === 'MARK' && a.value === 'tv-article-highlight')
            || (el.tagName === 'BLOCKQUOTE' && a.value === 'tv-article-callout')
            || (el.tagName === 'FIGURE' && (/^tv-article-image(?: tv-article-image--(?:full|medium|small))?$/.test(a.value)
              || /^tv-article-embed tv-article-embed--(?:video|audio|social|link)$/.test(a.value)
              || /^tv-article-upload tv-article-upload--(?:video|audio)$/.test(a.value)))
            || (el.tagName === 'DIV' && (a.value === 'tv-article-gallery' || a.value === 'tv-article-embed__player'))));
        if (!keep) el.removeAttribute(a.name);
      });
      if (!allowed.has(el.tagName) || (el.tagName === 'DIV' && !el.classList.contains('tv-article-gallery')
        && !el.classList.contains('tv-article-embed__player'))) el.replaceWith(...el.childNodes);
    });
  };
  walk(root);
  return root.innerHTML;
}

function embedProvider(raw) {
  let url;
  try { url = new URL(raw.trim()); } catch { return null; }
  if (url.protocol !== 'https:' || url.username || url.password) return null;
  const host = url.hostname.toLowerCase();
  const path = url.pathname;
  if (host === 'youtube.com' || host === 'www.youtube.com' || host === 'm.youtube.com') {
    const id = path === '/watch' || path === '/watch/' ? url.searchParams.get('v')
      : path.match(/^\/(?:shorts|live)\/([A-Za-z0-9_-]{11})\/?$/)?.[1];
    if (/^[A-Za-z0-9_-]{11}$/.test(id || '')) {
      return { name: 'YouTube', kind: 'video', url: `https://www.youtube.com/watch?v=${id}` };
    }
  }
  if (host === 'youtu.be' && /^\/[A-Za-z0-9_-]{11}\/?$/.test(path)) {
    return { name: 'YouTube', kind: 'video', url: `https://www.youtube.com/watch?v=${path.slice(1, 12)}` };
  }
  if ((host === 'vimeo.com' || host === 'www.vimeo.com') && /^\/\d+\/?$/.test(path)) {
    return { name: 'Vimeo', kind: 'video', url: `https://vimeo.com/${path.replaceAll('/', '')}` };
  }
  if (host === 'open.spotify.com' && /^\/(?:track|episode|show|playlist)\/[A-Za-z0-9]+\/?$/.test(path)) {
    return { name: 'Spotify', kind: 'audio', url: `https://open.spotify.com${path.replace(/\/$/, '')}` };
  }
  if (host === 'soundcloud.com' && /^\/[A-Za-z0-9_-]+\/[A-Za-z0-9_-]+\/?$/.test(path)) {
    return { name: 'SoundCloud', kind: 'audio', url: `https://soundcloud.com${path.replace(/\/$/, '')}` };
  }
  if ((host === 'x.com' || host === 'www.x.com' || host === 'twitter.com' || host === 'www.twitter.com')
    && /^\/[A-Za-z0-9_]{1,15}\/status\/\d+\/?$/.test(path)) {
    return { name: 'X', kind: 'social', url: `https://twitter.com${path.replace(/\/$/, '')}` };
  }
  if (host === 'gist.github.com' && /^\/[A-Za-z0-9-]+\/[a-fA-F0-9]{8,32}\/?$/.test(path)) {
    return { name: 'GitHub Gist', kind: 'link', url: `https://gist.github.com${path.replace(/\/$/, '')}` };
  }
  if (host.endsWith('.substack.com') && /^\/p\/[A-Za-z0-9-]+\/?$/.test(path)) {
    return { name: 'Substack', kind: 'link', url: `https://${host}${path.replace(/\/$/, '')}` };
  }
  return null;
}

function uploadKind(file) {
  const extension = file.name.split('.').pop()?.toLowerCase();
  const kind = ['mp4', 'webm'].includes(extension) ? 'video'
    : ['mp3', 'm4a', 'wav', 'ogg'].includes(extension) ? 'audio' : null;
  return kind && (!file.type || file.type.startsWith(`${kind}/`)) ? kind : null;
}

function ToolbarButton({ icon: Icon, title, onClick, active }) {
  return <button type="button" title={title} onMouseDown={(e) => { e.preventDefault(); onClick(); }}
    style={{ display: 'grid', placeItems: 'center', width: 32, height: 30, flex: '0 0 32px', border: 'none', borderRadius: 7, cursor: 'pointer', background: active ? 'var(--surface-container-low)' : 'transparent', color: 'var(--text-main)' }}>
    <Icon size={16} />
  </button>;
}

function ToolbarSeparator() {
  return <span style={{ width: 1, height: 20, flex: '0 0 1px', background: 'var(--outline-variant)', margin: '0 3px' }} />;
}

export default function RichTextEditor({ value, onChange, placeholder = 'Start writing your article…' }) {
  const ref = useRef(null);
  const [uploading, setUploading] = useState(false);
  const [empty, setEmpty] = useState(!value);
  const [words, setWords] = useState(0);
  const [linkDialog, setLinkDialog] = useState(null);
  const [linkError, setLinkError] = useState('');
  const linkRange = useRef(null);
  const imageInput = useRef(null);
  const galleryInput = useRef(null);
  const mediaInput = useRef(null);
  const imageRange = useRef(null);
  const mediaRange = useRef(null);
  const embedRange = useRef(null);
  const lastEditorRange = useRef(null);
  const [imageDialog, setImageDialog] = useState(null);
  const [galleryDialog, setGalleryDialog] = useState(null);
  const [embedDialog, setEmbedDialog] = useState(null);
  const [embedError, setEmbedError] = useState('');
  const [imageError, setImageError] = useState('');
  const [mediaDialog, setMediaDialog] = useState(null);
  const [mediaError, setMediaError] = useState('');
  const selectedImage = useRef(null);
  const selectedEmbed = useRef(null);
  const [hasSelectedImage, setHasSelectedImage] = useState(false);
  const [hasSelectedEmbed, setHasSelectedEmbed] = useState(false);
  const [imageDetails, setImageDetails] = useState(null);

  // Load initial content / a different post — without clobbering the cursor while typing.
  useEffect(() => {
    const el = ref.current;
    if (el && el.innerHTML !== (value || '')) {
      el.innerHTML = value || '';
      el.querySelectorAll('.tv-article-gallery').forEach((gallery) => { gallery.contentEditable = 'false'; });
      el.querySelectorAll('figure.tv-article-embed').forEach((embed) => { embed.contentEditable = 'false'; });
      el.querySelectorAll('figure.tv-article-upload').forEach((media) => { media.contentEditable = 'false'; });
      lastEditorRange.current = null;
      imageRange.current = null;
      embedRange.current = null;
      selectedImage.current = null;
      selectedEmbed.current = null;
      setHasSelectedImage(false);
      setHasSelectedEmbed(false);
      setImageDetails(null);
    }
    const txt = el ? el.textContent.trim() : '';
    setEmpty(!txt && !el?.querySelector('img,video,audio,figure'));
    setWords(txt ? txt.split(/\s+/).length : 0);
  }, [value]);

  const sync = () => {
    const el = ref.current;
    onChange(el.innerHTML);
    const txt = el.textContent.trim();
    setEmpty(!txt && !el.querySelector('img,video,audio,figure'));
    setWords(txt ? txt.split(/\s+/).length : 0);
  };

  const onPaste = (e) => {
    e.preventDefault();
    const html = e.clipboardData.getData('text/html');
    const text = e.clipboardData.getData('text/plain');
    const selection = window.getSelection();
    const block = selection?.anchorNode && elementOf(selection.anchorNode)?.closest('p');
    const emptyLine = block ? !block.textContent.trim() && !block.querySelector('img,figure')
      : !ref.current?.textContent.trim() && !ref.current?.querySelector('img,figure');
    if (selection?.isCollapsed && selection.rangeCount && ref.current?.contains(selection.anchorNode)
      && emptyLine && embedProvider(text)) {
      embedRange.current = selection.getRangeAt(0).cloneRange();
      setEmbedError('');
      setEmbedDialog({ url: text.trim(), target: null });
      return;
    }
    ref.current?.focus();
    if (html) document.execCommand('insertHTML', false, cleanHtml(html));
    else document.execCommand('insertText', false, text);
    sync();
  };
  const exec = (cmd, arg) => { ref.current?.focus(); document.execCommand(cmd, false, arg); sync(); };
  const block = (tag) => exec('formatBlock', tag);
  const elementOf = (node) => node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement;
  const selectedBlock = (node) => elementOf(node)?.closest('p,li,blockquote,h2,h3,h4') || ref.current;
  const toggleHighlight = () => {
    const selection = window.getSelection();
    if (!selection?.rangeCount || selection.isCollapsed || !ref.current?.contains(selection.anchorNode)
      || !ref.current?.contains(selection.focusNode)) return;
    const range = selection.getRangeAt(0);
    const start = selectedBlock(range.startContainer);
    if (!start || start !== selectedBlock(range.endContainer)) {
      window.alert('Select text within one paragraph to highlight it.');
      return;
    }
    const existing = elementOf(range.startContainer)?.closest('mark.tv-article-highlight');
    if (existing && existing.contains(range.endContainer)) {
      existing.replaceWith(...existing.childNodes);
    } else {
      const mark = document.createElement('mark');
      mark.className = 'tv-article-highlight';
      mark.append(range.extractContents());
      range.insertNode(mark);
      range.selectNodeContents(mark);
      selection.removeAllRanges();
      selection.addRange(range);
    }
    sync();
  };
  const toggleCallout = () => {
    const selection = window.getSelection();
    if (!selection?.rangeCount || !ref.current?.contains(selection.anchorNode)) return;
    const current = elementOf(selection.anchorNode)?.closest('blockquote.tv-article-callout');
    if (current) { block('<p>'); return; }
    ref.current.focus();
    document.execCommand('formatBlock', false, '<blockquote>');
    elementOf(window.getSelection()?.anchorNode)?.closest('blockquote')?.classList.add('tv-article-callout');
    sync();
  };
  const insertDivider = () => {
    const selection = window.getSelection();
    if (!selection?.rangeCount || !ref.current?.contains(selection.anchorNode)) return;
    const range = selection.getRangeAt(0);
    const blockNode = elementOf(range.startContainer)?.closest('p,h2,h3,h4,blockquote,li');
    const divider = document.createElement('hr');
    const paragraph = document.createElement('p');
    paragraph.append(document.createElement('br'));
    if (blockNode && ref.current.contains(blockNode) && blockNode.parentElement === ref.current) {
      blockNode.after(divider, paragraph);
    } else {
      range.deleteContents();
      range.insertNode(divider);
      divider.after(paragraph);
    }
    range.selectNodeContents(paragraph);
    range.collapse(true);
    selection.removeAllRanges();
    selection.addRange(range);
    sync();
  };

  const addLink = () => {
    const selection = window.getSelection();
    const range = selection?.rangeCount && ref.current?.contains(selection.anchorNode)
      && ref.current?.contains(selection.focusNode) ? selection.getRangeAt(0).cloneRange() : null;
    linkRange.current = range;
    setLinkError('');
    setLinkDialog({ text: range?.toString() || '', url: '', selected: Boolean(range && !range.collapsed) });
  };
  const saveLink = (event) => {
    event.preventDefault();
    const raw = linkDialog.url.trim();
    const candidate = raw.startsWith('/') ? `https://ties.tiesverse.com${raw}`
      : /^(https?:\/\/|mailto:)/i.test(raw) ? raw : `https://${raw}`;
    let url;
    try {
      url = new URL(candidate);
      if (!['https:', 'http:', 'mailto:'].includes(url.protocol)
        || (url.protocol !== 'mailto:' && !url.hostname.includes('.'))) throw new Error('Invalid URL');
    } catch {
      setLinkError('Enter a valid web address or email link.');
      return;
    }
    ref.current?.focus();
    const range = linkRange.current;
    if (range && !range.collapsed) {
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      document.execCommand('createLink', false, url.href);
    } else {
      const anchor = document.createElement('a');
      anchor.href = url.href;
      anchor.textContent = linkDialog.text.trim() || url.href;
      const insertAt = range || document.createRange();
      if (!range) { insertAt.selectNodeContents(ref.current); insertAt.collapse(false); }
      insertAt.insertNode(anchor);
      insertAt.setStartAfter(anchor);
      insertAt.collapse(true);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(insertAt);
    }
    linkRange.current = null;
    setLinkDialog(null);
    sync();
  };
  const rememberEditorRange = () => {
    const selection = window.getSelection();
    if (selection?.rangeCount && ref.current?.contains(selection.anchorNode)
      && ref.current?.contains(selection.focusNode)) {
      lastEditorRange.current = selection.getRangeAt(0).cloneRange();
    }
  };
  const selectImage = (event) => {
    const embed = event.target.closest?.('figure.tv-article-embed,figure.tv-article-upload');
    if (embed && ref.current?.contains(embed)) {
      event.preventDefault();
      ref.current.focus({ preventScroll: true });
      const range = document.createRange();
      range.selectNode(embed);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      selectedEmbed.current = embed;
      setHasSelectedEmbed(embed.classList.contains('tv-article-embed'));
      selectedImage.current = null;
      setHasSelectedImage(false);
      rememberEditorRange();
      return;
    }
    selectedEmbed.current = null;
    setHasSelectedEmbed(false);
    const img = event.target;
    if (img.tagName !== 'IMG' || !ref.current?.contains(img)) {
      selectedImage.current = null;
      setHasSelectedImage(false);
      setImageDetails(null);
      return;
    }
    ref.current.focus({ preventScroll: true });
    const range = document.createRange();
    range.selectNode(img);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    rememberEditorRange();
    selectedImage.current = img;
    setHasSelectedImage(true);
  };
  const removeImageWithKey = (event) => {
    if (event.key !== 'Backspace' && event.key !== 'Delete') return;
    const selection = window.getSelection();
    if (!selection?.rangeCount || !ref.current?.contains(selection.anchorNode)
      || !ref.current?.contains(selection.focusNode)) return;
    const range = selection.getRangeAt(0);
    const parent = range.startContainer;
    let img = null;
    if (parent === range.endContainer && parent.nodeType === Node.ELEMENT_NODE) {
      const index = range.startOffset;
      const selected = !range.collapsed && range.endOffset === index + 1;
      const adjacent = range.collapsed;
      const candidate = parent.childNodes[index + (adjacent && event.key === 'Backspace' ? -1 : 0)];
      if ((selected || adjacent) && (candidate?.tagName === 'IMG' || candidate?.matches?.('figure.tv-article-image,figure.tv-article-embed,figure.tv-article-upload'))) img = candidate;
    }
    if (!img && range.collapsed && parent.nodeType === Node.TEXT_NODE) {
      const atEdge = event.key === 'Backspace' ? range.startOffset === 0 : range.startOffset === parent.length;
      const candidate = atEdge ? (event.key === 'Backspace' ? parent.previousSibling : parent.nextSibling) : null;
      if (candidate?.tagName === 'IMG' || candidate?.matches?.('figure.tv-article-image,figure.tv-article-embed,figure.tv-article-upload')) img = candidate;
    }
    if (!img) return;
    event.preventDefault();
    const caret = document.createRange();
    const figure = img.closest('figure.tv-article-image');
    caret.setStartBefore(figure || img);
    caret.collapse(true);
    const gallery = figure?.closest('.tv-article-gallery');
    (figure || img).remove();
    if (gallery && !gallery.querySelector('figure')) gallery.remove();
    selection.removeAllRanges();
    selection.addRange(caret);
    rememberEditorRange();
    selectedImage.current = null;
    selectedEmbed.current = null;
    setHasSelectedImage(false);
    setHasSelectedEmbed(false);
    setImageDetails(null);
    sync();
  };
  const chooseImage = () => {
    rememberEditorRange();
    imageRange.current = lastEditorRange.current?.cloneRange() || null;
    imageInput.current?.click();
  };
  const chooseGallery = () => {
    rememberEditorRange();
    imageRange.current = lastEditorRange.current?.cloneRange() || null;
    galleryInput.current?.click();
  };
  const chooseEmbed = () => {
    rememberEditorRange();
    embedRange.current = lastEditorRange.current?.cloneRange() || null;
    setEmbedError('');
    setEmbedDialog({ url: '', target: null });
  };
  const saveEmbed = (event) => {
    event.preventDefault();
    const provider = embedProvider(embedDialog.url);
    if (!provider) {
      setEmbedError('Use a public YouTube, Vimeo, Spotify, SoundCloud, X, Gist, or Substack post link.');
      return;
    }
    const figure = document.createElement('figure');
    figure.className = `tv-article-embed tv-article-embed--${provider.kind}`;
    figure.contentEditable = 'false';
    const label = document.createElement('strong');
    label.textContent = `${provider.name} ${provider.kind === 'link' ? 'link' : 'embed'}`;
    const player = document.createElement('div');
    player.className = 'tv-article-embed__player';
    if (provider.kind !== 'link') player.textContent = `[embed]${provider.url}[/embed]`;
    const caption = document.createElement('figcaption');
    const link = document.createElement('a');
    link.href = provider.url;
    link.textContent = `Open on ${provider.name}`;
    caption.append(link);
    figure.append(label);
    if (provider.kind !== 'link') figure.append(player);
    figure.append(caption);
    const target = embedDialog.target;
    if (target && ref.current?.contains(target)) {
      target.replaceWith(figure);
    } else {
      const editor = ref.current;
      if (!editor) return;
      const range = embedRange.current?.cloneRange() || document.createRange();
      if (!embedRange.current || !editor.contains(range.commonAncestorContainer)) {
        range.selectNodeContents(editor);
        range.collapse(false);
      }
      range.deleteContents();
      insertFigureAtRange(range, figure);
    }
    selectedEmbed.current = null;
    setHasSelectedEmbed(false);
    embedRange.current = null;
    setEmbedDialog(null);
    sync();
  };
  const dropImage = (event) => {
    const file = [...(event.dataTransfer?.files || [])].find((item) => item.type.startsWith('image/') || uploadKind(item));
    if (!file) return;
    event.preventDefault();
    if (uploading) return;
    const droppedAt = document.caretRangeFromPoint?.(event.clientX, event.clientY);
    const selection = window.getSelection();
    if (droppedAt && ref.current?.contains(droppedAt.startContainer)) {
      (file.type.startsWith('image/') ? imageRange : mediaRange).current = droppedAt;
    } else if (selection?.rangeCount && ref.current?.contains(selection.anchorNode)) {
      (file.type.startsWith('image/') ? imageRange : mediaRange).current = selection.getRangeAt(0).cloneRange();
    } else {
      (file.type.startsWith('image/') ? imageRange : mediaRange).current = null;
    }
    if (file.type.startsWith('image/')) {
      setImageError('');
      setImageDialog({ file, alt: '', caption: '', size: 'full' });
    } else {
      setMediaError('');
      setMediaDialog({ file, kind: uploadKind(file), caption: '' });
    }
  };
  const chooseMedia = () => {
    rememberEditorRange();
    mediaRange.current = lastEditorRange.current?.cloneRange() || null;
    mediaInput.current?.click();
  };
  const addMedia = async (event) => {
    event.preventDefault();
    const { file, kind, caption } = mediaDialog;
    if (file.size > 25 * 1024 * 1024) {
      setMediaError('Choose a file under 25 MB. Larger video should be hosted externally and embedded by link.');
      return;
    }
    setUploading(true);
    setMediaError('');
    try {
      const result = await wpUploadMedia(file);
      const url = result?.data?.source_url;
      if (!/^https:\/\//i.test(url || '')) throw new Error('The upload did not return a media URL.');
      const editor = ref.current;
      if (!editor) return;
      const range = mediaRange.current?.cloneRange() || document.createRange();
      if (!mediaRange.current || !editor.contains(range.commonAncestorContainer)) {
        range.selectNodeContents(editor);
        range.collapse(false);
      }
      const figure = document.createElement('figure');
      figure.className = `tv-article-upload tv-article-upload--${kind}`;
      figure.contentEditable = 'false';
      const player = document.createElement(kind);
      player.src = url;
      player.controls = true;
      player.preload = 'metadata';
      figure.append(player);
      if (caption.trim()) {
        const figcaption = document.createElement('figcaption');
        figcaption.textContent = caption.trim();
        figure.append(figcaption);
      }
      range.deleteContents();
      insertFigureAtRange(range, figure);
      editor.focus();
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      lastEditorRange.current = range.cloneRange();
      mediaRange.current = null;
      setMediaDialog(null);
      sync();
    } catch (error) {
      setMediaError(error.message || 'Media upload failed. Nothing was added to the article.');
    } finally {
      setUploading(false);
    }
  };
  const imageFigure = (img, caption, size) => {
    const figure = document.createElement('figure');
    figure.className = `tv-article-image tv-article-image--${size}`;
    figure.append(img);
    if (caption.trim()) {
      const figcaption = document.createElement('figcaption');
      figcaption.textContent = caption.trim();
      figure.append(figcaption);
    }
    return figure;
  };
  const insertFigureAtRange = (range, figure) => {
    const editor = ref.current;
    const blockNode = elementOf(range.startContainer)?.closest('p,h2,h3,h4,blockquote');
    if (blockNode?.parentElement === editor) {
      const tailRange = document.createRange();
      tailRange.setStart(range.startContainer, range.startOffset);
      tailRange.setEnd(blockNode, blockNode.childNodes.length);
      const tail = tailRange.extractContents();
      const paragraph = document.createElement('p');
      paragraph.append(tail.hasChildNodes() ? tail : document.createElement('br'));
      blockNode.after(figure, paragraph);
      if (!blockNode.textContent.trim() && !blockNode.querySelector('img')) blockNode.remove();
      range.selectNodeContents(paragraph);
      range.collapse(true);
    } else {
      range.insertNode(figure);
      const paragraph = document.createElement('p');
      paragraph.append(document.createElement('br'));
      figure.after(paragraph);
      range.selectNodeContents(paragraph);
      range.collapse(true);
    }
  };
  const saveImageDetails = (event) => {
    event.preventDefault();
    const img = selectedImage.current;
    if (!img || !ref.current?.contains(img)) {
      setImageDetails(null);
      return;
    }
    const { alt, caption, size } = imageDetails;
    img.alt = alt.trim();
    const currentFigure = img.closest('figure.tv-article-image');
    if (currentFigure) {
      currentFigure.className = `tv-article-image tv-article-image--${size}`;
      const oldCaption = currentFigure.querySelector('figcaption');
      if (caption.trim()) {
        if (oldCaption) oldCaption.textContent = caption.trim();
        else {
          const figcaption = document.createElement('figcaption');
          figcaption.textContent = caption.trim();
          currentFigure.append(figcaption);
        }
      } else oldCaption?.remove();
      if (!caption.trim() && size === 'full' && !currentFigure.closest('.tv-article-gallery')) currentFigure.replaceWith(img);
    } else if (caption.trim() || size !== 'full') {
      const range = document.createRange();
      range.setStartBefore(img);
      img.remove();
      insertFigureAtRange(range, imageFigure(img, caption, size));
    }
    selectedImage.current = null;
    setHasSelectedImage(false);
    setImageDetails(null);
    sync();
  };
  const addImage = async (event) => {
    event.preventDefault();
    const { file, alt, caption, size } = imageDialog;
    setUploading(true);
    setImageError('');
    try {
      const res = await wpUploadMedia(file);
      const url = res?.data?.source_url;
      if (!/^https?:\/\//i.test(url || '')) throw new Error('The upload did not return an image URL.');
      const editor = ref.current;
      if (!editor) return;
      const range = imageRange.current?.cloneRange() || document.createRange();
      if (!imageRange.current || !editor.contains(range.commonAncestorContainer)) {
        range.selectNodeContents(editor);
        range.collapse(false);
      }
      const img = document.createElement('img');
      img.src = url;
      img.alt = alt.trim();
      range.deleteContents();
      if (caption.trim() || size !== 'full') insertFigureAtRange(range, imageFigure(img, caption, size));
      else {
        range.insertNode(img);
        range.setStartAfter(img);
        range.collapse(true);
      }
      editor.focus();
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      lastEditorRange.current = range.cloneRange();
      imageRange.current = null;
      setImageDialog(null);
      sync();
    } catch (e) {
      setImageError(e.message || 'Image upload failed.');
    } finally {
      setUploading(false);
    }
  };
  const addGallery = async (event) => {
    event.preventDefault();
    setUploading(true);
    setImageError('');
    try {
      const urls = [];
      for (const item of galleryDialog) {
        const result = await wpUploadMedia(item.file);
        const url = result?.data?.source_url;
        if (!/^https?:\/\//i.test(url || '')) throw new Error(`Upload failed: ${item.file.name}`);
        urls.push(url);
      }
      const editor = ref.current;
      if (!editor) return;
      const range = imageRange.current?.cloneRange() || document.createRange();
      if (!imageRange.current || !editor.contains(range.commonAncestorContainer)) {
        range.selectNodeContents(editor);
        range.collapse(false);
      }
      const gallery = document.createElement('div');
      gallery.className = 'tv-article-gallery';
      gallery.contentEditable = 'false';
      galleryDialog.forEach((item, index) => {
        const img = document.createElement('img');
        img.src = urls[index];
        img.alt = item.alt.trim();
        gallery.append(imageFigure(img, item.caption, 'full'));
      });
      range.deleteContents();
      insertFigureAtRange(range, gallery);
      editor.focus();
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      lastEditorRange.current = range.cloneRange();
      imageRange.current = null;
      setGalleryDialog(null);
      sync();
    } catch (error) {
      setImageError(error.message || 'Gallery upload failed. No gallery was added to the article.');
    } finally {
      setUploading(false);
    }
  };

  return (
    <div style={{ position: 'relative', border: '1px solid var(--outline-variant)', borderRadius: 10, overflow: 'hidden', background: 'var(--surface)' }}>
      <div role="toolbar" aria-label="Article formatting" style={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0, overflowX: 'auto', scrollbarWidth: 'thin', padding: '5px 7px', borderBottom: '1px solid var(--outline-variant)', background: 'var(--surface-container-low)' }}>
        <ToolbarButton icon={Bold} title="Bold (Ctrl+B)" onClick={() => exec('bold')} />
        <ToolbarButton icon={Italic} title="Italic (Ctrl+I)" onClick={() => exec('italic')} />
        <ToolbarButton icon={Underline} title="Underline" onClick={() => exec('underline')} />
        <ToolbarButton icon={Strikethrough} title="Strikethrough" onClick={() => exec('strikeThrough')} />
        <ToolbarButton icon={Subscript} title="Subscript" onClick={() => exec('subscript')} />
        <ToolbarButton icon={Superscript} title="Superscript" onClick={() => exec('superscript')} />
        <ToolbarSeparator />
        <ToolbarButton icon={Heading2} title="Heading" onClick={() => block('<h2>')} />
        <ToolbarButton icon={Heading3} title="Sub-heading" onClick={() => block('<h3>')} />
        <ToolbarButton icon={Heading4} title="Small heading" onClick={() => block('<h4>')} />
        <ToolbarButton icon={Pilcrow} title="Normal text" onClick={() => block('<p>')} />
        <ToolbarSeparator />
        <ToolbarButton icon={List} title="Bullet list" onClick={() => exec('insertUnorderedList')} />
        <ToolbarButton icon={ListOrdered} title="Numbered list" onClick={() => exec('insertOrderedList')} />
        <ToolbarButton icon={Quote} title="Block quote" onClick={() => block('<blockquote>')} />
        <ToolbarButton icon={Quote} title="Paragraph callout" onClick={toggleCallout} />
        <ToolbarButton icon={Highlighter} title="Highlight selected text" onClick={toggleHighlight} />
        <ToolbarButton icon={Minus} title="Insert divider" onClick={insertDivider} />
        <ToolbarSeparator />
        <ToolbarButton icon={AlignLeft} title="Align left" onClick={() => exec('justifyLeft')} />
        <ToolbarButton icon={AlignCenter} title="Align center" onClick={() => exec('justifyCenter')} />
        <ToolbarButton icon={AlignRight} title="Align right" onClick={() => exec('justifyRight')} />
        <ToolbarButton icon={AlignJustify} title="Justify text" onClick={() => exec('justifyFull')} />
        <ToolbarSeparator />
        <ToolbarButton icon={Link2} title="Add link" onClick={addLink} />
        <ToolbarButton icon={Link2Off} title="Remove link" onClick={() => exec('unlink')} />
        <button type="button" title="Insert image" aria-label="Insert image" disabled={uploading}
          onMouseDown={(e) => { e.preventDefault(); rememberEditorRange(); }} onClick={chooseImage}
          style={{ display: 'grid', placeItems: 'center', width: 32, height: 30, flex: '0 0 32px', border: 0, background: 'transparent', borderRadius: 7, cursor: 'pointer', color: 'var(--text-main)' }}>
          {uploading ? <Loader2 size={16} className="ma-spin" /> : <ImageIcon size={16} />}
        </button>
        <button type="button" title="Insert gallery" aria-label="Insert gallery" disabled={uploading}
          onMouseDown={(e) => { e.preventDefault(); rememberEditorRange(); }} onClick={chooseGallery}
          style={{ display: 'grid', placeItems: 'center', width: 32, height: 30, flex: '0 0 32px', border: 0, background: 'transparent', borderRadius: 7, cursor: 'pointer', color: 'var(--text-main)' }}>
          <Images size={16} />
        </button>
        <ToolbarButton icon={Clapperboard} title="Insert media embed" onClick={chooseEmbed} />
        <button type="button" title="Upload audio or video" aria-label="Upload audio or video" disabled={uploading}
          onMouseDown={(e) => { e.preventDefault(); rememberEditorRange(); }} onClick={chooseMedia}
          style={{ display: 'grid', placeItems: 'center', width: 32, height: 30, flex: '0 0 32px', border: 0, background: 'transparent', borderRadius: 7, cursor: 'pointer', color: 'var(--text-main)' }}>
          {uploading ? <Loader2 size={16} className="ma-spin" /> : <FileVideo size={16} />}
        </button>
        {hasSelectedEmbed && <ToolbarButton icon={Clapperboard} title="Edit selected embed" onClick={() => {
          const figure = selectedEmbed.current;
          if (!figure || !ref.current?.contains(figure)) return;
          const url = figure.querySelector('figcaption a')?.href || '';
          setEmbedError('');
          setEmbedDialog({ url, target: figure });
        }} />}
        {hasSelectedImage && <ToolbarButton icon={ImageIcon} title="Edit selected image" onClick={() => {
          const img = selectedImage.current;
          if (!img || !ref.current?.contains(img)) return;
          const figure = img.closest('figure.tv-article-image');
          setImageDetails({ alt: img.alt || '', caption: figure?.querySelector('figcaption')?.textContent || '',
            size: figure?.classList.contains('tv-article-image--small') ? 'small'
              : figure?.classList.contains('tv-article-image--medium') ? 'medium' : 'full' });
        }} />}
        <input ref={imageInput} type="file" accept="image/*" aria-label="Choose article image" style={{ display: 'none' }}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (file) {
              if (!file.type.startsWith('image/')) setImageError('Choose an image file.');
              else {
                setImageError('');
                setImageDialog({ file, alt: '', caption: '', size: 'full' });
              }
            }
          }} />
        <input ref={galleryInput} type="file" accept="image/*" multiple aria-label="Choose gallery images" style={{ display: 'none' }}
          onChange={(e) => {
            const files = [...(e.target.files || [])];
            e.target.value = '';
            if (files.length < 2 || files.length > 6 || files.some((file) => !file.type.startsWith('image/'))) {
              setImageError('Choose 2 to 6 image files for a gallery.');
              setGalleryDialog(null);
            } else {
              setImageError('');
              setGalleryDialog(files.map((file) => ({ file, alt: '', caption: '' })));
            }
          }} />
        <input ref={mediaInput} type="file" accept=".mp4,.webm,.mp3,.m4a,.wav,.ogg,video/mp4,video/webm,audio/mpeg,audio/mp4,audio/wav,audio/ogg" aria-label="Choose audio or video" style={{ display: 'none' }}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (!file) return;
            const kind = uploadKind(file);
            if (!kind) {
              setMediaError('Choose an MP4, WebM, MP3, M4A, WAV, or OGG file.');
              setMediaDialog({ file, kind: 'audio', caption: '' });
            } else {
              setMediaError('');
              setMediaDialog({ file, kind, caption: '' });
            }
          }} />
        <ToolbarSeparator />
        <ToolbarButton icon={Eraser} title="Clear formatting" onClick={() => exec('removeFormat')} />
        <ToolbarButton icon={Undo2} title="Undo" onClick={() => exec('undo')} />
        <ToolbarButton icon={Redo2} title="Redo" onClick={() => exec('redo')} />
      </div>

      {linkDialog && <form onSubmit={saveLink} style={{ display: 'grid', gap: 8, padding: 12, background: 'var(--surface)', borderBottom: '1px solid var(--outline-variant)' }}>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Link text
          <input value={linkDialog.text} disabled={linkDialog.selected} onChange={(e) => setLinkDialog({ ...linkDialog, text: e.target.value })}
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
        </label>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Destination URL
          <input autoFocus value={linkDialog.url} onChange={(e) => setLinkDialog({ ...linkDialog, url: e.target.value })} placeholder="https://... or /article/"
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
        </label>
        {linkError && <span role="alert" style={{ color: '#b91c1c', fontSize: 12 }}>{linkError}</span>}
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button type="button" onClick={() => { linkRange.current = null; setLinkDialog(null); }} style={{ border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'transparent', color: 'var(--text-main)', padding: '6px 10px' }}>Cancel</button>
          <button type="submit" style={{ border: 0, borderRadius: 5, background: 'var(--primary)', color: '#fff', padding: '6px 10px' }}>Add link</button>
        </div>
      </form>}

      {imageDialog && <form onSubmit={addImage} style={{ display: 'grid', gap: 8, padding: 12, background: 'var(--surface)', borderBottom: '1px solid var(--outline-variant)' }}>
        <strong style={{ fontSize: 13 }}>Insert image: {imageDialog.file.name}</strong>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Image description (alt text)
          <input autoFocus required maxLength={160} value={imageDialog.alt}
            onChange={(e) => setImageDialog({ ...imageDialog, alt: e.target.value })}
            placeholder="Describe what the image shows"
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
        </label>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Caption (optional)
          <input maxLength={240} value={imageDialog.caption} onChange={(e) => setImageDialog({ ...imageDialog, caption: e.target.value })}
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
        </label>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Image width
          <select value={imageDialog.size} onChange={(e) => setImageDialog({ ...imageDialog, size: e.target.value })}
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }}>
            <option value="full">Full width</option><option value="medium">75% width</option><option value="small">50% width</option>
          </select>
        </label>
        {imageError && <span role="alert" style={{ color: '#b91c1c', fontSize: 12 }}>{imageError}</span>}
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button type="button" disabled={uploading} onClick={() => { imageRange.current = null; setImageDialog(null); }} style={{ border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'transparent', color: 'var(--text-main)', padding: '6px 10px' }}>Cancel</button>
          <button type="submit" disabled={uploading} style={{ border: 0, borderRadius: 5, background: 'var(--primary)', color: '#fff', padding: '6px 10px' }}>{uploading ? 'Uploading...' : 'Insert image'}</button>
        </div>
      </form>}

      {galleryDialog && <form onSubmit={addGallery} style={{ display: 'grid', gap: 10, padding: 12, background: 'var(--surface)', borderBottom: '1px solid var(--outline-variant)', maxHeight: '45vh', overflowY: 'auto' }}>
        <strong style={{ fontSize: 13 }}>Gallery images</strong>
        {galleryDialog.map((item, index) => <div key={`${item.file.name}-${index}`} style={{ display: 'grid', gap: 7, borderTop: '1px solid var(--outline-variant)', paddingTop: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
            <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontSize: 12 }}>{index + 1}. {item.file.name}</span>
            <button type="button" title={`Move ${item.file.name} up`} aria-label={`Move gallery image ${index + 1} up`} disabled={index === 0 || uploading} onClick={() => setGalleryDialog((rows) => { const next = [...rows]; [next[index - 1], next[index]] = [next[index], next[index - 1]]; return next; })}><ArrowUp size={15} /></button>
            <button type="button" title={`Move ${item.file.name} down`} aria-label={`Move gallery image ${index + 1} down`} disabled={index === galleryDialog.length - 1 || uploading} onClick={() => setGalleryDialog((rows) => { const next = [...rows]; [next[index + 1], next[index]] = [next[index], next[index + 1]]; return next; })}><ArrowDown size={15} /></button>
          </div>
          <label style={{ fontSize: 12 }}>Image description
            <input required maxLength={160} value={item.alt} onChange={(e) => setGalleryDialog((rows) => rows.map((row, i) => i === index ? { ...row, alt: e.target.value } : row))}
              style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
          </label>
          <label style={{ fontSize: 12 }}>Caption (optional)
            <input maxLength={240} value={item.caption} onChange={(e) => setGalleryDialog((rows) => rows.map((row, i) => i === index ? { ...row, caption: e.target.value } : row))}
              style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
          </label>
        </div>)}
        {imageError && <span role="alert" style={{ color: '#b91c1c', fontSize: 12 }}>{imageError}</span>}
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button type="button" disabled={uploading} onClick={() => { imageRange.current = null; setGalleryDialog(null); }} style={{ border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'transparent', color: 'var(--text-main)', padding: '6px 10px' }}>Cancel</button>
          <button type="submit" disabled={uploading} style={{ border: 0, borderRadius: 5, background: 'var(--primary)', color: '#fff', padding: '6px 10px' }}>{uploading ? 'Uploading...' : 'Insert gallery'}</button>
        </div>
      </form>}

      {embedDialog && <form onSubmit={saveEmbed} style={{ display: 'grid', gap: 8, padding: 12, background: 'var(--surface)', borderBottom: '1px solid var(--outline-variant)' }}>
        <strong style={{ fontSize: 13 }}>{embedDialog.target ? 'Edit media embed' : 'Insert media embed'}</strong>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Media URL
          <input autoFocus type="url" required value={embedDialog.url} onChange={(e) => setEmbedDialog({ ...embedDialog, url: e.target.value })}
            placeholder="https://www.youtube.com/watch?v=..."
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
        </label>
        {embedError && <span role="alert" style={{ color: '#b91c1c', fontSize: 12 }}>{embedError}</span>}
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button type="button" onClick={() => { embedRange.current = null; setEmbedDialog(null); }} style={{ border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'transparent', color: 'var(--text-main)', padding: '6px 10px' }}>Cancel</button>
          <button type="submit" style={{ border: 0, borderRadius: 5, background: 'var(--primary)', color: '#fff', padding: '6px 10px' }}>{embedDialog.target ? 'Save embed' : 'Insert embed'}</button>
        </div>
      </form>}

      {mediaDialog && <form onSubmit={addMedia} style={{ display: 'grid', gap: 8, padding: 12, background: 'var(--surface)', borderBottom: '1px solid var(--outline-variant)' }}>
        <strong style={{ fontSize: 13 }}>Upload {mediaDialog.kind}: {mediaDialog.file.name}</strong>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Caption (optional)
          <input maxLength={240} value={mediaDialog.caption} onChange={(e) => setMediaDialog({ ...mediaDialog, caption: e.target.value })}
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
        </label>
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>MP4 or WebM video; MP3, M4A, WAV, or OGG audio. Maximum 25 MB.</span>
        {mediaError && <span role="alert" style={{ color: '#b91c1c', fontSize: 12 }}>{mediaError}</span>}
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button type="button" disabled={uploading} onClick={() => { mediaRange.current = null; setMediaDialog(null); setMediaError(''); }} style={{ border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'transparent', color: 'var(--text-main)', padding: '6px 10px' }}>Cancel</button>
          <button type="submit" disabled={uploading || Boolean(mediaError)} style={{ border: 0, borderRadius: 5, background: 'var(--primary)', color: '#fff', padding: '6px 10px' }}>{uploading ? 'Uploading...' : 'Insert media'}</button>
        </div>
      </form>}

      {imageDetails && <form onSubmit={saveImageDetails} style={{ display: 'grid', gap: 8, padding: 12, background: 'var(--surface)', borderBottom: '1px solid var(--outline-variant)' }}>
        <strong style={{ fontSize: 13 }}>Image details</strong>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Image description (alt text)
          <input autoFocus required maxLength={160} value={imageDetails.alt} onChange={(e) => setImageDetails({ ...imageDetails, alt: e.target.value })}
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
        </label>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Caption (optional)
          <input maxLength={240} value={imageDetails.caption} onChange={(e) => setImageDetails({ ...imageDetails, caption: e.target.value })}
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }} />
        </label>
        <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Image width
          <select value={imageDetails.size} onChange={(e) => setImageDetails({ ...imageDetails, size: e.target.value })}
            style={{ display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 4, padding: 8, border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface-container-low)', color: 'var(--text-main)' }}>
            <option value="full">Full width</option><option value="medium">75% width</option><option value="small">50% width</option>
          </select>
        </label>
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button type="button" onClick={() => setImageDetails(null)} style={{ border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'transparent', color: 'var(--text-main)', padding: '6px 10px' }}>Cancel</button>
          <button type="submit" style={{ border: 0, borderRadius: 5, background: 'var(--primary)', color: '#fff', padding: '6px 10px' }}>Save image</button>
        </div>
      </form>}

      <div style={{ position: 'relative' }}>
        {empty && <div style={{ position: 'absolute', top: 16, left: 18, color: 'var(--text-muted)', pointerEvents: 'none', fontSize: 15 }}>{placeholder}</div>}
        <div
          ref={ref}
          contentEditable
          suppressContentEditableWarning
          onInput={() => { rememberEditorRange(); sync(); }}
          onClick={selectImage}
          onKeyDown={removeImageWithKey}
          onKeyUp={rememberEditorRange}
          onMouseUp={rememberEditorRange}
          onBlur={sync}
          onPaste={onPaste}
          onDragOver={(event) => { if ([...(event.dataTransfer?.items || [])].some((item) => item.type.startsWith('image/') || item.type.startsWith('audio/') || item.type.startsWith('video/'))) event.preventDefault(); }}
          onDrop={dropImage}
          className="rte-body"
          style={{ minHeight: 300, maxHeight: '52vh', overflowY: 'auto', padding: '14px 18px', outline: 'none', fontSize: 15, lineHeight: 1.6, color: 'var(--text-main)' }}
        />
      </div>
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 12, padding: '5px 12px', borderTop: '1px solid var(--outline-variant)', background: 'var(--surface-container-low)', fontSize: 11.5, color: 'var(--text-muted)' }}>
        <span>{words} word{words === 1 ? '' : 's'}</span>
        <span>·</span>
        <span>{Math.max(1, Math.ceil(words / 200))} min read</span>
      </div>
      <style>{`
        .rte-body h2{font-size:1.5em;font-weight:800;margin:.6em 0 .3em}
        .rte-body h3{font-size:1.2em;font-weight:700;margin:.6em 0 .3em}
        .rte-body h4{font-size:1.05em;font-weight:700;margin:.6em 0 .3em}
        .rte-body p{margin:.5em 0}
        .rte-body ul,.rte-body ol{margin:.5em 0 .5em 1.4em}
        .rte-body blockquote{border-left:3px solid var(--primary);margin:.6em 0;padding:.2em 0 .2em 14px;color:var(--text-muted)}
        .rte-body blockquote.tv-article-callout{border-left-color:#be1e2d;color:var(--text-main);font-size:1.2em;line-height:1.45;padding-left:18px;margin:1.8em 0}
        .rte-body mark.tv-article-highlight{background:transparent;color:#be1e2d}
        .rte-body hr{border:0;border-top:1px solid var(--outline-variant);margin:1.4em 0}
        .rte-body p,.rte-body li,.rte-body blockquote{text-align:justify;text-justify:inter-word}
        .rte-body a{color:var(--primary);text-decoration:underline}
        .rte-body img{display:block;max-width:100%;height:auto;border-radius:8px;margin:.8em 0}
        .rte-body figure.tv-article-image{display:block;max-width:100%;margin:1.2em auto}
        .rte-body figure.tv-article-image--medium{width:75%}
        .rte-body figure.tv-article-image--small{width:50%}
        .rte-body figure.tv-article-image img{width:100%;margin:0}
        .rte-body figure.tv-article-image figcaption{text-align:center;color:var(--text-muted);font-size:.88em;margin-top:.45em}
        .rte-body .tv-article-gallery{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:1.2em 0}
        .rte-body .tv-article-gallery figure.tv-article-image{width:100%;min-width:0;margin:0}
        .rte-body .tv-article-gallery figure.tv-article-image img{aspect-ratio:4/3;object-fit:contain;background:var(--surface-container-low)}
        @media(max-width:600px){.rte-body .tv-article-gallery{gap:8px}}
        .rte-body figure.tv-article-embed{border:1px solid var(--outline-variant);border-radius:6px;padding:14px;margin:1.2em 0;cursor:pointer}
        .rte-body figure.tv-article-embed strong{display:block;font-size:.9em}
        .rte-body figure.tv-article-embed .tv-article-embed__player{font-size:.82em;color:var(--text-muted);overflow-wrap:anywhere}
        .rte-body figure.tv-article-embed figcaption{margin-top:8px;font-size:.85em}
        .rte-body figure.tv-article-upload{margin:1.2em 0;cursor:pointer}
        .rte-body figure.tv-article-upload video,.rte-body figure.tv-article-upload audio{display:block;width:100%;max-width:100%}
        .rte-body figure.tv-article-upload video{aspect-ratio:16/9;background:#111}
        .rte-body figure.tv-article-upload figcaption{margin-top:8px;color:var(--text-muted);font-size:.85em}
      `}</style>
    </div>
  );
}
