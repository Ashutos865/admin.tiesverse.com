import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, FileUp, LoaderCircle, ShieldCheck } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { API_URL } from '../../apiClient';
import './HRPortal.css';

export default function CandidateDocuments() {
  const { token } = useParams();
  const [request, setRequest] = useState(null);
  const [error, setError] = useState('');
  const [uploading, setUploading] = useState('');
  const [done, setDone] = useState(false);
  const load = useCallback(() => fetch(`${API_URL}/api/hr/public/document-request/${token}/`).then(async response => {
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail);
    setRequest(data);
  }).catch(err => setError(err.message)), [token]);
  useEffect(() => { load(); }, [load]);
  const upload = async (type, file) => {
    if (!file) return;
    setUploading(type); setError('');
    const form = new FormData(); form.append('document_type', type); form.append('file', file);
    const response = await fetch(`${API_URL}/api/hr/public/document-request/${token}/upload/`, { method: 'POST', body: form });
    const data = await response.json();
    if (!response.ok) setError(data.detail || 'Upload failed.');
    else load();
    setUploading('');
  };
  const submit = async () => {
    const response = await fetch(`${API_URL}/api/hr/public/document-request/${token}/submit/`, { method: 'POST' });
    if (response.ok) setDone(true);
  };
  if (error && !request) return <main className="candidate-doc-page"><div className="candidate-doc-card"><ShieldCheck size={36} /><h1>Document submission</h1><p>{error}</p></div></main>;
  if (!request) return <main className="candidate-doc-page"><LoaderCircle className="certificate-spin" /></main>;
  if (done || request.status === 'submitted') return <main className="candidate-doc-page"><div className="candidate-doc-card success"><CheckCircle2 size={44} /><h1>Documents submitted</h1><p>Thank you. The Tiesverse HR team has been notified.</p></div></main>;
  const uploadedTypes = new Set(request.documents.map(item => item.document_type));
  return <main className="candidate-doc-page"><div className="candidate-doc-card">
    <div className="candidate-doc-brand">Tiesverse HR</div><ShieldCheck size={34} /><h1>{request.phase === 'pre_joining' ? 'Pre-joining' : 'Post-joining'} documents</h1><p>Hi {request.candidate_name}, upload each requested document securely. PDF, JPG, PNG, or WebP; maximum 10 MB per file.</p>
    {error && <div className="hr-notice">{error}</div>}
    <div className="candidate-doc-list">{request.requirements.map(type => <label key={type} className={uploadedTypes.has(type) ? 'uploaded' : ''}><span>{uploadedTypes.has(type) ? <CheckCircle2 size={18} /> : <FileUp size={18} />}<b>{type}</b></span><input type="file" accept=".pdf,.jpg,.jpeg,.png,.webp" disabled={uploading === type} onChange={e => upload(type, e.target.files?.[0])} /> <em>{uploading === type ? 'Uploading…' : uploadedTypes.has(type) ? 'Replace' : 'Choose file'}</em></label>)}</div>
    <button className="hr-button candidate-submit" disabled={uploadedTypes.size < request.requirements.length} onClick={submit}>Submit documents</button>
  </div></main>;
}
