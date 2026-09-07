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
      setReview({ file, name: analysed?.name || file.name.replace(/\.pdf$/i, ''), report: analysed?.report || {} });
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
      const result = await importCertificatePdf(review.file, { name: review.name, onProgress: setProgress });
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
        const fields = r.fields || [];
        const missing = r.fonts_missing || [];
        return (
          <div className="certificate-import-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget && !uploading) setReview(null); }}>
            <div className="certificate-import-review" role="dialog" aria-modal="true" aria-label="Import review">
              <header>
                <strong>{fields.length ? `Found ${fields.length} field${fields.length === 1 ? '' : 's'} in the design` : (r.flattened ? 'No text layer in this PDF' : 'No placeholders found')}</strong>
                <span>
                  {fields.length
                    ? 'Each becomes a text field at exactly that spot, in that font, size and alignment. The placeholder words are removed from the artwork.'
                    : r.flattened
                      ? 'The PDF is flattened (text became pixels), so nothing can be detected. In Canva, download as PDF with "Flatten PDF" unticked. It can still be used as a blank artwork.'
                      : `The design has ${r.text_lines || 0} lines of text but none look like placeholders (NAME HERE, WEBINAR TITLE, {{date}}, [Speaker]). It will be imported as a blank artwork and fields placed by hand.`}
                </span>
              </header>
              <label className="certificate-field is-wide"><span>Template name</span><input value={review.name} onChange={(event) => setReview({ ...review, name: event.target.value })} /></label>
              {fields.length > 0 && (
                <ul className="certificate-import-fields">
                  {fields.map((f, i) => (
                    <li key={i}>
                      <code>{f.content}</code>
                      <span>found as “{f.found}”</span>
                      <em>{f.font}{f.bold ? ' Bold' : ''}{f.italic ? ' Italic' : ''} · {f.size} pt · {f.align}{f.page > 1 ? ` · page ${f.page}` : ''}</em>
                      {!f.font_matched && f.variable !== 'qr' && <b className="is-missing">font not uploaded, Helvetica for now</b>}
                    </li>
                  ))}
                </ul>
              )}
              {missing.length > 0 && (
                <p className="certificate-import-note">
                  Fonts used in the design but not in the studio yet: <strong>{missing.join(', ')}</strong>. Upload them in the editor (Upload font) and the fields will switch to them; until then those fields render in Helvetica.
                </p>
              )}
              <footer>
                <button type="button" className="certificate-secondary-action" disabled={uploading} onClick={() => setReview(null)}>Cancel</button>
                {fields.length > 0 && <button type="button" className="certificate-secondary-action" disabled={uploading} onClick={uploadAsIs} title="Keep the artwork exactly as exported, no fields">Import without fields</button>}
                <button type="button" className="certificate-primary-action" disabled={uploading} onClick={fields.length ? confirmImport : uploadAsIs}>
                  {uploading ? 'Importing…' : fields.length ? `Import with ${fields.length} field${fields.length === 1 ? '' : 's'}` : 'Import artwork'}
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
