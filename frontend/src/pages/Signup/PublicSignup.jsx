import { useState, useRef, useEffect, useCallback } from 'react';
import { useParams } from 'react-router-dom';
import { publicSignup, verifySignupOtp } from '../../apiClient';
import ImageCropper from '../../components/ImageCropper.jsx';
import Turnstile, { TURNSTILE_ENABLED } from '../../components/Turnstile';
import Wordmark from '../../components/Wordmark';

const OTP_LEN = 6;
const RESEND_SECS = 45;

const maskEmail = (e) => {
  const [u, d] = (e || '').split('@');
  if (!u || !d) return e || '';
  const head = u.slice(0, 2);
  const tail = u.length > 4 ? u.slice(-2) : '';
  return `${head}${'*'.repeat(Math.max(3, u.length - 4))}${tail}@${d}`;
};

// Segmented OTP: auto-advance, single-press backspace (delete + retreat), full
// paste, numeric keypad. Slots are held at fixed positions (empty = ' ') so a
// mid-code delete never shifts the later digits. The parent strips the spaces.
function OtpBoxes({ value, onChange }) {
  const refs = useRef([]);
  // Fixed-length view of the code; '' marks an empty slot.
  const slots = Array.from({ length: OTP_LEN }, (_, i) => {
    const c = value[i];
    return c && c !== ' ' ? c : '';
  });
  const emit = (arr) => onChange(arr.map((c) => c || ' ').join(''));

  const setDigit = (i, raw) => {
    const v = raw.replace(/\D/g, '');
    if (!v) return;                       // deletions are handled in onKey
    const arr = slots.slice();
    arr[i] = v.slice(-1);
    emit(arr);
    if (i < OTP_LEN - 1) refs.current[i + 1]?.focus();
  };

  const onKey = (i, e) => {
    if (e.key === 'Backspace') {
      e.preventDefault();               // take full control (mobile keydown is reliable on filled numeric inputs)
      const arr = slots.slice();
      if (arr[i]) {                     // clear this box, then retreat
        arr[i] = '';
        emit(arr);
        if (i > 0) refs.current[i - 1]?.focus();
      } else if (i > 0) {               // empty box: delete the previous digit in one press
        arr[i - 1] = '';
        emit(arr);
        refs.current[i - 1]?.focus();
      }
    } else if (e.key === 'ArrowLeft' && i > 0) {
      refs.current[i - 1]?.focus();
    } else if (e.key === 'ArrowRight' && i < OTP_LEN - 1) {
      refs.current[i + 1]?.focus();
    }
  };

  const onPaste = (e) => {
    const t = (e.clipboardData.getData('text') || '').replace(/\D/g, '').slice(0, OTP_LEN);
    if (!t) return;
    e.preventDefault();
    emit(Array.from({ length: OTP_LEN }, (_, k) => t[k] || ''));
    refs.current[Math.min(t.length, OTP_LEN - 1)]?.focus();
  };

  return (
    <div style={S.otpRow} onPaste={onPaste}>
      {slots.map((c, i) => (
        <input
          key={i} ref={el => (refs.current[i] = el)} value={c}
          className={`ps-fld ${c ? 'is-filled' : ''}`}
          onChange={e => setDigit(i, e.target.value)}
          onKeyDown={e => onKey(i, e)} inputMode="numeric" maxLength={1}
          style={{ ...S.otpCell, ...(c ? S.otpCellOn : {}) }} aria-label={`Digit ${i + 1}`}
        />
      ))}
    </div>
  );
}

export default function PublicSignup() {
  const { hash } = useParams();
  const [step, setStep] = useState('form');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [photo, setPhoto] = useState(null);
  const [preview, setPreview] = useState('');
  const [cropFile, setCropFile] = useState(null);   // raw file awaiting crop
  const [otp, setOtp] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [left, setLeft] = useState(0);
  const [popup, setPopup] = useState(false);   // "check your mail" modal after OTP success
  const [captcha, setCaptcha] = useState('');
  const [captchaReset, setCaptchaReset] = useState(0);
  const fileRef = useRef();

  useEffect(() => {
    if (left <= 0) return;
    const t = setInterval(() => setLeft(s => Math.max(0, s - 1)), 1000);
    return () => clearInterval(t);
  }, [left]);

  const pickPhoto = (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setCropFile(f);        // open the cropper first
    e.target.value = '';
  };
  const onCropped = (croppedFile) => {
    setPhoto(croppedFile);
    setPreview(URL.createObjectURL(croppedFile));
    setCropFile(null);
  };

  const sendCode = useCallback(async () => {
    const fd = new FormData();
    fd.append('name', name.trim());
    fd.append('email', email.trim());
    if (photo) fd.append('photo', photo);
    fd.append('cf_turnstile_token', captcha);
    return publicSignup(hash, fd).catch(() => ({ error: 'Network error.' }));
  }, [hash, name, email, photo, captcha]);

  const freshCaptcha = () => { setCaptcha(''); setCaptchaReset(n => n + 1); };

  const submit = async () => {
    if (!photo) return setErr('Add a profile photo to continue.');
    if (!name.trim()) return setErr('Your full name is required.');
    if (!email.trim()) return setErr('Your email is required.');
    if (TURNSTILE_ENABLED && !captcha) return setErr('Please complete the verification below.');
    setBusy(true); setErr('');
    const res = await sendCode();
    setBusy(false);
    if (res?.status === 'otp_sent') { setStep('otp'); setOtp(''); setLeft(RESEND_SECS); freshCaptcha(); }
    else { setErr(res?.error || 'Could not submit. Please try again.'); freshCaptcha(); }
  };

  const resend = async () => {
    if (left > 0) return;
    if (TURNSTILE_ENABLED && !captcha) return setErr('Please complete the verification below.');
    setBusy(true); setErr('');
    const res = await sendCode();
    setBusy(false);
    if (res?.status === 'otp_sent') { setOtp(''); setLeft(RESEND_SECS); }
    else setErr(res?.error || 'Could not resend.');
    freshCaptcha();
  };

  const verify = async () => {
    const code = otp.replace(/\s/g, '');
    if (code.length < OTP_LEN) return setErr(`Enter the ${OTP_LEN}-digit code.`);
    setBusy(true); setErr('');
    const res = await verifySignupOtp(hash, email.trim(), code).catch(() => ({ error: 'Network error.' }));
    setBusy(false);
    if (res?.status === 'verified') { setStep('done'); setPopup(true); }
    else setErr(res?.error || 'Incorrect or expired code.');
  };

  return (
    <div style={S.page}>
      <style>{`
        .ps-fld:focus{border-color:#fe7a00 !important;box-shadow:0 0 0 3px rgba(254,122,0,.15) !important}
        .ps-fld:hover:not(:focus){border-color:#c3cad4 !important}
        .ps-fld::placeholder{color:#9aa1ac}
        .ps-cta:hover:not(:disabled){background:#e96d00 !important;
          box-shadow:0 8px 22px -8px rgba(254,122,0,.6) !important}
        .ps-cta:active:not(:disabled){transform:translateY(1px)}
        .ps-cta:disabled{opacity:.55;cursor:not-allowed;box-shadow:none !important}
        .ps-ghost:hover{background:#e8eaee !important;border-color:#c3cad4 !important}
        /* The photo well answers the pointer: it is the first thing asked for
           and nothing about a dashed square says it can be clicked. */
        .ps-avatar:hover{border-color:#fe7a00 !important;background:#fff7ef !important}

        /* ── motion ──────────────────────────────────────────────────────
           Brief and small. Signing up is a chore; movement here confirms
           that something happened rather than asking to be admired. All of
           it is switched off for anyone who has asked for less motion. */

        /* The chosen photo arrives rather than appearing. */
        @keyframes psReveal {
          from { opacity: 0; transform: scale(.9); }
          to   { opacity: 1; transform: scale(1); }
        }
        .ps-avatar img { animation: psReveal .3s cubic-bezier(.2,.8,.3,1.15); }

        /* The empty well breathes very slightly, because it is the first
           thing asked for and a dashed square says nothing about being
           clickable. */
        @keyframes psBreathe {
          0%, 100% { border-color: #d8dce2; }
          50%      { border-color: #f0b478; }
        }
        .ps-avatar.is-empty { animation: psBreathe 2.6s ease-in-out infinite; }
        .ps-avatar.is-empty:hover { animation: none; }

        /* Working: the button, and the code boxes as they fill. */
        @keyframes psSpin { to { transform: rotate(360deg); } }
        .ps-spin {
          width: 14px; height: 14px; border-radius: 50%;
          border: 2px solid rgba(255,255,255,.45); border-top-color: #fff;
          animation: psSpin .7s linear infinite;
          display: inline-block; vertical-align: -2px; margin-right: 8px;
        }
        @keyframes psPulse {
          0%, 100% { box-shadow: 0 4px 14px -6px rgba(254,122,0,.55); }
          50%      { box-shadow: 0 4px 20px -4px rgba(254,122,0,.8); }
        }
        .ps-cta:disabled { animation: psPulse 1.6s ease-in-out infinite; }

        /* A digit landing in a code box. */
        @keyframes psDigit {
          0%   { transform: scale(.8); }
          60%  { transform: scale(1.06); }
          100% { transform: scale(1); }
        }
        .ps-fld.is-filled { animation: psDigit .2s ease-out; }

        /* The verified screen. */
        @keyframes psRing { from { transform: scale(.8); opacity: 0; } to { transform: scale(1); opacity: 1; } }
        @keyframes psDraw { from { stroke-dashoffset: 30; } to { stroke-dashoffset: 0; } }
        .ps-ring { animation: psRing .34s cubic-bezier(.2,.8,.3,1.2); }

        @media (prefers-reduced-motion: reduce) {
          .ps-avatar img, .ps-avatar.is-empty, .ps-cta:disabled,
          .ps-fld.is-filled, .ps-ring, .ps-spin {
            animation: none !important; transform: none !important;
          }
        }
      `}</style>
      <div style={S.shell}>
        {/* A slim brand bar. The heading that follows in the body does the
            talking, the same way every screen inside the panel works. */}
        <div style={S.hero}>
          <div style={S.wm}><Wordmark light mono size={17} /></div>
        </div>

        <div style={S.body}>
          {step === 'form' && (
            <>
              <h2 style={S.h2}>Join the movement</h2>
              <p style={S.sub}>
                Research, Media &amp; Technology, built by the youth, for Bharat.
                Add your details and we'll email you a code to verify.
              </p>
              <div style={S.photoRow}>
                <div className={`ps-avatar ${preview ? '' : 'is-empty'}`} style={S.avatar} onClick={() => fileRef.current?.click()}>
                  {preview ? <img src={preview} alt="" style={S.avatarImg} /> : <span style={S.plus}>+</span>}
                </div>
                <div>
                  <button className="ps-ghost" style={S.ghost} onClick={() => fileRef.current?.click()}>Upload photo<span style={S.req}> *</span></button>
                  <p style={S.hint}>Required · PNG / JPG, stored as WebP</p>
                </div>
                <input ref={fileRef} type="file" accept="image/*" style={{ display: 'none' }} onChange={pickPhoto} />
              </div>
              <label style={S.lbl}>
                <span style={S.lblText}>Full name<span style={S.req}> *</span></span>
                <input className="ps-fld" style={S.input} value={name} onChange={e => { setName(e.target.value); setErr(''); }} placeholder="Your name" />
              </label>
              <label style={S.lbl}>
                <span style={S.lblText}>Email<span style={S.req}> *</span></span>
                <input className="ps-fld" style={S.input} type="email" value={email} onChange={e => { setEmail(e.target.value); setErr(''); }} placeholder="you@example.com" />
              </label>
              {err && <p style={S.err}>{err}</p>}
              <Turnstile onToken={setCaptcha} resetKey={captchaReset} />
              <button className="ps-cta" style={S.cta} onClick={submit} disabled={busy}>{busy ? <><span className="ps-spin" />Sending code…</> : 'Continue'}</button>
            </>
          )}

          {step === 'otp' && (
            <>
              <h2 style={S.h2}>Enter verification code</h2>
              <p style={S.sub}>Enter the {OTP_LEN}-digit code sent to your mail</p>
              <div style={S.emailChip}>{maskEmail(email)}</div>
              <p style={S.helper}>Enter the verification code sent to your email address. If you can't find it, try checking your spam folder.</p>
              <OtpBoxes value={otp} onChange={v => { setOtp(v); setErr(''); }} />
              <div style={S.timerRow}>
                <span style={S.timer}>{left > 0 ? `0:${String(left).padStart(2, '0')}` : '0:00'}</span>
                <span style={S.resendWrap}>
                  Didn't get a code?{' '}
                  <button style={{ ...S.resend, ...(left > 0 ? S.resendOff : {}) }} onClick={resend} disabled={left > 0 || busy}>Resend</button>
                </span>
              </div>
              {err && <p style={S.err}>{err}</p>}
              <div style={{ display: TURNSTILE_ENABLED ? 'block' : 'none' }}><Turnstile onToken={setCaptcha} resetKey={captchaReset} /></div>
              <button className="ps-cta" style={S.cta} onClick={verify} disabled={busy}>{busy ? <><span className="ps-spin" />Verifying…</> : 'Continue'}</button>
              <button style={S.back} onClick={() => { setStep('form'); setErr(''); }}>← Change details</button>
            </>
          )}

          {step === 'done' && (
            <div style={{ textAlign: 'center', padding: '8px 0' }}>
              <div className="ps-ring" style={S.check}>✓</div>
              <h2 style={S.h2}>You're on the list</h2>
              <p style={S.sub}>Email verified. HR will review your request and set up your access. You'll get login details by email once approved.</p>
            </div>
          )}
        </div>
      </div>
      {cropFile && <ImageCropper file={cropFile} onCancel={() => setCropFile(null)} onCrop={onCropped} />}

      {popup && (
        <div style={S.modalOverlay} onClick={() => setPopup(false)}>
          <div style={S.modalCard} onClick={e => e.stopPropagation()}>
            <div className="ps-ring" style={S.modalIcon}>✓</div>
            <h3 style={S.modalTitle}>Email verified</h3>
            <p style={S.modalText}>
              Once HR approves your request, your login <b>ID and password</b> will be sent to your email.
              Keep an eye on your inbox, and be ready.
            </p>
            <button className="ps-cta" style={S.cta} onClick={() => setPopup(false)}>Got it</button>
          </div>
        </div>
      )}
    </div>
  );
}

/* The admin panel's own design language, on a public page.
 *
 * This used to be a bespoke "sandstone glass" screen — serif display type,
 * frosted translucent panels, full-pill inputs, a hand-picked palette written
 * in hex. It looked like a different product from the panel it signs people
 * into, and it is the first thing a new member ever sees of us.
 *
 * Everything here is now the panel's real vocabulary: the same tokens the
 * Finance, Content and Webinar screens use (--surface-container-lowest,
 * --outline-variant, --primary), the same 8–12px corners, the same compact
 * uppercase field labels, the same Google Sans.
 *
 * Fixed light, deliberately. Those tokens follow a .light / .dark class on the
 * root, and this page is opened by people who have no account yet and so no
 * saved preference — a first-time visitor should not meet a dark screen because
 * of what their phone decided. The values below are the light palette read
 * straight out of index.css, so the page still matches the panel exactly.
 */
const T = {
  surface: '#ffffff',            // --surface-container-lowest
  surfaceLow: '#f2f4f6',         // --surface-container-low
  outline: '#d8dce2',            // --outline-variant
  text: '#191c1e',               // --text-main
  muted: '#626873',              // --text-muted
  primary: '#fe7a00',            // --primary
  ok: '#0f7b4f',
};
const FONT = "'Google Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";

const S = {
  page: {
    minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
    padding: 20, boxSizing: 'border-box', fontFamily: FONT,
    // A quiet warm wash rather than a coloured field: the card is the subject.
    // A soft warm light from above rather than a flat grey field, so the card
    // sits in something instead of on nothing.
    background: 'radial-gradient(90% 60% at 50% -15%, #ffe9d2 0%, #fdf6ef 38%, #f6f7f9 100%)',
  },
  shell: {
    width: '100%', maxWidth: 460, boxSizing: 'border-box', borderRadius: 16,
    overflow: 'hidden', background: T.surface,
    border: '1px solid ' + T.outline,
    boxShadow: '0 1px 2px rgba(16,24,40,.05), 0 18px 44px -18px rgba(120,68,18,.28)',
  },
  /* A slim branded header, not a hero. The panel has no full-bleed gradient
     anywhere, and a 200px orange block here was the loudest thing in the
     product — on the one screen that should feel like the product. */
  hero: {
    position: 'relative', padding: '16px 22px', boxSizing: 'border-box',
    // A slight gradient and an inner highlight: the flat orange block read as
    // a placeholder rather than a header.
    background: 'linear-gradient(135deg, #ff8f2b 0%, #fe7a00 55%, #ef6f00 100%)',
    boxShadow: 'inset 0 -1px 0 rgba(0,0,0,.08), inset 0 1px 0 rgba(255,255,255,.25)',
    display: 'flex', alignItems: 'center', gap: 10,
  },
  wm: { display: 'flex', alignItems: 'center' },
  body: { padding: '22px 22px 20px', boxSizing: 'border-box' },
  h2: { color: T.text, fontSize: 19, fontWeight: 700, margin: '0 0 4px', letterSpacing: '-.01em' },
  sub: { color: T.muted, fontSize: 13.5, lineHeight: 1.5, margin: '0 0 18px' },
  req: { color: T.primary, fontWeight: 700 },

  photoRow: { display: 'flex', alignItems: 'center', gap: 14, marginBottom: 18 },
  avatar: {
    width: 56, height: 56, borderRadius: 10, background: T.surfaceLow,
    border: '1px dashed ' + T.outline, display: 'grid', placeItems: 'center',
    cursor: 'pointer', overflow: 'hidden', flex: 'none',
  },
  avatarImg: { width: '100%', height: '100%', objectFit: 'cover' },
  plus: { fontSize: 22, color: T.muted, lineHeight: 1 },
  ghost: {
    display: 'inline-flex', alignItems: 'center', gap: 6, padding: '8px 13px',
    borderRadius: 8, border: '1px solid ' + T.outline, background: T.surfaceLow,
    color: T.text, fontSize: 13, fontWeight: 700, cursor: 'pointer', fontFamily: FONT,
  },
  hint: { color: T.muted, fontSize: 11.5, margin: '6px 0 0' },

  lbl: { display: 'block', marginBottom: 14 },
  lblText: {
    display: 'block', fontSize: 10.5, fontWeight: 800, textTransform: 'uppercase',
    letterSpacing: '.05em', color: T.muted, marginBottom: 5,
  },
  input: {
    width: '100%', boxSizing: 'border-box', padding: '10px 12px', borderRadius: 8,
    fontSize: 14, border: '1px solid ' + T.outline, background: T.surface,
    color: T.text, outline: 'none', fontFamily: FONT,
    transition: 'border-color .16s, box-shadow .16s',
  },

  emailChip: {
    display: 'inline-block', background: '#fff4e8', border: '1px solid #ffd7ad',
    color: '#8a4b06', borderRadius: 8, padding: '7px 12px', fontSize: 13,
    fontWeight: 600, marginBottom: 12,
  },
  helper: { color: T.muted, fontSize: 12.5, lineHeight: 1.55, margin: '0 0 16px' },

  otpRow: { display: 'flex', gap: 8, marginBottom: 14, width: '100%' },
  otpCell: {
    flex: '1 1 0', minWidth: 0, boxSizing: 'border-box', padding: 0, height: 52,
    textAlign: 'center', fontSize: 20, fontWeight: 700, color: T.text,
    background: T.surface, border: '1px solid ' + T.outline, borderRadius: 10,
    outline: 'none', caretColor: T.primary, fontFamily: FONT,
    transition: 'border-color .16s, box-shadow .16s, background .16s',
  },
  otpCellOn: { borderColor: T.primary, background: '#fff8f1' },

  timerRow: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 },
  timer: {
    background: T.surfaceLow, color: T.muted, borderRadius: 8, padding: '4px 10px',
    fontSize: 12.5, fontWeight: 700, fontVariantNumeric: 'tabular-nums',
  },
  resendWrap: { color: T.muted, fontSize: 12.5 },
  resend: {
    background: 'none', border: 'none', color: T.primary, fontWeight: 700,
    cursor: 'pointer', fontSize: 12.5, padding: 0, fontFamily: FONT,
  },
  resendOff: { color: T.muted, cursor: 'not-allowed' },

  /* Errors get the panel's inline-warning treatment rather than bare red text,
     so a failure reads as part of the form instead of shouting at it. */
  err: {
    color: '#8c1d18', background: '#fdeceb', border: '1px solid #f5c6c3',
    borderRadius: 8, padding: '9px 11px', fontSize: 12.5, lineHeight: 1.5,
    margin: '0 0 14px',
  },
  cta: {
    width: '100%', height: 46, borderRadius: 9, border: 'none',
    background: T.primary, color: '#fff', fontWeight: 700, fontSize: 14.5,
    cursor: 'pointer', marginTop: 6, fontFamily: FONT,
    boxShadow: '0 4px 14px -6px rgba(254,122,0,.55)',
    transition: 'background .16s, box-shadow .16s, transform .1s',
  },
  back: {
    width: '100%', background: 'none', border: 'none', color: T.muted,
    cursor: 'pointer', marginTop: 12, fontSize: 12.5, fontFamily: FONT,
  },
  check: {
    width: 52, height: 52, borderRadius: '50%', background: '#e7f5ee',
    color: T.ok, display: 'grid', placeItems: 'center', fontSize: 26,
    margin: '0 auto 16px', border: '1px solid #b9e0cd',
  },

  modalOverlay: {
    position: 'fixed', inset: 0, background: 'rgba(16,24,40,.45)',
    display: 'grid', placeItems: 'center', padding: 20, zIndex: 3000,
  },
  modalCard: {
    width: '100%', maxWidth: 380, boxSizing: 'border-box', background: T.surface,
    border: '1px solid ' + T.outline, borderRadius: 14, padding: '26px 22px 22px',
    textAlign: 'center', fontFamily: FONT,
    boxShadow: '0 20px 48px -16px rgba(16,24,40,.28)',
  },
  modalIcon: {
    width: 52, height: 52, borderRadius: '50%', background: '#fff4e8',
    color: T.primary, display: 'grid', placeItems: 'center', fontSize: 24,
    margin: '0 auto 16px', border: '1px solid #ffd7ad',
  },
  modalTitle: { color: T.text, fontSize: 18, fontWeight: 700, margin: '0 0 8px' },
  modalText: { color: T.muted, fontSize: 13.5, lineHeight: 1.6, margin: '0 0 20px' },
};
