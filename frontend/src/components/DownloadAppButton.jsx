import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { Download, Loader2, ShieldCheck, Smartphone, X } from 'lucide-react';
import { downloadApp, getAppInfo } from '../apiClient';
import './DownloadAppButton.css';

export default function DownloadAppButton() {
  const [info, setInfo] = useState(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    getAppInfo()
      .then((result) => {
        if (active && result?.available && !result.error) setInfo(result);
      })
      .catch(() => {});
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    const closeOnEscape = (event) => {
      if (event.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [open]);

  if (!info) return null;

  const startDownload = async () => {
    setBusy(true);
    setError('');
    try {
      await downloadApp();
    } catch {
      setError('The download could not start. Check your connection and try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <button
        type="button"
        className="tv-download-app-button"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        aria-expanded={open}
      >
        <Download size={17} />
        Download app
      </button>

      {open && createPortal((
        <div className="download-app-backdrop" onMouseDown={() => setOpen(false)}>
          <section
            className="download-app-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="download-app-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <header className="download-app-dialog__header">
              <span className="download-app-dialog__icon"><Smartphone size={21} /></span>
              <div>
                <h2 id="download-app-title">Tiesverse HQ for Android</h2>
                <p>Version {info.version} · {info.size_mb} MB</p>
              </div>
              <button type="button" className="download-app-dialog__close" onClick={() => setOpen(false)} aria-label="Close download dialog">
                <X size={20} />
              </button>
            </header>

            <div className="download-app-dialog__body">
              <div className="download-app-dialog__trust">
                <ShieldCheck size={20} />
                <span>Production build signed by Tiesverse Foundation</span>
              </div>
              <p>Use the same Tiesverse account you use on this dashboard.</p>
              <ol>
                <li>Open this dashboard on your Android phone and tap Download below.</li>
                <li>If Android asks, allow installs from your browser.</li>
                <li>If an older Tiesverse Content app is present, Android will show <strong>Update</strong>.</li>
              </ol>

              {error && <div className="download-app-dialog__error" role="alert">{error}</div>}

              <button type="button" className="download-app-dialog__download" onClick={startDownload} disabled={busy}>
                {busy ? <Loader2 size={18} className="download-app-spin" /> : <Download size={18} />}
                {busy ? 'Preparing download…' : 'Download signed APK'}
              </button>

              <p className="download-app-dialog__checksum">
                SHA-256<br />{info.sha256}
              </p>
            </div>
          </section>
        </div>
      ), document.body)}
    </>
  );
}
