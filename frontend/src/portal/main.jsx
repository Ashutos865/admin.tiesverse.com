import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { HashRouter, Navigate, Route, Routes, useNavigate, useParams } from 'react-router-dom';

import '../index.css';
import FormBuilder from '../pages/Forms/FormBuilder';
import FormFill from '../pages/Forms/FormFill';
import FormSummary from '../pages/Forms/FormSummary';
import { mergeTheme } from '../pages/Forms/formConfig';
import * as api from './portalApi';
import PortalDashboard from './PortalDashboard';
import PortalLogin from './PortalLogin';

/* form.tiesverse.com — the standalone Forms portal.
   Same build as the admin panel (second Vite entry), same components,
   completely separate identity: the scoped portal token. */

function RequireAuth({ children }) {
  const [state, setState] = useState('checking');
  useEffect(() => {
    if (!api.getToken()) { setState('out'); return; }
    api.me().then(r => setState(r._auth ? 'out' : 'in'));
  }, []);
  if (state === 'checking') return <Center>Checking your key…</Center>;
  if (state === 'out') return <Navigate to="/login" replace />;
  return children;
}

export function Center({ children }) {
  return <div style={{ minHeight: '60vh', display: 'grid', placeItems: 'center',
                       color: '#6b7280', fontSize: 15 }}>{children}</div>;
}

function PortalBuilder() {
  return <FormBuilder api={api.builderApi} />;
}

function PortalResults() {
  const { id } = useParams();
  const nav = useNavigate();
  const [tab, setTab] = useState('summary');
  const [page, setPage] = useState({ responses: [], count: 0, page: 1, pages: 1 });
  const [title, setTitle] = useState('');
  useEffect(() => { api.getForm(id).then(f => setTitle(f.title || '')); }, [id]);
  useEffect(() => {
    if (tab === 'individual') api.getResponses(id, 1).then(setPage);
  }, [tab, id]);
  const loadPage = (p) => api.getResponses(id, p).then(setPage);
  return (
    <div style={{ maxWidth: 900, margin: '0 auto', padding: '24px 16px' }}>
      <button onClick={() => nav('/')} style={S.link}>← My forms</button>
      <h2 style={{ margin: '10px 0 4px' }}>{title}</h2>
      <div style={{ display: 'flex', gap: 8, margin: '14px 0' }}>
        {[['summary', 'Summary'], ['individual', 'Individual']].map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)}
            style={{ ...S.tab, ...(tab === k ? S.tabOn : {}) }}>{l}</button>
        ))}
      </div>
      {tab === 'summary' && <FormSummary formId={id} formTitle={title} fetcher={api.getSummary} />}
      {tab === 'individual' && (
        <div>
          <p style={{ color: '#6b7280', fontSize: 13 }}>{page.count} response{page.count === 1 ? '' : 's'}</p>
          {page.responses.map(r => (
            <details key={r.id} style={S.respCard}>
              <summary style={{ cursor: 'pointer', fontWeight: 600, fontSize: 14 }}>
                {r.submitter_name || r.submitter_email || 'Anonymous'}
                <span style={{ color: '#9ca3af', fontWeight: 400, marginLeft: 8, fontSize: 12 }}>
                  {r.submitted_at ? new Date(r.submitted_at).toLocaleString() : ''}
                </span>
              </summary>
              <pre style={S.answers}>{JSON.stringify(r.answers, null, 1)}</pre>
            </details>
          ))}
          {page.pages > 1 && (
            <div style={{ display: 'flex', gap: 10, justifyContent: 'center', margin: '14px 0' }}>
              <button style={S.pageBtn} disabled={page.page <= 1} onClick={() => loadPage(page.page - 1)}>← Prev</button>
              <span style={{ fontSize: 13, color: '#6b7280', alignSelf: 'center' }}>Page {page.page} / {page.pages}</span>
              <button style={S.pageBtn} disabled={page.page >= page.pages} onClick={() => loadPage(page.page + 1)}>Next →</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function PublicFill() {
  const { token } = useParams();
  const [form, setForm] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    api.getPublicForm(token).then(res => {
      if (res?.id || res?.schema) setForm({ ...res, theme: mergeTheme(res.theme) });
      else setError(res?.error || 'This form is not available.');
      setLoading(false);
    });
  }, [token]);
  if (loading) return <Center>Loading…</Center>;
  if (error) return <Center>{error}</Center>;
  // Bare `askIdentity` is JSX shorthand for {true}, so the form's own
  // `anonymous` flag was ignored here and the name/email block showed on every
  // form — including ones that ask for both as their own questions, which then
  // asked twice. The panel route (PublicFormPage) already honoured it; this
  // second entry point did not.
  return <FormFill form={form} askIdentity={!form.anonymous}
                   submitFn={(vals, identity) =>
                     api.submitPublicForm(token, { answers: vals, ...(identity || {}) })} />;
}

function App() {
  return (
    <HashRouter>
      <Routes>
        <Route path="/login" element={<PortalLogin />} />
        <Route path="/f/:token" element={<PublicFill />} />
        <Route path="/" element={<RequireAuth><PortalDashboard /></RequireAuth>} />
        <Route path="/forms/:id/edit" element={<RequireAuth><PortalBuilder /></RequireAuth>} />
        <Route path="/forms/:id/results" element={<RequireAuth><PortalResults /></RequireAuth>} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </HashRouter>
  );
}

const S = {
  link: { background: 'none', border: 'none', color: '#fe7a00', cursor: 'pointer', fontWeight: 600, padding: 0 },
  tab: { padding: '7px 16px', borderRadius: 20, cursor: 'pointer', fontWeight: 700, fontSize: 13,
         border: '1px solid #d7dbe2', background: '#fff', color: '#374151' },
  tabOn: { border: '1px solid #0d0d0d', background: '#0d0d0d', color: '#fff' },
  respCard: { border: '1px solid #e5e7eb', borderRadius: 10, padding: '10px 14px', margin: '8px 0', background: '#fff' },
  answers: { fontSize: 12.5, background: '#f9fafb', borderRadius: 8, padding: 10, overflowX: 'auto' },
  pageBtn: { padding: '6px 14px', borderRadius: 8, border: '1px solid #d7dbe2', background: '#fff', cursor: 'pointer' },
};

/* Legacy fill links: the panel has always shared forms as
   https://forms.tiesverse.com/f/<token> (a PATH, from before this portal
   existed). Translate them into the portal's hash route before the router
   mounts, so every link ever sent keeps working — straight to the form,
   no login. */
const legacy = window.location.pathname.match(/^\/f\/([^/]+)/);
if (legacy && !window.location.hash) {
  window.location.replace(`/#/f/${legacy[1]}`);
}

createRoot(document.getElementById('root')).render(<StrictMode><App /></StrictMode>);
