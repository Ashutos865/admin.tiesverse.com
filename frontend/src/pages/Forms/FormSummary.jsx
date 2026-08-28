import { useEffect, useState } from 'react';
import { getFormSummary } from '../../apiClient';

/* Google-Forms-style per-question summary (Tier 0.2).
   The server ships a tiny pre-aggregated JSON (cached 60 s) — the raw
   responses never load for this tab. Reuses the .answers-* styles that the
   webinar Answers analysis introduced. */
export default function FormSummary({ formId, formTitle, fetcher }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    setLoading(true); setData(null);
    (fetcher || getFormSummary)(formId).then(d => { if (alive) { setData(d); setLoading(false); } });
    return () => { alive = false; };
  }, [formId]);

  if (loading) return <div className="answers-summary"><em>Crunching answers…</em></div>;
  if (!data || data.error) return <div className="answers-summary"><em>{data?.error || 'Could not load summary.'}</em></div>;
  if (!data.total) return <div className="answers-summary"><em>No responses yet.</em></div>;

  const exportCsv = () => {
    const esc = (v) => '"' + String(v ?? '').replace(/"/g, '""') + '"';
    const lines = [['question', 'type', 'option/answer', 'count'].join(',')];
    data.questions.forEach(q => {
      (q.options || []).forEach(o => lines.push([esc(q.label), q.type, esc(o.label), o.count].join(',')));
      (q.other_options || []).forEach(o => lines.push([esc(q.label), q.type, esc(o.label + ' (former option)'), o.count].join(',')));
      (q.samples || []).forEach(t => lines.push([esc(q.label), q.type, esc(t), ''].join(',')));
      lines.push([esc(q.label), q.type, '(skipped)', q.skipped].join(','));
    });
    const blob = new Blob([lines.join('\n')], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `summary-${(formTitle || 'form').slice(0, 40)}.csv`;
    a.click();
  };

  return (
    <div className="answers-summary">
      <div className="answers-head">
        <strong>{data.total} response{data.total === 1 ? '' : 's'} analysed</strong>
        <button type="button" onClick={exportCsv}>Export CSV</button>
      </div>
      {data.meta && (
        <article className="answers-card">
          <header><strong>Where responses came from</strong>
            <span className="answers-meta">{data.meta.tagged} tagged · {data.meta.edited} edited</span></header>
          {(data.meta.sources || []).slice(0, 6).map(([label, n]) => (
            <div className="answers-row" key={label}>
              <span className="answers-opt">{label}</span>
              <span className="answers-track"><span className="answers-bar"
                style={{ width: `${(n / Math.max(1, data.meta.sources[0][1])) * 100}%` }} /></span>
              <span className="answers-count">{n}</span>
            </div>
          ))}
        </article>
      )}
      {data.questions.map(q => {
        const max = Math.max(1, ...(q.options || []).map(o => o.count),
                             ...(q.other_options || []).map(o => o.count));
        return (
          <article className="answers-card" key={q.label + q.type}>
            <header>
              <strong>{q.label}</strong>
              <span className="answers-meta">
                {q.answered} answered · {q.skipped} skipped
                {q.stats ? ` · min ${q.stats.min} · avg ${q.stats.avg} · max ${q.stats.max}` : ''}
              </span>
            </header>
            {(q.options || []).map(o => (
              <div className="answers-row" key={o.label}>
                <span className="answers-opt" title={o.label}>{o.label}</span>
                <span className="answers-track"><span className="answers-bar" style={{ width: `${(o.count / max) * 100}%` }} /></span>
                <span className="answers-count">{o.count}{q.answered ? ` · ${Math.round((o.count / Math.max(1, q.answered)) * 100)}%` : ''}</span>
              </div>
            ))}
            {(q.other_options || []).map(o => (
              <div className="answers-row is-former" key={'f' + o.label}>
                <span className="answers-opt" title={o.label}>{o.label} <em>(former option)</em></span>
                <span className="answers-track"><span className="answers-bar" style={{ width: `${(o.count / max) * 100}%` }} /></span>
                <span className="answers-count">{o.count}</span>
              </div>
            ))}
            {(q.samples || []).length > 0 && (
              <ul className="answers-samples">{q.samples.map((t, i) => <li key={i}>{t}</li>)}</ul>
            )}
          </article>
        );
      })}
    </div>
  );
}
