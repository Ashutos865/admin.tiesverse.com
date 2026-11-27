import { useState, useMemo } from 'react';
import { useNavigate, useSearchParams, Link } from 'react-router-dom';
import { Eye, EyeOff, LoaderCircle, Lock, CheckCircle2, AlertCircle } from 'lucide-react';
import { confirmPasswordReset } from '../apiClient';
import './Password.css';

const ResetPassword = () => {
  const [params] = useSearchParams();
  const uid = params.get('uid') || '';
  const token = params.get('token') || '';
  const linkValid = Boolean(uid && token);

  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);
  const navigate = useNavigate();

  const mismatch = useMemo(
    () => confirm.length > 0 && password !== confirm,
    [password, confirm],
  );

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError(null);
    if (password.length < 8) { setError('Password must be at least 8 characters.'); return; }
    if (password !== confirm) { setError('Passwords do not match.'); return; }
    setSubmitting(true);
    const res = await confirmPasswordReset({ uid, token, password });
    setSubmitting(false);
    if (res?.detail) {
      setDone(true);
      setTimeout(() => navigate('/login'), 2200);
    } else {
      setError(res?.error || 'Could not reset password. The link may have expired.');
    }
  };

  return (
    <main className="pw-page">
      <section className="pw-shell" aria-label="Password">
        <header className="pw-brand">
          <img src="/hq-logo.png" alt="Tiesverse HQ" width="400" height="97" />
        </header>

        <div className="pw-card">
          {!linkValid ? (
            <>
              <h2>That link is not complete</h2>
              <p>The reset link is missing part of its address, so it cannot be used.</p>

              <div className="pw-msg is-error" role="alert">
                <AlertCircle size={17} aria-hidden="true" />
                <span>
                  This usually happens when a link is copied by hand and part of
                  it is left behind. Request a new one and open it directly.
                </span>
              </div>

              <Link to="/forgot-password" className="pw-back">Request a new link</Link>
            </>
          ) : done ? (
            <>
              <h2>Password updated</h2>
              <p>You can sign in with your new password now.</p>

              <div className="pw-msg is-ok" role="status">
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>Taking you to the login page.</span>
              </div>
            </>
          ) : (
            <>
              <h2>Choose a new password</h2>
              <p>Pick something at least eight characters long, then confirm it.</p>

              <form onSubmit={handleSubmit}>
                {error && (
                  <div className="pw-msg is-error" role="alert">
                    <AlertCircle size={17} aria-hidden="true" />
                    <span>{error}</span>
                  </div>
                )}

                <label className="pw-field">
                  <span>New password</span>
                  <div className="pw-input">
                    <Lock size={18} aria-hidden="true" />
                    <input
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="new-password"
                      placeholder="At least 8 characters"
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      required
                    />
                    <button
                      type="button"
                      className="pw-eye"
                      onClick={() => setShowPassword((current) => !current)}
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                    >
                      {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                    </button>
                  </div>
                </label>

                <label className="pw-field">
                  <span>Confirm password</span>
                  <div className="pw-input">
                    <Lock size={18} aria-hidden="true" />
                    <input
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="new-password"
                      placeholder="Re-enter password"
                      value={confirm}
                      onChange={(event) => setConfirm(event.target.value)}
                      required
                    />
                  </div>
                </label>

                {mismatch && <p className="pw-note">Those two do not match.</p>}

                <button
                  className="pw-submit"
                  type="submit"
                  disabled={submitting || mismatch || !password}
                >
                  {submitting && (
                    <LoaderCircle size={17} className="pw-spin" aria-hidden="true" />
                  )}
                  {submitting ? 'Updating' : 'Update password'}
                </button>

                <Link to="/login" className="pw-back">Back to login</Link>
              </form>
            </>
          )}
        </div>
      </section>
    </main>
  );
};

export default ResetPassword;
