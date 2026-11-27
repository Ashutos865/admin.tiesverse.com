# GitHub source sync, 27 September 2026

This records existing local updates on review branches. It is not a production
deployment, a merge to main, or completion of the platform security audit fixes.

## Repositories

The branch name is `sync/local-updates-20260927` in each repository.

| Application | Repository | Included changes |
| --- | --- | --- |
| Admin | `TiesVerse/admin.tiesverse.com` | Gallery API, compression, migration and tests; custom reminders and approximate timing; mail updates; password screens; workload view; technical display; release notes and pending metadata |
| Website | `TiesVerse/Tiesverse.com` | Pending search metadata/rendering changes and white joining-page background |
| Careers | `TiesVerse/career.tiesverse.com` | Application-page noindex directive |
| IWT | `Ashutos865/iwt.tiesverse.com` | Postponement-aware metadata, crawler files and notice copy styling |

Admin, website and careers destinations were verified private. IWT is public;
no internal audit report or private operational data was added there. The public
admin/career forks were not used as push destinations.

Website commit: `77f19b43b129e8cb5f2cc1995a79c0975d15145d`.
Careers commit: `0bb9b78da762f943c9aca075d66c27ce8676fcb1`.
IWT commit: `9ba5c0142148e8fdf0d3d97caa09633f95300553`.
The admin commit is the commit containing this record.

## Checks

- Admin frontend, website and IWT client Vite builds passed. Build output was
  written to temporary directories, not staged. Admin retains a large-chunk warning.
- IWT prerender script passed syntax checking. Its full prerender pipeline was
  not rerun as part of this sync.
- Thirteen existing Django tests and three isolated audit probes passed with
  temporary databases, local email/cache backends and network access blocked.
  The three audit probes assert existing vulnerable behaviour; their passing
  does not mean those security findings are fixed.
- Pending file contents were checked for common credential patterns. The
  password matches in test files were synthetic fixtures. This is not a full
  historical secret scan.
- Staged whitespace checks passed. PHP runtime validation was unavailable
  because PHP was not installed on the local command path.

## Not included

- The one-off local `admin/_tasvi_check.py` script.
- Generated builds, installed dependencies, databases, uploads and secret values.
- Workspace audit documents, BRICS, standalone Docs and legacy Mail have no
  confirmed project-level GitHub destination yet. Keep the security audit private.
- Sambhala has no configured remote and tracks a backend environment file plus
  generated artifacts. Do not push its existing history blindly. Confirm a
  private destination and review secret/history handling first.
- Mobile has no configured remote and had no pending source changes at inspection.

The workspace root currently resolves to a Git repository at the user's home
directory. Do not run root-level staging/commits until that boundary is corrected.

## Release workflow

1. Review the scoped source diff and exclude secrets, user data and generated files.
2. Run the relevant tests and build from the reviewed source.
3. Commit and push to the intended repository; verify the remote commit ID.
4. Review and merge as appropriate. A backup branch is not release approval.
5. Build the approved commit, record its hash and deploy that artifact.
6. Verify live behaviour and record the previous release for rollback.

Do not rebuild and deploy an unrelated dirty working tree. Emergency direct
uploads must be reconciled into source control before another release.
