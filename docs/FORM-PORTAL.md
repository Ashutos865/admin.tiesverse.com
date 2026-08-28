# TIES Forms portal — forms.tiesverse.com

External form-builder portal on the existing admin backend. Zero new processes:
same gunicorn, same nginx box, same turso_db.

## Who gets in
- **Portal-wide key** (`FormPortalAccess`): invited email may sign in and (if
  `can_create`) build up to 20 forms of their own.
- **Single-form share** (`FormShare`): email may sign in and see/edit just the
  shared forms. A share alone never grants create.
- Both are managed from the admin panel (Forms page → **Portal access** button,
  org-wide forms scope required) or, for shares, by the form's owner inside the
  portal itself. Revocation takes effect on the holder's next request
  (60s grant cache, signal-flushed).

## Auth
Two doors, one identity — the email must hold a key either way:
- **Google Sign-In** (GIS button). Dedicated OAuth client
  `FORM_PORTAL_GOOGLE_CLIENT_ID` (env) / `VITE_GOOGLE_CLIENT_ID` (build); the
  calendar's client is untouched.
- **TIES admin credentials** (`authenticate()`), but the account email must
  still be invited — an admin login is not itself a key.

Session = scoped Django-Signer token (salt `career_app.form_portal`, 12h),
accepted **only** by `/api/form-portal/*`. Those views run
`@authentication_classes([])` so DRF's JWT auth never intercepts the Bearer
token; a portal token is worthless against panel APIs and vice versa.

## Endpoints
Portal (`/api/form-portal/`): `login/google/`, `login/admin/`, `me/`, `forms/`
(GET owned+shared / POST create), `forms/<pk>/` (GET/PATCH/DELETE owner-only),
`forms/<pk>/shares|responses|summary/`. Inaccessible forms answer **404**, not
403. File-upload fields are rejected on portal-created forms.

Panel (`/api/career/`, JWT + org-wide scope): `form-portal-access/` (GET keys +
share-only emails / POST invite), `form-portal-access/<pk>/` (PATCH toggles /
DELETE), `forms/<pk>/portal-shares/` (GET/POST/DELETE).

## Frontend
Second Vite entry `portal.html` in the same `frontend/` build (HashRouter).
nginx `forms.tiesverse.com` serves the same `/opt/admin/frontend/dist` with
`index portal.html`. Legacy public fill links (`forms.tiesverse.com/f/<token>`)
still work via a pre-router shim that rewrites to `/#/f/<token>`.

Panel side: Forms list shows a **Portal** badge on portal-created forms
(`created_via='portal'`, owner shown on hover) and the Portal access modal
(`PortalAccessModal.jsx`).

## Data
`Form` grew `owner_email` + `created_via`; new tables `FormPortalAccess`,
`FormShare` (migration `career_app/0040_form_portal.py`, **turso_db**).
Summary tab and portal analytics share `career_app/form_summary.py`
(cache `form-sum:v1:{pk}`, 60s).

## Verified (edge gauntlets)
31 portal tests + 13 panel tests on the VPS: token forge/expiry, both login
doors, invite-required, quota, file-field block, cross-user 404, share =
invitation, owner-only delete/share, instant revocation (key and share),
panel-vs-portal token isolation, anon 401, non-org-scope 403, lowercase
normalisation, cache flush on every toggle.
