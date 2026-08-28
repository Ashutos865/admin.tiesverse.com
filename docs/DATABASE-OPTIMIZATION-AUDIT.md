# Database Optimization Audit — admin panel

*Measured live on the VPS, 29 Aug 2026. Analysis only — nothing implemented.
Scope per user: the admin panel's own databases (forms and admin-related
tables). X-Scraper is explicitly out of scope and untouched.*

## 1 · The map

| Store | Size | What's in it |
|---|---|---|
| `supabase_db.sqlite3` (Django `default`) | 9.1 MB, 25 tables | auth/users/permissions, email campaigns + send logs, mail contacts |
| `turso_db.sqlite3` (Django `turso_db`) | 3.3 MB, 103 tables | career/HR, forms + portal, content, webinar, mail messages, nimble, finance |
| Remote Turso cloud | 81 rows | webinar `registrations` master copy (synced to sheet by cron) |
| Redis | 1.75 MB | permission cache, mail gate, portal grants — all signal-flushed |

Both admin DBs run WAL, 30s busy-timeout, nightly `backup + PRAGMA optimize +
wal_checkpoint(TRUNCATE)`, 7-day dated-backup prune. **Total admin data:
~12 MB.** At 50 active users this is a healthy, correctly configured setup —
the findings below are about keeping it that way, not rescuing it.

## 2 · Forms section (deep-dive, as requested)

| Table | Rows | Size | Indexes |
|---|---|---|---|
| `forms` | 2 | 16 KB | token (unique/auto), `owner_email`, `created_by_user` |
| `form_responses` | 20 | 48 KB | `form_id` FK, `edit_token`, `utm_source`, `submitted_by_user` |
| `form_portal_access` | 2 | 4 KB | email (unique/auto) |
| `form_portal_shares` | 0 | 4 KB | (form,email) unique + FK |

- **Every query path the forms UI takes is index-backed**: public fill by
  token (unique), responses by form FK, edit links by edit_token, portal
  grants by email. Nothing to add.
- **Row anatomy:** `forms.schema` averages 3.5 KB of JSON (max 6.2 KB);
  `form_responses.answers` averages 1.8 KB (max 11 KB). JSONField is TEXT in
  SQLite and unindexable, but both are always read whole — correct design.
- **Growth math:** a 50-question form ≈ 3–10 KB/response. Even 10,000
  responses ≈ 30–100 MB — SQLite handles that comfortably, and the responses
  endpoint already paginates at 50 and the summary tab is cached (60s), so a
  big form can't melt a page load.
- **One real future risk:** the answers-summary engine scans *all* responses
  of a form per cache rebuild. Fine to ~20K responses; past that the fix is
  incremental aggregation, not indexes. Noted for later, not needed now.
- File uploads never enter the DB (disk/R2), and portal-created forms have
  file fields blocked entirely. ✅

## 3 · Where admin bytes actually are (top tables)

| Table | Rows | Size | Note |
|---|---|---|---|
| `email_send_logs` | 9,353 (since 6 Jul) | 3.5 MB + 2.2 MB indexes | biggest admin table; 6 indexes are justified (SES webhook hits event_key/message_id per bounce/open) |
| `email_campaigns` | 62 | 1.1 MB | `body_html` ≈ 4.7 KB/row — duplicated per campaign, not worth normalising at this count |
| `mail_contacts` | 4,005 | 0.8 MB | healthy |
| `data_records` (tiesverse_app DataRecord) | 440 | 0.7 MB | ~1.7 KB JSON/row |
| `monitor_alerts` (Nimble) | 1,102 / 1 month | 0.3 MB | grows ~1K/month |
| `otp_challenges` | 319 | 84 KB | **expired rows never deleted** (only consumed ones) |
| `mail_messages` | 36 | 64 KB | soft-trash (`deleted_at`) is never emptied |

## 4 · Retention gaps — the only real admin findings

Nothing is big today; these are the tables with no ceiling. One nightly
purge lane (the scheduler already has 18 lanes and a purge precedent in
`purge_expired_project_chats`) would cover all four:

| Table | Proposal | Steady state |
|---|---|---|
| `email_send_logs` | archive-to-CSV + delete after 6 months | ~25K rows max |
| `otp_challenges` | delete `expires_at < now − 7d` | dozens |
| `mail_messages` trash | hard-delete 30 days after `deleted_at` | — |
| `monitor_alerts` | delete after 90 days | ~3K rows |
| `mail_sso_tickets` (48 rows) | delete consumed/expired after 1 day | dozens |

After the first sizeable purge, a one-time `VACUUM` per DB (off-peak)
returns the space — `auto_vacuum=0`, which is the right setting otherwise.

## 5 · Schema & data-type review — verified fine, no action

- Field census across 10 apps: 374 CharField, 180 DateTimeField, 136 FK,
  69 TextField, 42 JSONField, 2 FileField, **0 BinaryField** — no files or
  blobs stored in any database (resumes/offer PDFs on disk, attachments on
  R2). The most important thing is already done right.
- FKs are auto-indexed by Django; explicit `db_index` is sparse (webinar_app
  has zero) but every such table is under a few hundred KB — a full scan is
  microseconds. Adding indexes now would cost writes and save nothing.
- turso_db carries 246 indexes for 3.3 MB of data — index-rich but harmless;
  `PRAGMA optimize` runs nightly.
- `page_size` 4096, WAL, dual-DB router split, remote-Turso master for
  webinar registrations: all appropriate. `/opt/career/backend/db.sqlite3`
  is a dead empty legacy DB (journal_mode=delete) — removable for tidiness.

## 6 · Guard rails (proposals only)

- **Off-box backups (S6, still open):** nightly dated copies land on the
  *same disk* as the live DBs. Cheapest fix: push the two dated files
  (~12 MB/night) to R2 — credentials already exist for mail attachments.
- **Redis `maxmemory`:** currently unlimited with `noeviction`; a cache bug
  would grow until the OOM-killer fires on a RAM-starved box. `maxmemory
  64mb` + `allkeys-lru` closes that.
- `/opt/admin` holds ~10 scratch `.bak.*` DB copies (~11 MB) from past
  edits — deletable.

## 7 · Priority order (admin scope)

| # | Action | Why |
|---|---|---|
| 1 | Nightly retention lane (send-logs 6mo, expired OTPs, 30-day mail trash, 90-day monitor_alerts, stale SSO tickets) | keeps every admin table flat forever |
| 2 | Off-box backup push to R2 | the only real data-loss exposure |
| 3 | Redis maxmemory guard | resilience on a RAM-starved box |
| 4 | One-time VACUUM after first purge; delete scratch `.bak.*` + dead `/opt/career` DB | reclaim + tidiness |

Data types, indexes, journal modes, page sizes, the dual-DB split, and the
whole forms schema were each measured and are already right for this
system's size. No schema changes are recommended.

---
*Out of scope note: the X-Scraper store (separate app, 2.5 GB) dwarfs the
admin DBs but the user has directed it be left alone; it is not covered here.*
