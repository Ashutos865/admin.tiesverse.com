import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Award, Cloud, FileText, LoaderCircle, Plus, Trash2, Upload } from 'lucide-react';
import {
  CERTIFICATE_BACKEND,
  deleteCertificateTemplate,
  listCertificateTemplates,
  importCertificatePdf,
  uploadCertificateTemplate,
} from './certificateApi';
import './Certificates.css';

const CertificateTemplates = () => {
  const [templates, setTemplates] = useState([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState('');
  // The uploaded PDF is analysed first; what was found is shown before
  // anything is stored, so a wrong export is caught here, not in the editor.
  const [review, setReview] = useState(null);   // { file, name, report }
  const [deleting, setDeleting] = useState('');
  const inputRef = useRef(null);
  const navigate = useNavigate();

  useEffect(() => {
    listCertificateTemplates()
      .then(setTemplates)
      .catch((caught) => setError(caught?.message || 'Could not load templates.'))
      .finally(() => setLoading(false));
  }, []);

  const handleUpload = async (file) => {
    if (!file) return;
    if (file.type !== 'application/pdf' && !file.name.toLowerCase().endsWith('.pdf')) {
      setError('Choose a PDF exported from Canva or another design tool.');
      return;
    }
    setUploading(true);
    setProgress(3);
    setError('');
    try {
      // Analyse only: which placeholders the design carries, in which fonts.
      const analysed = await importCertificatePdf(file, { dryRun: true, onProgress: setProgress });
      setProgress(0);
      const report = analysed?.report || {};
      // Pre-tick what was recognised as a placeholder; the person adds the rest.
      const selection = Object.fromEntries((report.lines || []).filter((l) => l.suggested).map((l) => [l.key, l.suggested]));
      // A "GOES HERE" continuation line belongs to the field above it.
      (report.fields || []).forEach((f) => (f.keys || []).forEach((k) => { selection[k] = f.variable; }));
      setReview({ file, name: analysed?.name || file.name.replace(/\.pdf$/i, ''), report, selection, initial: { ...selection } });
    } catch (caught) {
      setError(caught?.message || 'The PDF could not be read.');
      setProgress(0);
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = '';
    }
  };

  // Store it: the cleaned artwork plus the detected fields (or, for a design
  // without placeholders, the artwork alone exactly as before).
  const confirmImport = async () => {
    if (!review) return;
    setUploading(true);
    setProgress(5);
    setError('');
    try {
      const selection = Object.fromEntries(Object.entries(review.selection || {}).filter(([, v]) => v));
      const substitutions = Object.fromEntries(Object.entries(review.substitutions || {}).filter(([, v]) => v));
      const result = await importCertificatePdf(review.file, { name: review.name, selection, substitutions, onProgress: setProgress });
      setProgress(100);
      setReview(null);
      navigate(`/certificates/templates/${result.template.id}/editor`);
    } catch (caught) {
      setError(caught?.message || 'Template import failed.');
      setProgress(0);
    } finally {
      setUploading(false);
    }
  };

  // The old path, kept for a design the importer should leave alone entirely.
  const uploadAsIs = async () => {
    if (!review) return;
    setUploading(true);
    setProgress(5);
    setError('');
    try {
      const template = await uploadCertificateTemplate(review.file, setProgress);
      setProgress(100);
      setReview(null);
      navigate(`/certificates/templates/${template.id}/editor`);
    } catch (caught) {
      setError(caught?.message || 'Template upload failed.');
      setProgress(0);
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (template) => {
    if (!window.confirm(`Delete "${template.name}" and its generated files?`)) return;
    setDeleting(template.id);
    setError('');
    try {
      await deleteCertificateTemplate(template.id);
      setTemplates((current) => current.filter((item) => item.id !== template.id));
    } catch (caught) {
      setError(caught?.message || 'Could not delete template.');
    } finally {
      setDeleting('');
    }
  };

  return (
    <section className="certificate-page">
      <header className="certificate-page-header">
        <div>
          <span className="certificate-eyebrow">Document automation</span>
          <h1>Certificate Generator</h1>
          <p>Upload designed PDFs, position reusable fields, and generate personalized certificates at scale.</p>
        </div>
        <span className="certificate-service-badge"><Cloud size={14} /> Connected to Render</span>
      </header>

      <button
        type="button"
        className={`certificate-upload-zone ${uploading ? 'is-busy' : ''}`}
        onClick={() => inputRef.current?.click()}
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault();
          handleUpload(event.dataTransfer.files?.[0]);
        }}
        disabled={uploading}
      >
        <input ref={inputRef} type="file" accept="application/pdf,.pdf" hidden onChange={(event) => handleUpload(event.target.files?.[0])} />
        <span className="certificate-upload-icon">{uploading ? <LoaderCircle className="certificate-spin" /> : <Upload />}</span>
        <strong>{uploading ? 'Preparing template…' : 'Upload certificate PDF'}</strong>
        <small>Type placeholders in the design where values go (NAME HERE, WEBINAR TITLE, DATE HERE, SPEAKER NAME, {'{{'}date{'}}'}) and export as PDF with “Flatten PDF” off: each becomes a field at that spot, in that font and size.</small>
        {uploading && <span className="certificate-progress"><i style={{ width: `${progress}%` }} /></span>}
      </button>

      <div className="certificate-section-heading">
        <div>
          <h2>Templates</h2>
          <p>{templates.length} reusable template{templates.length === 1 ? '' : 's'}</p>
        </div>
        <button type="button" onClick={() => inputRef.current?.click()} disabled={uploading}><Plus size={16} /> New template</button>
      </div>

      {error && <div className="certificate-alert is-error">{error}</div>}

      {loading ? (
        <div className="certificate-empty"><LoaderCircle className="certificate-spin" /> Waking the certificate service…</div>
      ) : templates.length === 0 ? (
        <div className="certificate-empty">
          <Award size={34} />
          <strong>No templates yet</strong>
          <span>Upload your first certificate PDF to open the editor.</span>
        </div>
      ) : (
        <div className="certificate-template-grid">
          {templates.map((template) => (
            <article className="certificate-template-card" key={template.id}>
              <button type="button" className="certificate-template-main" onClick={() => navigate(`/certificates/templates/${template.id}/editor`)}>
                <span><FileText size={24} /></span>
                <h3>{template.name}</h3>
                <p>{template.page_count} page{template.page_count === 1 ? '' : 's'} · {template.status}</p>
                <small>{template.original_filename}</small>
              </button>
              <footer>
                <button type="button" onClick={() => navigate(`/certificates/templates/${template.id}/generate`)}>Generate</button>
                <button type="button" className="is-danger" disabled={deleting === template.id} onClick={() => handleDelete(template)}>
                  <Trash2 size={15} /> {deleting === template.id ? 'Deleting…' : 'Delete'}
                </button>
              </footer>
            </article>
          ))}
        </div>
      )}

      <p className="certificate-backend-note">API: {CERTIFICATE_BACKEND}</p>
      {review && (() => {
        const r = review.report || {};
        const lines = r.lines || [];
        const selection = review.selection || {};
        const chosen = Object.entries(selection).filter(([, v]) => v);
        const count = chosen.length;
        const fetched = Object.keys(r.fonts_fetched || {});
        const missing = (r.fonts_not_found || r.fonts_missing || []).filter((family) => lines.some((l) => selection[l.key] && l.font === family));
        // Unticking remembers what the line was, so ticking it again restores
        // it; a fresh tick takes the recognised variable, else the ticked line
        // just above (a second title line), else the last one chosen.
        const previous = review.previous || {};
        const setLine = (key, variable) => setReview({
          ...review,
          selection: { ...selection, [key]: variable },
          previous: variable ? previous : { ...previous, [key]: selection[key] || '' },
        });
        const defaultFor = (line, index) => previous[line.key] || line.suggested || (index > 0 && selection[lines[index - 1].key]) || review.lastVariable || 'name';
        return (
          <div className="certificate-import-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget && !uploading) setReview(null); }}>
            <div className="certificate-import-review" role="dialog" aria-modal="true" aria-label="Import review">
              <header>
                <strong>
                  {r.flattened ? 'No text layer in this PDF'
                    : count ? `${count} field${count === 1 ? '' : 's'} will be created from the design`
                      : `Which of these ${lines.length} lines change per certificate?`}
                </strong>
                <span>
                  {r.flattened
                    ? 'The PDF is flattened (text became pixels), so nothing can be read from it. In Canva, download as PDF with "Flatten PDF" unticked. It can still be used as a blank artwork.'
                    : 'Tick the lines that hold a value that changes — the sample name, the webinar title, the date — and say what each is. Each becomes a field at exactly that spot, in that font, size and alignment, and the sample words are removed from the artwork. Everything unticked stays as it is.'}
                </span>
              </header>
              <label className="certificate-field is-wide"><span>Template name</span><input value={review.name} onChange={(event) => setReview({ ...review, name: event.target.value })} /></label>
              {lines.length > 0 && (
                <div className="certificate-import-tools">
                  <button type="button" className="certificate-secondary-action" disabled={uploading}
                    title="Every line of text becomes an object you can move, resize and restyle; the words stay as they are"
                    onClick={() => setReview({ ...review, selection: Object.fromEntries(lines.map((l) => [l.key, selection[l.key] || 'text'])) })}>
                    Make all text editable
                  </button>
                  <button type="button" className="certificate-secondary-action" disabled={uploading}
                    onClick={() => setReview({ ...review, selection: { ...(review.initial || {}) }, previous: {} })}>
                    Only placeholders
                  </button>
                  <small>Text is what can be edited here. Images, shapes, lines and signatures stay as artwork; change those in Canva and export again.</small>
                </div>
              )}
              {lines.length > 0 && (
                <ul className="certificate-import-lines">
                  {lines.map((l, index) => {
                    const variable = selection[l.key] || '';
                    return (
                      <li key={l.key} className={variable ? 'is-field' : ''}>
                        <input type="checkbox" checked={!!variable} aria-label={`Use “${l.text}” as a field`}
                          onChange={(event) => setLine(l.key, event.target.checked ? defaultFor(l, index) : '')} />
                        <div className="certificate-import-line-text">
                          <span title={l.text}>{l.text}</span>
                          <small>{l.font}{l.bold ? ' Bold' : ''}{l.italic ? ' Italic' : ''} · {Math.round(l.size * 2) / 2} pt · {l.align}{l.page > 1 ? ` · page ${l.page}` : ''}{variable && (r.fonts_not_found || r.fonts_missing || []).includes(l.font) ? ' · font not uploaded, Helvetica for now' : ''}</small>
                        </div>
                        <select value={variable} disabled={!variable} aria-label="Field" onChange={(event) => setReview({ ...review, lastVariable: event.target.value, selection: { ...selection, [l.key]: event.target.value } })}>
                          <option value="">— keep as artwork —</option>
                          <option value="text">editable text (keep the words)</option>
                          {['name', 'title', 'date', 'speakers', 'cert_id', 'qr', 'organization', 'role', 'duration', 'score'].map((v) => <option key={v} value={v}>{v === 'cert_id' ? 'certificate id' : v === 'qr' ? 'QR code' : v}</option>)}
                          {variable && !['text', 'name', 'title', 'date', 'speakers', 'cert_id', 'qr', 'organization', 'role', 'duration', 'score'].includes(variable) && <option value={variable}>{variable}</option>}
                        </select>
                      </li>
                    );
                  })}
                </ul>
              )}
              {fetched.length > 0 && (
                <p className="certificate-import-note is-ok">
                  Fonts the design uses were fetched into the studio from Google Fonts: <strong>{fetched.join(', ')}</strong>. The fields keep their faces.
                </p>
              )}
              {missing.length > 0 && (
                <div className="certificate-import-note">
                  <p style={{ margin: '0 0 8px' }}>
                    These fonts are used by chosen lines but are not on Google Fonts (a Canva-only face, usually), so the studio cannot fetch them: <strong>{missing.join(', ')}</strong>.
                    Pick a similar free font to stand in, or upload the real font file later in the editor (Upload font).
                  </p>
                  {missing.map((family) => {
                    const standIns = r.stand_ins || {};
                    const current = (review.substitutions || {})[family] || '';
                    return (
                      <label key={family} className="certificate-import-standin">
                        <span>{family} → use instead</span>
                        <select value={current} onChange={(event) => setReview({ ...review, substitutions: { ...(review.substitutions || {}), [family]: event.target.value } })}>
                          <option value="">Helvetica for now</option>
                          {Object.entries(standIns).map(([group, names]) => (
                            <optgroup key={group} label={group === 'script' ? 'Script / signature' : group === 'serif' ? 'Serif' : 'Sans'}>
                              {names.map((n) => <option key={n} value={n}>{n}</option>)}
                            </optgroup>
                          ))}
                        </select>
                      </label>
                    );
                  })}
                </div>
              )}
              <footer>
                <button type="button" className="certificate-secondary-action" disabled={uploading} onClick={() => setReview(null)}>Cancel</button>
                {count > 0 && <button type="button" className="certificate-secondary-action" disabled={uploading} onClick={uploadAsIs} title="Keep the artwork exactly as exported, no fields">Import without fields</button>}
                <button type="button" className="certificate-primary-action" disabled={uploading} onClick={count ? confirmImport : uploadAsIs}>
                  {uploading ? 'Importing…' : count ? `Import with ${count} field${count === 1 ? '' : 's'}` : 'Import artwork'}
                </button>
              </footer>
            </div>
          </div>
        );
      })()}
    </section>
  );
};

export default CertificateTemplates;
