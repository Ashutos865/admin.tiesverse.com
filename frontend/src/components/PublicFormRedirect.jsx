import { useEffect } from 'react';
import { useParams, useLocation } from 'react-router-dom';
import { PUBLIC_FORMS_ORIGIN } from '../pages/Forms/formConfig';

/* A public form opened on the admin host, sent where it belongs.
 *
 * Public forms are served from forms.tiesverse.com. The admin app used to
 * render them too, which meant an applicant could end up filling a form on
 * admin.tiesverse.com — the wrong host to hand a stranger, and a second place
 * for the same page to drift.
 *
 * This redirects instead of 404ing: links to the admin host have already been
 * shared, and a dead link is worse than a hop. The token, the edit token and
 * any query string (UTM tags included) all survive.
 */
export default function PublicFormRedirect({ edit = false }) {
  const { token, editToken } = useParams();
  const { search } = useLocation();

  useEffect(() => {
    const path = edit && editToken ? `/f/${token}/edit/${editToken}` : `/f/${token}`;
    // replace(), not assign(): Back should return to wherever they came from,
    // not to this page, which would bounce them forward again.
    window.location.replace(`${PUBLIC_FORMS_ORIGIN}${path}${search || ''}`);
  }, [token, editToken, edit, search]);

  return (
    <div style={S.wrap}>
      <div style={S.card}>
        <div style={S.spin} />
        <p style={S.text}>Taking you to the form…</p>
        <a style={S.link} href={`${PUBLIC_FORMS_ORIGIN}/f/${token}${search || ''}`}>
          Continue to forms.tiesverse.com
        </a>
      </div>
      <style>{'@keyframes pfr-spin{to{transform:rotate(360deg)}}'}</style>
    </div>
  );
}

const S = {
  wrap: { minHeight: '100vh', display: 'grid', placeItems: 'center', padding: 24,
          background: '#faf7f3' },
  card: { textAlign: 'center', display: 'flex', flexDirection: 'column',
          alignItems: 'center', gap: 12 },
  spin: { width: 26, height: 26, borderRadius: '50%', border: '3px solid #e8e2da',
          borderTopColor: '#fe7a00', animation: 'pfr-spin .7s linear infinite' },
  text: { margin: 0, fontSize: 14, color: '#6b7280' },
  // Shown for anyone the automatic redirect does not carry (a blocked
  // replace(), or JavaScript disabled after first paint).
  link: { fontSize: 13, fontWeight: 600, color: '#fe7a00', textDecoration: 'none' },
};
