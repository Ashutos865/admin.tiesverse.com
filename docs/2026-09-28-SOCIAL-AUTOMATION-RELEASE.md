# Social automation release: 28 September 2026

## Deployed state

The updated feature is available at `https://admin.tiesverse.com/content/social` to superusers. It includes public Instagram username/profile sources, free OpenRouter metadata settings, optional route timing, individual dates, and separate many-to-many publishing routes.

The release applied 29 feature files from source revision `e6605d9` to a staged copy of the current production checkout. The frontend was built from that staged production source. Existing production edits were preserved. The unrelated local Career/MyWork changes were not deployed.

- Migration `content_app.0015_social_automation_controls` is applied on `turso_db` only.
- Instaloader 4.15.3 and system FFmpeg/FFprobe are installed. No existing Python package or OS package was upgraded in this dependency installation.
- `tiesverse-social-worker.service` is enabled and running. Its source is in `deploy/tiesverse-social-worker.service`.
- The database configuration has publishing disabled, a five-minute check interval, and no AI key. There are zero accounts, routes, queue items, and uploads. Public uploads remain locked.
- The existing production environment and encryption key were unchanged. No OAuth secret, AI key, account login, or provider upload was added by deployment.

## Checks

| Check | Result |
| --- | --- |
| Local focused backend tests | 48 passed |
| Staged VPS backend tests | 48 passed, including a real two-photo FFmpeg render |
| Staged Django check | Passed |
| Migration drift check | Passed |
| Frontend build | Passed under a CPU/memory-limited build unit |
| Frontend asset references | Both entry documents and 220 JavaScript assets verified |
| Real authenticated social UI | Desktop 1440 pixels and phone 390 pixels passed |
| Social queue/connections/settings HTTP | Authenticated 200, unauthenticated 401 |
| Main website browser checks | 22 paths at two widths before release, repeated afterward; 88 successful page checks total |
| Shared public API checks | All 11 endpoints returned 200 before and after |
| Main-site critical data | Site images, tech products, and brands response hashes unchanged |
| Other public roots | Admin login, Forms, Sambhala, IWT, and BRICS returned 200 with no observed browser runtime errors |
| Services | Admin, scheduler, social worker, and nginx active |
| Error-level service logs | No entries during the release check window |
| Worker startup | Disabled one-shot command processed no publication |

The main website's hosted files and nginx configuration were not changed. The admin frontend publication installed all new assets before atomically replacing `index.html` and `portal.html`. Existing hashed assets were retained for open tabs. This avoids the missing-chunk failure from the earlier main-site release.

The admin application was fully restarted because it preloads Django. The scheduler was paused during promotion and resumed afterward. No server reboot, Docker restart, or unrelated service restart was performed.

## Resource limits

The worker handles one job at a time. It has a 50% quota on one CPU, a 768 MiB memory-pressure threshold, a 1200 MiB hard limit, lower scheduling priority, and a 64-task limit. With publishing disabled, it used approximately 80 MiB RAM and had no automatic restarts during observation. The VPS retained approximately 4.4 GiB available RAM after release.

These are idle observations and OS limits, not a Reel/carousel load benchmark. Actual source access, AI quality, upload latency, and large-media processing still require configured accounts and rights-cleared examples. An OS memory limit can kill an oversized job; uncertain uploads require Studio reconciliation.

The worker currently inherits the existing root-owned admin deployment. It drops capabilities, disables privilege escalation, uses private temporary files, and restricts filesystem writes. A non-root service/database permission migration remains a separate security improvement.

## Backups and recovery

Release directory: `/opt/admin/.ops/20260928-social-automation-e6605d9/`.

- `before/source/`: affected source files before the patch.
- `before/turso_db.sqlite3` and `before/supabase_db.sqlite3`: online SQLite backups with integrity checks.
- `previous-dist/`: previous complete frontend build.
- `candidate/`: staged production source and tested frontend output. This private directory contains a protected server environment copy; do not publish it.
- `manifest.json`: before/after source hashes.
- `candidate-tests.log`, `candidate-build.log`, `public-before.json`, `public-after.json`, and `live-api-verification.json`: verification artifacts.
- `deploy.py`: staging, validation, promotion, and code/frontend rollback helper.

To roll back, first stop the social worker. Run the release helper's `rollback` action, which restores the previous source and frontend and fully restarts the admin/scheduler. Keep both frontend asset generations. Leave the additive database fields in place. Do not restore database snapshots over newer registrations or other writes without reconciling them.

## Remaining launch steps

1. Enter the Google OAuth client ID/secret in the admin and authorize the intended YouTube channels.
2. Enter the OpenRouter key securely in Automation. Add owned/authorized Instagram sources and route policies.
3. Enable one rights-cleared private route and test a Reel, photo, and carousel. Public profile access can be blocked by Instagram; the official connection remains available.
4. Measure CPU, RAM, disk, and processing time during real jobs before unattended use. Verify destination identity and the actual Studio videos.
5. Enable automatic approval only after reviewing rights and metadata behavior. Public uploads additionally require the confirmed Google audit flag.

No live provider end-to-end test or public upload was performed during this release.
