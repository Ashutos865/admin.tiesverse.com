# Database Optimization Audit — whole system

*Measured live on the VPS, 29 Aug 2026. Analysis only — nothing here has been
implemented.*

## 1 · The map: where data actually lives

| Store | Size | What's in it | Health |
|---|---|---|---|
| `/opt/admin/supabase_db.sqlite3` (Django `default`) | **9.1 MB** | auth/users, mail campaigns, send logs, contacts | Healthy — WAL, nightly backup + `PRAGMA optimize`, 7-day prune |
| `/opt/admin/turso_db.sqlite3` (Django `turso_db`) | **3.3 MB** | career/HR, content, webinar, forms, mail messages, nimble | Healthy — same nightly care |
| **Remote Turso cloud** (webinar_app/turso_client) | 81 rows | webinar `registrations` master copy | Tiny |
| `/opt/x-scraper/data/` | **2.5 GB** | tasks.sqlite3 **549 MB** + raw_evidence **1.1 GB** + logs 42 MB + old backups **751 MB** | **The whole problem lives here** |
| `/opt/career/backend/db.sqlite3` | 0.2 MB | empty tables, journal_mode=delete | Dead — legacy leftover |
| iwtdialogue / ties / Ties-AI JSON stores | ≤68 KB each | app content | Trivial |
| Redis (`ties_redis`) | 1.75 MB used | perm cache, mail gate, portal grants | Fine; `maxmemory` unset (see §6) |

**The admin panel's databases total ~12 MB.** Nothing inside them needs
schema surgery at 50-user scale. Every meaningful saving is in X-Scraper and
in retention policy, not in data types.

## 2 · X-Scraper: 99.5% of all database bytes

`tasks.sqlite3` = 549 MB, of which **`rss_items` is 476 MB** (222,857 rows).
Measured growth since the RSS lanes went wide on 24 Aug:

| Day | rows | summary-text MB |
|---|---|---|
| Aug 24 | 28,012 | 22 |
| Aug 25 | 61,720 | 71 |
| Aug 26 | 47,890 | 52 |
| Aug 27 | 37,445 | 36 |
| Aug 28 | 47,495 | 30 |

≈ **45K rows / 40–90 MB per day**, and there is **no retention on
`rss_items`** (only raw-evidence failure retention exists). At this rate:
~1.5–3 GB/month. Disk has 77 GB free so it won't fall over soon, but the
SQLite page cache, the 8.7 MB of hot admin DBs and this 549 MB file all
compete for the same starved RAM, and every full-table scan on `rss_items`
evicts everything else.

Per-row anatomy: `summary` averages **951 bytes** — over 80% of the table.
`raw_evidence/` (1.1 GB of files) duplicates much of what the DB keeps.

**Proposals (pick any, all are independent):**
- **P1 — retention:** delete `rss_items` older than 14–30 days
  (fetched_at index already exists, so the delete is cheap). Steady state
  at 30 days ≈ 1.3 M rows / ~2 GB → at 14 days ≈ ~1 GB → at 7 days ≈ 300–500 MB.
- **P2 — one-time `VACUUM`** after the first purge. `auto_vacuum=0`, so
  deleted pages are never returned to the OS without it. (Do it off-peak;
  it rewrites the file.)
- **P3 — delete the stale copies:** `tasks.sqlite3.pre-030-backup` +
  `pre-031-backup` = **751 MB** of dead weight sitting next to the live file.
- **P4 — raw_evidence cap:** extend the existing failure-retention setting to
  successful captures too (or a size cap on the directory). Worth ~1 GB.
- **P5 — trim `summary`:** cap stored summaries at ~300 chars (the pipeline
  reads titles/links far more than full summaries). Halves the table going
  forward.

## 3 · Retention gaps in the admin DBs (small today, unbounded tomorrow)

Nothing here is urgent — listed so growth never surprises us:

| Table | Now | Growth | Proposal |
|---|---|---|---|
| `email_send_logs` | 9,353 rows / 3.5 MB (+2.2 MB of 6 indexes) since 6 Jul | ~4.5K/month | keep 6 months, then archive-to-CSV + delete |
| `monitor_alerts` (Nimble) | 1,102 / 1 month | ~1K/month | keep 90 days |
| `otp_challenges` | 319 rows, **expired rows never deleted** (only consumed ones) | slow | purge `expires_at < now-7d` in the nightly lane |
| `mail_messages` soft-trash | `deleted_at` set but never emptied | slow | empty trash after 30 days |
| `data_records` | 440 rows | slow | fine |
| project chats | — | — | already purged (purge_expired_project_chats, 15 days) ✅ |

## 4 · Schema & data-type review (the part that turned out fine)

- **Field census** (10 apps): 374 CharField, 180 DateTimeField, 136 FK, 69
  TextField, 42 JSONField, 2 FileField, 0 BinaryField. **No files/blobs are
  stored in the database** — resumes/offer PDFs are on-disk `FileField`s,
  mail attachments go to R2. That's the single most important thing done right.
- **JSONField** compiles to TEXT in SQLite — unindexable, but every JSON
  column here (form schemas/answers, checklists, theme blobs) is read whole,
  never queried into, and the tables are <1 MB. No change warranted.
- **Indexes:** FKs are auto-indexed by Django; explicit `db_index` is sparse
  (webinar_app has zero) but every table it would matter on is under a few
  MB — a full scan is microseconds. The one place indexes are already heavy
  is `email_send_logs` (6 indexes, 60% overhead vs data) — justified, the
  SES event webhook hits `event_key`/`message_id` on every bounce/open.
- **turso_db has 246 indexes across 349 schema objects** for 3.3 MB of data —
  index-rich but harmless at this size; `PRAGMA optimize` runs nightly.
- `page_size` 4096 (default, correct for this workload), WAL on both admin
  DBs, `wal_checkpoint(TRUNCATE)` nightly, busy-timeout 30s. All correct.
- `email_campaigns.body_html` averages 4.7 KB — templates duplicated per
  campaign, 62 rows, 1.2 MB total. Not worth normalising.

## 5 · Disk clutter that is not "database" but pays rent next to them

Deleting all of this reclaims **≈ 1.05 GB** and touches nothing live:

| Item | Size |
|---|---|
| `tasks.sqlite3.pre-030/031-backup` | 751 MB |
| `Ties-AI-BACKUP-2026-07-30-0924.tar.gz` (duplicate of -0926) | 133 MB |
| `/opt/admin.bak-20260710-033209` | 19 MB |
| 10× `turso_db.sqlite3.bak.*` / `supabase_db.sqlite3.bak.*` scratch copies in `/opt/admin` | ~11 MB |
| `/opt/career/backend/` dead Django app + empty DB | small, removes confusion |

## 6 · Guard rails worth adding (proposals only)

- **Redis `maxmemory`:** currently `0` with `noeviction` — if a bug ever
  floods the cache, Redis grows until the OOM-killer picks a victim on a
  RAM-starved box. `maxmemory 64mb` + `allkeys-lru` makes that impossible.
- **Off-box backups (S6, still open):** the nightly dated copies land in
  `/opt/admin/backups` **on the same disk**. A dead disk loses the DB *and*
  every backup. Cheapest fix: nightly push of the two dated files (~12 MB)
  to R2 — the credentials already exist for mail attachments.
- **auto_vacuum:** leave at 0 (incremental vacuum costs write amplification);
  rely on the occasional manual `VACUUM` after big purges instead.

## 7 · Priority order

| # | Action | Saves | Risk |
|---|---|---|---|
| 1 | Delete X-Scraper `.pre-03x` backups + duplicate Ties-AI tarball | 884 MB now | none |
| 2 | `rss_items` retention (14–30 d) + one-time VACUUM | caps the only real growth | low |
| 3 | raw_evidence retention/cap | ~1 GB | low |
| 4 | Nightly purge lane: expired OTPs, 30-day mail trash, 90-day monitor_alerts, 6-month send-log archive | keeps admin DBs ~flat forever | low |
| 5 | Redis maxmemory + off-box backup push to R2 | resilience, not bytes | none |
| 6 | Remove `/opt/career/backend` + `/opt/admin` scratch `.bak.*` files | tidiness | none |

Everything else measured — data types, indexes, journal modes, page sizes,
the three-store split — is already appropriate for this system's size and
does not need changing.
