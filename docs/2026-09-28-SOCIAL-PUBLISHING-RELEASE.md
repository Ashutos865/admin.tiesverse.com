# Social publishing admin release: 28 September 2026

## Scope and state

- The Instagram-to-YouTube admin UI and API are deployed at `https://admin.tiesverse.com/content/social` for superusers under Content Calendar > Social Publishing.
- Source commit `25892f5` is pushed to `TiesVerse/admin.tiesverse.com` branch `sync/local-updates-20260927`. A feature-only patch from that commit was applied to the existing, modified production checkout; this was not a clean Git checkout or a merge to main. The frontend was rebuilt from the production source after applying the patch. The unrelated local offboarding edits were not deployed.
- `content_app` migrations `0009` through `0014` are applied on `turso_db`. A server-side Fernet key was generated and placed only in the protected `/opt/admin/.env`; no key or OAuth secret is in this document or Git.
- `SOCIAL_PUBLISHING_ENABLED=0`, `SOCIAL_AUTO_APPROVE=0`, `SOCIAL_AUTO_PUBLIC=0`, and `SOCIAL_YT_PUBLIC_ALLOWED=0`. The scheduler's discovery lane therefore skips work. No upload worker service was started.
- No Instagram accounts, YouTube channels, routes, provider OAuth apps, uploads, or public videos were configured during deployment. FFmpeg and FFprobe are not installed on the VPS, so media rendering cannot run there yet.

## Verification

- Local: 22 focused Django tests passed; frontend production build passed.
- VPS: 22 focused Django tests passed, with one FFmpeg-dependent slideshow test skipped; `manage.py check` passed; production frontend build passed.
- Live: `/content/social` and its new JavaScript asset returned HTTP 200. The unauthenticated queue and connections endpoints returned HTTP 401. Read-only authenticated API checks returned HTTP 200, confirmed encryption ready, zero accounts/routes/queue items, and publishing disabled. Admin and scheduler services remained active; no error-level journal entries were present at verification.

## Recovery

- Source and previous frontend build: `/opt/admin/.ops/20260928-social-25892f5/before-source-and-dist.tgz` and `/opt/admin/.ops/20260928-social-25892f5/previous-dist`.
- Online SQLite backup taken before migration: `/opt/admin/.ops/20260928-social-25892f5/before/turso_db.sqlite3`.
- The patch and verification scripts are in `/opt/admin/.ops/20260928-social-25892f5/`.
- To roll back code, restore the previous frontend build and source files, then fully restart `tiesverse-admin` and `tiesverse-scheduler`. The new tables are additive and unused while the flag is off; do not overwrite the live database with the snapshot without reconciling writes made after this release.

## Launch gates

1. Install FFmpeg/FFprobe and measure representative Reel, photo, and carousel processing against VPS CPU, RAM, disk, and bandwidth limits.
2. Create and authorize the Meta and Google OAuth apps using the callback URLs shown in the admin panel. Connect the intended accounts and create the intended routes. Only posts newer than each route's enable time are eligible.
3. Confirm cross-platform media and audio rights, YouTube upload quota/audit status, and the desired privacy defaults. Test one private upload of each media type.
4. Only then enable discovery, start exactly one restricted upload worker, and monitor its queue, errors, resource usage, and YouTube Studio results. Leave automatic approval and public upload flags off until separately approved.
