import { useMemo, useState } from 'react';
import { AlertCircle, Check, CheckCircle2, ExternalLink, Link2, Loader2, Sparkles } from 'lucide-react';

const money = (value) => new Intl.NumberFormat('en-IN', {
  style: 'currency', currency: 'INR', minimumFractionDigits: 4, maximumFractionDigits: 6,
}).format(Number(value) || 0);
const actionStyle = { display: 'inline-flex', alignItems: 'center', gap: 5, border: '1px solid var(--outline-variant)',
  background: 'var(--surface-container-low)', color: 'var(--text-main)', borderRadius: 6,
  padding: '6px 10px', cursor: 'pointer', fontSize: 12.5 };

function checksFor(post) {
  const template = document.createElement('template');
  template.innerHTML = post.content || '';
  const links = [...template.content.querySelectorAll('a[href]')];
  const internal = links.some((link) => {
    try { return new URL(link.getAttribute('href'), 'https://ties.tiesverse.com').hostname === 'ties.tiesverse.com'; }
    catch { return false; }
  });
  const missingAlt = [...template.content.querySelectorAll('img')].some((image) => !image.getAttribute('alt')?.trim());
  return [
    { label: 'Clear article title', ready: Boolean(post.title?.trim()), action: 'Write a specific title that matches the article.' },
    { label: 'Short article summary', ready: Boolean(post.excerpt?.trim()), action: 'Add a factual summary for search previews.' },
    { label: 'Descriptive section heading', ready: Boolean(template.content.querySelector('h2, h3')), action: 'Break the article into descriptive sections.' },
    { label: 'Relevant internal article link', ready: internal, action: 'Link a relevant phrase to another TIES article, if one adds context.' },
    { label: 'Category selected', ready: Boolean(post.categories?.length), action: 'Choose the most relevant existing category.' },
    { label: 'Featured image selected', ready: Boolean(post.featured_media), action: 'Choose an image that accurately represents the article.' },
    ...(missingAlt ? [{ label: 'Alt text on inline images', ready: false, action: 'Describe informative inline images in the media editor.' }] : []),
  ];
}

function SourceLinkSuggestion({ item, index, done, onAddSourceLink }) {
  const [url, setUrl] = useState('');
  const [error, setError] = useState('');
  const add = () => {
    try {
      const destination = new URL(url.trim());
      if (destination.protocol !== 'https:' || !destination.hostname || destination.username || destination.password
        || destination.hostname === 'ties.tiesverse.com') throw new Error();
    } catch {
      setError('Enter a verified external HTTPS source URL.');
      return;
    }
    setError('');
    onAddSourceLink(item, index, url.trim());
  };
  return <div style={{ borderLeft: '2px solid var(--outline-variant)', paddingLeft: 11, fontSize: 13, color: 'var(--text-main)', minWidth: 0 }}>
    <strong>Cite a source for “{item.anchor}”</strong>
    {item.reason && <div style={{ color: 'var(--text-muted)', marginTop: 3 }}>{item.reason}</div>}
    <a href={`https://www.google.com/search?q=${encodeURIComponent(item.search_query)}`} target="_blank" rel="noopener noreferrer"
      style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: 'var(--primary)', margin: '5px 0 7px' }}>
      Find a primary source <ExternalLink size={13} />
    </a>
    <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
      <input type="url" aria-label={`Verified source URL for ${item.anchor}`} value={url}
        onChange={(event) => { setUrl(event.target.value); setError(''); }} disabled={done}
        placeholder="https://source.example/report" style={{ minWidth: 0, width: 260, maxWidth: '100%', padding: '7px 9px', border: '1px solid var(--outline-variant)', borderRadius: 5, background: 'var(--surface)', color: 'var(--text-main)' }} />
      <button type="button" onClick={add} disabled={done} style={actionStyle}>
        {done ? <Check size={14} /> : <Link2 size={14} />}{done ? 'Added' : 'Add verified link'}
      </button>
    </div>
    {error && <div role="alert" style={{ marginTop: 4, color: '#b91c1c' }}>{error}</div>}
  </div>;
}

export default function SeoReview({ post, review, totals, onReview, onUseExcerpt, onAddLink, onAddSourceLink, onApplyEdit, onAddTag, headingId = 'article-seo-heading' }) {
  const checks = useMemo(() => checksFor(post), [post]);
  const { result, error, busy, applied = [] } = review;
  const description = (post.excerpt || '').trim().replace(/\s+/g, ' ');
  const existingTags = (post._tagNames || '').split(',').map((tag) => tag.trim().toLocaleLowerCase());
  const estimatedInput = Math.ceil((new TextEncoder().encode((post.content || '').replace(/<[^>]+>/g, '')).length + 2500) / 3);
  const estimatedBudget = (estimatedInput * 15 + 2400 * 60) / 1_000_000;

  return (
    <section aria-labelledby={headingId} style={{ borderTop: '1px solid var(--outline-variant)', paddingTop: 16 }}>
      <h3 id={headingId} style={{ margin: '0 0 12px', fontSize: 15, color: 'var(--text-main)' }}>SEO review</h3>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 245px), 1fr))', gap: 8 }}>
        {checks.map(({ label, ready, action }) => (
          <div key={label} style={{ display: 'flex', gap: 8, alignItems: 'flex-start', fontSize: 13, color: 'var(--text-main)' }}>
            {ready ? <CheckCircle2 size={16} color="#198754" /> : <AlertCircle size={16} color="#b45309" />}
            <span>{label}{!ready && <small style={{ display: 'block', color: 'var(--text-muted)', lineHeight: 1.35 }}>{action}</small>}</span>
          </div>
        ))}
      </div>
      <div style={{ marginTop: 16 }}>
        <button type="button" onClick={onReview} disabled={busy || !post.title?.trim() || !post.content?.trim()}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 7, padding: '9px 12px', border: '1px solid var(--outline-variant)', borderRadius: 6, background: 'var(--surface-container-low)', color: 'var(--text-main)', fontWeight: 600, cursor: busy ? 'wait' : 'pointer' }}>
          {busy ? <Loader2 size={15} className="ma-spin" /> : <Sparkles size={15} />}
          {busy ? 'Reviewing...' : 'Review with Sarvam AI'}
        </button>
        <p style={{ margin: '7px 0 0', color: 'var(--text-muted)', fontSize: 12 }}>
          Rough budget {money(estimatedBudget)} per review with the full output allowance. Token-based charge estimate appears after review; GST extra.
          {' '}<a href="https://docs.sarvam.ai/api/getting-started/pricing" target="_blank" rel="noreferrer" style={{ color: 'var(--primary)' }}>Sarvam rates</a>
        </p>
        {(result?.usage || totals) && <p role="status" style={{ margin: '7px 0 0', color: 'var(--text-muted)', fontSize: 12 }}>
          {result?.usage?.cost_inr != null
            ? result.usage.charged_now ? `This review, estimated from metered tokens: ${money(result.usage.cost_inr)} (${result.usage.input_tokens} input, ${result.usage.output_tokens} output tokens). ` : 'Same draft reused; no new AI charge. '
            : result?.usage ? 'Sarvam usage was not reported; check billing. ' : ''}
          {totals && `Your recorded ${post.id ? 'article' : 'AI'} spend: ${money(totals.cost_inr)}.`}
        </p>}
        {error && <p role="alert" style={{ margin: '8px 0 0', color: '#b91c1c', fontSize: 12.5 }}>{error}</p>}
        {result && <div aria-live="polite" style={{ marginTop: 12, display: 'grid', gap: 12 }}>
          {result.article_chars != null && <p style={{ margin: 0, fontSize: 12, color: 'var(--text-muted)' }}>Reviewed the full article ({result.article_chars.toLocaleString()} text characters).</p>}
          {result.excerpt && <div style={{ fontSize: 13, color: 'var(--text-main)' }}>
            <strong>Suggested search summary</strong>
            <p style={{ margin: '4px 0 7px', color: 'var(--text-muted)' }}>{result.excerpt}</p>
            <button type="button" onClick={onUseExcerpt} disabled={description === result.excerpt} style={actionStyle}>{description === result.excerpt ? <Check size={14} /> : null}{description === result.excerpt ? 'Applied' : 'Use summary'}</button>
          </div>}
          {result.edits?.length > 0 && <strong style={{ fontSize: 13 }}>Suggested text edits</strong>}
          {(result.edits || []).map((item, index) => {
            const done = applied.includes(`edit-${index}`);
            return <div key={`edit-${index}`} style={{ borderLeft: '2px solid var(--primary)', paddingLeft: 11, fontSize: 13, color: 'var(--text-main)' }}>
              <div style={{ color: 'var(--text-muted)' }}>Replace: <s>{item.quote}</s></div>
              <div style={{ marginTop: 3 }}>With: <strong>{item.replacement}</strong></div>
              {item.reason && <div style={{ color: 'var(--text-muted)', margin: '4px 0 7px' }}>{item.reason}</div>}
              <button type="button" onClick={() => onApplyEdit(item, index)} disabled={done} style={actionStyle}>{done && <Check size={14} />}{done ? 'Applied' : 'Apply edit'}</button>
            </div>;
          })}
          {result.internal_links?.length > 0 && <strong style={{ fontSize: 13 }}>Internal links</strong>}
          {(result.internal_links || []).map((item, index) => (
            <div key={`${item.url}-${index}`} style={{ borderLeft: '2px solid var(--outline-variant)', paddingLeft: 11, fontSize: 13, color: 'var(--text-main)' }}>
              <strong>Link "{item.anchor}" to {item.title}</strong>
              {item.reason && <div style={{ color: 'var(--text-muted)', margin: '3px 0 7px' }}>{item.reason}</div>}
              <button type="button" onClick={() => onAddLink(item, index)} disabled={applied.includes(`link-${index}`)} style={actionStyle}>{applied.includes(`link-${index}`) ? <Check size={14} /> : <Link2 size={14} />}{applied.includes(`link-${index}`) ? 'Added' : 'Add link'}</button>
            </div>
          ))}
          {result.source_links?.length > 0 && <strong style={{ fontSize: 13 }}>Source hyperlinks</strong>}
          {(result.source_links || []).map((item, index) => <SourceLinkSuggestion
            key={`${item.anchor}-${index}`} item={item} index={index}
            done={applied.includes(`source-${index}`)} onAddSourceLink={onAddSourceLink} />)}
          {result.backlink_ideas?.length > 0 && <strong style={{ fontSize: 13 }}>Backlink outreach ideas</strong>}
          {(result.backlink_ideas || []).map((item, index) => <div key={`${item.audience}-${index}`}
            style={{ borderLeft: '2px solid var(--outline-variant)', paddingLeft: 11, fontSize: 13, color: 'var(--text-main)' }}>
            <strong>{item.audience}</strong><div style={{ color: 'var(--text-muted)', marginTop: 3 }}>{item.pitch}</div>
          </div>)}
          {result.tags?.length > 0 && <strong style={{ fontSize: 13 }}>Suggested tags</strong>}
          {result.tags?.map((tag, index) => {
            const done = applied.includes(`tag-${index}`) || existingTags.includes(tag.toLocaleLowerCase());
            return <div key={`tag-${index}`} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, flexWrap: 'wrap' }}>
              <span>{tag}</span><button type="button" disabled={done} onClick={() => onAddTag(tag, index)} style={actionStyle}>{done && <Check size={14} />}{done ? 'Added' : 'Add tag'}</button>
            </div>;
          })}
          {result.suggestions?.length > 0 && <strong style={{ fontSize: 13 }}>Editorial notes</strong>}
          {(result.suggestions || []).map((item, index) => (
            <div key={`${item.title}-${index}`} style={{ borderLeft: '2px solid var(--outline-variant)', paddingLeft: 11, fontSize: 13, color: 'var(--text-main)' }}>
              <strong>{item.title}</strong><div style={{ marginTop: 3, color: 'var(--text-muted)' }}>{item.action}</div>
            </div>
          ))}
        </div>}
      </div>
      <div style={{ marginTop: 18, borderTop: '1px solid var(--outline-variant)', paddingTop: 12, fontSize: 13, color: 'var(--text-main)' }}>
        <strong>Search preview</strong>
        <div style={{ marginTop: 7, color: '#2455a4', overflowWrap: 'anywhere' }}>{post.title?.trim() || 'Article title'}</div>
        <div style={{ color: 'var(--text-muted)', overflowWrap: 'anywhere' }}>{description || 'Add a summary to preview the description.'}</div>
      </div>
    </section>
  );
}
