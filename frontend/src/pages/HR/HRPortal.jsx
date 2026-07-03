import { useEffect, useMemo, useState } from 'react';
import {
  Award, BriefcaseBusiness, Check, FileBadge, FileText, LayoutDashboard,
  Mail, Plus, RefreshCw, Search, Send, Trash2, UserRoundCog, Users, X,
} from 'lucide-react';
import { hrRequest } from '../../apiClient';
import jsPDF from 'jspdf';
import './HRPortal.css';

const sections = {
  recruitment: {
    title: 'Recruitment',
    subtitle: 'Complete candidate database from application through joining.',
    endpoint: 'recruitment',
    icon: UserRoundCog,
    fields: [
      ['full_name', 'Full name', 'text', true],
      ['email', 'Email', 'email', true],
      ['phone', 'Phone'],
      ['position', 'Position', 'text', true],
      ['department', 'Department'],
      ['employment_type', 'Employment type', 'select', false, ['Full-time', 'Part-time', 'Contract', 'Internship']],
      ['source', 'Source'],
      ['stage', 'Hiring stage', 'select', true, ['applied', 'screening', 'interview', 'assessment', 'selected', 'offer_sent', 'offer_accepted', 'joined', 'rejected', 'withdrawn']],
      ['application_date', 'Application date', 'date'],
      ['interview_at', 'Interview date & time', 'datetime-local'],
      ['assigned_to', 'Assigned recruiter'],
      ['rating', 'Rating (1–5)', 'number'],
      ['expected_joining_date', 'Expected joining', 'date'],
      ['joining_date', 'Joined on', 'date'],
      ['notes', 'Notes', 'textarea'],
    ],
    columns: [
      ['full_name', 'Candidate'], ['position', 'Position'], ['department', 'Department'],
      ['stage', 'Stage', 'badge'], ['assigned_to', 'Owner'], ['updated_at', 'Updated', 'date'],
    ],
    defaults: { employment_type: 'Full-time', stage: 'applied' },
  },
  internships: {
    title: 'Internship & Volunteers',
    subtitle: 'Track tenure, supervisors, hours, completion, and certificate status.',
    endpoint: 'interns-volunteers',
    icon: Users,
    fields: [
      ['kind', 'Engagement', 'select', true, ['intern', 'volunteer']],
      ['full_name', 'Full name', 'text', true], ['email', 'Email', 'email', true],
      ['phone', 'Phone'], ['department', 'Department', 'text', true],
      ['role', 'Role', 'text', true], ['supervisor', 'Supervisor'],
      ['start_date', 'Start date', 'date', true], ['end_date', 'End date', 'date'],
      ['status', 'Status', 'select', true, ['planned', 'active', 'on_hold', 'completed', 'terminated']],
      ['hours_completed', 'Hours completed', 'number'],
      ['certificate_status', 'Certificate status', 'select', true, ['not_eligible', 'pending', 'issued', 'revoked']],
      ['certificate_number', 'Certificate number'], ['notes', 'Notes', 'textarea'],
    ],
    columns: [
      ['full_name', 'Person'], ['kind', 'Type', 'badge'], ['role', 'Role'],
      ['supervisor', 'Supervisor'], ['status', 'Status', 'badge'],
      ['certificate_status', 'Certificate', 'badge'],
    ],
    defaults: { kind: 'intern', status: 'planned', certificate_status: 'pending', hours_completed: 0 },
  },
  certificates: {
    title: 'All Certificates',
    subtitle: 'Central repository for employee, intern, volunteer, and generated certificates.',
    endpoint: 'certificates',
    icon: FileBadge,
    fields: [
      ['certificate_number', 'Certificate number', 'text', true],
      ['holder_name', 'Holder name', 'text', true], ['holder_email', 'Holder email', 'email'],
      ['category', 'Category', 'select', true, ['employment', 'internship', 'volunteer', 'experience', 'completion', 'appreciation', 'other']],
      ['title', 'Certificate title', 'text', true], ['issue_date', 'Issue date', 'date', true],
      ['expiry_date', 'Expiry date', 'date'],
      ['status', 'Status', 'select', true, ['valid', 'expired', 'revoked']],
      ['source_record_type', 'Source type'], ['source_record_id', 'Source record ID'],
      ['document_url', 'Document URL', 'url'], ['notes', 'Notes', 'textarea'],
    ],
    columns: [
      ['certificate_number', 'Certificate ID'], ['holder_name', 'Holder'],
      ['title', 'Title'], ['category', 'Category', 'badge'], ['issue_date', 'Issued', 'date'],
      ['status', 'Status', 'badge'], ['source_system', 'Source'],
    ],
    defaults: {
      category: 'employment', status: 'valid',
      issue_date: new Date().toISOString().slice(0, 10),
    },
  },
  offers: {
    title: 'Offer Letters',
    subtitle: 'Reusable templates and an auditable log of official offers and agreements.',
    endpoint: 'offer-letters',
    icon: FileText,
    fields: [
      ['candidate', 'Recruitment candidate', 'candidate'],
      ['template', 'Offer template', 'template'],
      ['candidate_name', 'Candidate name', 'text', true],
      ['candidate_email', 'Candidate email', 'email', true],
      ['role', 'Role', 'text', true], ['department', 'Department'],
      ['compensation', 'Compensation', 'number'], ['currency', 'Currency'],
      ['issue_date', 'Issue date', 'date', true], ['joining_date', 'Joining date', 'date'],
      ['status', 'Status', 'select', true, ['draft', 'approved', 'sent', 'accepted', 'declined', 'expired', 'revoked']],
      ['subject', 'Rendered subject'], ['body', 'Rendered offer body', 'textarea'],
      ['terms', 'Rendered terms', 'textarea'],
      ['document_url', 'Signed/generated document URL', 'url'], ['notes', 'Notes', 'textarea'],
    ],
    columns: [
      ['candidate_name', 'Candidate'], ['role', 'Role'], ['template_name', 'Template'],
      ['certificate_number', 'Certificate ID'], ['issue_date', 'Issued', 'date'],
      ['joining_date', 'Joining', 'date'], ['status', 'Status', 'badge'],
    ],
    defaults: {
      currency: 'INR', status: 'draft',
      issue_date: new Date().toISOString().slice(0, 10),
    },
  },
};

const templateConfig = {
  title: 'Offer Templates', endpoint: 'offer-templates',
  fields: [
    ['name', 'Template name', 'text', true],
    ['offer_type', 'Offer type', 'select', true, ['employment', 'internship', 'volunteer', 'contract']],
    ['subject', 'Email/document subject', 'text', true],
    ['body_template', 'Offer body', 'textarea', true],
    ['terms_template', 'Terms and conditions', 'textarea'],
    ['version', 'Version', 'number'], ['is_active', 'Active', 'checkbox'],
  ],
  columns: [
    ['name', 'Template'], ['offer_type', 'Type', 'badge'], ['version', 'Version'],
    ['subject', 'Subject'], ['is_active', 'Active', 'boolean'], ['updated_at', 'Updated', 'date'],
  ],
  defaults: {
    offer_type: 'employment', version: 1, is_active: true,
    subject: 'Offer from Tiesverse',
    body_template: 'Dear {{candidate_name}},\n\nWe are pleased to offer you the role of {{role}} at Tiesverse, with a joining date of {{joining_date}}.',
  },
};

const labelize = (value) => String(value ?? '—').replaceAll('_', ' ').replace(/\b\w/g, c => c.toUpperCase());
const formatDate = (value) => value ? new Date(value).toLocaleDateString() : '—';

function Field({ field, value, onChange, candidates, templates }) {
  const [name, label, type = 'text', required, options] = field;
  const common = { name, value: value ?? '', required, onChange };
  let control;
  if (type === 'textarea') control = <textarea {...common} rows={4} />;
  else if (type === 'select') control = (
    <select {...common}>
      {options.map(option => <option key={option} value={option}>{labelize(option)}</option>)}
    </select>
  );
  else if (type === 'candidate') control = (
    <select {...common}>
      <option value="">Select candidate</option>
      {candidates.map(item => <option key={item.id} value={item.id}>{item.full_name} — {item.position}</option>)}
    </select>
  );
  else if (type === 'template') control = (
    <select {...common}>
      <option value="">No template</option>
      {templates.map(item => <option key={item.id} value={item.id}>{item.name} v{item.version}</option>)}
    </select>
  );
  else if (type === 'checkbox') control = <input name={name} type="checkbox" checked={Boolean(value)} onChange={onChange} />;
  else control = <input {...common} type={type} min={name === 'rating' ? 1 : undefined} max={name === 'rating' ? 5 : undefined} step={name === 'compensation' || name === 'hours_completed' ? '0.1' : undefined} />;
  return <label className={type === 'textarea' ? 'hr-field hr-field-wide' : 'hr-field'}><span>{label}</span>{control}</label>;
}

function RecordModal({ config, value, onClose, onSave, candidates, templates }) {
  const [form, setForm] = useState(value);
  const change = event => {
    const { name, value: next, type, checked } = event.target;
    const updated = { ...form, [name]: type === 'checkbox' ? checked : next };
    if (name === 'candidate' && next) {
      const candidate = candidates.find(item => item.id === next);
      if (candidate) Object.assign(updated, {
        candidate_name: candidate.full_name, candidate_email: candidate.email,
        role: candidate.position, department: candidate.department,
      });
    }
    setForm(updated);
  };
  return (
    <div className="app-modal-overlay">
      <form className="app-modal app-modal-wide" onSubmit={event => { event.preventDefault(); onSave(form); }}>
        <div className="app-modal-header">
          <div><span><Plus size={20} /></span><div><small>HR record</small><h2>{value.id ? 'Update' : 'Add'} {config.title}</h2></div></div>
          <button type="button" onClick={onClose}><X size={18} /></button>
        </div>
        <div className="app-modal-body hr-form-grid">
          {config.fields.map(field => <Field key={field[0]} field={field} value={form[field[0]]} onChange={change} candidates={candidates} templates={templates} />)}
        </div>
        <div className="app-modal-footer"><button type="button" onClick={onClose}>Cancel</button><button type="submit">Save record</button></div>
      </form>
    </div>
  );
}

function Dashboard() {
  const [stats, setStats] = useState(null);
  useEffect(() => { hrRequest('dashboard').then(setStats); }, []);
  const cards = stats ? [
    ['Candidates', stats.recruitment_total, UserRoundCog, `${stats.recruitment_by_stage?.joined || 0} joined`],
    ['Active interns & volunteers', stats.active_interns_volunteers, Users, `${stats.intern_volunteer_total} total`],
    ['Certificates', stats.certificates_total, Award, 'Across HR and generator'],
    ['Open offers', stats.offers_open, FileText, `${stats.joining_this_month} joining this month`],
  ] : [];
  return (
    <div className="hr-page">
      <header className="hr-page-header"><div><span>People operations</span><h1>HR Dashboard</h1><p>Recruitment, engagement, credentials, and offers in one operational view.</p></div></header>
      <div className="hr-stat-grid">
        {cards.map(([label, total, Icon, hint]) => <article key={label}><Icon size={22} /><strong>{total}</strong><span>{label}</span><small>{hint}</small></article>)}
        {!stats && <div className="hr-loading">Loading HR overview…</div>}
      </div>
      <div className="hr-dashboard-panel">
        <div><LayoutDashboard size={24} /><h2>Hiring pipeline</h2></div>
        <div className="hr-pipeline">
          {Object.entries(stats?.recruitment_by_stage || {}).map(([stage, total]) => (
            <span key={stage}><b>{total}</b>{labelize(stage)}</span>
          ))}
          {stats && Object.keys(stats.recruitment_by_stage || {}).length === 0 && <p>No candidates yet. Import Career applications from Recruitment.</p>}
        </div>
      </div>
    </div>
  );
}

function Policies() {
  const blank = {
    policy_name: '', category: 'Ethics', version: 'v1.0',
    effective_date: new Date().toISOString().slice(0, 10),
    approved_by: 'HR Head', drive_link: '', status: 'draft', content: '',
  };
  const [items, setItems] = useState([]);
  const [editing, setEditing] = useState(null);
  const [query, setQuery] = useState('');
  const load = () => hrRequest('policies').then(data => setItems(Array.isArray(data) ? data : []));
  useEffect(() => { hrRequest('policies').then(data => setItems(Array.isArray(data) ? data : [])); }, []);
  const save = async event => {
    event.preventDefault();
    await hrRequest(`policies${editing.policy_id ? `/${editing.policy_id}` : ''}`, editing.policy_id ? 'PATCH' : 'POST', editing);
    setEditing(null); load();
  };
  const remove = async item => {
    if (!window.confirm(`Delete ${item.policy_id}?`)) return;
    await hrRequest(`policies/${item.policy_id}`, 'DELETE'); load();
  };
  const pdf = item => {
    const doc = new jsPDF();
    doc.setFont('helvetica', 'bold'); doc.setFontSize(20);
    doc.text(item.policy_name, 20, 24);
    doc.setFontSize(10); doc.setTextColor(90);
    doc.text(`${item.policy_id} • ${item.category} • ${item.version} • Effective ${item.effective_date || '—'}`, 20, 33);
    doc.setTextColor(20); doc.setFont('helvetica', 'normal'); doc.setFontSize(11);
    const lines = doc.splitTextToSize(item.content || 'Policy content has not been written yet.', 170);
    doc.text(lines, 20, 48);
    doc.save(`${item.policy_id}-${item.policy_name.replaceAll(' ', '-')}.pdf`);
  };
  const filtered = items.filter(item => JSON.stringify(item).toLowerCase().includes(query.toLowerCase()));
  return (
    <div className="hr-page">
      <header className="hr-page-header"><div><span>Governance</span><h1>HR Policies</h1><p>Create, version, approve, link, and export official policies.</p></div><button className="hr-button" onClick={() => setEditing(blank)}><Plus size={17} />New policy</button></header>
      <div className="hr-toolbar"><div><Search size={17} /><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search policies…" /></div><span>{filtered.length} policies</span></div>
      <div className="hr-table-card"><table><thead><tr><th>Policy ID</th><th>Policy Name</th><th>Category</th><th>Version</th><th>Effective Date</th><th>Approved By</th><th>Drive Link</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>{filtered.map(item => <tr key={item.policy_id}><td>{item.policy_id}</td><td>{item.policy_name}</td><td>{item.category}</td><td>{item.version}</td><td>{formatDate(item.effective_date)}</td><td>{item.approved_by}</td><td>{item.drive_link ? <a href={item.drive_link} target="_blank" rel="noreferrer">Drive Link</a> : '—'}</td><td><span className={`hr-badge ${item.status}`}>{labelize(item.status)} {item.status === 'active' ? '✓' : item.status === 'draft' ? '📝' : ''}</span></td><td><div className="hr-row-actions"><button title="Edit" onClick={() => setEditing(item)}><FileText size={15} /></button><button title="Generate PDF" onClick={() => pdf(item)}><Award size={15} /></button><button className="danger" title="Delete" onClick={() => remove(item)}><Trash2 size={15} /></button></div></td></tr>)}</tbody>
      </table></div>
      {editing && <div className="app-modal-overlay"><form className="app-modal app-modal-wide" onSubmit={save}><div className="app-modal-header"><div><span><FileText size={20} /></span><div><small>Policy editor</small><h2>{editing.policy_id || 'New HR Policy'}</h2></div></div><button type="button" onClick={() => setEditing(null)}><X size={18} /></button></div><div className="app-modal-body hr-form-grid">
        {[['policy_name','Policy Name'],['category','Category'],['version','Version'],['effective_date','Effective Date','date'],['approved_by','Approved By'],['drive_link','Drive Link','url']].map(([name,label,type='text']) => <label className="hr-field" key={name}><span>{label}</span><input type={type} required={name === 'policy_name'} value={editing[name] || ''} onChange={e => setEditing({...editing,[name]:e.target.value})} /></label>)}
        <label className="hr-field"><span>Status</span><select value={editing.status} onChange={e => setEditing({...editing,status:e.target.value})}><option value="active">Active</option><option value="draft">Draft</option><option value="archived">Archived</option></select></label>
        <label className="hr-field hr-field-wide"><span>Policy content</span><textarea rows={16} value={editing.content || ''} onChange={e => setEditing({...editing,content:e.target.value})} placeholder="Write the full policy here…" /></label>
      </div><div className="app-modal-footer"><button type="button" onClick={() => setEditing(null)}>Cancel</button><button type="submit">Save policy</button></div></form></div>}
    </div>
  );
}

function MailTemplates() {
  const [items, setItems] = useState([]);
  const [editing, setEditing] = useState(null);
  const [notice, setNotice] = useState('');
  const load = () => hrRequest('mail-templates').then(data => setItems(Array.isArray(data) ? data : []));
  useEffect(() => { hrRequest('mail-templates').then(data => setItems(Array.isArray(data) ? data : [])); }, []);
  const save = async event => {
    event.preventDefault();
    const result = await hrRequest(`mail-templates/${editing.template_key}`, 'PATCH', editing);
    if (result?.detail || result?.error) {
      setNotice(result.detail || result.error);
      return;
    }
    setEditing(null); setNotice('Email template saved.'); load();
  };
  const preview = item => {
    const replace = value => String(value || '')
      .replaceAll('{{candidate_name}}', 'Ahan Sardar')
      .replaceAll('{{candidate_email}}', 'ahansardarvis@gmail.com')
      .replaceAll('{{phase_label}}', item.template_key === 'pre_joining' ? 'Pre-joining' : 'Post-joining')
      .replaceAll('{{upload_url}}', 'https://admin.tiesverse.com/candidate-documents/example');
    const uploadButton = `<a href="#" style="display:inline-block;padding:13px 22px;border-radius:8px;text-decoration:none;font-weight:700;background:${item.primary_color || '#3525cd'};color:${item.button_text_color || '#ffffff'}">${replace(item.button_text)}</a>`;
    const customHtml = replace(item.custom_html)
      .replaceAll('{{upload_button}}', uploadButton)
      .replaceAll('{{primary_color}}', item.primary_color || '#3525cd')
      .replaceAll('{{background_color}}', item.background_color || '#f3f4fa')
      .replaceAll('{{card_color}}', item.card_color || '#ffffff')
      .replaceAll('{{text_color}}', item.text_color || '#1b1b1f')
      .replaceAll('{{button_text_color}}', item.button_text_color || '#ffffff')
      .replaceAll('{{font_family}}', item.font_family || 'Arial, sans-serif');
    return { ...item, heading: replace(item.heading), body: replace(item.body), button_text: replace(item.button_text), footer: replace(item.footer), custom_html: customHtml };
  };
  return <div className="hr-page">
    <header className="hr-page-header"><div><span>Candidate communications</span><h1>Email Templates</h1><p>Edit the emails sent by the pre-joining and post-joining document buttons.</p></div></header>
    {notice && <div className="hr-notice"><Check size={16} />{notice}<button onClick={() => setNotice('')}><X size={15} /></button></div>}
    <div className="hr-mail-grid">{items.map(item => {
      const sample = preview(item);
      return <article key={item.template_key} className="hr-mail-card" style={{ background: item.background_color || '#f3f4fa', fontFamily: item.font_family || 'Arial, sans-serif' }}>
        <div><span className="hr-badge">{labelize(item.template_key)}</span><button className="hr-button secondary" onClick={() => setEditing(item)}><FileText size={15} />Edit template</button></div>
        {Number(item.html_mode) === 1
          ? <iframe className="hr-html-preview" title={`${item.name} preview`} sandbox="" srcDoc={sample.custom_html} />
          : <div className="hr-visual-preview" style={{ background: item.card_color || '#fff', color: item.text_color || '#1b1b1f' }}><small>{item.subject}</small><h2 style={{ color: item.text_color }}>{sample.heading}</h2><p style={{ color: item.text_color }}>{sample.body}</p><button className="hr-mail-preview-button" style={{ background: item.primary_color, color: item.button_text_color }}>{sample.button_text}</button><footer style={{ color: item.text_color }}>{sample.footer}</footer></div>}
      </article>;
    })}</div>
    <p className="hr-template-help">Available placeholders: <code>{'{{candidate_name}}'}</code>, <code>{'{{candidate_email}}'}</code>, <code>{'{{phase_label}}'}</code>, <code>{'{{upload_url}}'}</code>, and <code>{'{{upload_button}}'}</code>.</p>
    {editing && <div className="app-modal-overlay"><form className="app-modal app-modal-wide" onSubmit={save}><div className="app-modal-header"><div><span><Mail size={20} /></span><div><small>Email editor</small><h2>{editing.name}</h2></div></div><button type="button" onClick={() => setEditing(null)}><X size={18} /></button></div>
      <div className="app-modal-body hr-form-grid">
        {[['name','Template name'],['sender_name','Sender name'],['subject','Subject'],['heading','Email heading'],['button_text','Button text']].map(([name,label]) => <label className="hr-field" key={name}><span>{label}</span><input required={name !== 'sender_name'} value={editing[name] || ''} onChange={e => setEditing({...editing,[name]:e.target.value})} /></label>)}
        <label className="hr-field"><span>Font family</span><select value={editing.font_family || 'Arial, sans-serif'} onChange={e => setEditing({...editing,font_family:e.target.value})}><option value="Arial, sans-serif">Arial</option><option value="Georgia, serif">Georgia</option><option value="'Trebuchet MS', sans-serif">Trebuchet MS</option><option value="'Courier New', monospace">Courier New</option><option value="Verdana, sans-serif">Verdana</option></select></label>
        {[['primary_color','Primary / button'],['background_color','Background'],['card_color','Card'],['text_color','Text'],['button_text_color','Button text']].map(([name,label]) => <label className="hr-field hr-color-field" key={name}><span>{label}</span><div><input type="color" value={editing[name] || '#ffffff'} onChange={e => setEditing({...editing,[name]:e.target.value})} /><input value={editing[name] || ''} pattern="#[0-9a-fA-F]{6}" onChange={e => setEditing({...editing,[name]:e.target.value})} /></div></label>)}
        <label className="hr-field hr-field-wide"><span>Email body</span><textarea rows={8} required value={editing.body || ''} onChange={e => setEditing({...editing,body:e.target.value})} /></label>
        <label className="hr-field hr-field-wide"><span>Footer</span><textarea rows={3} value={editing.footer || ''} onChange={e => setEditing({...editing,footer:e.target.value})} /></label>
        <label className="app-switch hr-field-wide"><input type="checkbox" checked={Boolean(Number(editing.html_mode))} onChange={e => setEditing({...editing,html_mode:e.target.checked ? 1 : 0})} /><span><strong>Use custom HTML</strong><small>Send your HTML instead of the visual template layout.</small></span></label>
        {Boolean(Number(editing.html_mode)) && <label className="hr-field hr-field-wide"><span>Custom HTML code</span><textarea className="hr-code-editor" rows={18} required value={editing.custom_html || ''} onChange={e => setEditing({...editing,custom_html:e.target.value})} placeholder={'<div style="background:{{background_color}}">\\n  <h1>Hello {{candidate_name}}</h1>\\n  {{upload_button}}\\n</div>'} /></label>}
      </div><div className="app-modal-footer"><button type="button" onClick={() => setEditing(null)}>Cancel</button><button type="submit">Save template</button></div></form></div>}
  </div>;
}

function RecordsSection({ initialConfig, isOffers = false }) {
  const [mode, setMode] = useState('records');
  const config = isOffers && mode === 'templates' ? templateConfig : initialConfig;
  const [items, setItems] = useState([]);
  const [candidates, setCandidates] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [query, setQuery] = useState('');
  const [modal, setModal] = useState(null);
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [linkedCertificates, setLinkedCertificates] = useState({});

  const endpoint = config.endpoint;
  const load = async () => {
    const data = await hrRequest(config.endpoint);
    setItems(Array.isArray(data) ? data : (data?.results || []));
    setLoading(false);
  };
  useEffect(() => {
    let active = true;
    hrRequest(endpoint).then(data => {
      if (!active) return;
      setItems(Array.isArray(data) ? data : (data?.results || []));
      setLoading(false);
    });
    return () => { active = false; };
  }, [endpoint]);
  useEffect(() => {
    if (initialConfig.endpoint !== 'offer-letters') return;
    hrRequest('certificates').then(data => {
      const records = Array.isArray(data) ? data : [];
      setLinkedCertificates(Object.fromEntries(
        records
          .filter(item => item.source_record_type === 'offer')
          .map(item => [String(item.source_record_id), item.certificate_number])
      ));
    });
  }, [initialConfig.endpoint, items]);
  useEffect(() => {
    if (isOffers) {
      hrRequest('recruitment').then(data => setCandidates(Array.isArray(data) ? data : data?.results || []));
      hrRequest('offer-templates').then(data => setTemplates(Array.isArray(data) ? data : data?.results || []));
    }
  }, [isOffers, mode]);

  const filtered = useMemo(() => {
    const needle = query.toLowerCase();
    return items.filter(item => !needle || Object.values(item).some(value => String(value ?? '').toLowerCase().includes(needle)));
  }, [items, query]);

  const save = async form => {
    const payload = Object.fromEntries(Object.entries(form).map(([key, val]) => [key, val === '' ? null : val]));
    ['external_application_id', 'phone', 'department', 'source', 'assigned_to', 'notes', 'certificate_number', 'holder_email', 'source_record_type', 'source_record_id', 'document_url', 'terms_template'].forEach(key => {
      if (key in form && form[key] === '') payload[key] = '';
    });
    const result = await hrRequest(`${config.endpoint}${form.id ? `/${form.id}` : ''}`, form.id ? 'PATCH' : 'POST', payload);
    if (result?.error || result?.detail || Object.values(result || {}).some(value => Array.isArray(value))) {
      setNotice(result?.detail || result?.error || 'Please check the form values.');
      return;
    }
    setModal(null); setNotice('Record saved.'); load();
  };
  const remove = async item => {
    if (item.source_system === 'certificate_generator') return;
    if (!window.confirm('Delete this HR record? This cannot be undone.')) return;
    await hrRequest(`${config.endpoint}/${item.id}`, 'DELETE');
    load();
  };
  const syncCareer = async () => {
    const result = await hrRequest('recruitment/import-career', 'POST');
    setNotice(result.detail || `Career sync complete: ${result.created || 0} created, ${result.updated || 0} updated.`);
    load();
  };
  const markSent = async item => {
    await hrRequest(`offer-letters/${item.id}/mark_sent`, 'POST');
    setNotice('Offer marked as sent and candidate pipeline updated.');
    load();
  };
  const sendDocumentLink = async (item, phase) => {
    const result = await hrRequest(`recruitment/${item.id}/send-document-link`, 'POST', { phase });
    setNotice(`${result.message || 'Document request created'}${result.emailed ? '' : ` Link: ${result.upload_url || ''}`}`);
  };

  const Icon = config.icon || (mode === 'templates' ? FileBadge : BriefcaseBusiness);
  return (
    <div className="hr-page">
      <header className="hr-page-header">
        <div><span>HR operations</span><h1>{config.title}</h1><p>{config.subtitle || initialConfig.subtitle}</p></div>
        <div className="hr-header-actions">
          {initialConfig.endpoint === 'recruitment' && <button className="hr-button secondary" onClick={syncCareer}><RefreshCw size={17} />Import Career applications</button>}
          <button className="hr-button" onClick={() => setModal({ ...config.defaults })}><Plus size={17} />Add record</button>
        </div>
      </header>
      {isOffers && <div className="hr-segmented"><button className={mode === 'records' ? 'active' : ''} onClick={() => setMode('records')}>Offer log</button><button className={mode === 'templates' ? 'active' : ''} onClick={() => setMode('templates')}>Templates</button></div>}
      {notice && <div className="hr-notice"><Check size={16} />{notice}<button onClick={() => setNotice('')}><X size={15} /></button></div>}
      <div className="hr-toolbar">
        <div><Search size={17} /><input value={query} onChange={e => setQuery(e.target.value)} placeholder={`Search ${config.title.toLowerCase()}…`} /></div>
        <span>{filtered.length} records</span>
      </div>
      <div className="hr-table-card">
        <table>
          <thead><tr>{config.columns.map(column => <th key={column[0]}>{column[1]}</th>)}<th>Actions</th></tr></thead>
          <tbody>
            {filtered.map(item => (
              <tr key={item.id}>
                {config.columns.map(([key, , type]) => <td key={key}>
                  {type === 'badge' ? <span className={`hr-badge ${item[key]}`}>{labelize(item[key])}</span>
                    : type === 'date' ? formatDate(item[key])
                    : type === 'boolean' ? (item[key] ? 'Yes' : 'No')
                    : key === 'certificate_number' ? (linkedCertificates[String(item.id)] || 'Not generated')
                    : key === 'source_system' ? labelize(item[key] || 'hr')
                    : item[key] ?? '—'}
                </td>)}
                <td><div className="hr-row-actions">
                  {initialConfig.endpoint === 'recruitment' && <button title="Send pre-joining document link" onClick={() => sendDocumentLink(item, 'pre_joining')}><Mail size={15} /></button>}
                  {initialConfig.endpoint === 'recruitment' && <button title="Send post-joining document link" onClick={() => sendDocumentLink(item, 'post_joining')}><Send size={15} /></button>}
                  {isOffers && mode === 'records' && !['sent', 'accepted'].includes(item.status) && <button title="Mark sent" onClick={() => markSent(item)}><Send size={15} /></button>}
                  {item.source_system !== 'certificate_generator' && <button title="Edit" onClick={() => setModal(item)}><FileText size={15} /></button>}
                  {item.source_system !== 'certificate_generator' && <button className="danger" title="Delete" onClick={() => remove(item)}><Trash2 size={15} /></button>}
                </div></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!loading && filtered.length === 0 && <div className="hr-empty"><Icon size={30} /><strong>No records found</strong><span>Add the first record to start this HR register.</span></div>}
        {loading && <div className="hr-loading">Loading records…</div>}
      </div>
      {modal && <RecordModal config={config} value={modal} onClose={() => setModal(null)} onSave={save} candidates={candidates} templates={templates} />}
    </div>
  );
}

export default function HRPortal({ section = 'dashboard' }) {
  if (section === 'dashboard') return <Dashboard />;
  if (section === 'policies') return <Policies />;
  if (section === 'mail-templates') return <MailTemplates />;
  return <RecordsSection initialConfig={sections[section]} isOffers={section === 'offers'} />;
}
