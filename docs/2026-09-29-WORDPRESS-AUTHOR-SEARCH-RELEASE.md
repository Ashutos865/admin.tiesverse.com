# WordPress author-search release

Deployed 29 September 2026 from commit `0d82347` on `sync/local-updates-20260927` to `https://admin.tiesverse.com/wordpress/posts`.

## Scope

- Changed only `frontend/src/pages/WordPress/Posts.jsx` in the live source. No backend, database, scheduler, worker, nginx, or Hostinger change.
- The credited-author options and automatic/keep label now show display names only. WordPress slugs and IDs remain in API data where needed, but are not shown beside author names in the Posts picker.
- Added a case-insensitive author-name search above the selector. A filtered-out current choice remains selected until explicitly changed; choosing an author clears the search.
- Pages and non-super-admin author controls remain read-only.

## Verification

- Local Vite production build passed. Five focused browser scenarios covered search, selection retention, empty results, name-only labels, permissions, and responsive overflow at 1440, 390, and 320 px. Thirty existing author-editor browser scenarios also passed.
- The isolated candidate built with production frontend files and dependencies. All 220 JavaScript assets were checked before promotion. The live source and entry hashes matched the validated candidate afterward; all 1,100 prior hashed assets were retained.
- Live authenticated browser checks passed at 1440, 390, and 320 px. The Posts picker matched the WordPress author directory's display names, search and selection worked, and Pages remained read-only. No post was written.
- Eleven public API reads passed before and after promotion. Admin, Forms, and the main Tiesverse homepage returned HTTP 200 from outside the VPS. Six Admin and 31 Forms entry assets returned HTTP 200. All four services remained active with no restart.
- A supplementary VPS-to-public-domain HTTP check received a Cloudflare 403. The external HTTP and live browser checks above succeeded; this was not an application or asset failure.
- Focused ESLint still reports three pre-existing `Posts.jsx` errors: unused `articleAccess`, the existing load effect rule, and unused `saved`. The search change introduced no additional lint error.

## Recovery

The private release directory is `/opt/admin/.ops/20260929-author-search-0d82347`. It contains the pre-release Posts source, previous frontend build, scoped patch, candidate, manifest, logs, and `deploy.py`.

Before any later edit to this source file or frontend entry documents, the reviewed rollback is:

```bash
python3 /opt/admin/.ops/20260929-author-search-0d82347/deploy.py rollback
```

The helper refuses to overwrite a later source or entry revision. It restores the previous Posts source and entry documents without deleting hashed assets. Recheck the editor and public APIs after a rollback.
