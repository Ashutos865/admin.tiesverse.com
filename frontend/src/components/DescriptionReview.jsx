import { useEffect, useRef, useState } from 'react';
import { reviewWebinarDescription } from '../apiClient';

const reviewKey = (form) => JSON.stringify([
  form.kind, form.title, form.description, form.date, form.time_tz, form.host,
]);

export default function DescriptionReview({ form, onApply, descriptionRef, disabled = false }) {
  const inputKey = reviewKey(form);
  const currentKey = useRef(inputKey);
  useEffect(() => { currentKey.current = inputKey; }, [inputKey]);
  const [pendingKey, setPendingKey] = useState(null);
  const [review, setReview] = useState(null);
  const [error, setError] = useState(null);
  const [announcement, setAnnouncement] = useState(null);
  const [expanded, setExpanded] = useState(true);
  const busy = pendingKey === inputKey;
  const canReview = Boolean(String(form.title || '').trim() && String(form.description || '').trim());
  const result = review?.key === inputKey ? review.data : null;
  const message = error?.key === inputKey ? error.message : '';

  const requestReview = async () => {
    const key = inputKey;
    setPendingKey(key);
    setError(null);
    setReview(null);
    setAnnouncement(null);
    try {
      const data = await reviewWebinarDescription({
        kind: form.kind, title: form.title, description: form.description,
        date: form.date, time_tz: form.time_tz, host: form.host,
      });
      if (currentKey.current !== key) return;
      const apiMessage = [data?.error, data?.detail]
        .find(value => typeof value === 'string' && value.trim());
      if (apiMessage) throw new Error(apiMessage.trim());
      if (!data || typeof data.score !== 'number' || !Number.isFinite(data.score))
        throw new Error('The review response was incomplete. Please try again.');
      setReview({ key, data });
      setExpanded(true);
      setAnnouncement({ key, text: `Review complete. Score ${Math.max(0, Math.min(100, Math.round(data.score)))} out of 100. ${data.verdict || 'Editorial review'}.` });
    } catch (cause) {
      if (currentKey.current === key) setError({ key, message: cause?.message || 'Review failed. Please try again.' });
    } finally {
      setPendingKey(value => value === key ? null : value);
    }
  };

  const applyRewrite = (description) => {
    onApply(description);
    descriptionRef?.current?.focus();
    setAnnouncement({
      key: reviewKey({ ...form, description }),
      text: 'Suggested rewrite applied to the description field. Save the event to publish it.',
    });
  };

  return (
    <section className="ww-description-review" aria-label="Description review">
      <div className="ww-description-review-intro">
        <div>
          <strong>About this session</strong>
          <p>Get specific editorial feedback before publishing.</p>
        </div>
        <button type="button" className="ww-btn ww-btn-ghost" onClick={requestReview}
          disabled={disabled || busy || !canReview}>
          {busy ? 'Reviewing…' : 'Review description'}
        </button>
      </div>
      <p className="ww-description-review-state" role="status" aria-live="polite" aria-atomic="true">
        {busy ? 'Reading the description…' : announcement?.key === inputKey ? announcement.text : ''}
      </p>
      {message && <p className="ww-description-review-error" role="alert">{message} <button type="button" onClick={requestReview} disabled={disabled || !canReview}>Try again</button></p>}
      {result && (
        <div className="ww-description-review-result">
          <button type="button" className="ww-description-review-toggle" aria-expanded={expanded}
            onClick={() => setExpanded(value => !value)}>
            <span><b>{Math.max(0, Math.min(100, Math.round(result.score)))}/100</b> {result.verdict || 'Editorial review'}</span>
            <span aria-hidden="true">{expanded ? '−' : '+'}</span>
          </button>
          {expanded && <div className="ww-description-review-notes">
            {result.needs_more_information && <p className="ww-description-review-caveat">Provisional review: add the missing details below before relying on this score or rewrite.</p>}
            {Array.isArray(result.improvements) && result.improvements.length > 0 && <div>
              <h4>What to improve</h4>
              <ol>{result.improvements.map((item, index) => <li key={index}>
                {item.priority && <small>{item.priority} priority · </small>}
                <strong>{item.issue}</strong>{item.action && <span> — {item.action}</span>}
              </li>)}</ol>
            </div>}
            {Array.isArray(result.missing_details) && result.missing_details.length > 0 && <div>
              <h4>Missing information</h4>
              <ul>{result.missing_details.map((detail, index) => <li key={index}>{detail}</li>)}</ul>
            </div>}
            {Array.isArray(result.search_phrases) && result.search_phrases.filter(Boolean).length > 0 && <div className="ww-description-review-context">
              <h4>Search phrases to consider</h4>
              <p>{result.search_phrases.filter(Boolean).join(' · ')}</p>
            </div>}
            {result.gtm_angle && <div className="ww-description-review-context">
              <h4>Promotion angle</h4>
              <p>{result.gtm_angle}</p>
            </div>}
            {result.suggested_description && <div className="ww-description-review-rewrite">
              <h4>Suggested rewrite</h4>
              <p>{result.suggested_description}</p>
              <button type="button" className="ww-btn ww-btn-primary" onClick={() => applyRewrite(result.suggested_description)} disabled={disabled}>Use this rewrite</button>
              <small>This changes the field only. Save the event to publish it.</small>
            </div>}
          </div>}
        </div>
      )}
    </section>
  );
}
