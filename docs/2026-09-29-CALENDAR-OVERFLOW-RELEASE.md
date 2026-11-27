# Calendar overflow release: 29 September 2026

## Live status

Deployed at `https://admin.tiesverse.com/career/applications`, in Calendar view. The former inert `+3 more` label is now an expand/collapse button. It reveals all seven interviews for the busy date, preserves chronological order and meeting links, and returns to four entries with `Show less`.

The shared component also fixes the calendar at `https://admin.tiesverse.com/webinar/webinars-workshops`. Each date expands independently. Month navigation and Today reset expanded dates. Long names and roles wrap when expanded. Narrow screens have contained horizontal calendar scrolling rather than page overflow.

## Release scope

- Feature commit: `d2228fd`, in `TiesVerse/admin.tiesverse.com`, branch `sync/local-updates-20260927`.
- Application source changed: `frontend/src/components/ScheduleCalendar.jsx` only.
- The live source matched the reviewed patch preimage exactly. A one-file patch was applied to an isolated copy of the existing production frontend, preserving live customizations and environment settings.
- The production candidate used existing dependencies. Its build ran with an 80% CPU quota, a 1536 MiB memory limit and lower scheduling priority.
- Assets were installed before atomically replacing `index.html` and `portal.html`. All 875 previous hashed assets were retained unchanged for existing tabs.
- No backend code, dependency installation, database migration, configuration change, service restart, email send, account provisioning, hosting-panel change or main website upload was performed.
- Unrelated local Career/MyWork changes and helper scripts were not included.

## Verification

| Check | Result |
| --- | --- |
| Local Chromium regression suite | 30 checks passed |
| Focused component ESLint and local production build | Passed |
| Isolated VPS production build | Passed |
| Candidate entry pages and JavaScript references | Both entries and 220 JS assets verified |
| Live pre-release reproduction | Inert overflow confirmed at 1440 px and 390 px |
| Live interviews, actual scheduled data | Seven entries expanded and collapsed at both widths |
| Last formerly hidden interview | Scrollable into the viewport at both widths |
| Live keyboard controls | Enter expands; Space collapses |
| Live calendar page overflow and runtime errors | None at either tested width |
| Webinar production bundle | Seven-event browser-only fixture expanded and collapsed at both widths |
| External admin and Forms entry pages | Correct candidate asset references |
| External entry assets | All 6 admin and 31 Forms asset references returned 200 with matching SHA-256 hashes |
| Public website routes | 46 routes at two widths before and after, 184 checks; no runtime or script failures |
| Public website menu navigation and reload | Passed before and after at both widths |
| Admin login, Forms, Sambhala, IWT and BRICS roots | 200 before and after |
| Shared public APIs | All 11 returned 200 before and after |
| Website images, products, brands and navigation payloads | Hashes unchanged |
| Other frontend source, environment and nginx fingerprints | Unchanged |
| Admin, scheduler, social worker and nginx | Active with unchanged process IDs |
| Production mutation requests during browser checks | Zero |

The webinar fixture existed only in the browser's intercepted GET response. No live webinar or interview record was created or edited. Short-lived browser verification credentials were stored privately and removed after testing.

Cloudflare adds its analytics script to the HTML responses, so whole-document byte hashes differ from the origin files. External checks compared the application's exact asset references and asset bytes instead. An initial Python HTTP request from the VPS received 403; the subsequent real-browser and browser-context HTTP checks passed without changing security settings.

The existing build chunk-size warning remains. The public timeline report at `/research/indus-waters-treaty-timeline` still has its pre-existing mobile overflow, observed identically before and after. This calendar release does not change that report.

## Backup and recovery

Private release directory: `/opt/admin/.ops/20260929-calendar-d2228fd/`.

It contains the original calendar source, previous frontend output, candidate frontend, reviewed patch, deployment helper, source/config fingerprints, build log, promotion record and verification reports. Protected environment copies must not be published.

To roll back this release before any later frontend deployment:

```bash
python3 /opt/admin/.ops/20260929-calendar-d2228fd/deploy-calendar.py rollback
```

The helper restores the previous calendar source and both entry documents, retaining all asset generations. It refuses to overwrite an unrelated later source or entry-page version. It does not restore databases or restart services. The rollback command was prepared and guarded, not exercised against the verified live release.
