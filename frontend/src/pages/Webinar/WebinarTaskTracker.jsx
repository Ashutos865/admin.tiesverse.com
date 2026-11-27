import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ArrowUpRight, ChevronRight, Plus, RefreshCw, Search, X } from 'lucide-react';
import { useMe } from '../../context/MeContext';
import {
  createWebinarTeamTask, deleteWebinarTeamTask, getWebinarTeamTasks,
  updateWebinarTaskAssignment, updateWebinarTeamTask,
} from '../../apiClient';
import './WebinarTaskTracker.css';

const STATUSES = [
  ['todo', 'To do'], ['in_progress', 'In progress'], ['review', 'In review'],
  ['done', 'Done'], ['cancelled', 'Cancelled'],
];
const PRIORITIES = [['low', 'Low'], ['medium', 'Medium'], ['high', 'High'], ['urgent', 'Urgent']];
const label = (value, options) => options.find(([key]) => key === value)?.[1] || String(value || '—').replaceAll('_', ' ');
const isClosed = (task) => ['done', 'cancelled'].includes(task.status);
const today = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
};
const overdue = (task) => Boolean(task.due_date && task.due_date < today() && !isClosed(task));
const dateLabel = (date) => date ? new Date(`${date.slice(0, 10)}T12:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : 'No due date';
const asLinks = (links) => Array.isArray(links) ? links : typeof links === 'string' ? links.split(/\r?\n/).filter(Boolean) : [];
const linkUrl = (link) => typeof link === 'string' ? link : link?.url || '';
const safeLink = (link) => /^https?:\/\//i.test(linkUrl(link));
const emptyForm = () => ({ title: '', description: '', priority: 'medium', due_date: '', notes: '', links: '', event_id: '', assignee_ids: [], owner_id: '' });
const formFromTask = (task) => ({
  title: task.title || '', description: task.description || '', priority: task.priority || 'medium',
  due_date: task.due_date?.slice(0, 10) || '', notes: task.notes || '',
  links: asLinks(task.links).map(linkUrl).join('\n'), event_id: task.event_id || '',
  assignee_ids: (task.assignees || []).map((person) => person.member_id),
  owner_id: task.owner_id ?? '',
});

export default function WebinarTaskTracker() {
  const { memberId } = useMe();
  const [searchParams, setSearchParams] = useSearchParams();
  const pageRef = useRef(null);
  const detailRef = useRef(null);
  const listHeadingRef = useRef(null);
  const [tasks, setTasks] = useState([]);
  const [members, setMembers] = useState([]);
  const [canManage, setCanManage] = useState(false);
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [actionError, setActionError] = useState('');
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [personFilter, setPersonFilter] = useState('');
  const [priorityFilter, setPriorityFilter] = useState('');
  const selectedId = searchParams.get('task');
  const setSelectedId = (id) => setSearchParams((current) => {
    const next = new URLSearchParams(current);
    if (id === null || id === undefined || id === '') next.delete('task');
    else next.set('task', String(id));
    return next;
  });
  const [editor, setEditor] = useState(null);
  const [form, setForm] = useState(emptyForm);
  const [assignmentDraft, setAssignmentDraft] = useState(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async (showLoading = false) => {
    if (showLoading) setLoading(true);
    try {
      const response = await getWebinarTeamTasks();
      if (response?.error) throw new Error(response.error);
      if (!Array.isArray(response?.tasks) || !Array.isArray(response?.members) || !Array.isArray(response?.events)) {
        throw new Error('The Webinar task response is missing tasks, members, or event choices. Please retry or ask an admin to check the API.');
      }
      if (response.tasks.some((task) => task.owner_id == null || task.owner_name == null)) {
        throw new Error('Some Webinar tasks are missing owner details. Please retry or ask an admin to check the API.');
      }
      setTasks(response.tasks);
      setMembers(response.members);
      setEvents(response.events);
      setCanManage(Boolean(response.can_manage));
      setLoadError('');
    } catch (caught) {
      setLoadError(caught?.message || 'Could not load webinar tasks. Please retry.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.resolve().then(() => { if (active) load(); });
    return () => { active = false; };
  }, [load]);
  const sorted = useMemo(() => [...tasks].sort((a, b) =>
    new Date(b.created_at || b.updated_at || 0) - new Date(a.created_at || a.updated_at || 0) || Number(b.id) - Number(a.id)), [tasks]);
  const filtered = useMemo(() => sorted.filter((task) => {
    const text = `${task.title || ''} ${task.description || ''} ${task.event_title || ''} ${(task.assignees || []).map((person) => person.name).join(' ')}`.toLowerCase();
    return (!query.trim() || text.includes(query.trim().toLowerCase()))
      && (!statusFilter || task.status === statusFilter || (statusFilter === 'overdue' && overdue(task)))
      && (!personFilter || (task.assignees || []).some((person) => String(person.member_id) === personFilter))
      && (!priorityFilter || task.priority === priorityFilter);
  }), [sorted, query, statusFilter, personFilter, priorityFilter]);
  const selected = tasks.find((task) => String(task.id) === String(selectedId));
  const activeId = selected?.id ?? null;
  const counts = {
    unique: tasks.length,
    current: tasks.filter((task) => !isClosed(task)).length,
    overdue: tasks.filter(overdue).length,
    completed: tasks.filter((task) => task.status === 'done').length,
  };
  const workload = members.map((member) => {
    const assignments = tasks.flatMap((task) => (task.assignees || []).filter((person) => String(person.member_id) === String(member.id)).map((person) => ({ task, person })));
    return { ...member, total: assignments.length, open: assignments.filter(({ person }) => !['done', 'cancelled'].includes(person.status)).length };
  });

  useEffect(() => {
    if (activeId === null && editor === null) return;
    const detail = detailRef.current;
    if (!detail) return;
    if (pageRef.current?.clientWidth < 900) detail.scrollIntoView({ behavior: 'smooth', block: 'start' });
    detail.focus({ preventScroll: true });
  }, [activeId, editor]);

  const backToTasks = () => {
    setSelectedId(null);
    setAssignmentDraft(null);
    window.requestAnimationFrame(() => listHeadingRef.current?.focus());
  };
  const beginCreate = () => { setEditor('new'); setForm(emptyForm()); setAssignmentDraft(null); setActionError(''); };
  const beginEdit = (task) => { setEditor(task.id); setForm(formFromTask(task)); setAssignmentDraft(null); setActionError(''); };
  const chooseTask = (task) => { setSelectedId(task.id); setEditor(null); setAssignmentDraft(null); setActionError(''); };
  const toggleAssignee = (id) => {
    setActionError('');
    setForm((current) => {
    const included = current.assignee_ids.some((member) => String(member) === String(id));
    return {
      ...current,
      assignee_ids: included
        ? current.assignee_ids.filter((member) => String(member) !== String(id))
        : [...current.assignee_ids, id],
      // The first person chosen owns a new task. Removing an owner requires an
      // explicit replacement, so an edit never silently changes ownership.
      owner_id: included && String(current.owner_id) === String(id)
        ? '' : !included && editor === 'new' && current.assignee_ids.length === 0
          ? id : current.owner_id,
    };
    });
  };

  const saveTask = async (event) => {
    event.preventDefault();
    if (!form.assignee_ids.length) { setActionError('Choose at least one assignee.'); return; }
    if (!form.owner_id || !form.assignee_ids.some((id) => String(id) === String(form.owner_id))) {
      setActionError('Choose an owner from the selected assignees before saving.'); return;
    }
    const links = form.links.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
    if (links.some((link) => !/^https?:\/\//i.test(link))) { setActionError('Each link must start with http:// or https://.'); return; }
    setSaving(true); setActionError(''); setNotice('');
    const payload = {
      title: form.title.trim(), description: form.description.trim(), priority: form.priority,
      due_date: form.due_date || null, notes: form.notes.trim(),
      links,
      event_id: form.event_id || null, assignee_ids: form.assignee_ids, owner_id: form.owner_id,
    };
    try {
      const result = editor === 'new' ? await createWebinarTeamTask(payload) : await updateWebinarTeamTask(editor, payload);
      if (result?.error) throw new Error(result.error);
      setSelectedId(result?.id || result?.task?.id || (editor !== 'new' ? editor : null));
      setEditor(null);
      setNotice(editor === 'new' ? 'Team task created.' : 'Team task updated.');
      await load();
    } catch (caught) { setActionError(caught?.message || 'Could not save the task.'); }
    finally { setSaving(false); }
  };

  const removeTask = async (task) => {
    if (!window.confirm(`Delete “${task.title}” and every linked HQ assignment? This cannot be undone.`)) return;
    setSaving(true); setActionError(''); setNotice('');
    try {
      const result = await deleteWebinarTeamTask(task.id);
      if (result?.error) throw new Error(result.error);
      setSelectedId(null); setEditor(null); setNotice('Team task deleted.');
      await load();
    } catch (caught) { setActionError(caught?.message || 'Could not delete the task.'); }
    finally { setSaving(false); }
  };

  const saveAssignment = async (event) => {
    event.preventDefault();
    if (!selected || !assignmentDraft) return;
    setSaving(true); setActionError(''); setNotice('');
    try {
      const result = await updateWebinarTaskAssignment(selected.id, assignmentDraft.member_id, {
        status: assignmentDraft.status, progress: Number(assignmentDraft.progress), completion_note: assignmentDraft.completion_note.trim(),
      });
      if (result?.error) throw new Error(result.error);
      setAssignmentDraft(null); setNotice('Assignment progress updated.');
      await load();
    } catch (caught) { setActionError(caught?.message || 'Could not update progress.'); }
    finally { setSaving(false); }
  };

  return <main id="webinar-task-tracker" className="wtt" ref={pageRef}>
    <header className="wtt-header">
      <div><span className="wtt-eyebrow">WEBINAR / TEAM WORK</span><h1>Task tracker</h1>
        <p>One team task, with individual progress for everyone assigned.</p></div>
      <div className="wtt-header-actions">
        <button type="button" className="wtt-btn" onClick={() => load(true)} disabled={loading || saving}><RefreshCw size={15} /> Refresh</button>
        {canManage && <button type="button" className="wtt-btn wtt-btn-primary" onClick={beginCreate}><Plus size={16} /> New task</button>}
      </div>
    </header>

    {notice && <p className="wtt-notice" role="status">{notice}</p>}
    {loadError && <div className="wtt-error" role="alert"><span>{loadError}</span><button type="button" onClick={() => load(true)}>Retry list</button></div>}
    {loading && !tasks.length ? <div className="wtt-state" role="status">Loading webinar team work…</div> : loadError && !tasks.length ? <div className="wtt-state"><h3>Tasks are unavailable</h3><p>Retry when the connection is ready.</p></div> : <>
      <section className="wtt-summary" aria-label="Task summary">
        <div><span>Unique tasks</span><strong>{counts.unique}</strong></div>
        <div><span>Current</span><strong>{counts.current}</strong></div>
        <div><span>Overdue</span><strong>{counts.overdue}</strong></div>
        <div><span>Completed</span><strong>{counts.completed}</strong></div>
      </section>

      <div className="wtt-layout">
        <section className="wtt-main-section" aria-labelledby="wtt-list-heading">
          <div className="wtt-section-head"><div><h2 id="wtt-list-heading" ref={listHeadingRef} tabIndex={-1}>Team tasks</h2><p>Recently created first · shared tasks appear once</p></div><span>{filtered.length} shown</span></div>
          <div className="wtt-filters">
            <label className="wtt-search"><Search size={16} /><span className="wtt-sr-only">Search tasks</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search tasks, events, people" /></label>
            <label><span className="wtt-sr-only">Status</span><select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}><option value="">All statuses</option><option value="overdue">Overdue</option>{STATUSES.map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
            <label><span className="wtt-sr-only">Assignee</span><select value={personFilter} onChange={(event) => setPersonFilter(event.target.value)}><option value="">Everyone</option>{members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}</select></label>
            <label><span className="wtt-sr-only">Priority</span><select value={priorityFilter} onChange={(event) => setPriorityFilter(event.target.value)}><option value="">All priorities</option>{PRIORITIES.map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
          </div>
          {!tasks.length ? <div className="wtt-state"><h3>No team tasks yet</h3><p>{canManage ? 'Create the first task and assign it to your webinar team.' : 'Tasks assigned to this team will appear here.'}</p>{canManage && <button type="button" className="wtt-btn wtt-btn-primary" onClick={beginCreate}>Create a task</button>}</div>
            : !filtered.length ? <div className="wtt-state"><h3>No matching tasks</h3><p>Try a different search or filter.</p><button type="button" className="wtt-btn" onClick={() => { setQuery(''); setStatusFilter(''); setPersonFilter(''); setPriorityFilter(''); }}>Clear filters</button></div>
              : <><div className="wtt-table-scroll"><table className="wtt-table"><thead><tr><th scope="col">Task</th><th scope="col">Team progress</th><th scope="col">Status</th><th scope="col">Due</th><th scope="col"><span className="wtt-sr-only">Open</span></th></tr></thead><tbody>{filtered.map((task) => {
                const assignees = task.assignees || [];
                const done = assignees.filter((person) => person.status === 'done').length;
                return <tr key={task.id} className={String(selectedId) === String(task.id) && !editor ? 'is-selected' : ''}>
                  <td><button type="button" className="wtt-task-link" onClick={() => chooseTask(task)}><strong>{task.title}</strong><small>{task.event_title || 'Team task'} · {label(task.priority, PRIORITIES)} priority</small><small className="wtt-owner-line">Owner: {task.owner_name}</small></button></td>
                  <td><span className="wtt-count">{done}/{assignees.length} done</span><small className="wtt-people">{assignees.map((person) => person.name).join(', ') || 'Unassigned'}</small></td>
                  <td><span className={`wtt-status status-${task.status}`}>{label(task.status, STATUSES)}</span></td>
                  <td className={overdue(task) ? 'wtt-overdue' : ''}>{dateLabel(task.due_date)}{overdue(task) && <small>Overdue</small>}</td>
                  <td><button type="button" className="wtt-open" aria-label={`Open ${task.title}`} onClick={() => chooseTask(task)}><ChevronRight size={17} /></button></td>
                </tr>;
              })}</tbody></table></div>
                <div className="wtt-mobile-list">{filtered.map((task) => {
                  const assignees = task.assignees || [];
                  const done = assignees.filter((person) => person.status === 'done').length;
                  return <article key={task.id} className={String(selectedId) === String(task.id) && !editor ? 'is-selected' : ''}>
                    <button type="button" className="wtt-mobile-task" onClick={() => chooseTask(task)} aria-label={`Open ${task.title}`}>
                      <span className="wtt-mobile-top"><strong>{task.title}</strong><ChevronRight size={17} aria-hidden="true" /></span>
                      {task.event_title && <span className="wtt-mobile-context">{task.event_title}</span>}
                      <span className="wtt-mobile-badges"><span className={`wtt-status status-${task.status}`}>{label(task.status, STATUSES)}</span><span className={overdue(task) ? 'wtt-overdue' : ''}>{task.due_date ? `Due ${dateLabel(task.due_date)}` : 'No due date'}{overdue(task) ? ' · Overdue' : ''}</span></span>
                      <span className="wtt-mobile-bottom"><span>Owner: {task.owner_name}</span><span>{done}/{assignees.length} done</span></span>
                    </button>
                  </article>;
                })}</div></>}
        </section>

        <aside className="wtt-side">
          {editor !== null ? <section className="wtt-detail" aria-labelledby="wtt-editor-heading" ref={detailRef} tabIndex={-1}>
            <div className="wtt-detail-head"><div><span className="wtt-eyebrow">TEAM TASK</span><h2 id="wtt-editor-heading">{editor === 'new' ? 'New task' : 'Edit task'}</h2></div><button type="button" className="wtt-icon-btn" aria-label="Close editor" onClick={() => setEditor(null)} disabled={saving}><X size={18} /></button></div>
            {actionError && <p className="wtt-form-error" role="alert">{actionError} Review the form and save again.</p>}
            <form onSubmit={saveTask} className="wtt-form">
              <label>Title <input required maxLength={255} value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} /></label>
              <label>Description <textarea rows={3} value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} /></label>
              <div className="wtt-form-pair"><label>Priority <select value={form.priority} onChange={(event) => setForm({ ...form, priority: event.target.value })}>{PRIORITIES.map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label><label>Due date <input type="date" value={form.due_date} onChange={(event) => setForm({ ...form, due_date: event.target.value })} /></label></div>
              <label>Webinar event <select value={form.event_id} onChange={(event) => setForm({ ...form, event_id: event.target.value })}><option value="">No linked event</option>{events.map((event) => <option key={event.id} value={event.id}>{event.title}</option>)}</select></label>
              <fieldset className="wtt-assignee-choices"><legend>Assignees <span>({form.assignee_ids.length} selected)</span></legend>{members.length ? <div>{members.map((member) => <label key={member.id}><input type="checkbox" checked={form.assignee_ids.some((id) => String(id) === String(member.id))} onChange={() => toggleAssignee(member.id)} />{member.name}</label>)}</div> : <p>No verified team members available.</p>}</fieldset>
              <label>Task owner <span className="wtt-hint">The owner must also be an assignee.</span><select required value={form.owner_id} onChange={(event) => { setActionError(''); setForm((current) => ({ ...current, owner_id: current.assignee_ids.find((id) => String(id) === event.target.value) ?? '' })); }}><option value="">Select an owner</option>{members.filter((member) => form.assignee_ids.some((id) => String(id) === String(member.id))).map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}</select></label>
              {form.assignee_ids.length > 0 && !form.assignee_ids.some((id) => String(id) === String(form.owner_id)) && <p className="wtt-owner-warning" role="status">Choose a new owner from the selected assignees before saving.</p>}
              <label>Notes <textarea rows={3} value={form.notes} onChange={(event) => setForm({ ...form, notes: event.target.value })} /></label>
              <label>Links <span className="wtt-hint">One web address per line</span><textarea rows={2} value={form.links} onChange={(event) => setForm({ ...form, links: event.target.value })} /></label>
              <div className="wtt-form-actions"><button type="button" className="wtt-btn" disabled={saving} onClick={() => setEditor(null)}>Cancel</button><button type="submit" className="wtt-btn wtt-btn-primary" disabled={saving || !members.length}>{saving ? 'Saving…' : editor === 'new' ? 'Create task' : 'Save changes'}</button></div>
            </form>
          </section> : selected && <section className="wtt-detail" aria-labelledby="wtt-detail-heading" ref={detailRef} tabIndex={-1}>
            <button type="button" className="wtt-back" onClick={backToTasks}>← Back to tasks</button>
            <div className="wtt-detail-head"><div><span className="wtt-eyebrow">TASK DETAIL</span><h2 id="wtt-detail-heading">{selected.title}</h2></div><button type="button" className="wtt-icon-btn" aria-label="Close task detail" onClick={backToTasks}><X size={18} /></button></div>
            {actionError && !assignmentDraft && <p className="wtt-form-error" role="alert">{actionError} The task was not changed.</p>}
            <div className="wtt-detail-meta"><span className={`wtt-status status-${selected.status}`}>{label(selected.status, STATUSES)}</span><span>{label(selected.priority, PRIORITIES)} priority</span><span className={overdue(selected) ? 'wtt-overdue' : ''}>{dateLabel(selected.due_date)}</span><span className="wtt-owner-meta">Owner: <strong>{selected.owner_name}</strong></span></div>
            {selected.event_title && <p className="wtt-event">Event · {selected.event_title}</p>}
            {selected.description && <p className="wtt-detail-copy">{selected.description}</p>}
            {selected.notes && <section className="wtt-detail-block"><h3>Notes</h3><p>{selected.notes}</p></section>}
            {asLinks(selected.links).filter(safeLink).length > 0 && <section className="wtt-detail-block"><h3>Links</h3><ul>{asLinks(selected.links).filter(safeLink).map((link, index) => <li key={`${linkUrl(link)}-${index}`}><a href={linkUrl(link)} target="_blank" rel="noopener noreferrer">{linkUrl(link)} <ArrowUpRight size={13} /></a></li>)}</ul></section>}
            <section className="wtt-detail-block"><h3>Assignee progress</h3><ul className="wtt-assignment-list">{(selected.assignees || []).map((person) => {
              const canUpdate = canManage || String(person.member_id) === String(memberId);
              return <li key={person.member_id}><div className="wtt-assignment-line"><strong>{person.name}{String(person.member_id) === String(selected.owner_id) && <span className="wtt-owner-tag">Owner</span>}</strong><span>{label(person.status, STATUSES)} · {person.progress ?? 0}%</span></div><div className="wtt-progress" role="progressbar" aria-label={`${person.name} progress`} aria-valuenow={Math.max(0, Math.min(100, Number(person.progress) || 0))} aria-valuemin="0" aria-valuemax="100"><span style={{ width: `${Math.max(0, Math.min(100, Number(person.progress) || 0))}%` }} /></div>{person.completion_note && <p className="wtt-completion-note">{person.completion_note}</p>}{canUpdate && <button type="button" className="wtt-text-btn" onClick={() => setAssignmentDraft({ member_id: person.member_id, status: person.status || 'todo', progress: person.progress ?? 0, completion_note: person.completion_note || '' })}>Update progress</button>}{String(person.member_id) === String(memberId) && <a className="wtt-hq-link" href="/me/tasks">My HQ tasks <ArrowUpRight size={13} /></a>}</li>;
            })}</ul></section>
            {assignmentDraft && <form className="wtt-form wtt-update-form" onSubmit={saveAssignment}><h3>Update {selected.assignees?.find((person) => String(person.member_id) === String(assignmentDraft.member_id))?.name}</h3>{actionError && <p className="wtt-form-error" role="alert">{actionError} Review this update and save again.</p>}<div className="wtt-form-pair"><label>Status <select value={assignmentDraft.status} onChange={(event) => setAssignmentDraft({ ...assignmentDraft, status: event.target.value })}>{STATUSES.map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label><label>Progress <input type="number" min="0" max="100" required value={assignmentDraft.progress} onChange={(event) => setAssignmentDraft({ ...assignmentDraft, progress: event.target.value })} /></label></div><label>Completion note <textarea rows={2} value={assignmentDraft.completion_note} onChange={(event) => setAssignmentDraft({ ...assignmentDraft, completion_note: event.target.value })} /></label><div className="wtt-form-actions"><button type="button" className="wtt-btn" disabled={saving} onClick={() => setAssignmentDraft(null)}>Cancel</button><button type="submit" className="wtt-btn wtt-btn-primary" disabled={saving}>{saving ? 'Saving…' : 'Save progress'}</button></div></form>}
            {canManage && <div className="wtt-detail-actions"><button type="button" className="wtt-btn" disabled={saving} onClick={() => beginEdit(selected)}>Edit task</button><button type="button" className="wtt-btn wtt-danger" disabled={saving} onClick={() => removeTask(selected)}>Delete task</button></div>}
          </section>}
          <section className="wtt-workload" aria-labelledby="wtt-workload-heading"><div className="wtt-section-head"><div><h2 id="wtt-workload-heading">Team workload</h2><p>Every verified team member</p></div></div>
            {workload.length ? <ul>{workload.map((member) => <li key={member.id}><span className="wtt-avatar" aria-hidden="true">{member.name?.trim().charAt(0).toUpperCase() || '?'}</span><span className="wtt-member-name">{member.name}</span><span className="wtt-workload-count"><strong>{member.open}</strong> open <span>· {member.total} total</span></span></li>)}</ul> : <p className="wtt-muted">No team members are available yet.</p>}
          </section>
        </aside>
      </div>
    </>}
  </main>;
}
