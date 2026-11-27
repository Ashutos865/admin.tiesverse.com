import { useState, useEffect, useCallback } from 'react';
import RichText from '../../components/RichText';
import { NavLink } from 'react-router-dom';
import { MessageCircle } from 'lucide-react';
import {
    getAttendanceList, checkIn, checkOut,
    getLeaveList, createLeaveRequest,
    getOffboardingList, createOffboardingRequest, getOffboardingDetail, updateOffboardingRequest,
    getTasks, updateTask,
    getTaskSteps, createTaskStep, updateTaskStep,
    getAssets,
    getMyNotificationPrefs, updateMyNotificationPrefs,
} from '../../apiClient';
import { useMe } from '../../context/MeContext';
import WorkSessionsPanel from './WorkSessionsPanel.jsx';
// import LeaderboardWidget from './LeaderboardWidget.jsx'; // hidden from users (kept for later)

const TABS = [
    { key: 'attendance', label: 'Attendance', path: '/me/attendance' },
    { key: 'leave', label: 'Leave', path: '/me/leave' },
    { key: 'offboarding', label: 'Offboarding', path: '/me/offboarding' },
    { key: 'tasks', label: 'Tasks', path: '/me/tasks' },
    { key: 'assets', label: 'Assets', path: '/me/assets' },
    { key: 'profile', label: 'Profile', path: '/me/profile' },
];

const LEAVE_TYPES = ['sick', 'casual', 'personal', 'unpaid', 'other'];
const TASK_STATUSES = ['todo', 'in_progress', 'review', 'done'];

/* The content board's production stages, in board order.
 *
 * A task has five blunt states, and a piece of content moves through six —
 * 'in progress' cannot tell Writing from Editing from Designing. So somebody
 * doing content work had to leave the tracker and open the calendar to say
 * where the piece actually was. These appear only on a task that came from the
 * calendar; every other task is untouched. */
const CONTENT_STAGES = [
    ['writing', 'Writing'], ['editing', 'Editing'], ['designing', 'Designing'],
    ['published', 'Published'], ['rejected', 'Rejected'], ['reassigned', 'Reassigned'],
];

const todayISO = () => {
    const t = new Date();
    return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
};
const fmtDate = (d) => d ? new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—';
const fmtTime = (d) => d ? new Date(d).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—';

const APPROVAL_BADGE = {
    pending: { bg: 'var(--secondary-container)', color: 'var(--on-secondary-container)', label: 'Pending' },
    approved: { bg: '#d1fae5', color: '#065f46', label: 'Approved' },
    rejected: { bg: '#fee2e2', color: '#991b1b', label: 'Rejected' },
};
const LEAVE_STATUS = {
    pending: { bg: 'var(--secondary-container)', color: 'var(--on-secondary-container)' },
    approved: { bg: '#d1fae5', color: '#065f46' },
    rejected: { bg: '#fee2e2', color: '#991b1b' },
    cancelled: { bg: '#f3f4f6', color: '#6b7280' },
};

export default function MyWork({ tab = 'attendance' }) {
    const { member, memberId, isMember, loading: meLoading } = useMe();
    const [toast, setToast] = useState(null);
    const showToast = (msg, err = false) => { setToast({ msg, err }); setTimeout(() => setToast(null), 3000); };

    if (meLoading) return <div style={wrap}><p style={{ color: 'var(--text-muted)' }}>Loading…</p></div>;
    if (!isMember) return (
        <div style={wrap}>
            <h1 style={h1}>My Work</h1>
            <p style={{ color: 'var(--text-muted)', marginTop: 8 }}>
                Your account isn't linked to a member profile, so there's nothing here.
                This area is for members to manage their own attendance, leave, tasks, and assets.
            </p>
        </div>
    );

    return (
        <div style={wrap}>
            {toast && (
                <div style={{
                    position: 'fixed', top: 20, right: 20, zIndex: 9999,
                    background: toast.err ? '#ef4444' : 'var(--primary)', color: '#fff',
                    borderRadius: 10, padding: '10px 18px', fontSize: 13, boxShadow: '0 4px 16px rgba(0,0,0,.2)',
                }}>{toast.msg}</div>
            )}

            <div style={{ marginBottom: 18 }}>
                <h1 style={h1}>My Work</h1>
                <p style={{ color: 'var(--text-muted)', fontSize: 13, marginTop: 4 }}>
                    {member?.candidate_name} · {(member?.portal_role || 'member').replace('_', ' ')}
                    {member?.assigned_departments?.length ? ` · ${member.assigned_departments.join(', ')}` : ''}
                </p>
            </div>

            {/* Tab bar */}
            <div style={{ display: 'flex', gap: 4, marginBottom: 22, borderBottom: '1px solid var(--outline-variant)', flexWrap: 'wrap' }}>
                {TABS.map(t => (
                    <NavLink key={t.key} to={t.path} style={({ isActive }) => ({
                        padding: '9px 16px', fontSize: 13, fontWeight: 600, textDecoration: 'none',
                        color: isActive ? 'var(--primary)' : 'var(--text-muted)',
                        borderBottom: isActive ? '2px solid var(--primary)' : '2px solid transparent',
                        marginBottom: -1,
                    })}>{t.label}</NavLink>
                ))}
            </div>

            {tab === 'attendance' && (
                <>
                    <WorkSessionsPanel memberId={memberId} showToast={showToast} />
                    <div style={{ height: 20 }} />
                    {/* "Hours this week" leaderboard hidden from users (kept for later). */}
                    {/* <LeaderboardWidget /> */}
                    {/* <div style={{ height: 20 }} /> */}
                    <AttendancePanel memberId={memberId} showToast={showToast} />
                </>
            )}
            {tab === 'leave' && <LeavePanel showToast={showToast} />}
            {tab === 'offboarding' && <OffboardingPanel showToast={showToast} />}
            {tab === 'tasks' && <TasksPanel showToast={showToast} />}
            {tab === 'assets' && <AssetsPanel />}
            {tab === 'profile' && <ProfilePanel member={member} />}
        </div>
    );
}

// ── Attendance ──
function AttendancePanel({ memberId, showToast }) {
    const [records, setRecords] = useState([]);
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [showCheckout, setShowCheckout] = useState(false);
    const [report, setReport] = useState('');

    const load = useCallback(async () => {
        setLoading(true);
        const recs = await getAttendanceList({ member: memberId });
        setRecords(Array.isArray(recs) ? recs : []);
        setLoading(false);
    }, [memberId]);
    useEffect(() => { load(); }, [load]);

    const today = records.find(r => r.date === todayISO());

    const doCheckIn = async () => {
        setSaving(true);
        const res = await checkIn(memberId);
        setSaving(false);
        if (res?.error) return showToast(res.error, true);
        showToast('Checked in'); load();
    };
    const doCheckOut = async () => {
        if (!report.trim()) return showToast('Please write what you did today', true);
        setSaving(true);
        const res = await checkOut(memberId, { work_report: report });
        setSaving(false);
        if (res?.error) return showToast(res.error, true);
        showToast('Checked out'); setShowCheckout(false); setReport(''); load();
    };

    return (
        <div>
            {/* Today card */}
            <div style={{ ...card, marginBottom: 20 }}>
                <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '.05em', marginBottom: 10 }}>
                    Today · {fmtDate(todayISO())}
                </div>
                {!today || !today.check_in ? (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
                        <span style={{ color: 'var(--text-muted)', fontSize: 14 }}>Not checked in yet.</span>
                        <button onClick={doCheckIn} disabled={saving} style={primaryBtn}>Check In</button>
                    </div>
                ) : !today.check_out ? (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
                        <span style={{ fontSize: 14, color: 'var(--text-main)' }}>Checked in at <strong>{fmtTime(today.check_in)}</strong></span>
                        <button onClick={() => { setShowCheckout(true); setReport(''); }} style={{ ...primaryBtn, background: '#f59e0b' }}>Check Out & Submit Report</button>
                    </div>
                ) : (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
                        <span style={{ fontSize: 14, color: 'var(--text-main)' }}>
                            {fmtTime(today.check_in)} → {fmtTime(today.check_out)}
                        </span>
                        <StatusBadge badge={APPROVAL_BADGE[today.approval_status] || APPROVAL_BADGE.pending} />
                        <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>Report submitted ✓</span>
                    </div>
                )}
            </div>

            {/* History */}
            <SectionTitle>My attendance history</SectionTitle>
            {loading ? <Muted>Loading…</Muted> : records.length === 0 ? <Muted>No records yet.</Muted> : (
                <TableWrap>
                    <thead><tr>{['Date', 'In', 'Out', 'Status', 'Approval', 'Report'].map(h => <Th key={h}>{h}</Th>)}</tr></thead>
                    <tbody>
                        {records.map(r => (
                            <tr key={r.id} style={rowBorder}>
                                <Td>{r.date}</Td>
                                <Td>{fmtTime(r.check_in)}</Td>
                                <Td>{fmtTime(r.check_out)}</Td>
                                <Td style={{ textTransform: 'capitalize' }}>{r.status}</Td>
                                <Td><StatusBadge badge={APPROVAL_BADGE[r.approval_status] || APPROVAL_BADGE.pending} /></Td>
                                <Td title={r.work_report} style={{ maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.work_report || '—'}</Td>
                            </tr>
                        ))}
                    </tbody>
                </TableWrap>
            )}

            {showCheckout && (
                <Modal title="Check Out — Daily Report" onClose={() => setShowCheckout(false)}>
                    <label style={label}>What did you work on today? *</label>
                    <textarea value={report} onChange={e => setReport(e.target.value)} rows={5}
                        placeholder="Summary of today's work…" style={{ ...input, resize: 'vertical' }} />
                    <ModalActions>
                        <button onClick={() => setShowCheckout(false)} style={ghostBtn}>Cancel</button>
                        <button onClick={doCheckOut} disabled={saving} style={primaryBtn}>{saving ? 'Saving…' : 'Submit & Check Out'}</button>
                    </ModalActions>
                </Modal>
            )}
        </div>
    );
}

// ── Leave ──
function LeavePanel({ showToast }) {
    const [records, setRecords] = useState([]);
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [showForm, setShowForm] = useState(false);
    const [form, setForm] = useState({ leave_type: 'casual', from_date: '', to_date: '', reason: '' });

    const load = useCallback(async () => {
        setLoading(true);
        const recs = await getLeaveList();
        setRecords(Array.isArray(recs) ? recs : []);
        setLoading(false);
    }, []);
    useEffect(() => { load(); }, [load]);

    const submit = async () => {
        if (!form.from_date || !form.to_date) return showToast('Pick both dates', true);
        if (form.to_date < form.from_date) return showToast('"To" cannot be before "From"', true);
        setSaving(true);
        const res = await createLeaveRequest(form);   // backend forces member = me
        setSaving(false);
        if (res?.id) { showToast('Leave request submitted'); setShowForm(false); setForm({ leave_type: 'casual', from_date: '', to_date: '', reason: '' }); load(); }
        else showToast(res?.error || 'Failed', true);
    };

    return (
        <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
                <SectionTitle>My leave requests</SectionTitle>
                <button onClick={() => setShowForm(true)} style={primaryBtn}>+ Request Leave</button>
            </div>
            <p style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 14 }}>All leave is unpaid. Requests are reviewed and approved by HR.</p>
            {loading ? <Muted>Loading…</Muted> : records.length === 0 ? <Muted>No requests yet.</Muted> : (
                <TableWrap>
                    <thead><tr>{['Type', 'From', 'To', 'Days', 'Reason', 'Status', 'Reviewed by'].map(h => <Th key={h}>{h}</Th>)}</tr></thead>
                    <tbody>
                        {records.map(r => {
                            const st = LEAVE_STATUS[r.status] || LEAVE_STATUS.pending;
                            return (
                                <tr key={r.id} style={rowBorder}>
                                    <Td style={{ textTransform: 'capitalize' }}>{r.leave_type}</Td>
                                    <Td>{fmtDate(r.from_date)}</Td>
                                    <Td>{fmtDate(r.to_date)}</Td>
                                    <Td>{r.duration_days}</Td>
                                    <Td title={r.reason} style={{ maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.reason || '—'}</Td>
                                    <Td><span style={{ padding: '2px 8px', borderRadius: 20, fontSize: 11, fontWeight: 600, background: st.bg, color: st.color }}>{r.status}</span></Td>
                                    <Td>{r.reviewed_by_name || '—'}</Td>
                                </tr>
                            );
                        })}
                    </tbody>
                </TableWrap>
            )}

            {showForm && (
                <Modal title="Request Leave" onClose={() => setShowForm(false)}>
                    <div style={{ display: 'grid', gap: 12 }}>
                        <div>
                            <label style={label}>Type</label>
                            <select value={form.leave_type} onChange={e => setForm(f => ({ ...f, leave_type: e.target.value }))} style={{ ...input, width: '100%' }}>
                                {LEAVE_TYPES.map(t => <option key={t} value={t}>{t.charAt(0).toUpperCase() + t.slice(1)}</option>)}
                            </select>
                        </div>
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                            <div><label style={label}>From *</label><input type="date" value={form.from_date} onChange={e => setForm(f => ({ ...f, from_date: e.target.value }))} style={{ ...input, width: '100%' }} /></div>
                            <div><label style={label}>To *</label><input type="date" value={form.to_date} onChange={e => setForm(f => ({ ...f, to_date: e.target.value }))} style={{ ...input, width: '100%' }} /></div>
                        </div>
                        <div><label style={label}>Reason</label><textarea value={form.reason} onChange={e => setForm(f => ({ ...f, reason: e.target.value }))} rows={3} style={{ ...input, width: '100%', resize: 'vertical' }} /></div>
                    </div>
                    <ModalActions>
                        <button onClick={() => setShowForm(false)} style={ghostBtn}>Cancel</button>
                        <button onClick={submit} disabled={saving} style={primaryBtn}>{saving ? 'Saving…' : 'Submit'}</button>
                    </ModalActions>
                </Modal>
            )}
        </div>
    );
}

// ── Offboarding ──
const OFFBOARD_TYPES = [
    ['resignation', 'Resignation'],
    ['end_of_internship', 'End of internship'],
    ['other', 'Other'],
];
const OFF_STATUS = {
    pending: { bg: 'var(--secondary-container)', color: 'var(--on-secondary-container)' },
    approved: { bg: '#fef3c7', color: '#92400e' },
    rejected: { bg: '#fee2e2', color: '#991b1b' },
    cancelled: { bg: '#f3f4f6', color: '#6b7280' },
    completed: { bg: '#e0e7ff', color: '#3730a3' },
};

function OffboardingPanel({ showToast }) {
    const [records, setRecords] = useState([]);
    const [detail, setDetail] = useState(null);
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [showForm, setShowForm] = useState(false);
    const [reasonRecord, setReasonRecord] = useState(null);
    const [editingId, setEditingId] = useState(null);
    const [form, setForm] = useState({ offboard_type: 'resignation', reason: '', desired_last_day: '' });

    const load = useCallback(async () => {
        setLoading(true);
        const recs = await getOffboardingList();
        const list = Array.isArray(recs) ? recs : [];
        setRecords(list);
        const active = list.find(r => r.status === 'approved') || null;
        if (active) {
            const d = await getOffboardingDetail(active.id);
            setDetail(d && !d.error ? d : null);
        } else setDetail(null);
        setLoading(false);
    }, []);
    useEffect(() => { load(); }, [load]);

    const hasActive = records.some(r => r.status === 'pending' || r.status === 'approved');
    const openEdit = (record) => {
        setEditingId(record.id);
        setForm({ offboard_type: record.offboard_type || 'resignation', reason: record.reason || '', desired_last_day: record.desired_last_day || '' });
        setShowForm(true);
    };
    const closeForm = () => { setShowForm(false); setEditingId(null); };

    const submit = async () => {
        if (!form.reason.trim()) {
            showToast('Please provide a reason for leaving.', true);
            return;
        }
        setSaving(true);
        const payload = { offboard_type: form.offboard_type, reason: form.reason.trim() };
        if (editingId) payload.desired_last_day = form.desired_last_day || null;
        else if (form.desired_last_day) payload.desired_last_day = form.desired_last_day;
        const res = editingId
            ? await updateOffboardingRequest(editingId, payload)
            : await createOffboardingRequest(payload);   // backend forces member = me on creation
        setSaving(false);
        if (res?.id) {
            showToast(editingId ? 'Offboarding request updated' : 'Offboarding request submitted');
            closeForm();
            setForm({ offboard_type: 'resignation', reason: '', desired_last_day: '' });
            load();
        } else showToast(res?.reason?.[0] || res?.error || 'Failed', true);
    };

    return (
        <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
                <SectionTitle>Offboarding</SectionTitle>
                <button onClick={() => { setEditingId(null); setForm({ offboard_type: 'resignation', reason: '', desired_last_day: '' }); setShowForm(true); }} disabled={hasActive}
                    style={{ ...primaryBtn, opacity: hasActive ? 0.5 : 1, cursor: hasActive ? 'not-allowed' : 'pointer' }}>
                    + Request offboarding
                </button>
            </div>
            <p style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 14 }}>
                Requesting offboarding notifies HR (and your team lead). HR sets your notice period; your portal access
                ends after your last working day. Your records stay with the organisation.
            </p>

            {detail && (
                <div style={{ border: '1px solid var(--outline-variant)', borderRadius: 12, padding: 16, marginBottom: 18, background: 'var(--surface-container-low, #f8f8fb)' }}>
                    <div style={{ fontWeight: 700, marginBottom: 6 }}>You’re serving notice</div>
                    <div style={{ fontSize: 13, color: 'var(--text-muted)', marginBottom: 14 }}>
                        Last working day: <strong style={{ color: 'var(--text-main)' }}>{fmtDate(detail.last_working_day)}</strong>
                        {detail.notice_period_days != null ? ` · ${detail.notice_period_days}-day notice` : ''}
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                        <div>
                            <div style={checklistHead}>Assets to return ({(detail.assets_to_return || []).length})</div>
                            {(detail.assets_to_return || []).length === 0 ? <Muted>Nothing assigned.</Muted>
                                : (detail.assets_to_return || []).map(a => (
                                    <div key={a.id} style={{ fontSize: 13, padding: '4px 0' }}>• {a.name}{a.serial_number ? ` (${a.serial_number})` : ''}</div>
                                ))}
                        </div>
                        <div>
                            <div style={checklistHead}>Tasks to hand over ({(detail.tasks_to_handover || []).length})</div>
                            {(detail.tasks_to_handover || []).length === 0 ? <Muted>No open tasks.</Muted>
                                : (detail.tasks_to_handover || []).map(t => (
                                    <div key={t.id} style={{ fontSize: 13, padding: '4px 0' }}>• {t.title} <span style={{ color: 'var(--text-muted)' }}>({(t.status || '').replace('_', ' ')})</span></div>
                                ))}
                        </div>
                    </div>
                </div>
            )}

            {loading ? <Muted>Loading…</Muted> : records.length === 0 ? <Muted>No offboarding requests.</Muted> : (
                <TableWrap>
                    <thead><tr>{['Type', 'Reason', 'Requested day', 'Status', 'Last working day', 'Reviewed by', ''].map(h => <Th key={h}>{h}</Th>)}</tr></thead>
                    <tbody>
                        {records.map(r => {
                            const st = OFF_STATUS[r.status] || OFF_STATUS.pending;
                            return (
                                <tr key={r.id} style={rowBorder}>
                                    <Td style={{ textTransform: 'capitalize' }}>{(r.offboard_type || '').replace(/_/g, ' ')}</Td>
                                    <Td style={{ maxWidth: 220 }}>
                                        {r.reason ? <button type="button" onClick={() => setReasonRecord(r)}
                                            style={{ ...ghostBtn, maxWidth: '100%', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', textAlign: 'left' }}
                                            aria-label="Read your full reason for leaving">{r.reason}</button> : 'No reason recorded'}
                                    </Td>
                                    <Td>{fmtDate(r.desired_last_day)}</Td>
                                    <Td><span style={{ padding: '2px 8px', borderRadius: 20, fontSize: 11, fontWeight: 600, background: st.bg, color: st.color }}>{r.status}</span></Td>
                                    <Td>{fmtDate(r.last_working_day)}</Td>
                                    <Td>{r.reviewed_by_name || '—'}</Td>
                                    <Td>{r.status === 'pending' && <button type="button" onClick={() => openEdit(r)} style={ghostBtn}>Edit request</button>}</Td>
                                </tr>
                            );
                        })}
                    </tbody>
                </TableWrap>
            )}

            {showForm && (
                <Modal title={editingId ? 'Edit offboarding request' : 'Request offboarding'} onClose={closeForm}>
                    <div style={{ display: 'grid', gap: 12 }}>
                        <div>
                            <label style={label}>Type</label>
                            <select value={form.offboard_type} onChange={e => setForm(f => ({ ...f, offboard_type: e.target.value }))} style={{ ...input, width: '100%' }}>
                                {OFFBOARD_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                            </select>
                        </div>
                        <div><label style={label}>Desired last working day (optional)</label><input type="date" value={form.desired_last_day} onChange={e => setForm(f => ({ ...f, desired_last_day: e.target.value }))} style={{ ...input, width: '100%' }} /></div>
                        <div><label style={label}>Reason (required)</label><textarea value={form.reason} onChange={e => setForm(f => ({ ...f, reason: e.target.value }))} rows={3} required placeholder="Let HR know why you're moving on." style={{ ...input, width: '100%', resize: 'vertical' }} /></div>
                    </div>
                    <ModalActions>
                        <button onClick={closeForm} style={ghostBtn}>Cancel</button>
                        <button onClick={submit} disabled={saving || !form.reason.trim()} style={primaryBtn}>{saving ? 'Saving…' : editingId ? 'Save changes' : 'Submit request'}</button>
                    </ModalActions>
                </Modal>
            )}
            {reasonRecord && <Modal title="Your reason for leaving" onClose={() => setReasonRecord(null)}>
                <div style={{ color: 'var(--text-main)', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', maxHeight: '50vh', overflowY: 'auto', lineHeight: 1.6 }}>
                    {reasonRecord.reason}
                </div>
                <ModalActions><button onClick={() => setReasonRecord(null)} style={ghostBtn}>Close</button></ModalActions>
            </Modal>}
        </div>
    );
}

const checklistHead = { fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.05em', color: 'var(--text-muted)', marginBottom: 8 };

// ── Tasks ──
function TasksPanel({ showToast }) {
    const { memberId } = useMe();
    // 'mine'   — work given to me
    // 'given'  — work I gave to somebody else, and how far they have got
    //
    // The second view is the point of this screen for a lead or an editor: the
    // API has always been able to answer "what did I hand out", but nothing
    // ever asked it, so there was no way to see somebody's progress without
    // going and asking them.
    const [view, setView] = useState('mine');
    const [tasks, setTasks] = useState([]);
    const [given, setGiven] = useState([]);
    const [loading, setLoading] = useState(true);

    const load = useCallback(async () => {
        setLoading(true);
        const mine = await getTasks();
        setTasks(Array.isArray(mine) ? mine : []);
        if (memberId) {
            const out = await getTasks({ assigned_by: memberId });
            setGiven(Array.isArray(out) ? out : []);
        } else {
            setGiven([]);
        }
        setLoading(false);
    }, [memberId]);
    useEffect(() => { load(); }, [load]);

    const setStatus = async (id, status) => {
        const res = await updateTask(id, { status });
        if (res?.id) { showToast('Task updated'); load(); }
        else showToast(res?.error || 'Failed', true);
    };

    // Moving the piece itself, from the task. The task's own state follows on
    // the server, so the card is reloaded rather than patched in place.
    const setContentStage = async (id, content_status) => {
        const res = await updateTask(id, { content_status });
        if (res?.id) {
            const label = (CONTENT_STAGES.find(([v]) => v === content_status) || [])[1];
            showToast(`Content moved to ${label || content_status}`);
            load();
        } else showToast(res?.error || 'Failed', true);
    };

    const rows = view === 'mine' ? tasks : given;
    const tab = (key, text, n) => (
        <button
            onClick={() => setView(key)}
            style={{
                padding: '6px 12px', borderRadius: 7, cursor: 'pointer', fontSize: 12.5, fontWeight: 700,
                border: 'none',
                background: view === key ? 'var(--surface-container-lowest)' : 'transparent',
                color: view === key ? 'var(--text-main)' : 'var(--text-muted)',
            }}>
            {text}{n > 0 ? ` · ${n}` : ''}
        </button>
    );

    return (
        <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                <SectionTitle>Tasks</SectionTitle>
                <div style={{ flex: 1 }} />
                <div style={{ display: 'flex', gap: 3, background: 'var(--surface-container-low)', padding: 3, borderRadius: 9 }}>
                    {tab('mine', 'Assigned to me', tasks.length)}
                    {tab('given', 'I assigned', given.length)}
                </div>
            </div>

            {loading ? <Muted>Loading…</Muted> : rows.length === 0 ? (
                <Muted>
                    {view === 'mine'
                        ? 'No tasks assigned to you.'
                        : 'You have not assigned any tasks yet. Anything you give somebody will appear here with their progress.'}
                </Muted>
            ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 8 }}>
                    {rows.map(t => (
                        <TaskCard
                            key={t.id} t={t}
                            onStatus={setStatus} onStage={setContentStage} onSaved={load} showToast={showToast}
                            // On work I handed out I am a reader: their update and
                            // progress are shown, but editing them is theirs to do.
                            readOnly={view === 'given'}
                        />
                    ))}
                </div>
            )}
        </div>
    );
}

/* One task, with somewhere to say what was done.
 *
 * The card used to carry a status dropdown and nothing else, so a person who
 * had done the work had no way to hand over the draft they produced or say how
 * far along they were — a lead asking "where is this?" got one word back.
 *
 * Nothing new had to be stored for this: the task already carried a note, a
 * progress percent and a checklist, and the API already let the assignee write
 * them. Only the screen was missing.
 */
function TaskCard({ t, onStatus, onStage, onSaved, showToast, readOnly = false }) {
    const [open, setOpen] = useState(false);
    const [note, setNote] = useState(t.completion_note || '');
    const [pct, setPct] = useState(Number(t.progress) || 0);
    const [saving, setSaving] = useState(false);
    const [steps, setSteps] = useState([]);
    const [stepText, setStepText] = useState('');

    // The note and percent belong to the task, so a reload or a change made
    // elsewhere is picked up rather than silently overwritten by stale state.
    useEffect(() => {
        setNote(t.completion_note || '');
        setPct(Number(t.progress) || 0);
    }, [t.completion_note, t.progress]);

    // Steps are only fetched when the panel is opened: most cards are never
    // expanded, and a list of tasks should not make one request per card.
    useEffect(() => {
        if (!open) return;
        let alive = true;
        getTaskSteps(t.id)
            .then(rows => { if (alive) setSteps(Array.isArray(rows) ? rows : []); })
            .catch(() => { if (alive) setSteps([]); });
        return () => { alive = false; };
    }, [open, t.id]);

    const dirty = note !== (t.completion_note || '') || pct !== (Number(t.progress) || 0);

    const save = async () => {
        setSaving(true);
        const res = await updateTask(t.id, { completion_note: note, progress: pct });
        setSaving(false);
        if (res?.id) { showToast('Update saved'); onSaved(); }
        else showToast(res?.error || 'Could not save', true);
    };

    const addStep = async () => {
        const text = stepText.trim();
        if (!text) return;
        const res = await createTaskStep({ task: t.id, text });
        if (res?.id) {
            setSteps(s => [...s, res]);
            setStepText('');
        } else showToast(res?.error || 'Could not add that step', true);
    };

    const toggleStep = async (step) => {
        // Moved at once, then put back if the server disagrees: ticking a box
        // should feel immediate.
        setSteps(s => s.map(x => (x.id === step.id ? { ...x, is_done: !x.is_done } : x)));
        const res = await updateTaskStep(step.id, { is_done: !step.is_done });
        if (!res?.id) {
            setSteps(s => s.map(x => (x.id === step.id ? { ...x, is_done: step.is_done } : x)));
            showToast(res?.error || 'Could not update that step', true);
        }
    };

    const done = steps.filter(s => s.is_done).length;

    return (
        <div style={card}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'flex-start' }}>
                <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600, color: 'var(--text-main)', fontSize: 14 }}>{t.title}</div>
                    {t.description && (
                        <RichText text={t.description}
                            style={{ fontSize: 12.5, color: 'var(--text-muted)', marginTop: 4, lineHeight: 1.55 }} />
                    )}
                    <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 6 }}>
                        Priority: <span style={{ textTransform: 'capitalize' }}>{t.priority}</span>
                        {t.due_date ? ` · Due ${fmtDate(t.due_date)}` : ''}
                        {readOnly
                            ? (t.assigned_to_name ? ` · With ${t.assigned_to_name}` : ' · Unassigned')
                            : (t.assigned_by_name ? ` · From ${t.assigned_by_name}` : '')}
                    </div>
                </div>
                {readOnly ? (
                    <span style={{
                        flexShrink: 0, fontSize: 11.5, fontWeight: 700, padding: '4px 10px',
                        borderRadius: 20, textTransform: 'capitalize',
                        background: 'var(--surface-container-high)', color: 'var(--text-muted)',
                    }}>
                        {String(t.status || '').replace('_', ' ')}
                    </span>
                ) : (
                    <select value={t.status} onChange={e => onStatus(t.id, e.target.value)} style={{ ...input, flexShrink: 0 }}>
                        {TASK_STATUSES.map(s => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}
                    </select>
                )}
            </div>

            {/* Content work moves the piece, not just the task.
                Only on a task that came from the calendar — `content_item` is
                null on every other task, so this row never appears there. */}
            {t.content_item && (
                <div style={{
                    display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap',
                    marginTop: 10, paddingTop: 10, borderTop: '1px dashed var(--outline-variant)',
                }}>
                    <span style={{ fontSize: 11, fontWeight: 700, letterSpacing: '.06em',
                                   textTransform: 'uppercase', color: 'var(--text-muted)' }}>
                        Content stage
                    </span>
                    {readOnly ? (
                        <span style={{
                            fontSize: 11.5, fontWeight: 700, padding: '4px 10px', borderRadius: 20,
                            textTransform: 'capitalize',
                            background: 'var(--surface-container-high)', color: 'var(--text-muted)',
                        }}>{t.content_item.status}</span>
                    ) : (
                        <select
                            value={t.content_item.status}
                            onChange={e => onStage(t.id, e.target.value)}
                            style={{ ...input, flexShrink: 0, minWidth: 130 }}
                        >
                            {CONTENT_STAGES.map(([v, label]) => (
                                <option key={v} value={v}>{label}</option>
                            ))}
                        </select>
                    )}
                    {/* The draft, one click away rather than hunted for on the board. */}
                    {t.content_item.doc_url && (
                        <a href={t.content_item.doc_url} target="_blank" rel="noreferrer"
                           style={{ fontSize: 12, fontWeight: 600, color: 'var(--primary)', textDecoration: 'none' }}>
                            Open draft ↗
                        </a>
                    )}
                    <NavLink to={`/content/calendar?item=${t.content_item.id}`}
                             style={{ fontSize: 12, fontWeight: 600, color: 'var(--primary)', textDecoration: 'none' }}>
                        On the calendar →
                    </NavLink>
                </div>
            )}

            {t.webinar_team_task && (
                <NavLink to={`/webinar/tasks?task=${t.webinar_team_task}`}
                         style={{ display: 'inline-block', marginTop: 10, fontSize: 12,
                                  fontWeight: 600, color: 'var(--primary)', textDecoration: 'none' }}>
                    View in Webinar Task Tracker →
                </NavLink>
            )}

            {/* How far along, always visible: a lead reading the list should not
                have to open anything to see it. */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 10 }}>
                <div style={{ flex: 1, height: 6, borderRadius: 99, background: 'var(--surface-container-high)', overflow: 'hidden' }}>
                    <div style={{
                        width: `${Math.max(0, Math.min(100, Number(t.progress) || 0))}%`,
                        height: '100%', borderRadius: 99,
                        background: (Number(t.progress) || 0) >= 100 ? '#0f7b4f' : 'var(--primary)',
                        transition: 'width .25s ease',
                    }} />
                </div>
                <span style={{ fontSize: 11.5, fontWeight: 700, color: 'var(--text-muted)', minWidth: 34, textAlign: 'right' }}>
                    {Number(t.progress) || 0}%
                </span>
                {!readOnly && (
                    <button
                        onClick={() => setOpen(o => !o)}
                        style={{
                            background: 'none', border: 'none', cursor: 'pointer', padding: '2px 4px',
                            fontSize: 12, fontWeight: 700, color: 'var(--primary)',
                        }}>
                        {open ? 'Close' : (t.completion_note ? 'Update' : 'Add an update')}
                    </button>
                )}
            </div>

            {/* What was done, once somebody has written it — visible to whoever
                reads the card, not hidden behind the editor. */}
            {readOnly && !t.completion_note && (
                <div style={{ marginTop: 8, fontSize: 12, color: 'var(--text-muted)', fontStyle: 'italic' }}>
                    No update from {t.assigned_to_name || 'them'} yet.
                </div>
            )}

            {!open && t.completion_note && (
                <div style={{
                    marginTop: 8, padding: '8px 10px', borderRadius: 8,
                    background: 'var(--surface-container-low)',
                    border: '1px solid var(--outline-variant)',
                }}>
                    <RichText text={t.completion_note}
                        style={{ fontSize: 12.5, color: 'var(--text-main)', lineHeight: 1.55 }} />
                </div>
            )}

            {open && !readOnly && (
                <div style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid var(--outline-variant)' }}>
                    <label style={{ ...label, marginBottom: 5 }}>What you did</label>
                    <textarea
                        rows={4}
                        value={note}
                        onChange={e => setNote(e.target.value)}
                        placeholder={'What you finished, what is left, anything the lead should know.\nPaste a link to the draft and it becomes clickable.'}
                        style={{ ...input, width: '100%', boxSizing: 'border-box', resize: 'vertical', lineHeight: 1.5 }}
                    />

                    <label style={{ ...label, margin: '12px 0 5px' }}>Progress · {pct}%</label>
                    <input
                        type="range" min={0} max={100} step={5}
                        value={pct}
                        onChange={e => setPct(Number(e.target.value))}
                        style={{ width: '100%', accentColor: 'var(--primary)' }}
                    />

                    {/* The checklist, if this task has one. */}
                    <div style={{ marginTop: 12 }}>
                        <label style={{ ...label, marginBottom: 5 }}>
                            Steps{steps.length ? ` · ${done} of ${steps.length} done` : ''}
                        </label>
                        {steps.map(s => (
                            <label key={s.id} style={{
                                display: 'flex', alignItems: 'flex-start', gap: 8, marginBottom: 5,
                                fontSize: 12.5, cursor: 'pointer', color: 'var(--text-main)',
                            }}>
                                <input type="checkbox" checked={!!s.is_done}
                                    onChange={() => toggleStep(s)}
                                    style={{ marginTop: 2, accentColor: 'var(--primary)' }} />
                                <span style={{ textDecoration: s.is_done ? 'line-through' : 'none', opacity: s.is_done ? 0.65 : 1 }}>
                                    {s.text}
                                </span>
                            </label>
                        ))}
                        <div style={{ display: 'flex', gap: 6, marginTop: 6 }}>
                            <input
                                value={stepText}
                                onChange={e => setStepText(e.target.value)}
                                onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addStep(); } }}
                                placeholder="Add a step…"
                                style={{ ...input, flex: 1 }}
                            />
                            <button onClick={addStep} disabled={!stepText.trim()}
                                style={{ ...input, cursor: 'pointer', fontWeight: 700, flexShrink: 0, width: 'auto', padding: '0 14px' }}>
                                Add
                            </button>
                        </div>
                    </div>

                    <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 12 }}>
                        <button onClick={() => { setNote(t.completion_note || ''); setPct(Number(t.progress) || 0); setOpen(false); }}
                            style={{ ...input, cursor: 'pointer', width: 'auto', padding: '0 14px' }}>
                            Cancel
                        </button>
                        <button onClick={save} disabled={saving || !dirty}
                            style={{
                                ...input, width: 'auto', padding: '0 16px', cursor: (saving || !dirty) ? 'default' : 'pointer',
                                background: 'var(--primary)', color: '#fff', border: 'none', fontWeight: 700,
                                opacity: (saving || !dirty) ? 0.55 : 1,
                            }}>
                            {saving ? 'Saving…' : 'Save update'}
                        </button>
                    </div>
                </div>
            )}
        </div>
    );
}


// ── Assets ──
function AssetsPanel() {
    const [assets, setAssets] = useState([]);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        (async () => { const a = await getAssets(); setAssets(Array.isArray(a) ? a : []); setLoading(false); })();
    }, []);
    return (
        <div>
            <SectionTitle>Assets assigned to me</SectionTitle>
            {loading ? <Muted>Loading…</Muted> : assets.length === 0 ? <Muted>No assets assigned to you.</Muted> : (
                <TableWrap>
                    <thead><tr>{['Asset', 'Category', 'Serial', 'Condition', 'Assigned'].map(h => <Th key={h}>{h}</Th>)}</tr></thead>
                    <tbody>
                        {assets.map(a => (
                            <tr key={a.id} style={rowBorder}>
                                <Td style={{ fontWeight: 500, color: 'var(--text-main)' }}>{a.name}</Td>
                                <Td style={{ textTransform: 'capitalize' }}>{a.category}</Td>
                                <Td>{a.serial_number || '—'}</Td>
                                <Td style={{ textTransform: 'capitalize' }}>{a.condition}</Td>
                                <Td>{fmtDate(a.assigned_at)}</Td>
                            </tr>
                        ))}
                    </tbody>
                </TableWrap>
            )}
        </div>
    );
}

// ── Profile ──
function ProfilePanel({ member }) {
    const rows = [
        ['Name', member?.candidate_name],
        ['Email', member?.candidate_email],
        ['Role', (member?.portal_role || '').replace('_', ' ')],
        ['Employment', member?.employment_type],
        ['Departments', (member?.assigned_departments || []).join(', ')],
        ['Joining date', member?.joining_date ? fmtDate(member.joining_date) : ''],
        ['Login', member?.account_username],
    ];
    return (
        <div>
            <SectionTitle>My profile</SectionTitle>
            <div style={{ ...card, maxWidth: 520, marginTop: 8 }}>
                {rows.map(([k, v]) => (
                    <div key={k} style={{ display: 'flex', padding: '9px 0', borderBottom: '1px solid var(--outline-variant)' }}>
                        <div style={{ width: 140, fontSize: 12.5, color: 'var(--text-muted)' }}>{k}</div>
                        <div style={{ fontSize: 13.5, color: 'var(--text-main)', fontWeight: 500 }}>{v || '—'}</div>
                    </div>
                ))}
            </div>
            <p style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 12 }}>
                Need a change to your details? Contact HR.
            </p>
            <NotificationPrefs />
        </div>
    );
}

/* WhatsApp notifications — the member's own number and consent.

   Deliberately self-service: being messaged about work is the member's choice,
   not something HR switches on for them. Without both a number and the tick,
   nothing is ever sent. */
function NotificationPrefs() {
    const [prefs, setPrefs] = useState(null);
    const [number, setNumber] = useState('');
    const [busy, setBusy] = useState(false);
    const [msg, setMsg] = useState(null);

    useEffect(() => {
        let alive = true;
        getMyNotificationPrefs()
            .then((r) => {
                if (!alive || !r || r.error) { if (alive) setPrefs({}); return; }
                setPrefs(r);
                setNumber(r.whatsapp_number || '');
            })
            .catch(() => { if (alive) setPrefs({}); });
        return () => { alive = false; };
    }, []);

    const flash = (type, text) => { setMsg({ type, text }); setTimeout(() => setMsg(null), 4000); };

    const save = async (patch) => {
        setBusy(true);
        const res = await updateMyNotificationPrefs(patch);
        setBusy(false);
        if (res && !res.error) {
            setPrefs(res);
            setNumber(res.whatsapp_number || '');
            flash('ok', 'Saved.');
        } else flash('error', res?.error || 'Could not save.');
    };

    if (prefs === null) return null;

    const optedIn = !!prefs.notify_whatsapp;
    return (
        <div style={{ ...card, maxWidth: 520, marginTop: 18 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                <MessageCircle size={16} style={{ color: '#25D366' }} />
                <h3 style={{ margin: 0, fontSize: 14, fontWeight: 800, color: 'var(--text-main)' }}>
                    WhatsApp notifications
                </h3>
            </div>
            <p style={{ fontSize: 12, color: 'var(--text-muted)', margin: '0 0 14px', lineHeight: 1.55 }}>
                Get a WhatsApp message when you are assigned content work. Your number is
                used only for work notifications.
            </p>

            {msg && (
                <div style={{
                    padding: '8px 11px', borderRadius: 7, fontSize: 12.5, fontWeight: 600, marginBottom: 12,
                    background: msg.type === 'error' ? 'rgba(185,28,28,.1)' : 'rgba(6,122,80,.1)',
                    color: msg.type === 'error' ? '#b91c1c' : '#067a50',
                }}>{msg.text}</div>
            )}

            <label style={{ display: 'block', fontSize: 11, fontWeight: 700, textTransform: 'uppercase',
                            letterSpacing: '.04em', color: 'var(--text-muted)', marginBottom: 5 }}>
                WhatsApp number
            </label>
            <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
                <input value={number} onChange={(e) => setNumber(e.target.value)} disabled={busy}
                    placeholder="+91 98765 43210"
                    style={{ flex: 1, padding: '9px 11px', borderRadius: 8, fontSize: 13,
                             border: '1px solid var(--outline-variant)', color: 'var(--text-main)',
                             background: 'var(--surface-container-lowest)', outline: 'none' }} />
                <button onClick={() => save({ whatsapp_number: number })}
                    disabled={busy || number === (prefs.whatsapp_number || '')}
                    style={{ padding: '8px 14px', borderRadius: 8, border: 'none', cursor: 'pointer',
                             fontSize: 13, fontWeight: 700, color: '#fff', background: 'var(--primary)',
                             opacity: (busy || number === (prefs.whatsapp_number || '')) ? .5 : 1 }}>
                    Save
                </button>
            </div>

            <label style={{ display: 'flex', alignItems: 'center', gap: 9,
                            cursor: prefs.whatsapp_number ? 'pointer' : 'not-allowed' }}>
                <input type="checkbox" checked={optedIn} disabled={busy || !prefs.whatsapp_number}
                    onChange={(e) => save({ notify_whatsapp: e.target.checked })}
                    style={{ width: 16, height: 16, accentColor: 'var(--primary)' }} />
                <span style={{ fontSize: 13, color: 'var(--text-main)' }}>
                    Send me WhatsApp notifications
                    {!prefs.whatsapp_number && (
                        <span style={{ color: 'var(--text-muted)', fontSize: 12 }}> — add a number first</span>
                    )}
                </span>
            </label>
        </div>
    );
}

// ── Shared bits ──
const StatusBadge = ({ badge }) => (
    <span style={{ padding: '2px 8px', borderRadius: 20, fontSize: 11, fontWeight: 600, background: badge.bg, color: badge.color }}>{badge.label}</span>
);
const SectionTitle = ({ children }) => <h2 style={{ fontSize: 15, fontWeight: 700, color: 'var(--text-main)', margin: '0 0 6px' }}>{children}</h2>;
const Muted = ({ children }) => <p style={{ color: 'var(--text-muted)', fontSize: 13 }}>{children}</p>;
const Th = ({ children }) => <th style={{ padding: '8px 12px', textAlign: 'left', color: 'var(--text-muted)', fontWeight: 600, borderBottom: '2px solid var(--outline-variant)' }}>{children}</th>;
const Td = ({ children, style: s }) => <td style={{ padding: '10px 12px', color: 'var(--text-muted)', ...s }}>{children}</td>;
const TableWrap = ({ children }) => (
    <div style={{ overflowX: 'auto' }}><table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>{children}</table></div>
);
function Modal({ title, onClose, children }) {
    return (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.5)', zIndex: 999, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <div style={{ background: 'var(--surface-container-low)', borderRadius: 14, padding: 28, width: '100%', maxWidth: 480, boxShadow: '0 8px 40px rgba(0,0,0,.3)', border: '1px solid var(--outline-variant)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 18 }}>
                    <h3 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: 'var(--text-main)' }}>{title}</h3>
                    <button onClick={onClose} style={{ background: 'none', border: 'none', fontSize: 20, cursor: 'pointer', color: 'var(--text-muted)' }}>&times;</button>
                </div>
                {children}
            </div>
        </div>
    );
}
const ModalActions = ({ children }) => <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', marginTop: 16 }}>{children}</div>;

const wrap = { padding: '28px 32px', maxWidth: 1000 };
const h1 = { fontSize: 22, fontWeight: 700, color: 'var(--text-main)', margin: 0 };
const rowBorder = { borderBottom: '1px solid var(--outline-variant)' };
const card = { background: 'var(--surface-container-low)', border: '1px solid var(--outline-variant)', borderRadius: 12, padding: '16px 18px' };
const label = { display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--text-muted)', marginBottom: 5 };
const input = { padding: '8px 12px', borderRadius: 8, border: '1px solid var(--outline-variant)', background: 'var(--surface-container-low)', color: 'var(--text-main)', fontSize: 13, boxSizing: 'border-box' };
const primaryBtn = { padding: '8px 18px', borderRadius: 8, border: 'none', background: 'var(--primary)', color: '#fff', fontSize: 13, fontWeight: 600, cursor: 'pointer' };
const ghostBtn = { padding: '8px 18px', borderRadius: 8, border: '1px solid var(--outline-variant)', background: 'transparent', color: 'var(--text-muted)', fontSize: 13, cursor: 'pointer' };
