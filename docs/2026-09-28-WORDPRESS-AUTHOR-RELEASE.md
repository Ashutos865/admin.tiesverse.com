# WordPress author-credit release: 28 September 2026

## Live state

The feature is deployed at `https://admin.tiesverse.com/wordpress/users`, under Articles & Reports > Authors.

New WordPress posts use the logged-in portal person's exact same-email WordPress identity. There is no author dropdown. The API rejects manual author selection by all roles. Leads publishing an existing writer's draft retain its author. Missing or ambiguous connections block new creation instead of crediting the shared integration account.

The related self-profile security fix is also live. Profile settings cannot change email identity, passwords or account privileges. Administrator User Management and the existing OTP password-change workflow remain separate.

## Source and deployment scope

- Feature source commit: `bce71e7`, published to `TiesVerse/admin.tiesverse.com` on `sync/local-updates-20260927`.
- A 16-file feature-only patch was staged against the current modified production checkout. Existing production customizations were retained. Two CRLF source files required whitespace-tolerant context matching; the staged result was tested before promotion.
- The production frontend was built from that staged production source and its existing environment/dependencies, not from the local development build.
- All new assets were installed before atomically replacing `index.html` and `portal.html`. Old hashed assets remain available to open tabs.
- The preloaded admin application was fully restarted. The scheduler was paused during promotion and resumed. The social worker and nginx were not restarted or reconfigured.
- No database migration, dependency installation, server reboot, hosting-panel change, Hostinger website upload, OAuth configuration, email campaign or provider publication was performed.
- The unrelated local Career/MyWork changes and local helper scripts were not included.

## Verification

| Check | Result |
| --- | --- |
| Local author/profile and social suites | 92 passed |
| Staged VPS author/profile and social suites | 92 passed |
| Staged and live Django system checks | Passed |
| Staged production frontend build | Passed |
| Frontend references | Both entry documents and 220 JavaScript assets verified |
| Real live manager, connected writer and unlinked writer | Passed at 1440 px and 390 px |
| Read-only author credit in new-post editor | Automatic connected name; no selector; unlinked save disabled |
| Live author API | Authenticated 200 for three roles; unauthenticated 401 |
| Existing profile, member, WordPress-post and social API reads | 200 |
| Shared public APIs | All 11 returned 200 before and after |
| Website image/product/brand/navigation payloads | Hashes unchanged |
| Main website pages | 46 routes at two widths before and after, 184 checks; no runtime or script failures |
| Main website navigation and reload | Passed at both widths before and after |
| Information-warfare report follow-up | Full report rendered at both widths, over 72,000 characters |
| Other roots | Admin login, Forms, Sambhala, IWT and BRICS returned 200 without observed runtime errors |
| Admin, scheduler, social worker and nginx | Active; no automatic restarts observed |
| Error-level service journal during release | No entries |

The broad page check briefly sampled a loading state on the long information-warfare report. A separate heading/content wait confirmed that the full report loads at both widths. The existing mobile overflow on `/research/indus-waters-treaty-timeline` appeared both before and after release; it was not introduced or changed by this admin deployment.

Build output still contains the existing large-chunk warning. This release does not claim that unrelated lint, bundle-size or website-layout issues have been fixed.

## Account setup decision

There are 46 active portal users with Articles access. Three resolve to a usable WordPress identity; 43 remain unresolved. Two article-access accounts share a portal email. The user explicitly chose administrator-managed profile creation rather than bulk provisioning.

Administrators must resolve duplicate email identities in User Management and create missing same-email Contributor profiles through Authors. No live WordPress user or post was created, changed or published in these release checks. The real destination-site create/publish cycle and theme byline remain pending an approved test draft. They were exercised through the mocked WordPress transport in the backend suite, not by publishing live content.

See [author-credit workflow](WORDPRESS-AUTHOR-CREDIT.md) for setup steps and limitations, including legacy shared-account posts.

## Backups and recovery

Private release directory: `/opt/admin/.ops/20260928-wordpress-authors-bce71e7/`.

- `before/source/`: prior affected source files.
- `before/turso_db.sqlite3` and `before/supabase_db.sqlite3`: online backups checked with SQLite `quick_check`.
- `previous-dist/`: previous full frontend output.
- `candidate/`: tested production candidate, including a protected environment copy. Do not publish this directory.
- `feature.patch`, `manifest.json`, `inspection.json`, `validated.json`, and `promoted.json`: scoped patch, source/config fingerprints and promotion evidence.
- `candidate-tests.log`, `candidate-build.log`, `public-before.json`, `public-after.json`, and `live-api-verification.json`: test and read-only API evidence.
- `tiesverse-wordpress-author-deploy.py`: deployment and source/frontend rollback helper.

To roll back only this release:

```bash
python3 /opt/admin/.ops/20260928-wordpress-authors-bce71e7/tiesverse-wordpress-author-deploy.py rollback
```

The helper restores the prior source and frontend entry documents, retains both asset generations, restarts the admin and starts the scheduler. It does not restore database snapshots or change WordPress content. Do not overwrite live databases with snapshots over newer registrations or other writes.

## Remaining tasks

- Resolve the duplicate portal emails and provision missing authors through the administrator workflow.
- Verify a rights-cleared draft's native WordPress author before and after lead publication, only with an approved test post.
- Confirm the WordPress theme displays the native author byline.
- Address the pre-existing mobile timeline-report overflow separately; the main website was not modified here.
