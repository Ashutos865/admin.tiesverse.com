# Article autosave release

Deployed 2 October 2026 to `https://admin.tiesverse.com/wordpress/posts`.

## Behavior

- Article edits are written immediately to this browser's local storage under the signed-in user's ID and the article ID. On return after an accidental close or reload, the editor offers Restore or Discard.
- New articles and existing WordPress drafts also save to WordPress as drafts on a four-second check while the editor is open. An empty new article is not created. The editor shows whether the latest change is on this device or in WordPress.
- Published, private, and pending articles are **not** modified by background saves. Their unsaved edits remain on this device until an explicit Save draft or Publish/Update.
- Manual saves wait for an in-progress autosave and reuse its new draft ID. This prevents a normal autosave/publish overlap from creating two articles.
- WordPress's existing credited-author validation still applies. If WordPress or browser storage is unavailable, the editor reports the relevant limitation and warns before closing when neither copy has the latest change.

Local recovery is device- and browser-specific. It is not a substitute for a successful WordPress draft save, and browser storage clearing removes it.

## Scope and checks

- Changed `frontend/src/pages/WordPress/Posts.jsx` and added `articleDraft.js`. No backend, schema, WordPress plugin, service, or main website change.
- Added `articleDraft.test.js` for user/article scoping, recoverable fields, and published-post exclusion.
- Local Node tests, focused ESLint, and the production Vite build passed.
- Local mocked-browser checks passed for reload recovery, WordPress draft create/update, explicit publish, and published-post local-only recovery at 390 px. No real article was written during testing.
- An isolated copy of the production frontend built on the VPS. The live editor source was checked against its expected pre-release hash. New assets were installed before the admin and Forms entry HTML changed atomically; old hashed assets were retained.
- External checks returned HTTP 200 for the admin Posts route, Forms, and the Tiesverse homepage. All six admin entry assets and the new Posts bundle returned HTTP 200; the bundle includes the new recovery and autosave UI. `tiesverse-admin` and `nginx` remained active.

## Recovery

Private release directory: `/opt/admin/.ops/20261002-article-autosave`. It contains the pre-release editor, pre-release entry HTML, staged production build, build log, release hashes, and deployment helper.

If this is still the current release, the guarded rollback command is:

```bash
python3 /opt/admin/.ops/20261002-article-autosave/deploy-article-autosave.py rollback
```

It refuses to overwrite a later source or entry revision. It restores the previous editor and entry HTML and keeps hashed assets available for open tabs.
