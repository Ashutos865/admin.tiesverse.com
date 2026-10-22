import { useCallback, useEffect, useState } from 'react';
import { ChevronDown, ChevronUp, Edit2, FileQuestion, Plus, Trash2, X } from 'lucide-react';
import {
  getFormQuestions, createFormQuestion, updateFormQuestion,
  deleteFormQuestion, reorderFormQuestions,
  getFormSections, createFormSection, updateFormSection, deleteFormSection,
  reorderFormSections,
} from '../apiClient';

/* The registration form builder.
 *
 * Shared by the Webinars & Workshops screen and the Events screen, because a
 * city event's form is the same thing as a webinar's: the same questions, the
 * same steps, the same table behind it. The registration system always
 * accepted event_type 'event' — the website has been asking for those
 * questions all along — but there was no screen to write them on, so every
 * city event silently fell back to the default fields.
 *
 * `item` is the listing being edited: { title, kind }. `kind` decides which
 * event_type the questions are filed under, so a webinar's form and an event's
 * form never collide even if the two share a title.
 */

const EMPTY_Q = { label: '', field_type: 'text', placeholder: '', options: '', required: true, section: 1 };
const FIELD_TYPES = [
  { value: 'text',     label: 'Short Text' },
  { value: 'textarea', label: 'Long Text' },
  { value: 'email',    label: 'Email' },
  { value: 'phone',    label: 'Phone' },
  { value: 'select',   label: 'Dropdown' },
  { value: 'radio',    label: 'Radio' },
  { value: 'checkbox', label: 'Checkbox' },
];

const toSlug = (str) =>
  String(str || '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const badge = (kind) => kind === 'event' ? 'Event' : kind === 'webinar' ? 'Webinar' : 'Workshop';

const makeDefaultQuestions = (eKey, eType) => [
  { label: 'Full Name',                    field_type: 'text',     required: true,  order: 0, section: 1, maps_to: 'name',             placeholder: 'Your full name',                   event_key: eKey, event_type: eType },
  { label: 'Email Address',                field_type: 'email',    required: true,  order: 1, section: 1, maps_to: 'email',            placeholder: 'you@example.com',                   event_key: eKey, event_type: eType },
  { label: 'WhatsApp Number',              field_type: 'phone',    required: true,  order: 2, section: 1, maps_to: 'phone',            placeholder: 'Include country code (e.g. +91)',    event_key: eKey, event_type: eType },
  { label: 'Current Role',                 field_type: 'select',   required: true,  order: 3, section: 2, maps_to: 'role',             placeholder: 'Select your role',                   options: 'College Student,Working Professional,Researcher / Analyst,NGO / Non-Profit,Teacher / Professor,Other', event_key: eKey, event_type: eType },
  { label: 'Organization / University',    field_type: 'text',     required: true,  order: 4, section: 2, maps_to: 'organization',     placeholder: 'Where do you study or work?',        event_key: eKey, event_type: eType },
  { label: 'Country',                      field_type: 'text',     required: true,  order: 5, section: 2, maps_to: 'country',          placeholder: 'e.g. India',                         event_key: eKey, event_type: eType },
  { label: 'City',                         field_type: 'text',     required: true,  order: 6, section: 2, maps_to: 'city',             placeholder: 'e.g. New Delhi',                     event_key: eKey, event_type: eType },
  { label: 'How did you hear about this?', field_type: 'select',   required: true,  order: 7, section: 3, maps_to: 'source',           placeholder: 'Select one',                         options: 'LinkedIn,X / Twitter,Instagram,Email from TIES,TIES Website,Referral', event_key: eKey, event_type: eType },
  { label: 'What do you hope to learn?',   field_type: 'textarea', required: true,  order: 8, section: 3, maps_to: 'expectations',     placeholder: 'Your interest in this session…', event_key: eKey, event_type: eType },
  { label: 'Question for the Speaker',     field_type: 'textarea', required: false, order: 9, section: 3, maps_to: 'speaker_question', placeholder: 'Ask a targeted question (optional)', event_key: eKey, event_type: eType },
];

/* ═══════════════════════════════════════════════════════════════
   Sub-component: FormQuestionsTab
═══════════════════════════════════════════════════════════════ */
export default function FormQuestionsTab({ item }) {
  const [questions, setQuestions] = useState([]);
  const [loading, setLoading]     = useState(true);
  const [modal, setModal]         = useState(null);   // null | { mode:'add'|'edit', q }
  const [form, setForm]           = useState(EMPTY_Q);
  const [saving, setSaving]       = useState(false);
  const [msg, setMsg]             = useState('');
  const [loadError, setLoadError] = useState('');
  const eKey  = toSlug(item.title || '');
  /* Which kind of listing this form belongs to.
     'event' is a city event; a webinar and a workshop keep their own names, so
     the three never share a set of questions even when titles are alike. */
  const eType = item.kind === 'event' ? 'event'
    : (item.kind === 'webinar' ? 'webinar' : 'workshop');

  const [seeding, setSeeding] = useState(false);
  const [sections, setSections] = useState([]);
  const [secModal, setSecModal] = useState(null);   // null | {mode, sec}
  const [secForm, setSecForm]   = useState({ title: '', subtitle: '' });

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const [data, secs] = await Promise.all([
        getFormQuestions(eKey, eType),
        getFormSections(eKey, eType),
      ]);
      setQuestions(data);
      setSections(secs);
      setMsg('');
    } catch (error) {
      setLoadError(error.message || 'Unable to load form questions.');
    } finally {
      setLoading(false);
    }
  }, [eKey, eType]);

  /* Section handling. The server assigns section numbers and refuses to
     delete the last one, so this only has to ask. */
  const saveSection = async () => {
    const title = secForm.title.trim();
    if (!title) return setMsg('A section needs a title.');
    try {
      const res = secModal.mode === 'add'
        ? await createFormSection({ event_key: eKey, event_type: eType, title, subtitle: secForm.subtitle })
        : await updateFormSection(secModal.sec.id, { title, subtitle: secForm.subtitle });
      if (res?.error) throw new Error(res.error);
      setSecModal(null);
      await load();
    } catch (error) {
      setMsg(error.message || 'Unable to save step.');
    }
  };

  const removeSection = async (sec) => {
    const inIt = questions.filter(q => Number(q.section) === Number(sec.number)).length;
    const warn = inIt
      ? `Delete “${sec.title}”?\n\n${inIt} question${inIt === 1 ? '' : 's'} will move to the first section — nothing is deleted.`
      : `Delete “${sec.title}”?`;
    if (!window.confirm(warn)) return;
    try {
      const res = await deleteFormSection(sec.id);
      if (res?.error) throw new Error(res.error);
      await load();
    } catch (error) {
      setMsg(error.message || 'Unable to delete step.');
    }
  };

  const moveSection = async (idx, dir) => {
    const next = [...sections];
    const swap = idx + dir;
    if (swap < 0 || swap >= next.length) return;
    [next[idx], next[swap]] = [next[swap], next[idx]];
    try {
      const res = await reorderFormSections(next.map((sec, i) => ({ id: sec.id, order: i })));
      if (res?.error) throw new Error(res.error);
      await load();
    } catch (error) {
      setMsg(error.message || 'Unable to reorder steps.');
    }
  };

  /* Sections as the admin sees them, with their questions attached. An
     event that has never been edited has no rows of its own, so the server
     describes the three the form has always had; those have no id and can
     only be added to, not renamed, until the first real edit creates them. */
  const grouped = (sections.length ? sections : []).map(sec => ({
    ...sec,
    questions: questions
      .filter(q => Number(q.section || 1) === Number(sec.number))
      .sort((a, b) => (a.order || 0) - (b.order || 0)),
  }));
  // Anything pointing at a section that no longer exists still has to be
  // reachable, so it is shown rather than quietly hidden.
  const orphans = questions.filter(
    q => !sections.some(sec => Number(sec.number) === Number(q.section || 1)));

  useEffect(() => {
    let active = true;
    Promise.all([getFormQuestions(eKey, eType), getFormSections(eKey, eType)])
      .then(([data, secs]) => {
        if (!active) return;
        setQuestions(data);
        setSections(secs);
        setMsg('');
      })
      .catch(error => {
        if (active) setLoadError(error.message || 'Unable to load form questions.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [eKey, eType]);

  const openAdd  = () => { setMsg(''); setForm(EMPTY_Q); setModal({ mode: 'add' }); };
  const openEdit = (q) => { setMsg(''); setForm({ ...q }); setModal({ mode: 'edit', q }); };

  const seedDefaults = async () => {
    setSeeding(true);
    try {
      const existing = await getFormQuestions(eKey, eType);
      for (const question of makeDefaultQuestions(eKey, eType)) {
        if (existing.some(q => q.maps_to === question.maps_to)) continue;
        const result = await createFormQuestion(question);
        if (result?.error) throw new Error(result.error);
      }
      await load();
    } catch (error) {
      setMsg(error.message || 'Unable to add default questions.');
    } finally {
      setSeeding(false);
    }
  };

  const save = async () => {
    if (!form.label.trim()) return setMsg('Label is required.');
    setSaving(true);
    const payload = {
      ...form, event_key: eKey, event_type: eType,
      section: Number(form.section) || 1,
      // A new question joins the end of the form; an edited one keeps its place.
      ...(modal.mode === 'add' ? { order: questions.length } : {}),
    };
    try {
      const res = modal.mode === 'add'
        ? await createFormQuestion(payload)
        : await updateFormQuestion(modal.q.id, payload);
      if (res?.error) throw new Error(res.error);
      setModal(null);
      await load();
    } catch (error) {
      setMsg(error.message || 'Unable to save question.');
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id) => {
    if (!window.confirm('Delete this question?')) return;
    try {
      const res = await deleteFormQuestion(id);
      if (res?.error) throw new Error(res.error);
      await load();
    } catch (error) {
      setMsg(error.message || 'Unable to delete question.');
    }
  };

  const move = async (question, dir) => {
    const peers = questions.filter(q => Number(q.section || 1) === Number(question.section || 1))
      .sort((a, b) => (a.order || 0) - (b.order || 0));
    const index = peers.findIndex(q => q.id === question.id);
    const other = peers[index + dir];
    if (!other) return;
    try {
      const res = await reorderFormQuestions([
        { id: question.id, order: other.order },
        { id: other.id, order: question.order },
      ]);
      if (res?.error) throw new Error(res.error);
      await load();
    } catch (error) {
      setMsg(error.message || 'Unable to reorder questions.');
    }
  };

  return (
    <div className="ww-tab-body">
      <div className="ww-tab-header">
        <p className="ww-tab-hint">
          These questions appear on the registration form for this {badge(item.kind).toLowerCase()}.
        </p>
        <div style={{display:'flex',gap:8}}>
          {questions.length > 0 && (
            <button className="ww-btn ww-btn-ghost" onClick={seedDefaults} disabled={seeding} title="Add the 10 standard questions">
              {seeding ? 'Seeding…' : <><Plus size={14}/> Seed defaults</>}
            </button>
          )}
          <button className="ww-btn ww-btn-ghost" onClick={() => { setMsg(''); setSecForm({ title: '', subtitle: '' }); setSecModal({ mode: 'add' }); }}>
            <Plus size={14} /> Add Step
          </button>
          <button className="ww-btn ww-btn-primary" onClick={openAdd}>
            <Plus size={15} /> Add Question
          </button>
        </div>
      </div>

      {msg && !modal && !secModal && <p className="ww-err" role="alert">{msg}</p>}

      {loading ? (
        <p className="ww-loading">Loading questions…</p>
      ) : loadError ? (
        <div className="ww-empty" role="alert">
          <p>{loadError}</p>
          <button className="ww-btn ww-btn-ghost" onClick={load}>Try again</button>
        </div>
      ) : questions.length === 0 ? (
        <div className="ww-empty">
          <FileQuestion size={36} strokeWidth={1.3} />
          <p>No questions yet. Add one manually or seed the standard set.</p>
          <button className="ww-btn ww-btn-primary" onClick={seedDefaults} disabled={seeding} style={{marginTop:12}}>
            {seeding ? 'Seeding…' : <><Plus size={14}/> Seed 10 default questions</>}
          </button>
        </div>
      ) : (
        <div className="ww-sec-list">
          {grouped.map((sec, si) => (
            <div key={sec.id ?? `n${sec.number}`} className="ww-sec">
              <div className="ww-sec-head">
                <div>
                  <span className="ww-sec-step">Step {si + 1}</span>
                  <span className="ww-sec-title">{sec.title}</span>
                  {sec.subtitle && <span className="ww-sec-sub">{sec.subtitle}</span>}
                  <span className="ww-sec-count">
                    {sec.questions.length} question{sec.questions.length === 1 ? '' : 's'}
                  </span>
                </div>
                <div className="ww-q-actions">
                  <button onClick={() => moveSection(si, -1)} disabled={si === 0 || !sec.id} title="Move section up"><ChevronUp size={14}/></button>
                  <button onClick={() => moveSection(si, 1)} disabled={si === grouped.length - 1 || !sec.id} title="Move section down"><ChevronDown size={14}/></button>
                  <button onClick={() => { setSecForm({ title: sec.title, subtitle: sec.subtitle || '' }); setSecModal({ mode: 'edit', sec }); }}
                    disabled={!sec.id} title={sec.id ? 'Rename section' : 'Add a section first to edit these'}><Edit2 size={14}/></button>
                  <button onClick={() => removeSection(sec)} disabled={!sec.id}
                    title="Delete section (its questions move, they are not deleted)"
                    className="ww-btn-danger-icon"><Trash2 size={14}/></button>
                </div>
              </div>

              {sec.questions.length === 0 ? (
                <p className="ww-sec-empty">No questions in this step yet.</p>
              ) : sec.questions.map((q, idx) => (
                <div key={q.id} className="ww-q-card">
                  <div className="ww-q-info">
                    <span className="ww-q-label">
                      {q.label}
                      {q.is_locked && (
                        <span className="ww-badge ww-badge-lock" title="Every confirmation, reminder and certificate is addressed using this answer, so it cannot be removed. You can still reword it or move it to another step.">
                          Permanent
                        </span>
                      )}
                    </span>
                    <span className="ww-q-meta">
                      {FIELD_TYPES.find(f => f.value === q.field_type)?.label || q.field_type}
                      {q.required && <span className="ww-badge ww-badge-red">Required</span>}
                    </span>
                  </div>
                  <div className="ww-q-actions">
                    <button onClick={() => move(q, -1)} disabled={idx === 0} title="Move up"><ChevronUp size={14}/></button>
                    <button onClick={() => move(q, 1)} disabled={idx === sec.questions.length - 1} title="Move down"><ChevronDown size={14}/></button>
                    <button onClick={() => openEdit(q)} title="Edit"><Edit2 size={14}/></button>
                    <button onClick={() => remove(q.id)} title={q.is_locked ? 'This question cannot be removed' : 'Delete'}
                      disabled={q.is_locked} className="ww-btn-danger-icon"><Trash2 size={14}/></button>
                  </div>
                </div>
              ))}
            </div>
          ))}

          {orphans.length > 0 && (
            <div className="ww-sec">
              <div className="ww-sec-head">
                <div>
                  <span className="ww-sec-title">Not in any step</span>
                  <span className="ww-sec-sub">Edit each one to choose where it is asked.</span>
                </div>
              </div>
              {orphans.map(q => (
                <div key={q.id} className="ww-q-card">
                  <div className="ww-q-info">
                    <span className="ww-q-label">{q.label}</span>
                    <span className="ww-q-meta">{FIELD_TYPES.find(f => f.value === q.field_type)?.label || q.field_type}</span>
                  </div>
                  <div className="ww-q-actions">
                    <button onClick={() => openEdit(q)} title="Edit"><Edit2 size={14}/></button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Section modal */}
      {secModal && (
        <div className="ww-inner-overlay" onClick={() => setSecModal(null)}>
          <div className="ww-inner-modal" onClick={e => e.stopPropagation()}>
            <div className="ww-inner-modal-head">
              <h4>{secModal.mode === 'add' ? 'Add Step' : 'Rename Step'}</h4>
              <button onClick={() => setSecModal(null)}><X size={16}/></button>
            </div>
            <div className="ww-inner-modal-body">
              {msg && <p className="ww-err">{msg}</p>}
              <label>Step name <span>*</span>
                <input value={secForm.title} autoFocus
                  onChange={e => setSecForm(f => ({ ...f, title: e.target.value }))}
                  placeholder="e.g. Your Interests" />
              </label>
              <label>Subtitle <small>(optional)</small>
                <input value={secForm.subtitle}
                  onChange={e => setSecForm(f => ({ ...f, subtitle: e.target.value }))}
                  placeholder="A line of guidance shown under the step name" />
              </label>
            </div>
            <div className="ww-inner-modal-foot">
              <button className="ww-btn ww-btn-ghost" onClick={() => setSecModal(null)}>Cancel</button>
              <button className="ww-btn ww-btn-primary" onClick={saveSection}>Save Step</button>
            </div>
          </div>
        </div>
      )}

      {/* Question modal */}
      {modal && (
        <div className="ww-inner-overlay" onClick={() => setModal(null)}>
          <div className="ww-inner-modal" onClick={e => e.stopPropagation()}>
            <div className="ww-inner-modal-head">
              <h4>{modal.mode === 'add' ? 'Add Question' : 'Edit Question'}</h4>
              <button onClick={() => setModal(null)}><X size={16}/></button>
            </div>
            <div className="ww-inner-modal-body">
              {msg && <p className="ww-err">{msg}</p>}
              <label>Question Label <span>*</span>
                <input value={form.label} onChange={e => setForm(f => ({...f, label: e.target.value}))} placeholder="e.g. Your LinkedIn URL" />
              </label>
              <label>Field Type
                <select value={form.field_type} onChange={e => setForm(f => ({...f, field_type: e.target.value}))}>
                  {FIELD_TYPES.map(ft => <option key={ft.value} value={ft.value}>{ft.label}</option>)}
                </select>
              </label>
              <label>Placeholder Text
                <input value={form.placeholder} onChange={e => setForm(f => ({...f, placeholder: e.target.value}))} placeholder="Optional hint shown inside the field" />
              </label>
              {['select','radio','checkbox'].includes(form.field_type) && (
                <label>Options <small>(comma-separated)</small>
                  <input value={form.options} onChange={e => setForm(f => ({...f, options: e.target.value}))} placeholder="Option A, Option B, Option C" />
                </label>
              )}
              <label>Ask this in
                <select value={form.section || 1} onChange={e => setForm(f => ({...f, section: Number(e.target.value)}))}>
                  {(sections.length ? sections : [{ number: 1, title: 'Personal Info' }]).map((sec, i) => (
                    <option key={sec.id ?? sec.number} value={sec.number}>Step {i + 1} · {sec.title}</option>
                  ))}
                </select>
              </label>
              <label className="ww-checkbox-label">
                <input type="checkbox" checked={form.required}
                  disabled={modal.mode === 'edit' && modal.q?.is_locked}
                  onChange={e => setForm(f => ({...f, required: e.target.checked}))} />
                Required field
              </label>
              {modal.mode === 'edit' && modal.q?.is_locked && (
                <p className="ww-tab-hint" style={{ margin: '2px 0 0' }}>
                  This answer addresses every confirmation, reminder and certificate, so it
                  stays required and cannot be removed. Its wording and step are yours to change.
                </p>
              )}
            </div>
            <div className="ww-inner-modal-foot">
              <button className="ww-btn ww-btn-ghost" onClick={() => setModal(null)}>Cancel</button>
              <button className="ww-btn ww-btn-primary" onClick={save} disabled={saving}>
                {saving ? 'Saving…' : 'Save Question'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/* ═══════════════════════════════════════════════════════════════
   Sub-component: GuestSpeakerTab
═══════════════════════════════════════════════════════════════ */
