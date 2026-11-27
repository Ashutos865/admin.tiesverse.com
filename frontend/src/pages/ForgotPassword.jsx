import { useState } from 'react';
import { Link } from 'react-router-dom';
import { LoaderCircle, Mail, ArrowLeft, CheckCircle2 } from 'lucide-react';
import { requestPasswordReset } from '../apiClient';
import './Password.css';

const ForgotPassword = () => {
  const [identifier, setIdentifier] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);

  const handleSubmit = async (event) => {
    event.preventDefault();
    setSubmitting(true);
    await requestPasswordReset(identifier.trim());
    // The API always returns the same generic response — never reveal whether
    // an account exists. Show the confirmation regardless.
    setSubmitting(false);
    setDone(true);
  };

  return (
    <main className="pw-page">
      <section className="pw-shell" aria-label="Password">
        <header className="pw-brand">
          <img src="/hq-logo.png" alt="Tiesverse HQ" width="400" height="97" />
        </header>

        <div className="pw-card">
          {done ? (
            <>
              <h2>Check your inbox</h2>
              <p>
                If an account matches that address, a reset link is on its way.
                It can take a minute to arrive.
              </p>

              <div className="pw-msg is-ok" role="status">
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>
                  Not there? Look in spam and promotions. The mail comes from
                  noreply-hq@mail.tiesverse.com.
                </span>
              </div>

              <Link to="/login" className="pw-back">
                <ArrowLeft size={15} aria-hidden="true" /> Back to login
              </Link>
            </>
          ) : (
            <>
              <h2>Reset your password</h2>
              <p>Enter your username or email and we will send you a reset link.</p>

              <form onSubmit={handleSubmit}>
                <label className="pw-field">
                  <span>Username or email</span>
                  <div className="pw-input">
                    <Mail size={18} aria-hidden="true" />
                    <input
                      type="text"
                      autoComplete="username"
                      placeholder="you@example.com"
                      value={identifier}
                      onChange={(event) => setIdentifier(event.target.value)}
                      required
                    />
                  </div>
                </label>

                <button
                  className="pw-submit"
                  type="submit"
                  disabled={submitting || !identifier.trim()}
                >
                  {submitting && (
                    <LoaderCircle size={17} className="pw-spin" aria-hidden="true" />
                  )}
                  {submitting ? 'Sending' : 'Send reset link'}
                </button>

                <Link to="/login" className="pw-back">
                  <ArrowLeft size={15} aria-hidden="true" /> Back to login
                </Link>
              </form>
            </>
          )}
        </div>
      </section>
    </main>
  );
};

export default ForgotPassword;
