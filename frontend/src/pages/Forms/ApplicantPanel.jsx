import { useState } from 'react';
import { CalendarClock, Check, Video, Copy, Pencil } from 'lucide-react';
import { setFormResponseStage, scheduleFormResponseInterview, joinFormResponseInterviewAsHost } from '../../apiClient';
import useIsMobile from '../../hooks/useIsMobile';

/* The decision column beside an application.
 *
 * Sits next to the answers rather than under them: the call is made WHILE
 * reading, not after the answers have scrolled out of view.
 *
 * Scheduling here books the same way the candidate pipeline does — one Google
 * Calendar event, one Meet link, one email from Tiesverse.
 */

const STAGES = [
  ['new', 'New'],
  ['shortlisted', 'Shortlisted'],
  ['interview', 'Interview'],
  ['selected', 'Selected'],
  ['rejected', 'Not selected'],
];

// A local datetime string for <input type="datetime-local">, defaulting to
// tomorrow at 3pm — a sensible slot, not "now", which is never the answer.
const defaultSlot = () => {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  d.setHours(15, 0, 0, 0);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

export default function ApplicantPanel({ response, onChanged, interviewTemplateKey }) {
  const isMobile = useIsMobile();
  const [busy, setBusy] = useState('');
  const [err, setErr] = useState('');
  const [msg, setMsg] = useState('');
  const [open, setOpen] = useState(false);
  const [when, setWhen] = useState(
    response.interview_at ? String(response.interview_at).slice(0, 16) : defaultSlot());
  const [mins, setMins] = useState(response.interview_duration_min || 30);
  const [who, setWho] = useState(response.interviewer_name || '');
  const [whoMail, setWhoMail] = useState(response.interviewer_email || '');
  const [notify, setNotify] = useState(true);
  const [copied, setCopied] = useState(false);

  const stage = response.stage || 'new';

  const move = async (next) => {
    setBusy(next); setErr(''); setMsg('');
    const res = await setFormResponseStage(response.id, { stage: next })
      .catch(() => ({ error: 'Failed' }));
    setBusy('');
    if (res?.error) { setErr(res.error); return; }
    onChanged?.({ stage: next });
  };

  const book = async () => {
    if (!when) { setErr('Pick a date and time.'); return; }
    setBusy('book'); setErr(''); setMsg('');
    const res = await scheduleFormResponseInterview(response.id, {
      interview_at: when,
      duration_min: Number(mins) || 30,
      interviewer: who,
      interviewer_email: whoMail,
      notify: notify ? 'true' : 'false',
    }).catch(() => ({ error: 'Failed' }));
    setBusy('');
    if (res?.error) { setErr(res.error); return; }
    setOpen(false);
    setMsg(res.note
      || (res.emailed ? 'Booked — the invite has been emailed.' : 'Booked.'));
    onChanged?.({
      stage: 'interview',
      interview_at: when,
      interview_duration_min: Number(mins) || 30,
      interview_link: res.meet_link || '',
      interviewer_name: who,
      interviewer_email: whoMail,
    });
  };

  const copyLink = () => {
    navigator.clipboard?.writeText(response.interview_link);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };

  return (
    <aside style={isMobile ? S.wrapMobile : S.wrap}>
      <div style={S.block}>
        <div style={S.h}>Stage</div>
        <div style={S.stages}>
          {STAGES.map(([key, label]) => (
            <button
              key={key}
              type="button"
              disabled={!!busy}
              onClick={() => move(key)}
              style={{ ...S.stage, ...(stage === key ? S.stageOn : {}) }}
            >
              {stage === key && <Check size={12} />}
              {busy === key ? '…' : label}
            </button>
          ))}
        </div>
      </div>

      <div style={S.block}>
        <div style={S.h}>Interview</div>

        {response.interview_at && !open ? (
          <div style={S.booked}>
            <div style={S.bookedWhen}>
              <CalendarClock size={14} />
              {new Date(response.interview_at).toLocaleString([], {
                dateStyle: 'medium', timeStyle: 'short' })}
            </div>
            <div style={S.bookedMeta}>
              {response.interview_duration_min || 30} min
              {response.interviewer_name ? ` · ${response.interviewer_name}` : ''}
            </div>
            {response.interview_link && (
              <div style={S.linkRow}>
                <a href={response.interview_link} target="_blank" rel="noreferrer" style={S.link}>
                  <Video size={13} /> Ties Meet link
                </a>
                {response.interview_link.includes('/interview/') && <button type="button" style={S.copyBtn} title="Join as interviewer" onClick={async () => {
                  const result = await joinFormResponseInterviewAsHost(response.id);
                  if (result?.launch_url) window.location.assign(result.launch_url);
                  else setErr(result?.error || 'Only listed interviewers can host.');
                }}>Host</button>}
                <button type="button" style={S.copyBtn} onClick={copyLink} title="Copy the link">
                  {copied ? <Check size={12} /> : <Copy size={12} />}
                </button>
              </div>
            )}
            <button type="button" style={S.ghost} onClick={() => setOpen(true)}>
              Reschedule
            </button>
          </div>
        ) : open ? (
          <div style={S.form}>
            <label style={S.lbl}>Date &amp; time
              <input type="datetime-local" style={S.input} value={when}
                     onChange={(e) => setWhen(e.target.value)} />
            </label>
            <label style={S.lbl}>Length
              <select style={S.input} value={mins} onChange={(e) => setMins(e.target.value)}>
                {[15, 20, 30, 45, 60, 90].map(n => <option key={n} value={n}>{n} minutes</option>)}
              </select>
            </label>
            <label style={S.lbl}>Interviewer
              <input style={S.input} value={who} placeholder="Name"
                     onChange={(e) => setWho(e.target.value)} />
            </label>
            <label style={S.lbl}>Their email
              <input style={S.input} value={whoMail} placeholder="name@tiesverse.com"
                     onChange={(e) => setWhoMail(e.target.value)} />
            </label>
            <label style={S.check}>
              <input type="checkbox" checked={notify}
                     onChange={(e) => setNotify(e.target.checked)} />
              Email the applicant
            </label>
            {notify && (
              // The wording lives in a shared template, not on this booking:
              // editing it here would change it for one candidate and leave
              // every future invite on the old text. This opens the real
              // editor, where HTML mode and the token preview already live.
              <a href={`/accounts/email-templates?key=${interviewTemplateKey || 'interview_shortlisted'}`}
                 target="_blank" rel="noreferrer" style={S.tmplLink}>
                <Pencil size={11} /> Edit what this email says
              </a>
            )}
            <div style={S.actions}>
              <button type="button" style={S.ghost} onClick={() => setOpen(false)}>Cancel</button>
              <button type="button" style={S.primary} disabled={busy === 'book'} onClick={book}>
                {busy === 'book' ? 'Booking…' : 'Book interview'}
              </button>
            </div>
          </div>
        ) : (
          <button type="button" style={S.primaryFull} onClick={() => setOpen(true)}>
            <CalendarClock size={14} /> Schedule interview
          </button>
        )}
      </div>

      {err && <p style={S.err}>{err}</p>}
      {msg && <p style={S.ok}>{msg}</p>}
    </aside>
  );
}

const S = {
  wrap: { display: 'flex', flexDirection: 'column', gap: 16, overflowY: 'auto',
          paddingLeft: 20, borderLeft: '1px solid var(--border,#f0f1f3)' },
  // Stacked, the left border becomes a stray vertical line; a bottom rule
  // separates the two blocks the way the border did.
  wrapMobile: { display: 'flex', flexDirection: 'column', gap: 14, paddingBottom: 16,
                borderBottom: '1px solid var(--border,#f0f1f3)' },
  block: { display: 'flex', flexDirection: 'column', gap: 9 },
  h: { fontSize: 11.5, fontWeight: 700, letterSpacing: '.05em', textTransform: 'uppercase',
       color: 'var(--text-muted,#9ca3af)' },
  stages: { display: 'flex', flexWrap: 'wrap', gap: 6 },
  stage: { display: 'inline-flex', alignItems: 'center', gap: 5, padding: '6px 11px',
           border: '1px solid var(--border,#e5e7eb)', borderRadius: 20, background: '#fff',
           color: 'var(--text-main,#374151)', fontSize: 12.5, fontWeight: 600,
           fontFamily: 'inherit', cursor: 'pointer' },
  stageOn: { background: '#0d0d0d', color: '#fff', borderColor: '#0d0d0d' },
  form: { display: 'flex', flexDirection: 'column', gap: 10 },
  lbl: { display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12,
         fontWeight: 600, color: 'var(--text-muted,#6b7280)' },
  input: { padding: '8px 10px', fontSize: 13, fontFamily: 'inherit',
           border: '1px solid var(--border,#e5e7eb)', borderRadius: 8,
           background: '#fff', color: 'var(--text-main,#111827)' },
  check: { display: 'flex', alignItems: 'center', gap: 7, fontSize: 12.5,
           color: 'var(--text-main,#374151)', cursor: 'pointer' },
  actions: { display: 'flex', gap: 8, marginTop: 2 },
  primary: { flex: 1, padding: '9px 12px', border: 'none', borderRadius: 9,
             background: 'linear-gradient(180deg,#ff9a3d,#fe7a00 58%,#ef6f00)',
             color: '#fff', fontSize: 13, fontWeight: 700, fontFamily: 'inherit',
             cursor: 'pointer' },
  primaryFull: { display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
                 gap: 7, padding: '10px 12px', border: 'none', borderRadius: 9,
                 background: 'linear-gradient(180deg,#ff9a3d,#fe7a00 58%,#ef6f00)',
                 color: '#fff', fontSize: 13, fontWeight: 700, fontFamily: 'inherit',
                 cursor: 'pointer' },
  ghost: { padding: '8px 12px', border: '1px solid var(--border,#e5e7eb)', borderRadius: 9,
           background: '#fff', color: 'var(--text-main,#374151)', fontSize: 12.5,
           fontWeight: 600, fontFamily: 'inherit', cursor: 'pointer' },
  booked: { display: 'flex', flexDirection: 'column', gap: 7, padding: 12,
            border: '1px solid var(--border,#e5e7eb)', borderRadius: 11, background: '#fafafa' },
  bookedWhen: { display: 'flex', alignItems: 'center', gap: 6, fontSize: 13.5,
                fontWeight: 700, color: 'var(--text-main,#111827)' },
  bookedMeta: { fontSize: 12, color: 'var(--text-muted,#6b7280)' },
  linkRow: { display: 'flex', alignItems: 'center', gap: 6 },
  link: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12.5,
          fontWeight: 600, color: '#fe7a00', textDecoration: 'none' },
  copyBtn: { border: '1px solid var(--border,#e5e7eb)', borderRadius: 6, background: '#fff',
             padding: '3px 6px', cursor: 'pointer', color: 'var(--text-muted,#6b7280)',
             lineHeight: 0 },
  tmplLink: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11.5,
              fontWeight: 600, color: 'var(--text-muted,#6b7280)', textDecoration: 'none',
              marginTop: -4 },
  err: { margin: 0, fontSize: 12.5, fontWeight: 600, color: '#b4472e' },
  ok: { margin: 0, fontSize: 12.5, fontWeight: 600, color: '#067a50' },
};
