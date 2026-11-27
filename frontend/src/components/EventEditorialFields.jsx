import React from 'react';
import './EventEditorialFields.css';

export default function EventEditorialFields({ form, setForm, disabled = false }) {
  const faqs = Array.isArray(form.public_faqs) ? form.public_faqs : [];
  const facts = Array.isArray(form.interesting_facts) ? form.interesting_facts : [];
  const change = (field, index, key, value) => setForm(previous => ({
    ...previous,
    [field]: (Array.isArray(previous[field]) ? previous[field] : []).map((entry, i) => i === index ? { ...entry, [key]: value } : entry),
  }));
  const add = (field, entry) => setForm(previous => ({ ...previous, [field]: [...(Array.isArray(previous[field]) ? previous[field] : []), entry] }));
  const remove = (field, index) => setForm(previous => ({ ...previous, [field]: previous[field].filter((_, i) => i !== index) }));
  return <>
    <section className="event-editorial" aria-label="Public questions">
      <h3>Frequently asked questions</h3>
      <p>Only answers you write here appear on the public page.</p>
      {faqs.map((entry, i) => <div key={i} className="event-editorial-row">
        <div className="event-editorial-fields">
          <label>Question<input value={entry.question || ''} onChange={e => change('public_faqs', i, 'question', e.target.value)} maxLength={250} disabled={disabled} /></label>
          <label>Answer<textarea rows={2} value={entry.answer || ''} onChange={e => change('public_faqs', i, 'answer', e.target.value)} maxLength={1500} disabled={disabled} /></label>
        </div>
        <button className="event-editorial-remove" type="button" onClick={() => remove('public_faqs', i)} aria-label={`Remove question ${i + 1}`} disabled={disabled}>Remove</button>
      </div>)}
      <button className="event-editorial-add" type="button" onClick={() => add('public_faqs', { question: '', answer: '' })} disabled={disabled}>+ Add question</button>
    </section>
    <section className="event-editorial" aria-label="Interesting facts">
      <h3>Interesting facts</h3>
      <p>Use verifiable facts about this session or its speakers; add a source link when possible.</p>
      {facts.map((entry, i) => <div key={i} className="event-editorial-row">
        <div className="event-editorial-fields">
          <label>Fact<textarea rows={2} value={entry.text || ''} onChange={e => change('interesting_facts', i, 'text', e.target.value)} maxLength={500} disabled={disabled} /></label>
          <label>Source URL<input type="url" value={entry.source_url || ''} onChange={e => change('interesting_facts', i, 'source_url', e.target.value)} placeholder="https://…" disabled={disabled} /></label>
        </div>
        <button className="event-editorial-remove" type="button" onClick={() => remove('interesting_facts', i)} aria-label={`Remove fact ${i + 1}`} disabled={disabled}>Remove</button>
      </div>)}
      <button className="event-editorial-add" type="button" onClick={() => add('interesting_facts', { text: '', source_url: '' })} disabled={disabled}>+ Add fact</button>
    </section>
  </>;
}
