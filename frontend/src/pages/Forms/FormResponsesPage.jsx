import { useEffect, useState, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { ArrowLeft, Download, Eye, Inbox, X } from 'lucide-react';
import { getFormResponses, exportFormResponsesCsv } from '../../apiClient';
import { isStatic } from './formConfig';
import { useMe } from '../../context/MeContext';
import TemplatesMenu from './TemplatesMenu';
import { PUBLIC_FORMS_ORIGIN } from './formConfig';
import FormSummary from './FormSummary';
import ApplicantPanel from './ApplicantPanel';
import useIsMobile from '../../hooks/useIsMobile';
import FormShare from './FormShare';
import FormSheetPanel from './FormSheetPanel';

export default function FormResponsesPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { scope } = useMe();

  const [form, setForm] = useState(null);
  const [responses, setResponses] = useState([]);
  const [loading, setLoading] = useState(true);
  const [viewing, setViewing] = useState(null);
  const isMobile = useIsMobile();
  const [tab, setTab] = useState('summary');       // 'summary' | 'individual'
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [count, setCount] = useState(0);

  const load = useCallback(async (p = 1) => {
    setLoading(true);
    const res = await getFormResponses(id, p).catch(() => ({ error: 'Failed' }));
    if (res?.form) {
      setForm(res.form); setResponses(res.responses || []);
      setPage(res.page || 1); setPages(res.pages || 1); setCount(res.count ?? (res.responses || []).length);
    }
    setLoading(false);
  }, [id]);
  useEffect(() => { load(); }, [load]);

  if (scope !== 'all') return <div style={{ padding: 40, textAlign: 'center', color: '#9ca3af' }}>Only HR &amp; Advisory can view responses.</div>;
  if (loading) return <div style={{ padding: 40, color: '#9ca3af' }}>Loading…</div>;
  if (!form) return <div style={{ padding: 40, textAlign: 'center', color: '#9ca3af' }}>This form is not available.</div>;

  const fields = (form.schema || []).filter(f => !isStatic(f.type));
  const cell = (r, f) => {
    const v = (r.answers || {})[f.id];
    if (Array.isArray(v)) return v.join(', ');
    return v === undefined || v === null ? '' : String(v);
  };

  return (
    <div style={tab === 'individual' ? S.wrapWide : S.wrap}>
      <div style={S.head}>
        <button style={S.iconBtn} onClick={() => navigate('/hr/forms')}><ArrowLeft size={18} /></button>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h1 style={S.title}>{form.title}</h1>
          <p style={S.sub}>{count} response{count === 1 ? '' : 's'}</p>
        </div>
        <TemplatesMenu style={S.tmplBtn} />
        {count > 0 && (
          <button style={S.primary} onClick={() => exportFormResponsesCsv(id, `${form.title || 'form'}-responses.csv`)}>
            <Download size={15} style={{ verticalAlign: -3, marginRight: 6 }} />Export CSV
          </button>
        )}
      </div>

      {form.visibility === 'public' && form.token && (
        <div style={{ marginBottom: 14 }}>
          {/* Always forms.tiesverse.com, never window.location.origin: shared from
              the admin panel this produced an admin.tiesverse.com link, which
              is not where applicants should ever be sent. */}
          <FormShare publicUrl={`${PUBLIC_FORMS_ORIGIN}/f/${form.token}`} formTitle={form.title} />
        </div>
      )}

      <div style={{ marginBottom: 14 }}>
        <FormSheetPanel formId={id} sheetUrl={(form.settings || {}).sheet_url} onChanged={load} />
      </div>

      {/* Google-Forms-style tabs (Tier 0.2): Summary aggregates server-side;
          Individual pages through raw responses 50 at a time (Tier 0.3). */}
      <div style={{ display: 'flex', gap: 8, margin: '14px 0' }}>
        {[['summary', 'Summary'], ['individual', 'Individual']].map(([k, label]) => (
          <button key={k} type="button" onClick={() => setTab(k)}
            style={{ padding: '7px 16px', borderRadius: 20, cursor: 'pointer', fontWeight: 700, fontSize: 13,
                     border: '1px solid ' + (tab === k ? '#0d0d0d' : '#d7dbe2'),
                     background: tab === k ? '#0d0d0d' : '#fff', color: tab === k ? '#fff' : '#374151' }}>
            {label}
          </button>
        ))}
      </div>
      {tab === 'summary' && <FormSummary formId={id} formTitle={form.title} />}

      {tab === 'individual' && (responses.length === 0 ? (
        <div style={S.empty}>
          <Inbox size={40} style={{ color: '#cbd0d8', marginBottom: 10 }} />
          <div>No responses yet.</div>
        </div>
      ) : (
        <div style={S.tableWrap}>
          <table style={S.table}>
            <thead>
              <tr>
                <th style={S.th}>Submitted</th>
                <th style={S.th}>Name</th>
                <th style={S.th}>Came from</th>
                {fields.map(f => <th key={f.id} style={S.th}>{f.label || 'Untitled'}</th>)}
                <th style={S.th}></th>
              </tr>
            </thead>
            <tbody>
              {responses.map(r => (
                <tr key={r.id} style={{ ...S.tr, cursor: 'pointer' }}
                    onClick={() => setViewing(r)}
                    title="Open this application">
                  <td style={S.td}>{r.submitted_at ? new Date(r.submitted_at).toLocaleString() : ''}</td>
                  <td style={S.td}>{r.submitter_name || <span style={{ color: '#9ca3af' }}>—</span>}</td>
                  <td style={S.td}>
                    {r.utm_source
                      ? <span title={[r.utm_medium, r.utm_campaign].filter(Boolean).join(' · ')}
                          style={{ fontSize: 11.5, fontWeight: 700, padding: '3px 9px', borderRadius: 20, background: '#0d0d0d', color: '#fff', whiteSpace: 'nowrap' }}>
                          {r.utm_source}
                        </span>
                      : <span style={{ color: '#cbd0d8' }}>—</span>}
                  </td>
                  {fields.map(f => <td key={f.id} style={S.td}>{cell(r, f) || <span style={{ color: '#cbd0d8' }}>—</span>}</td>)}
                  <td style={S.td}>
                    <button style={S.viewBtn} title="Open"
                      onClick={(e) => { e.stopPropagation(); setViewing(r); }}><Eye size={14} /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}

      {tab === 'individual' && pages > 1 && (
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', justifyContent: 'center', margin: '14px 0' }}>
          <button type="button" disabled={page <= 1} onClick={() => load(page - 1)}
            style={{ padding: '6px 14px', borderRadius: 8, border: '1px solid #d7dbe2', background: '#fff', cursor: page <= 1 ? 'default' : 'pointer', opacity: page <= 1 ? .5 : 1 }}>← Prev</button>
          <span style={{ fontSize: 13, color: '#6b7280' }}>Page {page} of {pages}</span>
          <button type="button" disabled={page >= pages} onClick={() => load(page + 1)}
            style={{ padding: '6px 14px', borderRadius: 8, border: '1px solid #d7dbe2', background: '#fff', cursor: page >= pages ? 'default' : 'pointer', opacity: page >= pages ? .5 : 1 }}>Next →</button>
        </div>
      )}
      {viewing && (
        <div style={S.overlay} onMouseDown={() => setViewing(null)}>
          <div style={S.sheet} onMouseDown={e => e.stopPropagation()}>
            <div style={S.sheetHead}>
              <div style={{ minWidth: 0 }}>
                <strong style={{ fontSize: 17 }}>
                  {viewing.submitter_name || viewing.submitter_email || 'Application'}
                </strong>
                <div style={S.metaLine}>
                  {viewing.submitted_at ? new Date(viewing.submitted_at).toLocaleString() : ''}
                  {viewing.submitter_email ? ` · ${viewing.submitter_email}` : ''}
                </div>
              </div>
              <button style={S.iconBtn} onClick={() => setViewing(null)}><X size={18} /></button>
            </div>

            <div style={isMobile ? S.sheetBodyMobile : S.sheetBody}>
              {/* answers */}
              <div style={S.answers}>
                {fields.map(f => (
                  <div key={f.id}>
                    <div style={S.qLabel}>{f.label || 'Untitled'}</div>
                    <div style={S.aVal}>{cell(viewing, f) || <span style={{ color: '#9ca3af' }}>No answer</span>}</div>
                  </div>
                ))}
              </div>

              {/* decide + schedule, beside the answers rather than after them:
                  the decision is made WHILE reading, not once the reading is
                  finished and the answers have scrolled away. */}
              <ApplicantPanel response={viewing}
                interviewTemplateKey={(form.settings?.email_templates || {}).interview}
                onChanged={(patch) => {
                setViewing(v => ({ ...v, ...patch }));
                setResponses(rs => rs.map(x => x.id === viewing.id ? { ...x, ...patch } : x));
              }} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

const S = {
  tmplBtn: { padding: '9px 14px', borderRadius: 10, border: '1px solid var(--outline-variant,#d7dbe2)', background: 'transparent', color: 'var(--text-main,#374151)', fontWeight: 600, cursor: 'pointer', fontSize: 13, flex: 'none' },
  // Summary reads like a document, so it stays a column. Individual is a
  // wide table of applications — capping it at 1100px was what forced the
  // horizontal scrollbar and hid the answers.
  wrap: { padding: 24, maxWidth: 1100, margin: '0 auto' },
  wrapWide: { padding: 24, maxWidth: 1600, margin: '0 auto' },
  head: { display: 'flex', alignItems: 'center', gap: 12, marginBottom: 18 },
  iconBtn: { border: '1px solid var(--border,#e5e7eb)', background: 'transparent', borderRadius: 9, padding: 7, cursor: 'pointer', color: 'var(--text-main,#374151)', display: 'inline-flex', flex: 'none' },
  title: { fontSize: 22, fontWeight: 800, margin: 0, color: 'var(--text-main,#111827)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  sub: { color: 'var(--text-muted,#6b7280)', fontSize: 13, marginTop: 2 },
  primary: { padding: '9px 16px', borderRadius: 10, border: 'none', background: 'linear-gradient(180deg,#ff9a3d,#fe7a00 58%,#ef6f00)', color: '#fff', fontWeight: 700, cursor: 'pointer', fontSize: 13, flex: 'none' },
  empty: { textAlign: 'center', color: 'var(--text-muted,#9ca3af)', padding: 54, background: 'var(--surface,#fff)', borderRadius: 16, border: '1px solid var(--border,#e5e7eb)' },
  tableWrap: { overflowX: 'auto', border: '1px solid var(--border,#e5e7eb)', borderRadius: 14, background: 'var(--surface,#fff)' },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: 13.5 },
  th: { textAlign: 'left', padding: '11px 14px', fontSize: 11.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-muted,#9ca3af)', borderBottom: '1px solid var(--border,#e5e7eb)', whiteSpace: 'nowrap' },
  tr: { borderBottom: '1px solid var(--border,#f0f1f3)' },
  td: { padding: '11px 14px', color: 'var(--text-main,#374151)', maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  viewBtn: { border: '1px solid var(--border,#e5e7eb)', background: 'transparent', borderRadius: 8, padding: 6, cursor: 'pointer', color: 'var(--text-main,#374151)', display: 'inline-flex' },
  overlay: { position: 'fixed', inset: 0, background: 'rgba(20,12,4,.4)', backdropFilter: 'blur(3px)', display: 'flex', alignItems: 'flex-start', justifyContent: 'center', padding: '5vh 16px', zIndex: 1000 },
  // Wide enough for the answers and the decision panel side by side; the
  // answers are long-form, so a 560px column made them unreadable.
  sheet: { width: '100%', maxWidth: 1080, background: 'var(--surface,#fff)', borderRadius: 18, padding: 22, boxShadow: '0 24px 60px rgba(0,0,0,.25)', maxHeight: '90vh', display: 'flex', flexDirection: 'column' },
  sheetHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, paddingBottom: 12, borderBottom: '1px solid var(--border,#f0f1f3)' },
  sheetBody: { display: 'grid', gridTemplateColumns: 'minmax(0,1fr) 300px', gap: 22, overflow: 'hidden', paddingTop: 14 },
  // On a phone the decision panel goes ABOVE the answers: it is why the sheet
  // was opened, and putting it below a long application means scrolling past
  // everything to reach it.
  sheetBodyMobile: { display: 'flex', flexDirection: 'column-reverse', gap: 16, overflowY: 'auto', paddingTop: 14 },
  answers: { display: 'flex', flexDirection: 'column', gap: 16, overflowY: 'auto', paddingRight: 6 },
  modal: { width: '100%', maxWidth: 560, background: 'var(--surface,#fff)', borderRadius: 18, padding: 22, boxShadow: '0 24px 60px rgba(0,0,0,.25)', maxHeight: '84vh', overflowY: 'auto' },
  modalHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  metaLine: { fontSize: 12.5, color: 'var(--text-muted,#9ca3af)', paddingBottom: 10, borderBottom: '1px solid var(--border,#f0f1f3)' },
  qLabel: { fontSize: 12.5, fontWeight: 700, color: 'var(--text-muted,#6b7280)', marginBottom: 3 },
  aVal: { fontSize: 14.5, color: 'var(--text-main,#111827)', whiteSpace: 'pre-wrap', lineHeight: 1.5 },
};
