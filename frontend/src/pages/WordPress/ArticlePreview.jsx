import { useEffect, useRef, useState } from 'react';
import DOMPurify from 'dompurify';
import { Monitor, Smartphone } from 'lucide-react';

const ORIGIN = 'https://ties.tiesverse.com';
const PREVIEW_DOCUMENT = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline' https://ties.tiesverse.com https://fonts.googleapis.com; font-src https://fonts.gstatic.com data:; img-src https: data: blob:; media-src https:; frame-src https://www.youtube-nocookie.com https://player.vimeo.com https://open.spotify.com https://w.soundcloud.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css?family=Inter:400,500,700&amp;display=swap">
<link rel="stylesheet" href="https://fonts.googleapis.com/css?family=Fraunces:400,500,700&amp;display=swap">
<link rel="stylesheet" href="${ORIGIN}/wp-content/themes/maag/style.css">
<link rel="stylesheet" href="${ORIGIN}/wp-content/mu-plugins/tiesverse-editorial-light-2ee3139fabbfb686.css">
<style>
  :root{
    --cs-font-base-family:Inter;--cs-font-base-size:1rem;--cs-font-base-weight:400;--cs-font-base-line-height:1.5;
    --cs-font-primary-family:Inter;--cs-font-primary-weight:500;--cs-font-primary-line-height:1.4;
    --cs-font-secondary-family:Inter;--cs-font-secondary-size:.75rem;--cs-font-secondary-weight:500;
    --cs-font-headings-family:Fraunces;--cs-font-headings-weight:400;--cs-font-headings-line-height:1.2;
    --cs-font-post-title-family:Fraunces;--cs-font-post-title-weight:400;--cs-font-post-title-size:3rem;--cs-font-post-title-line-height:1.2;
    --cs-font-post-subtitle-family:Inter;--cs-font-post-subtitle-weight:500;--cs-font-post-subtitle-size:1rem;
    --cs-font-category-family:Inter;--cs-font-category-size:.75rem;--cs-font-category-weight:500;
    --cs-font-post-meta-family:Inter;--cs-font-post-meta-size:.75rem;--cs-font-post-meta-weight:500;
    --cs-font-post-content-family:Inter;--cs-font-post-content-size:1.25rem;--cs-font-post-content-weight:400;--cs-font-post-content-line-height:1.8;
  }
  html,body{margin:0;min-height:100%;background:#fff;color:#202020}
  .tv-preview-shell{max-width:840px;margin:0 auto;padding:38px 32px 72px}
  .cs-entry__header-standard .cs-entry__title{margin:0 0 14px}
  .cs-entry__post-meta{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
  .tv-preview-featured{display:block;width:100%;height:auto;margin:28px 0}
  .entry-content{overflow-wrap:anywhere}
  .entry-content img,.entry-content video,.entry-content audio{max-width:100%;height:auto}
  .tv-preview-placeholder{color:#777;font:16px/1.6 Arial,sans-serif}
  .tv-article-embed__player iframe{display:block;width:100%;max-width:100%;border:0}
  .tv-article-embed--video .tv-article-embed__player iframe{aspect-ratio:16/9;height:auto}
  @media(max-width:600px){.tv-preview-shell{padding:26px 20px 60px}}
</style></head>
<body class="single single-post"><main class="cs-site-content"><article class="cs-entry"><div class="cs-entry__content-wrap tv-preview-shell">
  <header class="cs-entry__header cs-entry__header-standard"><div class="cs-entry__header-content">
    <h1 class="cs-entry__title"></h1><div class="cs-entry__subtitle"></div>
    <div class="cs-entry__post-meta"><span class="tv-preview-categories"></span><span class="tv-preview-date"></span><span class="tv-preview-author"></span></div>
  </div></header><img class="tv-preview-featured" alt="" hidden><div class="entry-content"></div>
</div></article></main></body></html>`;

function playerUrl(raw) {
  let url;
  try { url = new URL(raw); } catch { return null; }
  if (url.protocol !== 'https:') return null;
  const path = url.pathname;
  if (url.hostname === 'www.youtube.com' && path === '/watch') {
    const id = url.searchParams.get('v');
    if (/^[A-Za-z0-9_-]{11}$/.test(id || '')) return `https://www.youtube-nocookie.com/embed/${id}`;
  }
  if (url.hostname === 'vimeo.com' && /^\/\d+$/.test(path)) return `https://player.vimeo.com/video/${path.slice(1)}`;
  if (url.hostname === 'open.spotify.com' && /^\/(track|episode|show|playlist)\/[A-Za-z0-9]+$/.test(path)) {
    return `https://open.spotify.com/embed${path}`;
  }
  if (url.hostname === 'soundcloud.com' && /^\/[A-Za-z0-9_-]+\/[A-Za-z0-9_-]+$/.test(path)) {
    return `https://w.soundcloud.com/player/?url=${encodeURIComponent(url.href)}`;
  }
  return null;
}

function updatePreview(doc, { title, excerpt, author, date, categoryText, featuredUrl, content }) {
  doc.querySelector('.cs-entry__title').textContent = title?.trim() || 'Untitled article';
  doc.querySelector('.tv-preview-categories').textContent = categoryText || '';
  doc.querySelector('.tv-preview-author').textContent = author ? `by ${author}` : '';
  doc.querySelector('.tv-preview-date').textContent = date || '';
  const image = doc.querySelector('.tv-preview-featured');
  let safeImage = '';
  try {
    const url = new URL(featuredUrl);
    if (url.protocol === 'https:') safeImage = url.href;
  } catch { /* No featured image yet. */ }
  image.hidden = !safeImage;
  if (safeImage) image.src = safeImage;
  else image.removeAttribute('src');

  const body = doc.querySelector('.entry-content');
  body.innerHTML = DOMPurify.sanitize(content || '', {
    FORBID_TAGS: ['script', 'style', 'iframe', 'object', 'embed', 'form', 'meta', 'link'],
  });
  const subtitle = doc.querySelector('.cs-entry__subtitle');
  const summary = excerpt?.trim() || body.querySelector('p')?.textContent?.trim().slice(0, 220) || '';
  subtitle.textContent = summary;
  subtitle.hidden = !summary;
  if (!body.textContent.trim() && !body.querySelector('img,video,audio,figure')) {
    body.innerHTML = '<p class="tv-preview-placeholder">Article content will appear here.</p>';
  }
  body.querySelectorAll('.tv-article-embed__player').forEach((player) => {
    const match = player.textContent.trim().match(/^\[embed\](https:\/\/[^\s]+)\[\/embed\]$/);
    if (!match) return;
    const src = playerUrl(match[1]);
    player.replaceChildren();
    if (!src) {
      const link = doc.createElement('a');
      link.href = match[1];
      link.textContent = 'View original post';
      player.append(link);
      return;
    }
    const frame = doc.createElement('iframe');
    frame.src = src;
    frame.title = 'Embedded media preview';
    frame.loading = 'lazy';
    frame.referrerPolicy = 'no-referrer';
    frame.allow = 'encrypted-media; fullscreen; picture-in-picture';
    frame.allowFullscreen = true;
    player.append(frame);
  });
}

export default function ArticlePreview({ article }) {
  const frameRef = useRef(null);
  const stageRef = useRef(null);
  const [loaded, setLoaded] = useState(0);
  const [device, setDevice] = useState(() => window.matchMedia('(max-width: 1100px)').matches ? 'phone' : 'desktop');
  const [layout, setLayout] = useState({ scale: 1, height: 500 });
  const { title, excerpt, author, date, categoryText, featuredUrl, content } = article;

  useEffect(() => {
    const breakpoint = window.matchMedia('(max-width: 1100px)');
    const onChange = (event) => setDevice(event.matches ? 'phone' : 'desktop');
    breakpoint.addEventListener('change', onChange);
    return () => breakpoint.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    const stage = stageRef.current;
    if (!stage) return undefined;
    const measure = () => {
      const style = window.getComputedStyle(stage);
      const horizontalPadding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
      const verticalPadding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
      const availableWidth = Math.max(1, stage.clientWidth - horizontalPadding);
      const availableHeight = Math.max(500, stage.clientHeight - verticalPadding);
      const logicalWidth = device === 'phone' ? 390 : 840;
      const scale = Math.min(1, availableWidth / logicalWidth);
      setLayout({ scale, height: availableHeight / scale });
    };
    const observer = new ResizeObserver(measure);
    observer.observe(stage);
    measure();
    return () => observer.disconnect();
  }, [device]);

  useEffect(() => {
    if (!loaded) return;
    const doc = frameRef.current?.contentDocument;
    if (!doc?.querySelector('.entry-content')) return;
    updatePreview(doc, { title, excerpt, author, date, categoryText, featuredUrl, content });
  }, [title, excerpt, author, date, categoryText, featuredUrl, content, loaded]);

  useEffect(() => {
    if (!loaded) return undefined;
    const doc = frameRef.current?.contentDocument;
    if (!doc) return undefined;
    const preventNavigation = (event) => {
      if (event.target.closest?.('a')) event.preventDefault();
    };
    doc.addEventListener('click', preventNavigation);
    return () => doc.removeEventListener('click', preventNavigation);
  }, [loaded]);

  return <section className="wp-article-preview-pane" aria-label="Live article preview">
    <div className="wp-article-preview-toolbar">
      <strong>Live preview</strong>
      <div role="group" aria-label="Preview width" className="wp-article-preview-modes">
        <button type="button" title="Desktop preview" aria-label="Desktop preview" aria-pressed={device === 'desktop'} onClick={() => setDevice('desktop')}><Monitor size={16} /></button>
        <button type="button" title="Phone preview" aria-label="Phone preview" aria-pressed={device === 'phone'} onClick={() => setDevice('phone')}><Smartphone size={16} /></button>
      </div>
    </div>
    <div className="wp-article-preview-stage" ref={stageRef}>
      <div className="wp-article-preview-frame-holder" style={{ width: (device === 'phone' ? 390 : 840) * layout.scale, height: layout.height * layout.scale }}>
        <iframe ref={frameRef} title="Article as it appears on TIES" sandbox="allow-same-origin"
          srcDoc={PREVIEW_DOCUMENT} onLoad={() => setLoaded((count) => count + 1)}
          className="wp-article-preview-frame" style={{ width: device === 'phone' ? 390 : 840, height: layout.height, transform: `scale(${layout.scale})` }} />
      </div>
    </div>
  </section>;
}
