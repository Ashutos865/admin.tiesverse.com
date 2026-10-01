# WordPress post-author override release

Deployed 29 September 2026 from reviewed commit `3b5900b` on `sync/local-updates-20260927` to `https://admin.tiesverse.com/wordpress/posts`.

## Scope

- Changed only `config/wordpress_authors.py`, `config/wordpress_proxy.py`, and `frontend/src/pages/WordPress/Posts.jsx` in the live runtime.
- Promoted the backend before the frontend. Restarted `tiesverse-admin` only; scheduler, social worker and nginx retained their process IDs.
- Made no database migration, WordPress post/user write, Hostinger change, or main website source change.
- Retained all 1,080 prior hashed assets so open tabs can finish using their existing bundle.

## Verification

- Live source preimages matched the reviewed patch. The server had adequate memory/disk, and all four services were active.
- An isolated candidate using the live checkout and dependencies passed Django system checks and all 113 author/social tests. Its Vite production build passed, with 220 JavaScript assets checked.
- Post-promotion source and entry-document hashes matched the validated candidate. No other frontend source or server configuration file changed.
- The authenticated live author-directory read returned HTTP 200, `can_select_author: true` for an actual super admin, and 10 selectable WordPress authors. The live Posts editor displayed the selector and accepted a choice at 1440 and 390 px. The Pages editor stayed read-only at both widths. These were read-only browser checks; nothing was saved.
- Eleven public API reads passed before and after promotion. The four stable public-data responses compared byte-for-byte. Admin, Forms, the admin Posts route, and the main Tiesverse homepage returned HTTP 200 externally.
- The temporary verification token was removed from the local and server release directories after use. It had a 20-minute expiry.

## Recovery

The private release directory is `/opt/admin/.ops/20260929-author-override-3b5900b`. It contains the pre-release source, SQLite snapshots, the previous frontend build, candidate, logs, manifests, and `deploy-override.py`. Access is limited to the server administrator.

If this release must be reverted before any later edit to these three files or the frontend entry documents, run:

```bash
python3 /opt/admin/.ops/20260929-author-override-3b5900b/deploy-override.py rollback
```

The helper refuses to overwrite a later source or entry-document revision. Rollback restores the previous three files and frontend entry documents, then restarts `tiesverse-admin`. It does not touch databases or delete hashed assets. Recheck the public APIs and editor afterward.

## Follow-up

An administrator still needs to correct duplicate/missing portal emails and create missing WordPress Contributor profiles. The explicit override has not been exercised against a live WordPress write; test it on a rights-cleared draft and confirm the public byline before changing a published article.
