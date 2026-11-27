import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import { fetchCertificateAssetBuffer, listCertificateFonts } from './certificateApi';
import { FIT_WARN_PT, fitReportFor } from './certificateTextObjects';

// Load the template's uploaded fonts into the browser once, so the fit rule
// measures with the real faces (the same files the PDF renderer uses).
let fontsPromise = null;
const ensureFonts = () => {
  if (fontsPromise) return fontsPromise;
  fontsPromise = (async () => {
    if (typeof FontFace === 'undefined' || !document.fonts) return;
    const fonts = await listCertificateFonts().catch(() => []);
    await Promise.allSettled(fonts.filter((f) => f.file_url && !document.fonts.check(`12px "${f.family}"`)).map(async (font) => {
      const face = new FontFace(font.family, await fetchCertificateAssetBuffer(font.file_url));
      await face.load();
      document.fonts.add(face);
    }));
  })();
  return fontsPromise;
};

export default function CertificateFitReport({ template, rows, rowLabel }) {
  const [fontsReady, setFontsReady] = useState(false);
  useEffect(() => { ensureFonts().finally(() => setFontsReady(true)); }, []);
  const report = useMemo(
    () => (template && rows?.length ? fitReportFor(template, rows) : null),
    // fontsReady changes the measured widths, so it is a real dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [template, rows, fontsReady],
  );
  if (!report) return null;
  const label = (f) => (rowLabel ? rowLabel(rows[f.index], f.index) : `Row ${f.index + 1}`);
  const ok = report.shrunk === 0;
  return (
    <div className={`certificate-fit-report ${report.bad ? 'is-bad' : ok ? 'is-ok' : 'is-warn'}`}>
      <div className="certificate-fit-summary">
        {ok ? <CheckCircle2 /> : <AlertTriangle />}
        <div>
          <strong>
            {ok
              ? `All ${report.total} fit at full size`
              : `${report.shrunk} of ${report.total} will be shrunk to fit${report.bad ? `, ${report.bad} below ${FIT_WARN_PT} pt` : ''}`}
          </strong>
          <span>
            {ok
              ? 'Every value fits the room its text has on the certificate.'
              : 'A value wider than the room its text has is shrunk on one line, never wrapped. Give the text more room in the editor (drag a side handle) or shorten the value.'}
          </span>
        </div>
      </div>
      {!ok && (
        <ul className="certificate-fit-list">
          {report.findings.slice(0, 12).map((f, i) => (
            <li key={i} className={f.bad ? 'is-bad' : ''}>
              <span className="certificate-fit-row">{label(f)}</span>
              <span className="certificate-fit-text" title={f.text}>{f.text.length > 48 ? `${f.text.slice(0, 48)}…` : f.text}</span>
              <span className="certificate-fit-size">{f.from} → {f.to} pt</span>
            </li>
          ))}
          {report.findings.length > 12 && <li className="certificate-fit-more">and {report.findings.length - 12} more</li>}
        </ul>
      )}
    </div>
  );
}
