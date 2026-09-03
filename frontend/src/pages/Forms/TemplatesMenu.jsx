import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ChevronDown, Mail, Pencil } from 'lucide-react';

/*
 * "Mail templates" — the Forms section's door to the email designer.
 *
 * Every mail the forms machinery sends (the application receipt, the
 * interview invitations, a reschedule) is worded in a shared template, and
 * until this existed the ONLY way to reach the editor from here was a small
 * link inside the interview-booking card, visible after opening one response,
 * starting a booking AND ticking "email the applicant" — four steps deep, so
 * to anyone looking at the Forms screens the option simply did not exist.
 *
 * One menu, listing the templates this section actually sends, each opening
 * the real editor (HTML mode, token preview and all) on that template via
 * its ?key= deep link. Editing happens THERE on purpose: the wording is
 * shared, and an inline editor here would invite changing it for one form
 * while every other keeps the old text.
 */
const FORM_TEMPLATES = [
  ['career_application', 'Application received (receipt)'],
  ['interview_shortlisted', 'Interview — shortlisted'],
  ['interview_link', 'Interview — joining link'],
  ['interview_rescheduled', 'Interview — rescheduled'],
];

export default function TemplatesMenu({ style }) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const boxRef = useRef(null);

  // Close on any outside click — a dropdown that only closes by re-clicking
  // its own button reads as stuck.
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  const go = (key) => {
    setOpen(false);
    navigate(`/accounts/email-templates${key ? `?key=${key}` : ''}`);
  };

  return (
    <div ref={boxRef} style={{ position: 'relative', flex: 'none' }}>
      <button type="button" style={style} onClick={() => setOpen(o => !o)}>
        <Mail size={15} style={{ verticalAlign: -3, marginRight: 6 }} />
        Mail templates
        <ChevronDown size={13} style={{ verticalAlign: -2, marginLeft: 5 }} />
      </button>
      {open && (
        <div style={M.menu}>
          <p style={M.hint}>The wording of every mail this section sends.</p>
          {FORM_TEMPLATES.map(([key, label]) => (
            <button key={key} type="button" style={M.item} onClick={() => go(key)}>
              <Pencil size={12} style={{ flex: 'none', opacity: 0.55 }} />
              {label}
            </button>
          ))}
          <div style={M.rule} />
          <button type="button" style={M.item} onClick={() => go('')}>
            All templates…
          </button>
        </div>
      )}
    </div>
  );
}

const M = {
  menu: {
    position: 'absolute', right: 0, top: 'calc(100% + 6px)', zIndex: 60,
    minWidth: 250, padding: 6, borderRadius: 12,
    background: 'var(--surface, #fff)',
    border: '1px solid var(--border, #e5e7eb)',
    boxShadow: '0 10px 30px rgba(16,24,40,.14)',
  },
  hint: {
    margin: '4px 6px 6px', fontSize: 11, lineHeight: 1.4,
    color: 'var(--text-muted, #9ca3af)',
  },
  item: {
    display: 'flex', alignItems: 'center', gap: 8, width: '100%',
    padding: '8px 10px', borderRadius: 8, border: 'none',
    background: 'transparent', textAlign: 'left', cursor: 'pointer',
    fontSize: 13, fontWeight: 600, color: 'var(--text-main, #374151)',
  },
  rule: { height: 1, margin: '4px 6px', background: 'var(--border, #e5e7eb)' },
};
