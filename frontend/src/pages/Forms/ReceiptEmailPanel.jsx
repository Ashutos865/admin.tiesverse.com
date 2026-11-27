import { useMemo, useState } from 'react';
import { Mail, RefreshCw, Eye, Code, AlertTriangle } from 'lucide-react';

/*
 * "Email after submit" — the receipt THIS form sends, written here.
 *
 * Two decisions worth stating, because both were asked for explicitly:
 *
 *   1. The template belongs to the FORM, not to the shared Email Templates
 *      library. It is stored in form.settings.receipt_email, so a form's
 *      wording travels with it, deleting the form deletes its email, and the
 *      library never fills with one-per-form copies.
 *
 *   2. It NEVER echoes the answers back. Only the person's name and email are
 *      merged in. A receipt sits in an inbox for years and email is not a
 *      private channel; a form may ask things nobody should keep re-reading
 *      in plain text. The generator therefore reads the form's questions only
 *      to FIND the name and email fields — never to list what was answered.
 */

// The tokens the server fills at send time (see _send_form_confirmation).
const TOKENS = ['name', 'email', 'form_title', 'submitted_at', 'edit_url'];

const findField = (schema, kinds, labelRe) => (schema || []).find(f => (
  (kinds.includes(f.type) || labelRe.test(String(f.label || '')))
  && !['heading', 'paragraph'].includes(f.type)
));

/** The default receipt, built from THIS form's own questions. */
export function generateReceiptHtml(form) {
  const schema = form?.schema || [];
  const nameField = findField(schema, [], /name/i);
  const emailField = findField(schema, ['email'], /e-?mail/i);
  const accent = form?.theme?.accent || '#fe7a00';
  const title = form?.title || 'our form';

  return `<div style="margin:0;padding:24px 12px;background:#f6f7f9;font-family:'Helvetica Neue',Helvetica,Arial,sans-serif">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
    <tr><td align="center">
      <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0"
             style="max-width:600px;width:100%;background:#ffffff;border-radius:14px;overflow:hidden">
        <tr><td style="height:5px;background:${accent}"></td></tr>
        <tr><td style="padding:32px 34px">

          <p style="margin:0 0 6px;font-size:13px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:${accent}">
            Received
          </p>
          <h1 style="margin:0 0 16px;font-size:23px;line-height:1.3;color:#111827">
            Thanks, {{name}}.
          </h1>

          <p style="margin:0 0 14px;font-size:15px;line-height:1.65;color:#374151">
            We have your response to <strong>${title}</strong>, submitted on {{submitted_at}}.
          </p>
          <p style="margin:0 0 14px;font-size:15px;line-height:1.65;color:#374151">
            We read everything that comes in. If it is a fit, we will get back to you
            at <strong>{{email}}</strong>.
          </p>

          <p style="margin:22px 0 0;font-size:13px;line-height:1.6;color:#6b7280">
            No reply is needed to this message.
          </p>
        </td></tr>
      </table>

      <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;width:100%">
        <tr><td align="center" style="padding:16px 20px;font-size:12px;line-height:1.6;color:#9ca3af">
          Tiesverse Foundation &middot;
          <a href="https://tiesverse.com" style="color:#9ca3af;text-decoration:underline">tiesverse.com</a><br>
          If you did not submit this form, you can safely ignore this email.
        </td></tr>
      </table>

    </td></tr>
  </table>
</div>
<!-- fields used: name=${nameField?.label || '(none found)'} | email=${emailField?.label || '(none found)'} -->`;
}

export default function ReceiptEmailPanel({ form, onSettings, S }) {
  const s = form.settings || {};
  const cfg = (s.receipt_email && typeof s.receipt_email === 'object') ? s.receipt_email : {};
  const [tab, setTab] = useState('preview');

  const emailField = useMemo(
    () => findField(form.schema, ['email'], /e-?mail/i), [form.schema]);
  const nameField = useMemo(
    () => findField(form.schema, [], /name/i), [form.schema]);

  // A signature of the fields the email depends on. If it moves after the
  // template was written, we OFFER a regenerate — never silently overwrite
  // wording somebody spent time on.
  const sig = `${nameField?.id || ''}|${emailField?.id || ''}|${form.title || ''}`;
  const stale = Boolean(cfg.html && cfg.sig && cfg.sig !== sig);

  const write = (patch) => onSettings({
    receipt_email: { ...cfg, ...patch, sig: patch.html !== undefined ? sig : (cfg.sig || sig) },
  });

  const generate = () => write({ html: generateReceiptHtml(form), enabled: true });

  return (
    <>
      <div style={S.group}>
        <Mail size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
        Email after submit
      </div>

      {!emailField && (
        <div style={W.warn}>
          <AlertTriangle size={13} style={{ flex: 'none', marginTop: 1 }} />
          <span>
            This form has no <strong>Email</strong> question, so there is nowhere to send a
            receipt. Add one on the Build tab first.
          </span>
        </div>
      )}

      <label style={W.check}>
        <input
          type="checkbox"
          checked={!!cfg.enabled}
          onChange={e => write({
            enabled: e.target.checked,
            html: cfg.html || generateReceiptHtml(form),
          })}
        />
        Send a receipt written for this form
      </label>
      <div style={W.hint}>
        Written here and owned by this form — it is not added to the shared Email Templates
        library. Only the person&rsquo;s <strong>name</strong> and <strong>email</strong> are
        merged in; their answers are never included.
      </div>

      {cfg.enabled && (
        <>
          {stale && (
            <div style={W.stale}>
              <AlertTriangle size={13} style={{ flex: 'none', marginTop: 1 }} />
              <span>
                The form&rsquo;s title or its name/email questions changed since this email was
                written. Your wording is untouched —{' '}
                <button type="button" style={W.linkBtn} onClick={generate}>regenerate it</button>{' '}
                if you want the default back.
              </span>
            </div>
          )}

          <div style={{ display: 'flex', gap: 6, marginTop: 10 }}>
            <button type="button" style={W.btn} onClick={generate}>
              <RefreshCw size={12} style={{ verticalAlign: -2, marginRight: 5 }} />
              {cfg.html ? 'Regenerate from this form' : 'Generate from this form'}
            </button>
            <button type="button" style={{ ...W.tab, ...(tab === 'preview' ? W.tabOn : {}) }}
              onClick={() => setTab('preview')}>
              <Eye size={12} style={{ verticalAlign: -2, marginRight: 4 }} />Preview
            </button>
            <button type="button" style={{ ...W.tab, ...(tab === 'html' ? W.tabOn : {}) }}
              onClick={() => setTab('html')}>
              <Code size={12} style={{ verticalAlign: -2, marginRight: 4 }} />HTML
            </button>
          </div>

          <input
            style={{ ...S.select, marginTop: 8 }}
            value={cfg.subject || ''}
            placeholder={`We received your response - ${form.title || 'this form'}`}
            onChange={e => write({ subject: e.target.value })}
          />
          <div style={W.hint}>Subject line. {'{{name}}'} and {'{{form_title}}'} work here too.</div>

          {tab === 'html' ? (
            <>
              <textarea
                style={W.code}
                value={cfg.html || ''}
                spellCheck={false}
                onChange={e => write({ html: e.target.value })}
                placeholder="Click “Generate from this form” to start."
              />
              <div style={W.hint}>
                Available: {TOKENS.map(t => `{{${t}}}`).join(' · ')}
              </div>
            </>
          ) : (
            <div style={W.previewWrap}>
              {cfg.html ? (
                <iframe
                  title="Receipt preview"
                  style={W.frame}
                  srcDoc={String(cfg.html)
                    .replace(/\{\{name\}\}/g, 'Rishit')
                    .replace(/\{\{email\}\}/g, 'rishit@example.com')
                    .replace(/\{\{form_title\}\}/g, form.title || 'this form')
                    .replace(/\{\{submitted_at\}\}/g, '04 September 2026 at 14:30')
                    .replace(/\{\{edit_url\}\}/g, '#')}
                />
              ) : (
                <p style={{ ...W.hint, margin: 0 }}>Nothing generated yet.</p>
              )}
            </div>
          )}
        </>
      )}
    </>
  );
}

const W = {
  check: { display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 600,
           color: 'var(--text-main,#374151)', cursor: 'pointer', marginTop: 4 },
  hint: { fontSize: 11.5, lineHeight: 1.5, color: 'var(--text-muted,#9ca3af)', marginTop: 4 },
  btn: { padding: '7px 11px', borderRadius: 8, border: '1px solid var(--outline-variant,#d7dbe2)',
         background: 'transparent', color: 'var(--text-main,#374151)', fontWeight: 600,
         fontSize: 12, cursor: 'pointer', flex: 'none' },
  tab: { padding: '7px 10px', borderRadius: 8, border: '1px solid transparent',
         background: 'transparent', color: 'var(--text-muted,#6b7280)', fontWeight: 600,
         fontSize: 12, cursor: 'pointer' },
  tabOn: { background: 'rgba(254,122,0,.12)', color: '#c2410c' },
  code: { width: '100%', minHeight: 210, marginTop: 8, padding: 10, borderRadius: 10,
          border: '1px solid var(--border,#e5e7eb)', background: 'var(--surface,#fff)',
          color: 'var(--text-main,#111827)', fontFamily: 'ui-monospace,Menlo,Consolas,monospace',
          fontSize: 11.5, lineHeight: 1.55, resize: 'vertical' },
  previewWrap: { marginTop: 8, border: '1px solid var(--border,#e5e7eb)', borderRadius: 10,
                 overflow: 'hidden', background: '#f6f7f9' },
  frame: { width: '100%', height: 340, border: 0, display: 'block' },
  warn: { display: 'flex', gap: 7, alignItems: 'flex-start', padding: '9px 11px', borderRadius: 9,
          background: 'rgba(220,38,38,.08)', color: '#b91c1c', fontSize: 12, lineHeight: 1.5,
          marginBottom: 8 },
  stale: { display: 'flex', gap: 7, alignItems: 'flex-start', padding: '9px 11px', borderRadius: 9,
           background: 'rgba(217,119,6,.10)', color: '#92400e', fontSize: 12, lineHeight: 1.5,
           marginTop: 10 },
  linkBtn: { background: 'none', border: 0, padding: 0, font: 'inherit', fontWeight: 700,
             color: '#b45309', textDecoration: 'underline', cursor: 'pointer' },
};
