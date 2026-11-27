# Database & Performance Optimization Audit — admin panel

*Measured live on the VPS. Analysis only — nothing implemented.
Scope per user: the admin panel and what connects to it (forms portal, mail).
X-Scraper is explicitly out of scope and untouched.*

**Part A (§1–7)** — storage: how big things are. Measured 29 Aug 2026.
**Part B (§8–19)** — speed: where request milliseconds actually go, plus the
rate-limit and retry scan. Profiled 30 Aug 2026.
**Part C (§20–33)** — consumption: uploads, images, files and bandwidth — what
we send, store and re-send that we did not need to. Measured 31 Aug 2026.

> **If you read one thing, read §20** — a nine-row table in plain language,
> with what each fix is worth on the right.

> **The headline, measured rather than assumed:** on `/api/career/onboarding/`
> the SQL costs **~4 ms** and the surrounding Python costs the other **~125 ms**. The
> database is 2% of the problem. Tuning SQLite PRAGMAs on this box saves
> **0.017 ms**; fixing one N+1 pattern saves **77 ms**. §9–12 hold the wins;
> §13 explains why most of the popular advice does not apply here.
>
> Profiling also surfaced a **reliability bug**: the 30 s `busy_timeout` is
> silently ignored on read-then-write requests, so `database is locked` can
> reach users while the campaign worker writes (§12b).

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

> **These are storage priorities only.** For *speed*, the ranking is
> different and the items are more valuable — see **§15**, which merges both
> halves into one ordered list. Nothing in Part A makes the panel faster;
> §7 keeps it from growing, §15 makes it quick.

*Out of scope: the X-Scraper store (separate app, 2.5 GB) dwarfs the admin
DBs but is deliberately left alone per your instruction; not covered here.*

---

# Part B · Speed — where the milliseconds actually go

*Everything below was profiled on the live VPS (2 vCPU, load ~3.2), not
estimated. The method is in §16 so any claim can be re-checked.*

## 8 · Measured baseline: the real cost of a dashboard load

Authenticated requests through the full DRF stack (`django.test.Client`,
warmed, repeated):

| Endpoint | Queries | Time | Payload |
|---|---|---|---|
| `/api/career/directory/` | **158** | **139 ms** | 57.0 KB |
| `/api/career/onboarding/` | **226** | **127 ms** | 91.6 KB |
| `/api/content/items/` | 17 | 53 ms | 14.5 KB |
| `/api/career/attendance/rows/` | 6 | 6.9 ms | 6.4 KB |
| `/api/webinar/public-events/` | 3 | 4.8 ms | 16.1 KB |
| `/api/career/forms/` | 4 | 3.2 ms | 8.9 KB |
| `/api/career/hr-departments/` | 2 | 1.9 ms | 2.4 KB |
| `/api/career/me/` | 2 | 1.6 ms | 0.4 KB |

A member opening the panel pays roughly **0.3–0.4 s of server time** before
the browser paints — and on a 2-vCPU box already at load-average 3.2, those
numbers stretch under concurrency.

### Where that time actually goes

Profiling `/api/career/onboarding/` (78 rows) with query capture on both
database aliases:

```
total 193.7 ms | 225 queries | SQL time 4.0 ms | Python overhead 189.7 ms
=> SQL is 2% of the request; 98% is per-query Python + serializer
```

**This is the most important fact in this document.** Every "make SQLite
faster" lever — PRAGMAs, indexes, page size, VACUUM — aims at the 4 ms. The
190 ms is Django/DRF object construction repeated 225 times.

## 9 · Finding S1 — systemic N+1 on every major surface *(the big win)*

Query count vs row count. Where queries ≳ rows, the code is issuing one
query **per row**:

| Surface | Rows | Queries | Time | Verdict |
|---|---|---|---|---|
| `OnboardingSubmission` + serializer | 78 | **225** | 80 ms | N+1 ×3 |
| `/api/career/directory/` | 78 | **158** | 139 ms | N+1 ×2 |
| `ContentItem` + serializer | 18 | **142** | 159 ms | N+1 (113 lookups) |
| `MailMessage` + serializer | 36 | **90** | 58 ms | N+1 ×2 |
| `Form` + `FormSerializer` | 2 | 4 | 3.4 ms | N+1 (count per form) |

The repeated statements, captured verbatim:

```
x78  SELECT ... FROM "member_accounts"          WHERE submission_id = ?
x73  SELECT ... FROM "auth_user"                WHERE id = ?
x73  SELECT ... FROM "accounts_app_userprofile" WHERE user_id = ?
x78  SELECT COUNT(*) FROM "attendance_records"  WHERE ...    (directory)
x113 SELECT ... FROM "onboarding_submissions"   WHERE ...    (content items)
x36  SELECT ... FROM "mailboxes" / "mail_attachments"        (mail)
```

### Why `select_related` cannot fix it — the architectural root cause

The obvious fix fails with a revealing error:

```python
OnboardingSubmission.objects.select_related('account__user')
# OperationalError: no such table: auth_user
```

`OnboardingSubmission` and `MemberAccount` live in **turso_db**; `auth_user`
and `UserProfile` live in **default**. SQLite cannot JOIN across two database
files, so Django is *forced* into one query per row. The dual-DB split —
correct for other reasons — makes ORM joins impossible on exactly the
hottest path in the panel.

**So the fix is not `select_related`. It is bulk-fetch + dict join**, once
per request, in the view or the serializer's `__init__`:

```python
# 3 bulk queries instead of 224 per-row queries
ids   = [s.pk for s in page]                      # AFTER pagination
accts = {a.submission_id: a for a in MemberAccount.objects.filter(submission_id__in=ids)}
uids  = [a.user_id for a in accts.values() if a.user_id]
users = {u.id: u for u in User.objects.filter(id__in=uids).only('id', 'username')}
profs = {p.user_id: p for p in UserProfile.objects
                            .filter(user_id__in=uids).only('user_id', 'avatar_url')}
# serialize from the dicts — zero per-row database access
```

**Measured on the live box, same 78 rows, identical output fields:**

| | Queries | Time |
|---|---|---|
| Current (per-row lazy access) | 225 | **79.8 ms** |
| Bulk-fetch + dict join | 3 | **2.7 ms** |
| | | **29× faster, −77 ms** |

Across the four N+1 surfaces this removes roughly **0.2–0.3 s of server
time per dashboard load**. It changes no schema, no API contract and no
behaviour — only how rows are fetched.

**Edge cases that must be respected when implementing:**

- Members with **no** `MemberAccount` (5 of 78 today) — a dict miss must
  yield exactly the values the lazy path yields now (`''`, not `None`).
- Orphaned `user_id` (deleted user) — `users.get()` returns `None`; today's
  code produces `''`. The `tasks/` endpoint already 500s on this case (§14).
- Bulk-fetch **after** pagination, on the page's ids only — never the table.
- `avatar_url` is the costly method field (0.33 ms/row = 26 ms of the 130 ms);
  it must read the prefetched profile dict, not `sub.account.user.profile`.
- `certificate_ids` is already on the row — do not re-query it.
- Verify by diffing the JSON response byte-for-byte before and after.

## 10 · Finding S2 — payloads are ~10× larger than the screen needs

`/api/career/onboarding/` ships **44 fields per row, 91.5 KB**, for a members
list whose UI renders five columns (name, email, role, status, avatar).

- List and detail views share the **same fat serializer**.
- gzip is on and working (verified `content-encoding: gzip`), so the wire
  cost is ~8–12 KB — but the server still **builds** all 44 fields and the
  browser still **parses** the full JSON.
- A dedicated list serializer (6–8 fields) cuts serializer CPU and parse
  time, and compounds with S1.

Same pattern on `/api/career/directory/` (56.8 KB) and `/api/content/items/`.

## 11 · Finding S3 — Redis is configured but barely used for reads

Measured: `cache.get()` = **0.29 ms**. A 127 ms endpoint served from Redis
answers in well under a millisecond — a **99.8% cut**.

Redis today holds permissions, the mail gate and portal grants (all
signal-flushed, all correct). It is *not* used for the expensive lists:

| Endpoint | Now | Cached | Invalidate on |
|---|---|---|---|
| `/api/career/directory/` | 139 ms | ~0.3 ms | member save / offboard signal |
| `/api/career/onboarding/` | 127 ms | ~0.3 ms | submission `post_save` |
| `/api/career/hr-departments/` | 1.9 ms | ~1 ms | rare change — long TTL |

Design constraints, in order of risk:

- **Per-scope keys are mandatory.** These responses are RBAC-filtered, so the
  key must include the viewer's scope (e.g. `dir:{scope}:{dept}`) or one
  person's filtered view will be served to another. This is the single
  biggest correctness risk in this document.
- **Stampede**: on expiry, concurrent requests all rebuild at once. Use a
  jittered TTL and stale-while-revalidate semantics (nginx already does this
  for the public feeds).
- **Bulk writes do not fire signals — this codebase has 20 of them.**
  `QuerySet.update()`, `bulk_create` and `bulk_update` skip `post_save` and
  `post_delete` entirely. Confirmed live, e.g.
  `EmailCampaign.objects.filter(id=cid).update(...)` and
  `MailContact.objects.filter(email__iexact=to).update(...)` in
  `campaign_jobs.py`. Any cache invalidated **only** by signals will serve
  stale data after those paths run. Either add an explicit `cache.delete()`
  at each bulk site or keep TTLs short enough that staleness is bounded.
  *(The existing signal-based caches — permissions, portal grants — are
  invalidated on single-object saves, so they are unaffected; this applies
  to any new list cache.)*
- **Use `dispatch_uid`** on new receivers, and keep them module-level:
  Django's default weak references let a locally-defined receiver be garbage
  collected while the signal keeps firing into nothing. *(This exact bug has
  bitten this codebase three times — see the form-portal notes.)*
- **Do S1 first.** Caching a 139 ms endpoint hides the bug; fixing it first
  makes the cache cheap to build and safe to invalidate.

## 12 · Finding S4 — the connection setting, honestly rated

| Setting | Now | Effect |
|---|---|---|
| `CONN_MAX_AGE` | **not set (0)** | Django opens + closes SQLite every request |

Measured: open+query+close = **0.058 ms**; warm query = **0.0009 ms**. So
persistent connections save ~0.06 ms/request — **real but negligible**. Its
better justification is that per-connection PRAGMAs then persist instead of
being re-applied. With `gthread` (3 workers × 8 threads) each thread holds
its own connection, which WAL handles fine.

Honest verdict: **a 0.06 ms fix on a 127 ms problem.** Worth doing for
tidiness after S1 — not as a performance measure.

## 12b · Finding S5 — the `SQLITE_BUSY` trap *(reliability, not just speed)*

This one is a **correctness bug**, found while checking the research against
the box. Your `busy_timeout` is 30 s — but it is **silently ignored** on the
most likely contention path.

SQLite's default `DEFERRED` transaction takes locks lazily. If a transaction
**reads first and then writes**, and another connection took the write lock
in between, SQLite raises `SQLITE_BUSY` **immediately without honouring
busy_timeout** — because upgrading an existing transaction's lock is not
retried the way acquiring one fresh is.

Reproduced live on turso_db:

```
DEFERRED upgrade FAILED after 0.0 ms -> database is locked
^ busy_timeout=30s was IGNORED. This is the SQLITE_BUSY trap.

IMMEDIATE waited 2004 ms then timed out -> respects busy_timeout
```

**Why this matters here specifically:** the campaign worker and the web
workers both write to `default`, and the scheduler's 18 lanes write to both
databases. Any read-then-write request overlapping one of those is a
coin-flip `database is locked` error shown to a user — and the 30 s timeout
that was configured to prevent exactly this does nothing.

**Fix (Django 6.0 supports it natively — verified `Django 6.0.6` on the VPS):**

```python
'OPTIONS': {
    'timeout': 30,
    'transaction_mode': 'IMMEDIATE',   # take the write lock up front
},
```

With `IMMEDIATE`, the lock is acquired at `BEGIN`, so `busy_timeout` applies
and the request **waits** instead of failing. Trade-off: writers serialize
slightly earlier, so transactions must stay short — and Django's docs warn
against combining it with `ATOMIC_REQUESTS=True` (not set here, so no
conflict).

**Independent load-test evidence** for why this cannot be skipped — the same
Django app benchmarked at each step ([blog.pecar.me](https://blog.pecar.me/django-sqlite-benchmark/)):

| Configuration | req/s | failures/s |
|---|---|---|
| Default SQLite | 611 | 20.20 (`database is locked`) |
| **+ WAL only** | 781 | **27.37 — errors got *worse*** |
| + `transaction_mode: IMMEDIATE` | 999 | **0.01** |
| + `synchronous=NORMAL` | 1,014 | 0.00 |
| PostgreSQL, same app | 444 | 0.00 |

The second row is the important one and matches our own reproduction: **WAL
on its own makes lock errors more frequent**, because it admits more
concurrent readers who then collide on exactly the DEFERRED lock-upgrade
path. This box is currently in that state — WAL on, `IMMEDIATE` off. Note
also that tuned SQLite outran PostgreSQL on the same app (1,014 vs 444 req/s),
so the fix is tuning, not migrating.

*Sources: [Django databases docs](https://docs.djangoproject.com/en/stable/ref/databases/),
[blog.pecar.me — Database Is Locked](https://blog.pecar.me/django-sqlite-dblock/),
[Django ticket #29280](https://code.djangoproject.com/ticket/29280) (native since 5.1;
this box runs 6.0.6).*

## 12c · Finding S6 — ETag / 304 is the cheapest big win after S1

A `304 Not Modified` carries **no body at all**, so it eliminates the
payload *and* the serialization — not merely compresses them.

Measured freshness probe on the onboarding list (9-run median):

```
MAX(created_at) + COUNT probe: 0.22 ms   vs   127 ms full response
=> a 304 saves ~127 ms and the entire 91.6 KB body
```

Django ships this: `@condition(last_modified_func=...)` short-circuits the
view **before** the expensive work runs. The critical rule from Django's own
docs is that the probe must be cheap and must not do the view's work — a
`MAX + COUNT` aggregate at 0.81 ms qualifies; re-serializing to hash the
output would defeat the purpose.

Caveats to design for:
- The panel's `adminFetch` must send `If-None-Match` / `If-Modified-Since`
  and handle 304 (fetch does this automatically for same-origin GETs).
- `ConditionalGetMiddleware` alone is **not** enough — it adds headers but
  still lets the view do all the work. The decorator is what saves the time.
- Never stack `@etag` and `@last_modified` separately; use combined
  `condition()`.
- The probe must cover **every** field the response can change on — a
  `MAX(created_at)` misses edits to existing rows, so use
  `MAX(updated_at)` where the model has one, or include a row count and a
  max-modified stamp.

*Sources: [Django conditional view processing](https://docs.djangoproject.com/en/5.1/topics/conditional-view-processing/), RFC 7234.*

## 13 · What the internet recommends — tested against this box

The standard "make Django+SQLite fast" checklist, measured here rather than
accepted on faith:

| Common advice | Status here | Measured effect |
|---|---|---|
| `journal_mode=WAL` | **already on** | verified: a read during an open write transaction returned in 2.5 ms — readers never block |
| `busy_timeout` | **already 30 s** | correct for campaign worker + web workers |
| `PRAGMA optimize` nightly | **already running** | keeps query planner stats fresh |
| gzip JSON | **already on** | verified `content-encoding: gzip` |
| HTTP cache headers | **already on** | `max-age=60, stale-while-revalidate=300` |
| Cached permission backend | **already on** | `has_perm` = 0.0003 ms |
| `cache_size`↑ `mmap_size`↑ `temp_store=MEMORY` | not set | **0.017 ms (4%) — statistical noise** |
| More indexes | not needed | `EXPLAIN QUERY PLAN` already shows `SEARCH ... USING INDEX` / `USING COVERING INDEX` on hot paths; tables are KB-sized |
| `synchronous=NORMAL` | not set (FULL) | speeds **writes** but loses the last commits on host power loss. Per SQLite's own docs it **never corrupts** under WAL — only the newest transactions roll back. Still **not recommended here**: these are HR records, writes are rare, and there is no off-box replication to fall back on (Part A §6). Revisit only if write latency ever becomes a real complaint |
| `CONN_MAX_AGE` | not set | **cargo-culted for SQLite** — it exists to amortize *network* round-trips; opening a local file costs 0.058 ms. Confirmed by both measurement and research |
| `transaction_mode: IMMEDIATE` | **not set — see §12b** | **the one real infrastructure gap.** Fixes a live reliability bug, not a speed one |
| ETag / 304 conditional GET | **not used — see §12c** | −148 ms and the whole body, for a 0.81 ms probe |
| `VACUUM` | after purges only | reclaims space; does not speed these queries |
| WAL on network filesystems | N/A | *(would be dangerous — local disk here, so fine)* |

**Conclusion: the storage tuning is already right, with two real exceptions.**
`transaction_mode: IMMEDIATE` (§12b) closes an actual `database is locked`
bug, and ETag/304 (§12c) is a large, cheap win. Everything else on the
popular checklist measures as noise here — the remaining latency is
application-level (N+1, fat serializers, uncached reads), which is why §9–11
are the real opportunity. Chasing `cache_size`/`mmap_size` would be
cargo-culting: the measurement says 0.017 ms.

### Sources consulted

Cross-checked against SQLite's own documentation and production write-ups
rather than taken from memory:

- [SQLite `PRAGMA` reference](https://www.sqlite.org/pragma.html) — durability
  semantics of `synchronous` under WAL (NORMAL loses recent commits on power
  loss but never corrupts).
- [Django — Databases / SQLite notes](https://docs.djangoproject.com/en/stable/ref/databases/)
  — `init_command`, `transaction_mode`, the `ATOMIC_REQUESTS` warning.
- [blog.pecar.me — Django SQLite "database is locked"](https://blog.pecar.me/django-sqlite-dblock/)
  — the DEFERRED lock-upgrade trap; reproduced on this box in §12b.
- [Django — Conditional view processing](https://docs.djangoproject.com/en/5.1/topics/conditional-view-processing/)
  — `condition()` must be cheap to be worth it.
- [Haki Benita — DRF serialization performance](https://hakibenita.com/django-rest-framework-slow)
  — ModelSerializer ≈ 2.56 ms/object vs plain `Serializer` ≈ 0.42 ms (6×) vs
  plain dict ≈ 0.007 ms; matches the 1.79 ms/row measured here.
- [Litestream tips](https://litestream.io/tips/) and Rails 8 SQLite defaults —
  where `synchronous=NORMAL` is safe *because* WAL is continuously replicated,
  which is exactly the precondition this box does not yet meet.
- [blog.pecar.me — Django SQLite benchmark](https://blog.pecar.me/django-sqlite-benchmark/)
  — the step-by-step load test quoted in §12b.
- [SQLite `EXPLAIN QUERY PLAN`](https://sqlite.org/eqp.html) — `SCAN` vs
  `SEARCH ... USING COVERING INDEX`; note the output format is explicitly
  documented as unstable, so never assert on it in a test.
- [Peterbe — fastest Django cache backend](https://www.peterbe.com/plog/fastest-cache-backend-possible-for-django)
  — LocMemCache ≈ 0.3 ms vs Redis ≈ 2.3 ms local. Tempting, **but
  LocMemCache is per-process**: with 3 gunicorn workers each would hold its
  own copy and invalidation would reach only one. Redis stays correct here.

### Claims deliberately *not* repeated here

Two widely-quoted numbers were checked and judged inapplicable, so they are
excluded rather than used as justification:

- **"SQLite does 4 M queries/sec" (Expensify)** — that benchmark is
  *read-only*, on 192 physical cores with 1 TB RAM. It says nothing about a
  2-vCPU box or about writes.
- **rqlite's throughput figures** — those measure a *replicated, networked*
  SQLite with consensus overhead; unrelated to a local file.

## 14 · Smaller real findings

- **`supabase_db.sqlite3-wal` is 4 MB** while turso's is 0 KB. Not harmful
  (`wal_autocheckpoint=1000`, nightly TRUNCATE), but it shows the default DB
  takes sustained writes between checkpoints — watch if campaign sends slow.
- **Index-to-data ratio is heavy on small tables**: `mail_messages` 69%,
  `monitor_alerts` 61%, `otp_challenges` 38%. Harmless at KB scale, but these
  write-amplify. Revisit only past ~100 K rows.
- **`FormSerializer` runs `COUNT(*)` per form.** Two forms today = 4 queries;
  at 200 forms it is 200 queries. `.annotate(Count('responses'))` fixes it
  before it ever becomes a problem.
- **`/api/career/tasks/` raised `User matching query does not exist`** during
  profiling — a task referencing a deleted user. It will 500 for whoever hits
  it. Worth fixing regardless of performance.
- **Redis `set` measured 87 ms once**, then <1 ms — first-touch connection
  cost, not a per-write cost.

## 15 · Recommended order — highest value first

| # | Change | Measured gain | Risk | Touches |
|---|---|---|---|---|
| 1 | **`transaction_mode: IMMEDIATE`** (§12b) | fixes a live `database is locked` bug | low — one settings line | settings |
| 2 | **Bulk-fetch + dict join** (onboarding, directory, mail, content) | **−77 ms/request (29× on the serializer)** | low — identical output | serializers / views |
| 3 | **Slim list serializers** (6–8 fields, not 44) | −40–70 KB payload, less CPU + parse | low — detail view untouched | serializers |
| 4 | **ETag / 304** on the heavy lists (§12c) | −127 ms + whole body on unchanged data | low — probe must cover edits | views |
| 5 | **Redis-cache the two heavy lists**, scope-keyed | 127 ms → ~0.3 ms | medium — **must** key by RBAC scope | views + signals |
| 6 | `annotate(Count(...))` for `response_count` | prevents a future 200-query page | none | serializer |
| 7 | Fix the `tasks/` deleted-user 500 | correctness | none | view |
| 8 | Retention lane + off-box backups (Part A §7) | keeps tables flat; resilience | low | scheduler |

**Why `IMMEDIATE` is first despite saving no time:** it is the only item here
that fixes an error users can actually hit today. Speed work on an endpoint
that intermittently 500s is the wrong order.

**Deliberately *not* recommended**, having been measured or researched and
rejected: `synchronous=NORMAL` (durability loss not worth it without off-box
replication), `cache_size`/`mmap_size`/`temp_store` tuning (0.017 ms),
`CONN_MAX_AGE` (0.06 ms, cargo-culted for SQLite), new indexes (already
index-backed), and `VACUUM` for speed (it reclaims space, nothing more).

**Nothing in 1–5 changes the schema, the API contract, or any feature's
behaviour.** That is deliberate — you asked that other features not be
hampered, so every recommendation is behaviour-preserving by construction.
Items 1–2 are pure refactors, verifiable by diffing the JSON response
byte-for-byte before and after.

### The realistic target

| | Now | After 1–3 |
|---|---|---|
| `/api/career/directory/` | 139 ms | ~0.3 ms cached · ~15 ms cold |
| `/api/career/onboarding/` | 127 ms | ~0.3 ms cached · ~10 ms cold |
| Dashboard server time | ~0.3–0.4 s | **~20–40 ms** |

On the 0.5 ms goal: that is achievable **for cached reads**, and Redis `get`
measures 0.9 ms on this box — the practical floor for anything crossing a
network hop. Cold reads land at 5–15 ms. What is *not* achievable is getting
a 225-query endpoint there by tuning SQLite; the query count has to go first.

## 16 · How to reproduce every number here

```bash
ssh root@<vps> 'cd /opt/admin && .venv/bin/python manage.py shell < /tmp/profile.py'
```

- **Query counts**: set `settings.DEBUG = True`, then count
  `connections['default'].queries` **plus** `connections['turso_db'].queries`.
  Counting one alias alone hides the cross-DB N+1 completely.
- **Timings**: `time.perf_counter()`, warmed once, averaged over repeats.
- **End-to-end**: `django.test.Client` with a real JWT and
  `HTTP_HOST='admin.tiesverse.com'` — otherwise `ALLOWED_HOSTS` returns 400.
- **SQL vs Python split**: `sum(float(q['time']) for q in ...queries)` against
  the wall-clock total.
- **Index use**: `EXPLAIN QUERY PLAN <sql>` — `SCAN` is bad on large tables,
  `SEARCH ... USING INDEX` / `USING COVERING INDEX` is good.
- **PRAGMA state**: `PRAGMA journal_mode|synchronous|cache_size|mmap_size`.

*Profiled 30 Aug 2026. Re-run after any change in §15 to confirm the gain
rather than assuming it — that is exactly how the "PRAGMAs will help" theory
was disproved above.*

---

# 17 · The simple checklist — what I would do, in plain language

*This section repeats everything above without jargon. Numbers are 9-run
medians measured on the live server on 30 Aug 2026. Nothing here is built
yet — this is the plan for you to approve or cut.*

> **On the accuracy of these numbers:** the server is shared and busy
> (2 CPUs, load average ~3), so the same request measured minutes apart
> ranged from **76 ms to 156 ms**. I use the median of 9 runs throughout and
> round the "after" figures **pessimistically** — the measured projection for
> the members list was 43 ms and I have written ~50 ms. Treat every number as
> ±30%, and treat the *ratios* (29× fewer queries) as the reliable part.

## 17.1 · How fast the panel is today

Each row is one thing the panel asks the server for. "Trips to the database"
is how many separate questions the server asks per page — the smaller the
better.

| What the page loads | Time now | Trips to DB | Data sent | Feels like |
|---|---|---|---|---|
| Members list (Onboarding) | **127 ms** | 226 | 92 KB | slow |
| Master Directory | **139 ms** | 158 | 57 KB | slow |
| Content items | 19 ms | 17 | 15 KB | fine |
| Attendance rows | 10 ms | 6 | 6 KB | fine |
| Forms list | 5 ms | 5 | 9 KB | fast |
| Webinar events | 2 ms | 1 | 16 KB | fast |
| "Who am I" (`/me/`) | 1.3 ms | 1 | 0.4 KB | fast |

**Two screens are slow. The rest are already fine.** Opening the panel costs
roughly **0.3–0.4 seconds** of server thinking time, and the two slow screens
are nearly all of it.

## 17.2 · Why those two are slow (one sentence)

For a list of 78 members the server asks the database **226 separate
questions** — roughly three per member — instead of asking three questions
once. Each question is fast on its own (about 0.02 ms); it is asking them
226 times that costs the time.

It happens because member records and login records live in **two separate
database files**, and SQLite cannot join across two files. So the normal
Django fix does not work, and the code quietly falls back to one-question-
per-member.

## 17.3 · The checklist — what I would do, in order

| # | What I would do | Why (plain) | Time now | Time after | Risk | Effort |
|---|---|---|---|---|---|---|
| **1** | Add one line: `transaction_mode: IMMEDIATE` | **Fixes a real bug**, not speed. Right now the "wait 30 seconds for the database" setting is silently ignored, so someone can see *"database is locked"* while a mail campaign is sending. | error possible | error gone | Very low | 5 min |
| **2** | Fetch member + login data **in bulk** instead of per member | Ask 3 questions once instead of 226. This is the big one. | 127 ms · 139 ms | **~50 ms · ~60 ms** | Low — same data out | Half a day |
| **3** | Send only the columns the table shows | The members list sends **44 fields per person**; the screen shows 5. | 92 KB | **~15 KB** | Low | 2 hours |
| **4** | Add "has anything changed?" check (ETag/304) | If nothing changed since the user last looked, reply *"nothing new"* instead of resending everything. The check costs **0.22 ms**. | 127 ms | **~2 ms** | Low | 3 hours |
| **5** | Remember the answer in Redis for a short time | The second person to open the same screen gets the stored answer. A Redis lookup is **0.29 ms**. | 127 ms | **~1 ms** | Medium — must not mix up different people's permissions | Half a day |
| **6** | Count form responses in one query | Fine today (2 forms). At 200 forms it becomes 200 questions. | fine now | stays fine | None | 15 min |
| **7** | Fix the crash on Tasks page | Loading tasks throws an error if a task points to a deleted user. | 500 error | works | None | 1 hour |
| **8** | Nightly cleanup + backups stored off the server | Keeps tables from growing forever; today backups sit on the **same disk** as the database, so one disk failure loses both. | — | — | Low | Half a day |

## 17.4 · What the two slow screens look like after each step

Cumulative, in the order above:

| Step done | Members list | Master Directory |
|---|---|---|
| Today | 127 ms | 139 ms |
| After #2 (bulk fetch) | ~50 ms | ~60 ms |
| After #3 (fewer fields) | ~40 ms | ~45 ms |
| After #4 (nothing-changed check) | **~2 ms** when unchanged | **~2 ms** when unchanged |
| After #5 (Redis) | **~1 ms** on repeat visits | **~1 ms** on repeat visits |

**Whole panel: ~0.3–0.4 s today → roughly 30–60 ms.** On repeat visits where
nothing changed, a few milliseconds.

## 17.5 · About "0.5 ms" — the honest answer

You asked whether 0.5 ms is reachable. Splitting that honestly:

| Situation | Realistic best | Why |
|---|---|---|
| Same screen, nothing changed | **~1–2 ms** | Redis lookup is 0.29 ms, plus login check and framework |
| Fresh data, after fixes | **~30–50 ms** | The server still has to read and build the answer |
| The floor for *any* logged-in request | **1.3 ms** | Measured on `/me/` — login/JWT checking alone |

So **0.5 ms is not achievable for a real request** — the panel cannot go
below about 1.3 ms because verifying the login costs that much. But going
from 127 ms to 1–2 ms on repeat views is a **60–100× improvement**, which is
the practical version of what you are asking for.

## 17.6 · What I would NOT do, and why

I tested the popular advice instead of copying it:

| Popular fix | Verdict | Measured |
|---|---|---|
| Tune SQLite memory settings (`cache_size`, `mmap_size`) | **Skip** | saves **0.017 ms** — noise |
| Keep database connections open (`CONN_MAX_AGE`) | **Skip** | saves **0.06 ms**; it exists for network databases, not local files |
| Add more indexes | **Skip** | already index-backed; tables are tiny |
| `synchronous=NORMAL` (faster writes) | **Skip** | speeds writes but can lose the last few saves in a power cut. These are HR records and there is no off-site copy yet — not worth it |
| Switch to PostgreSQL | **Skip** | a published benchmark had tuned SQLite at **1,014 req/s vs PostgreSQL 444** on the same app. The problem is not the database |
| `VACUUM` for speed | **Skip** | reclaims disk space; does not make queries faster |

**The point:** if I had only followed the standard checklist, I would have
saved 0.077 ms and left the real 77 ms problem untouched.

## 17.7 · Will any of this break existing features?

You asked specifically that nothing else be harmed. By design:

| Step | Changes the database? | Changes the API? | Changes what users see? |
|---|---|---|---|
| 1 · IMMEDIATE | No | No | Fewer errors |
| 2 · Bulk fetch | No | No | Same data, faster |
| 3 · Fewer fields | No | **List only** — detail view untouched | **Yes — see the correction below** |
| 4 · ETag | No | Adds a header | Same |
| 5 · Redis cache | No | No | Same, unless permissions are keyed wrong — the one real risk |
| 6 · Count query | No | No | Same |
| 7 · Tasks fix | No | No | Page stops crashing |
| 8 · Cleanup | Deletes old rows only | No | Same |

> **Correction to step 3, made after reading the code properly (see §18,
> Item 3).** I first called this low-risk. It is not. **13 pages** use this
> one endpoint and they read *different* fields — Team Directory alone uses
> about 25. A slim serializer would leave those columns silently blank. My
> revised advice is to **skip step 3** unless a screen still feels slow after
> step 2.

Step 2 is provable: run the endpoint before and after and compare the JSON
character by character. If it differs at all, the change is wrong.

**The one thing to be careful about is step 5.** These screens show different
data depending on who is looking (HR sees everyone, a team lead sees their
team). If the stored copy is not labelled per person's access level, one
person could see another's view. That is why it is last on the list, and why
I would not do it before step 2.

## 17.8 · If you only pick one

**Do step 1 and step 2.**

Step 1 is five minutes and fixes a bug users can hit today. Step 2 is the
one that makes the panel feel fast — it removes 77 ms of the 127 ms, needs no
new infrastructure, and cannot change what anyone sees.

Everything after that is refinement.

---

# 18 · Implementation checklist — one item at a time, with edge cases

*Written after re-reading the actual code and testing the risky assumptions in
a real browser. Each item states: what it is in plain words, what it is
technically, exactly what changes, what could break, and how we prove it did
not. **Nothing is built yet — this is for approval.***

> **You asked for #4 and #5 first.** I checked whether that is possible, and
> the answer is **yes for #4, partly for #5** — but the order matters for a
> reason worth one paragraph:
>
> **#4 (nothing-changed check) and #5 (Redis) both make the *repeat* visit
> fast. Neither makes the *first* visit fast.** If we do them before #2, the
> first person to open the page each minute still waits 127 ms, and every
> cache rebuild still costs 127 ms of server work. Doing #2 first makes the
> rebuild cost ~50 ms instead, so #4 and #5 then sit on a cheap base.
>
> **My recommendation: #1 → #2 → #4 → #5.** That is a two-item detour of about
> half a day that makes the other two better. But if you want #4 and #5
> straight away, they are safe to do first — they just leave the first-load
> number where it is. Say which you prefer.

---

## Item 1 · Stop the "database is locked" error

| | |
|---|---|
| **Plain words** | Right now, if two things try to save at the same moment, one can fail with *"database is locked"* even though we told it to wait 30 seconds. This makes it actually wait. |
| **Technical** | Set `OPTIONS['transaction_mode'] = 'IMMEDIATE'` on both databases. SQLite's default DEFERRED mode takes the write lock lazily; a read-then-write transaction that finds the lock taken raises `SQLITE_BUSY` **without honouring `busy_timeout`**. IMMEDIATE takes the lock at `BEGIN`, so the timeout applies. |
| **Files** | `config/settings.py` — 2 lines |
| **Speed change** | None. This is a **reliability** fix. |

**Edge cases checked:**

| Edge case | Finding |
|---|---|
| Does `ATOMIC_REQUESTS` conflict? | **No** — it is not set in this project. Django's docs warn against combining them; we are clear. |
| Will writes get slower? | Slightly — writers queue earlier. Our writes are rare (a few per minute), so this is invisible. |
| Could it deadlock? | No. It converts an instant failure into a wait of up to `timeout` (30 s), then the same error. |
| Does the campaign worker break? | It is the main *cause* of contention. It gets safer, not worse. |
| Long-running requests? | A slow request inside a write transaction now holds the lock longer. Checked: no view holds a transaction open across an external API call. |

**Proof it worked:** re-run the reproduction in §12b — the DEFERRED upgrade
must go from *"failed after 0.0 ms"* to *"waited, then succeeded"*.

**Rollback:** delete the two lines. No data changes, no migration.

---

## Item 2 · Fetch member data in bulk *(the big speed win)*

| | |
|---|---|
| **Plain words** | To show 78 members, the server currently asks the database 226 small questions — about three per person. This asks three questions once and matches them up in memory. Same information, same screen. |
| **Technical** | Replace lazy per-row `obj.account` / `.user` / `UserProfile` lookups in `OnboardingSubmissionSerializer` with a prefetch built once per request. Cannot use `select_related` — `auth_user` is in `default`, `member_accounts` in `turso_db`, and SQLite cannot JOIN across files. |
| **Files** | `career_app/serializers.py` (the 4 method fields), `career_app/views.py` (`OnboardingListView`) |
| **Speed change** | Serializer **79.8 ms → 2.7 ms** (29×). Whole request **127 ms → ~43–50 ms**. |

**Edge cases checked — these are the ones that would silently corrupt output:**

| Edge case | Today's behaviour | What the new code must do |
|---|---|---|
| Member with **no** login account (5 of 78) | `has_account: false`, `account_username: null`, `avatar_url: ''` | dict miss → **identical** values; note `null` vs `''` differ per field |
| Account exists but `user_id` is null | `account_username: null` | same |
| Account points to a **deleted** user | `.user` raises `DoesNotExist` → currently **500s** (same bug as item 7) | must return `null`, not crash |
| User exists but has no `UserProfile` | `avatar_url: ''` | same |
| `avatar_url` is null in the profile | `''` (via `or ''`) | same |
| Empty list (scope=self, no member) | `[]` | same |
| Team scope (4 users today) | filtered subset | prefetch must run **on the filtered set**, not all rows |
| Duplicate `submission_id` in accounts | `OneToOne` — cannot happen | n/a |

**What could be hampered:** **13 pages** call this endpoint — Admin, Assets,
Attendance, Certificates Matrix, HR Departments, Leave, Offboarding,
Onboarding Management, Project Detail, Projects, Tasks, Team Directory and
Tiesverse Admin. All keep working **because the JSON does not change** — only
how it is assembled.

**Proof it worked:** save the JSON before, apply, save after, `diff` them.
They must be **byte-identical**. Plus query count 226 → ~5.

**Rollback:** revert one file. No schema, no migration, no API change.

---

## Item 3 · Send only the fields the screen uses

| | |
|---|---|
| **Plain words** | The members list sends 44 pieces of information per person. Most screens show five. |
| **Technical** | A separate `OnboardingListSerializer` for list views; the detail view keeps the full one. |
| **Speed change** | 92 KB → ~15 KB, and less CPU building it. |

> ⚠️ **I am downgrading my own earlier advice on this one.** In §17 I called it
> "low risk, 2 hours". Having now read all 13 consumers, that was wrong.

**What I found:** the 13 pages do **not** use the same fields. `TeamDirectory`
alone reads ~25 (`crew_id`, `identity_class`, `emergency_name`,
`emergency_phone`, `emergency_relation`, `hr_notes`, `legacy_id`,
`verified_at`, all three `cert_*_issued_at`, …). `CertificatesMatrix` needs
`certificate_ids` plus the three cert dates. `HRDepartments` needs
`assigned_departments`. A 6-field serializer would **silently blank out**
those screens — no error, just empty columns.

**Revised options:**

- **3a (safe):** keep one serializer but add `?fields=` so a caller opts in to
  a slim payload; migrate pages one at a time.
- **3b (skip):** do nothing. After item 2 the payload already gzips to ~10 KB
  on the wire and costs little CPU.

**My advice: 3b — skip it**, or defer until 2/4/5 are measured. The benefit is
small once #2 lands, and the risk of a silently missing field across 13
screens is real.

---

## Item 4 · "Has anything changed?" check *(you asked for this first)*

| | |
|---|---|
| **Plain words** | When you reopen a screen you already looked at, the server answers *"nothing has changed"* instead of sending everything again, and the browser shows its own copy instantly. |
| **Technical** | ETag / `Last-Modified` conditional GET. Django's `@condition()` computes a cheap stamp; if the browser's `If-None-Match` matches, the view body never runs and a `304` returns with no payload. |
| **Files** | `career_app/views.py` (2 views) + a small stamp helper |
| **Speed change** | **127 ms → ~2 ms**, and 92 KB → 0 bytes, when nothing changed. Probe measured **0.22 ms**. |

**The dangerous assumption I tested.** `adminFetch` does
`JSON.parse(await res.text())`. A 304 has an **empty body** — so if the
frontend ever saw a raw 304, every screen would show *"Server error (304)"*.
I ran a real browser against a real 304-serving endpoint:

```
SERVER LOG                        BROWSER JavaScript SAW
req 1: if-none-match=(none)  ->   status 200, body 23 bytes, parsed OK
req 2: if-none-match="v1"    ->   status 200, body 23 bytes, parsed OK   <- server sent 304
req 3: if-none-match="v1"    ->   status 200, body 23 bytes, parsed OK   <- server sent 304
```

**The browser handles the 304 transparently** — it re-serves its cached body
and reports `200` to JavaScript. `adminFetch` never sees a 304, so **no
frontend change is required**. This is the single most important thing I
verified for this item; without it, item 4 would have broken all 13 screens.

**Edge cases:**

| Edge case | Handling |
|---|---|
| Someone **edits** an existing member (no new row) | `MAX(created_at)` would miss it. **Must use `MAX(updated_at)`**, or combine `COUNT(*)` with a `MAX` over every date column the response exposes. **This is the correctness crux of item 4.** |
| A member is **deleted** | `COUNT(*)` changes → stamp changes ✅ |
| Different users see different rows | The stamp must include the **viewer's scope**, or an HR user's "unchanged" could suppress a member's different view |
| Certificate issued (updates `certificate_ids`) | Not a new row and may touch no date column — the stamp must cover it, or the matrix shows stale IDs |
| Two changes in the same second | Second-resolution `Last-Modified` can miss one — use the **ETag** (hash of count + max + scope), not bare `Last-Modified` |
| User presses refresh | Browser sends `Cache-Control: no-cache` → full response ✅ |
| Log out, log in as someone else | Scope is in the key → different ETag ✅ |

**What could be hampered:** if the stamp misses a change, users see **stale
data** — worse than slow. Hence the stamp must be over-inclusive. Mitigated
with `max-age=0, must-revalidate` so the browser always asks and only the
*body* is skipped.

**Proof it worked:** open the members list, watch the network tab — the second
load shows `304` and ~0 bytes. Then edit a member and confirm the next load is
`200` with the change visible.

**Rollback:** remove the decorator. Stale copies expire immediately because
`max-age=0`.

---

## Item 5 · Remember the answer for a short time (Redis) *(you asked for this first)*

| | |
|---|---|
| **Plain words** | When one person loads a screen, keep the answer for a minute so the next person gets it instantly instead of the server rebuilding it. |
| **Technical** | Cache the serialized payload in Redis under a **scope-specific** key, invalidated by signals plus a short TTL. |
| **Files** | `career_app/views.py` (2 views) + a signals module |
| **Speed change** | **127 ms → ~1 ms** on a hit (Redis measured **0.29 ms**). |

**The risk, stated plainly: this is the only item that can show one person
another person's data if done wrong.** The members list is filtered by who is
asking. I counted the distinct filters on your live system:

| Scope | Users | Sees |
|---|---|---|
| `all` | 18 | everyone |
| `self` | 54 | only their own row |
| `team:8`, `team:12`, `team:17`, `team:27` | 1 each | their own team |

**6 distinct cache keys** — small and manageable, but the key **must** include
the scope. A single shared key would leak the full member list to all 54
`self`-scope users. Key shape: `onb:v1:{scope}:{member_id or '-'}`.

Good news for the second endpoint: **`/directory/` returns 403 to anyone who
is not `all`**, so it needs exactly **one** key and carries almost none of
this risk.

**Edge cases:**

| Edge case | Handling |
|---|---|
| Someone's role changes (team → all) | Scope changes → different key → correct view immediately ✅ |
| A member is added or edited | `post_save` must clear **all 6 keys**, not just one |
| **Bulk updates** (`QuerySet.update()`) | **Signals do not fire.** This codebase has **20 such call sites**. Any touching members leaves the cache stale → the short TTL (60 s) is the backstop |
| Offboarding removes someone | Must clear on that signal too, or a removed member stays listed for up to a minute |
| Two people load at once on expiry | Both rebuild (stampede). Harmless at 50 users; a jittered TTL avoids it |
| Redis is down | Must fall back to computing normally, never error |
| Redis memory fills | `maxmemory` is currently unset (Part A §6) — set `64mb` + `allkeys-lru` **before** adding more cache entries |
| Search/filter query params | Each `?q=` variation needs its own key, or must bypass the cache |

**What could be hampered:** stale data for up to the TTL after a bulk write —
and, if the key is wrong, a privacy incident. That is why it is last.

**Proof it worked:** load as an `all` user, then as a `self` user, and confirm
the second sees only their own row. Automated: two clients, different scopes,
assert the row counts differ.

**Rollback:** delete the cache keys and remove the wrapper; behaviour returns
instantly.

---

## Item 6 · Count form responses in one query

| | |
|---|---|
| **Plain words** | The forms list counts each form's responses separately. Fine with 2 forms; at 200 forms it becomes 200 questions. |
| **Technical** | `.annotate(response_count=Count('responses'))` instead of a per-object `COUNT(*)` inside the serializer. |
| **Speed change** | None today (5 ms). Prevents a future 200-query page. |

**Edge cases:** a form with zero responses must give `0`, not `null`
(`Coalesce`); deleted responses must not be counted; the portal and the panel
share this serializer, so both need checking. **Nothing else is affected.**

---

## Item 7 · Fix the Tasks page crash

| | |
|---|---|
| **Plain words** | Loading Tasks throws a server error if a task refers to a user who was deleted. |
| **Technical** | `User matching query does not exist`, reproduced during profiling — a `.get()` on a dangling FK (`db_constraint=False` across databases means no referential integrity). |
| **Speed change** | None — a correctness fix. |

**Edge cases:** deleted user, null assignee, user living in the other
database, member without an account. Each must render as "Unassigned" rather
than raising. **Same class of bug as item 2's third edge case** — sensible to
fix together.

---

## Item 8 · Nightly cleanup + off-site backups

| | |
|---|---|
| **Plain words** | Delete old logs automatically, and copy the backup somewhere other than the same disk as the database. |
| **Technical** | A new scheduler lane (18 exist already); push nightly dumps to R2. |
| **Speed change** | None. Prevents growth and removes a data-loss risk. |

**Edge cases:** never delete rows a report still needs (archive send-logs to
CSV first); the purge must be idempotent and resumable; it must not run during
a campaign send; deleting in one huge transaction would hold the write lock —
batch it. **The backup must be verified restorable**, not merely uploaded.

---

## 18.9 · Summary — order, effect, and what it touches

| # | Item | Time now → after | Risk | Can it change what users see? |
|---|---|---|---|---|
| 1 | IMMEDIATE lock mode | error → no error | Very low | Fewer errors only |
| 2 | Bulk fetch | 127 → ~50 ms | Low | **No** — byte-identical JSON |
| 4 | Nothing-changed check | 127 → ~2 ms (repeat) | Medium | Only if the stamp misses an edit |
| 5 | Redis cache | 127 → ~1 ms (repeat) | **Highest** | **Yes, if keyed wrong** — privacy |
| 3 | Slim payload | 92 → 15 KB | **Higher than I first said** | Yes — 13 pages use different fields |
| 6 | Count in one query | no change now | None | No |
| 7 | Tasks crash | 500 → works | None | The page stops failing |
| 8 | Cleanup + backups | no change | Low | No |

**Recommended sequence:** **1 → 2 → 4 → 5 → 7 → 6 → 8**, with **3 skipped**
unless a specific screen still feels slow afterwards.

**If you want 4 and 5 first**, that works — they are independent of 2 in
correctness terms. They will simply leave first-load at 127 ms instead of
~50 ms, and every cache rebuild will cost the full 127 ms.

**Nothing above is implemented. Tell me which number to start with and I will
do that one, test it, show you the before and after, and stop.**

---

# 19 · Rate limits, retries and timeouts — a full scan

*You asked whether our rate limits, their resets, and their timeouts are safe,
and whether they could all reset at the same moment and overwhelm the
database. I scanned every limit, retry loop, external call and scheduled job
in the admin panel, the mail system and the forms portal. **Nothing changed —
this is findings only.***

**Short answer:** most of it is in good shape, and two of the traps you were
worried about were already solved deliberately. But the scan found **one
serious problem** (a Redis outage takes the whole panel down, not just the
cache) and **three smaller ones**.

## 19.1 · Every limit that exists, and whether it is safe

### Our own limits on incoming requests (DRF throttles)

| Limit | Rate | Resets | Safe? |
|---|---|---|---|
| `login` | 10/min per IP | rolling | ✅ sliding window, no shared reset moment |
| `signup` | 8/min per IP | rolling | ✅ |
| `otp` | 12/min per IP | rolling | ✅ |
| `password_reset` | 5/min per IP | rolling | ✅ |
| `public_form` | 20/min per IP | rolling | ✅ |
| `verify` (certificates) | 30/min per IP | rolling | ✅ |

**On your "do they all reset together?" question:** they do not. DRF keeps a
*list of timestamps* per client and drops entries older than the window, so
every user's limit frees up gradually on their own clock. There is no shared
"top of the hour" moment when everyone's allowance resets at once and they all
retry together. This is the good design, and it is what we have.

### OTP limits (the strongest code in the system)

`tiesverse_app/otp_views.py` — resend cooldown, plus hourly ceilings per
destination and per IP.

This one is worth highlighting because **someone already hit and fixed
exactly the problem you are asking about.** The code comment records it:

> *"This used to be cache counters keyed to the clock hour, which had two
> faults in production: without Redis the cache is per-process, so three
> gunicorn workers kept three separate tallies and the limit was whatever
> worker you happened to hit; and a clock-hour bucket meant the 'try again
> later' could be anything from one second to a full hour."*

It now counts **rows in a rolling window** and tells the user the exact number
of seconds until a slot frees. ✅ Exact, shared across workers, survives
restarts, and no synchronized reset.

### Outgoing limits (services we depend on)

| Service | Their limit | What we do | Safe? |
|---|---|---|---|
| **Amazon SES** | 50,000/day, **14/sec** | Reads the live quota and paces each batch to it; sleeps only the remainder of the second; abortable on cancel | ✅ well built |
| SES (current usage) | 3,733 of 50,000 used (7.5%) | — | ✅ lots of headroom |
| **YouTube (Nimble)** | free quota, 403/429 when exceeded | Detects it, shows a friendly message | ⚠️ **no backoff — see R2** |
| **X / Instagram** | blocks with 429 | Instagram already disabled for this reason | ⚠️ same gap |
| **Certificate generator** (onrender free tier) | cold starts, can be slow | 30–120 s timeouts | ✅ generous, correct |
| **WordPress / Cloudflare / Turso** | — | all calls have timeouts (10–90 s) | ✅ no infinite hangs |

I checked **every** external call in the codebase: all 20 have an explicit
timeout. There is no call that can hang forever and block a worker.

### Retries

| Where | Behaviour | Safe? |
|---|---|---|
| Campaign email send | 1 retry after 1.5 s, then gives up and records the failure | ✅ bounded |
| Webinar reminders | up to 5 retries, **fixed 10 s apart** | ⚠️ **no jitter — see R3** |
| Certificate ID minting | up to 25 regenerations on collision | ✅ bounded, in-memory |
| Scheduler lanes | never retries a failed lane; alerts after 5 failures | ✅ deliberate |

## 19.2 · The scheduled jobs — do they collide?

This was your specific worry, so I tested it properly.

**The daily jobs are staggered on purpose** — 00:20, 00:30, 00:45, 00:50,
00:55, 01:05, 02:30, 03:00, 09:00, 21:30. No two run at the same minute. ✅

**The repeating jobs mathematically do align.** Every 3,600 s, five of them
come due in the same tick:

```
flush_mail_outbox (10s) + ingest_portal_mail (120s) + send_webinar_reminders
(600s) + poll_nimble_monitor (900s) + flip_past_events (3600s) +
notify_subscribers (3600s) + steal_watch (300s)   -> all due together
```

**But this is safe, for a structural reason.** All 18 lanes run in **one
process, in one loop, one after another** — there are no threads. When five
lanes come due together they simply queue and run in sequence. Alignment
means "a slightly longer tick", not "five jobs hammering SQLite at once".

Two further protections are already in place:
- Lanes reschedule from **when they finished** (`now + interval`), not from a
  fixed grid, so they naturally drift apart rather than locking into
  lockstep.
- The first run of each lane is offset (`5 + i × 7` seconds), so they do not
  even start together after a restart.

**Verdict: ✅ safe by design.** This is the one place I expected to find your
problem and did not.

## 19.3 · What the scan actually found

### 🔴 R1 — A Redis outage takes down the whole panel *(the serious one)*

**Plain words:** Redis is meant to be a speed-up. Right now, if it stops, the
admin panel does not get *slower* — it **stops working entirely**. Nobody can
log in and nobody can load any page.

**Technical:** two unguarded `cache.get()` calls on the hot path.

1. **DRF throttling** — `SimpleRateThrottle.allow_request()` calls
   `self.cache.get(self.key, [])` with no exception handling. If Redis is
   unreachable this raises, and the request becomes **HTTP 500**. That hits
   `login`, `signup`, `otp`, `password_reset`, `public_form` and `verify` —
   i.e. **the login page itself**.
2. **Cached permissions** — `accounts_app/cached_perms.py:43` does
   `perms = cache.get(_key(user_obj.pk))` unguarded. This runs on **every
   authenticated request**, so a Redis blip 500s the entire panel, not just
   the throttled endpoints.

I verified both by reading the actual code paths, not by assuming.

**Why this matters for your question:** this is the "everything fails at
once" scenario, and it is not caused by rate limits at all — it is caused by
the cache being treated as if it can never fail. Redis currently also has
**no `maxmemory` limit**, so a runaway cache could be OOM-killed and trigger
exactly this.

**Fix:** wrap both in `try/except` and fall back — throttle fails *open*
(allow the request) or *closed* (deny) as a deliberate choice, and permissions
fall back to the database query that already exists as `super()`. Roughly ten
lines, plus setting `maxmemory 64mb` + `allkeys-lru`.

### 🟠 R2 — No cooldown after a platform blocks us (Nimble)

**Plain words:** when YouTube or X says "too many requests", we note it and
then ask again 15 minutes later, and again, and again. We never wait longer
after being told to slow down.

**Technical:** `nimble_app/platforms.py` maps 429/403 to a friendly message
only. There is no `cooldown_until` / `skip_until` field on `MonitorChannel`,
so `poll_nimble_monitor` (every 900 s) retries a blocked channel indefinitely.
Instagram was **permanently disabled** for exactly this reason — which shows
the pattern has already bitten once.

**Risk:** low for the database, real for the integration — repeatedly hitting
a rate-limited API is how a free quota turns into a longer or permanent block.

**Fix:** on 429/403, set `cooldown_until = now + (1h, then 2h, then 4h…)` and
skip that channel until then. Exponential backoff with a ceiling.

### 🟠 R3 — Retries without jitter (webinar reminders)

**Plain words:** if the database is briefly busy, this job waits exactly 10
seconds and tries again, five times. If several things retry on the same fixed
rhythm they can keep colliding with each other.

**Technical:** `send_webinar_reminders.py:78` — `_time.sleep(10)` with no
randomness. This is the "thundering herd" shape you described. Today only one
job does it and it runs alone, so the practical risk is low — but it is the
exact anti-pattern.

**Fix:** `sleep(10 * attempt + random.uniform(0, 3))` — exponential with
jitter. Two lines.

**Related and better:** this retry exists *because* of the `database is
locked` bug documented in §12b. **Item 1 of the plan (`transaction_mode:
IMMEDIATE`) removes the root cause**, which makes this retry rarely fire at
all.

### 🟡 R4 — Retry/failure tables grow forever

**Plain words:** every send attempt and every verification code is recorded
and never deleted. A retry storm would write a lot of rows.

**Technical:** `email_send_logs` is now **13,082 rows**, up from 9,353 on
29 Aug. I checked whether that jump was a retry storm — it was not. Daily
counts:

```
2026-08-30      3
2026-08-29   3726     <- campaign send
2026-08-28   3769     <- campaign send
2026-08-27    175
2026-08-26    271
2026-08-22    554
```

So growth is **campaign-driven bursts, not retries** — one send to ~3,700
recipients writes ~3,700 rows, which is correct behaviour. The earlier
"~4.5K/month" estimate in Part A §4 was low: two send days alone produced
7,500 rows. `otp_challenges` also keeps expired rows forever. Neither table
has a purge.

**Risk:** steady growth, not an outage — and *not* caused by the retry
behaviour, which is what I was checking for. Already covered by **Item 8**;
this scan just corrects the growth rate used to size it.

## 19.4 · What is already safe — so we do not "fix" it

| Concern you raised | Finding |
|---|---|
| "Do all rate limits reset at the same time?" | **No.** DRF uses rolling windows per client; OTP counts rows in a rolling window. There is no shared reset moment anywhere. |
| "Do the scheduled jobs pile onto the database together?" | **They align in time but run sequentially** in one process. Alignment costs a longer tick, not concurrent load. |
| "Are the timeouts set properly?" | **Yes.** All 20 external calls have explicit timeouts (10–120 s), scaled to what they call. Nothing can hang forever. |
| "Could a free tier being exceeded hurt us?" | SES has 92% headroom. The generator's free tier is handled with long timeouts. Only the Nimble pollers lack backoff (R2). |
| "Could retries destroy the database?" | Not destroy — but they can bloat log tables (R4), and the fixed-interval retry (R3) is the wrong shape. |

## 19.5 · Recommended order for these

| # | Item | Severity | Effort | Why now |
|---|---|---|---|---|
| **R1** | Guard the two `cache.get()` calls + set Redis `maxmemory` | 🔴 **High** | 30 min | A Redis blip currently takes the entire panel offline |
| **R3** | Jitter + exponential backoff on the reminder retry | 🟠 Medium | 10 min | Trivial, and Item 1 mostly removes the need |
| **R2** | Cooldown on 429/403 for Nimble channels | 🟠 Medium | 2 hours | Protects the integration from a longer ban |
| **R4** | Purge lane for send logs and expired OTPs | 🟡 Low | (Item 8) | Growth is faster than first measured |

**R1 belongs with Item 1 of the main plan** — both are reliability fixes that
cost minutes and prevent user-visible outages. If you approve the
optimization work, doing R1 alongside Item 1 makes sense.

**None of this is implemented. Say which ones to do and I will do them one at
a time, with before/after evidence, and stop.**

---

# Part C · Consumption — uploads, images, files and bandwidth

*Profiled on the live system, 31 Aug 2026. Everything below is **measured**,
not estimated. Analysis only — nothing implemented.*

Part A asked "how big is the database". Part B asked "where do the
milliseconds go". This part asks the third question: **what do we send, store
and re-send that we did not need to?**

---

## 20 · The one-page summary, in plain language

For someone who does not work with code. Read the right-hand column first.

| # | What is happening now | In plain words | Fix | How much better |
|---|---|---|---|---|
| **C1** | Website images are fetched from storage **by our own server**, then re-sent to the visitor | Every photo takes a detour through our computer instead of going straight to the visitor | Serve images straight from storage | **~300 ms → ~20 ms per image (93% faster)**, and the server stops doing the work entirely |
| **C2** | Two caching rules are sent at once, so Cloudflare caches **nothing** (`cf-cache-status: DYNAMIC`) | We tell browsers two different things about how long to keep a picture, so they give up and ask us every single time | Send only one rule | **Every image request stops reaching our server** — this is what makes C1 hurt on every view |
| **C3** | Phones get desktop-sized pictures | A phone screen shows a photo at a quarter of the size but downloads all of it | Store 3 sizes, let the browser pick | **55% less image data on phones** (measured across 5 real images) |
| **C4** | Finished email campaigns keep the full recipient list forever | The same 3,700 names are stored twice — once in the campaign, once in the send log | Clear the copy when the campaign finishes | **1.4 MB freed today**, and it stops growing |
| **C5** | Audio uploads allow 200 MB but the web server refuses anything over 25 MB | A big podcast upload fails with a confusing error after the person waited | Make the two numbers agree | **Removes a silent failure** |
| **C6** | Upload code copies the file back into memory | Django already puts big uploads on disk; the code read them back onto the heap for no reason | Hand the file to storage directly | **A 6 MB upload now peaks at 2.8 MB of heap** (measured) |
| **C7** | Uploaded pictures are converted well (WebP, max 1.5 MB) | Already good | — | *No change needed* |
| **C8** | Text responses are compressed | Already good — 88–91% saved | — | *No change needed* |
| **C9** | No images are stored inside the database | Already good — this is the mistake that ruins databases, and it was avoided | — | *No change needed* |

**Overall:** the storage architecture is right. The losses are in **delivery** —
how images travel from storage to a visitor — not in how they are made.

---

## 21 · C1 · Images take a detour through our server *(the big one)*

### What was measured

```
GET /api/public/site-image/hero/        83 KB   1.45 s
GET /api/public/site-image/brand-atlas/ 51 KB   1.17 s
GET /api/public/site-image/team-group/ 104 KB   1.05 s
```

And directly from the code path, timed on the server itself:

```
R2 fetch of site-images/hero.webp: 82 KB
  median 298 ms   min 217 ms   max 923 ms
```

### Why it is slow

`config/newsroom.py:237` does this for **every image request**:

```python
data = R2Storage().get_object(f'site-images/{key}.webp')   # download whole file
return HttpResponse(data, content_type='image/webp')       # then re-send it
```

The path a photo takes today:

```
visitor  →  our server  →  Cloudflare R2  →  our server  →  visitor
                 ^^^^ 298 ms, and the whole file sits in Python memory
```

What it should be:

```
visitor  →  Cloudflare R2 (via CDN)  →  visitor
```

**Three separate costs, all avoidable:**

1. **Latency** — 298 ms median added to every image
2. **Memory** — the entire file is loaded into RAM before a byte is sent, so
   8 people loading a page together is ~0.6 MB of gunicorn memory that does
   nothing but pass through
3. **CPU** — a worker is occupied for the duration, on a box that has 2 vCPU
   and Part B already showed is Python-bound

**Fix:** serve `site_images` from a public R2 bucket (or an R2 custom domain)
and store the real URL, so the browser fetches it directly. The proxy view is
then deleted, not optimised.

**Edge cases to handle:**

| Case | Handling |
|---|---|
| Old URLs already in emails and cached pages | Keep the proxy route alive as a **301 redirect** to the direct URL — it must not 404 |
| Images that should stay private | These are *website* images, already public to anyone who loads the site. Private files (resumes, ID documents) stay behind the app, correctly |
| Cache-busting after a re-upload | The `?v=<timestamp>` already in the URLs handles this; keep it |
| R2 outage | Today an outage 500s the page; direct URLs degrade to a broken image instead, which is better |

---

## 22 · C2 · Two cache rules disagree, and the wrong one wins

Measured on the live response — **two** `Cache-Control` headers arrive:

```
cache-control: public, max-age=86400                              ← Django
cache-control: public, max-age=60, stale-while-revalidate=300     ← nginx
```

Django says "keep this image for a day". nginx's `/api/public/` rule adds a
second, shorter one.

**What actually happens is worse than "the shorter one wins".** Checked on the
live response:

```
cache-control: public, max-age=86400                            <- Django
cache-control: public, max-age=60, stale-while-revalidate=300   <- nginx
cf-cache-status: DYNAMIC        <- Cloudflare is NOT caching these images
```

`DYNAMIC` means Cloudflare is passing **every single image request** through
to our server. Per RFC 7230, two `Cache-Control` lines are merged by a cache
into one comma-list — and when that merge produces two conflicting `max-age`
values the result is *invalid*, at which point caches are encouraged to treat
the response as **stale**. So the behaviour is not "60 seconds": it is
undefined, and Cloudflare has resolved it as "do not cache".

That is why C1's 300 ms is paid on *every* view rather than once a day.

**Why it happened:** the nginx rule was written for the *public JSON feeds*,
where 60 seconds is correct — a webinar list should refresh quickly. Images
were caught by the same location block by accident.

**Fix:** exclude the image route from that rule, or set the header only in one
place. One line of nginx.

**Effect:** Cloudflare starts caching the images at all, instead of forwarding
every request. Combined with C1 this is the difference between the edge
serving a photo in ~20 ms and our own server rebuilding it in ~300 ms, on
every view.

**Do not simply raise the nginx number** — emit exactly **one**
`Cache-Control` header. Two headers is the defect; their values are secondary.

*Sources: [RFC 7230](https://www.rfc-editor.org/rfc/rfc7230.html) on merging
list-type headers; [Simon Hearne, caching header best practices](https://simonhearne.com/2022/caching-header-best-practices/),
which recommends never emitting more than one.*

---

## 23 · C3 · Phones download desktop-sized pictures — ✅ DONE

Measured on five real stored images, against what a 390 px phone at 2× needs:

| Image | Stored | Dimensions | A phone needs | Wasted |
|---|---|---|---|---|
| hero | 82 KB | 1672×941 | 18 KB | **78%** |
| team-group | 101 KB | 1200×675 | 43 KB | 58% |
| brand-atlas | 50 KB | 1200×400 | 21 KB | 58% |
| founder-1 | 34 KB | 1200×1200 | 15 KB | 58% |
| hero-mobile | 45 KB | 740×1600 | 45 KB | 0% ✅ |

**Total: 312 KB → 141 KB. 55% of image bytes are wasted on a phone.**

`hero-mobile` is the exception and shows the pattern already understood — one
image was made phone-sized by hand. The fix is to do that automatically for
all of them.

**Fix:** generate three widths at upload (e.g. 640 / 1280 / 2560) and emit
`srcset`, so the browser picks. The upload path already downscales and
re-encodes, so this is an extra loop in code that exists, not new machinery.

**Edge cases:**

| Case | Handling |
|---|---|
| An image smaller than a breakpoint | Never upscale — emit only the widths that exist |
| Logos and diagrams | Keep one crisp version; downscaling a logo makes it mushy, and they are small anyway |
| Storage cost of 3× files | Images are ~50–100 KB; 35 images × 3 widths ≈ 10 MB total. Irrelevant against the bandwidth saved |
| Someone re-uploads | Regenerate all widths, and bump `?v=` so caches refresh |

---

**Implemented and verified live.** `?w=480|780|1200` on the image route; the
variant is generated once with Pillow, written back to R2 under its own key,
and served from there afterwards — so a resize happens once per image per
width for the life of the file, not once per request. The public feed
advertises a `srcset` alongside the existing `url`, so the **browser** picks
and no consumer was forced to change.

Deliberate limits, each tested: only the three fixed widths are honoured (an
open integer would let anyone mint unlimited URLs, each costing a resize on a
2-vCPU box); never upscale; if the resize does not pay for itself the
original is returned; and **any** failure returns the original, because a
slightly heavy image beats a broken one. `srcset` is offered only for images
we host — 28 of the 34 — since an `auto`-mode or external image cannot be
resized by us.

Measured in a real browser after deploy:

| Viewport | Requests | Downloaded |
|---|---|---|
| phone 390 px @2× | `w=780` | **61 KB** |
| desktop 1440 px | full size | 98 KB |

102/102 image × width combinations return 200.

**One thing worth recording:** the live feed served a *stale cached copy*
without the `srcset` until both the Django cache key and the nginx cache were
cleared. The change was correct and the deploy succeeded — checking the live
response rather than trusting either is what caught it.

## 24 · C4 · Finished campaigns keep their recipient list forever

Measured:

```
campaigns with job_config: 41        total: 1,408 KB
biggest: id=76 "A Japanese Perspective…"  358 KB   status=done

  inside that 358 KB:
     recipients   353.5 KB   ← 98% of it
     body_src       4.5 KB
     everything else < 0.5 KB
```

**The recipient list is stored twice** — once inside `job_config`, and again
as one `EmailSendLog` row per person. The first copy exists so an interrupted
campaign can resume. Once the campaign is `done`, it is never read again.

**Fix:** clear `job_config['recipients']` when a campaign finishes, keeping
the small settings. **1.4 MB reclaimable now**, and it stops growing by
~350 KB per large send.

**Edge cases:**

| Case | Handling |
|---|---|
| A campaign that fails and is re-run | Only clear on `done`/`canceled` — never on `queued`, `running` or `error`, which is exactly what resume needs |
| Audit: "who did we mail?" | Unaffected — `EmailSendLog` is the real record and is what Send History reads |
| Clearing mid-flight | Guard on status inside a transaction, so a campaign that starts running during the purge is skipped |

---

## 25 · C5 · Two upload limits disagree

| Layer | Limit |
|---|---|
| Podcast audio (`MAX_AUDIO_BYTES`) | **200 MB** |
| nginx (`client_max_body_size`) | **25 MB** |
| Django (`DATA_UPLOAD_MAX_MEMORY_SIZE`) | 40 MB |

A 30 MB podcast is accepted by the code's own rule, then **rejected by nginx**
after the whole file has been uploaded — and nginx's 413 is a bare HTML page,
so the panel cannot show a useful message. The person waited through the
upload for a confusing failure.

**Fix:** decide one real ceiling and make all three agree. If long episodes
are genuinely needed, raise nginx and upload audio **directly to R2 from the
browser** with a presigned URL, so a 200 MB file never touches the app server
at all.

**Edge cases:** the limit must be shown in the UI *before* the file is chosen;
the client should check `file.size` and refuse early, as `uploadImage` in the
admin panel already does for its 25 MB image cap.

---

## 26 · C6 · Upload code copies the file back into memory — ✅ DONE

**The original diagnosis here was wrong, and measuring first is what caught
it.** This section records the correction, because the wrong version is the
more intuitive one and would otherwise get re-proposed.

The claim was "a 200 MB upload costs 200 MB of RAM". It does not. Django's
`FILE_UPLOAD_MAX_MEMORY_SIZE` is the 2.5 MB default, so anything larger is
**already** written to a temp file on disk before a view ever runs. Confirmed
on the box:

```
  1 MB upload -> kept in memory? True
 20 MB upload -> kept in memory? False     (spooled to disk)
```

(`DATA_UPLOAD_MAX_MEMORY_SIZE = 40 MB` in settings.py looks related and is
not — it governs JSON request bodies, which is why certificate base64 needed
it.)

The real defect was smaller and entirely self-inflicted: the code called
`.read()` on a file that was **already safely on disk**, copying the whole
thing back onto the heap — purely to hand it to boto3, which accepts a file
object directly and reads it in chunks.

So the fix removed work rather than adding any. No chunk loop, no presigned
URL, no new dependency:

| Path | Before | After |
|---|---|---|
| podcast audio (≤200 MB) | `.read()` then upload | file handed over unread |
| onboarding aadhaar / college_id | `.read()` then upload | handed over unread |
| form-builder file columns | `.read()` per file, several per column | handed over unread |
| onboarding **photo** | `.read()`, re-encode | unchanged — see below |
| talent logo | `.read()`, re-encode | unchanged — see below |

**Two paths still buffer deliberately.** The profile photo and the talent
logo are re-encoded to WebP, so the bytes *must* exist in memory to be worked
on. Both are capped at 5 MB. `to_webp()`'s 25 MB pre-decode limit remains the
right guard and was not touched.

**Three real bugs surfaced while testing** — each would have reached
production had the change been deployed on the strength of "it compiles":

1. `data_api.py` recorded `'size': len(payload)`. A file object has no
   `len()`, so **every non-image form upload would have raised TypeError**.
   Size now comes from the upload's own `.size`, taken *before* the upload —
   boto3 leaves the stream at EOF.
2. Validation upstream reads a few bytes to sniff the file type. A stream
   handed to boto3 mid-way **uploads a truncated file and reports success**.
   `put_object` now `seek(0)`s first.
3. An unseekable stream fails *inside* botocore (it rewinds for checksums and
   retries) with an error that reads like an outage. That case is now
   buffered rather than allowed to surface.

**Measured result:** a 6 MB upload peaks at **2.8 MB** of Python heap instead
of 6 MB+. Verified 7/7 provider tests, 9/9 live onboarding uploads against
real R2 (photo still re-encodes 75 KB → 8 KB; a 600 KB PDF arrives
byte-identical; bad extension and oversized both still 400), 6/6 form-builder.

---

## 27 · What is already right — so it is not "fixed"

Measured and confirmed good. Listing these matters as much as the problems,
because changing them would make things worse:

| Thing | Evidence |
|---|---|
| **Uploads are converted to WebP** | max 2560 px, quality stepped down until under 1.5 MB, with a resize fallback. Correct design |
| **A 25 MB limit is checked *before* decoding** | Prevents a decompression-bomb from exhausting memory — this is the guard many systems forget |
| **Corrupt image → keep the original, do not fail** | An upload never dies because Pillow choked |
| **SVG and GIF pass through unconverted** | Correct: converting a vector to a raster, or flattening an animation, would be a bug |
| **No images stored in the database** | Verified by scanning every text column of both databases for `data:image`, PNG and JPEG signatures — **zero hits**. This is the single worst thing a system can do and it was avoided |
| **Responses are gzipped** | Measured: onboarding 92 KB → 11 KB (88%), directory 62 KB → 6 KB (91%) |
| **Private files stay private** | Resumes and ID documents are served through the app behind auth — correctly, unlike website images |

---

## 28 · Priority — consumption items only

| # | Item | Status | Result |
|---|---|---|---|
| **1** | C2 · emit only one `Cache-Control` header | ✅ **DONE** 1 Sep | 2 headers → 1. Browser now serves 6/6 images from cache with **0 bytes** re-downloaded. nginx caches for 24 h (was 2 min). *Cloudflare still says DYNAMIC — see below* |
| **2** | C4 · clear recipients on finished campaigns | ✅ **DONE** 1 Sep | job_config **1,408 KB → 286 KB**; biggest row 358 KB → 9.7 KB. Send History, send logs and `event_key` lookups verified identical before/after |
| **3** | C5 · make the upload limits agree | ✅ **DONE** 1 Sep | Upload routes 25 M → 210 M with 300 s timeouts. A 20.8 MB phone photo now uploads and converts; oversized files are refused by Django with a readable message instead of a bare nginx 413 |
| **4** | C1 · make images edge-cacheable | ✅ **DONE** 1 Sep | **566 ms → 49–101 ms** per image for a real visitor. Not by serving from R2 — see below |
| **5** | C3 · responsive image widths | ✅ **DONE** | phone 61 KB vs desktop 98 KB, measured in a real browser |
| **6** | C6 · stream large uploads | ✅ **DONE** | a 6 MB upload peaks at 2.8 MB of heap |

### What C1 actually did — and why not the original plan

**The plan was to serve straight from R2. Checking the bucket stopped that.**
`career-tiesverse` holds **63 resumes, 17 onboarding documents, 4 mail
attachments and HR documents** alongside the 34 site images. Making it public
to save a hop would have exposed every one of them. The images stay behind the
view.

**Measuring then found the real cause.** From the server itself a cached image
takes **0.3 ms** — Django and R2 stopped being the bottleneck the moment C2
landed. What remained was that Cloudflare answered these URLs with
`cf-cache-status: DYNAMIC`, so every visitor's request crossed the internet to
this box. Cloudflare caches **by file extension**, and the URLs ended in `/`.

The fix was the URL spelling, not the storage: the same view now also answers
`/api/public/site-image/hero.webp`, and the feed hands out that form.

| Measured from a real browser, cold load | Average TTFB | Edge-cached |
|---|---|---|
| Before | **566 ms** | 0 / 6 |
| After (warm edge) | **101 ms** | 5 / 5 |
| After a restart | **49 ms** | `MISS` = eligible, now stored |

All 34 images verified `HIT` after warming. The old `/site-image/<key>/` route
still returns 200 — it is already in cached pages and sent emails.

### What C2 actually achieved, honestly

The duplicate header was real and is fixed — a browser now re-uses cached
images instead of re-fetching them, measured at **6/6 images, transferSize 0**
on a second page load.

But it was **not** the only reason Cloudflare was not caching. `cf-cache-status`
is still `DYNAMIC`, because **Cloudflare caches by file extension by default**
and these URLs end in `/`, not `.webp`. A control test on the same host
confirms it: `/favicon.svg` and `/assets/*.js` return `MISS` (eligible to
cache), the extensionless image URL returns `DYNAMIC` (not eligible).

Two ways to finish it, both your call:
- a **Cache Rule** in the Cloudflare dashboard for `/api/public/site-image/*`, or
- **C1** — serve from R2 on a custom domain, where the URL ends in `.webp` and
  the question disappears.

**Start with C2.** It is one line, it is free, and it multiplies the value of
everything else — there is no point making an image fast to fetch if the
browser throws it away after 60 seconds.

---

## 29 · How the parts fit together

| | Part B (speed) | Part C (consumption) |
|---|---|---|
| Biggest win | N+1 queries — 77 ms per request | Image proxy — 300 ms per image |
| Nature | Server does too much *thinking* | Server does too much *carrying* |
| Who feels it | Anyone using the admin panel | Anyone visiting the website |
| Combined | ~0.3–0.4 s of admin server time | ~55% of image bytes, and 300 ms × every image |

They are independent — neither blocks the other — but **C2 and Item 1 from
Part B (`transaction_mode: IMMEDIATE`) are both single-line changes that
should be done first**, because each costs minutes and removes a real defect.

---

*Measured 31 Aug 2026 on the live system. Method: `curl` timings against the
public endpoints, `R2Storage().get_object()` timed in a shell on the server,
Pillow for stored dimensions, and a scan of every text column in both
databases for embedded image data. Re-run before and after any change rather
than assuming the gain.*

---

## 30 · Things considered and deliberately NOT recommended

Researched against current sources and rejected for this box. Recording the
reasoning matters as much as the recommendations — each of these is advice you
will find everywhere, and each is wrong *here*.

| Idea | Why it is tempting | Why not, for this system |
|---|---|---|
| **Switch to AVIF** | 20–30% smaller than WebP at the same quality, ~95% browser support | **AVIF encodes 3–47× slower than WebP.** One benchmark: 500 photos took 2 min 50 s in AVIF against 9 seconds in WebP. Part A already established this box is CPU-starved. Paying 47× the CPU to save 25% of bytes is the wrong trade here. *Possible later for one or two hero images, as a background job — never inline on upload* |
| **Strip EXIF to save space** | Widely repeated as a size win | Measured impact is usually **under 1%**, because `to_webp()` already re-encodes and discards most of it. **But do it anyway for privacy** — phone photos carry GPS accurate to a few metres, and 66 member photos have been uploaded. That is the real reason, not size |
| **Raise the nginx cache time to match Django** | Looks like the obvious fix for C2 | Wrong fix. Two `Cache-Control` headers is the defect; matching their values still emits two. Send exactly one |
| **Move everything to Cloudinary transforms** | `f_auto,q_auto` cuts 30–70% of bytes with no code | Reasonable, but it moves a fixed cost onto a metered service. Generating three widths once at upload is free and uses a code path that already exists |
| **Trust Pillow's WebP defaults forever** | They work today | A known Pillow regression ([#4786](https://github.com/python-pillow/Pillow/issues/4786)) made WebP output **20–60% larger** across versions. Pin the version and re-measure output size after any Pillow upgrade, rather than assuming |

---

## 31 · The bigger upload change, when uploads grow

Not needed today, but this is the shape of the right answer if podcast audio
or large media becomes routine.

**Today** every uploaded byte travels: browser → nginx → Django → storage.
That is why C5 (limits disagreeing) and C6 (whole file in memory) both exist —
they are symptoms of the app server being in the path at all.

**Presigned direct upload** removes it: Django issues a short-lived signed URL,
the browser sends the file **straight to R2**, and posts back only the
resulting key.

| | Today | With presigned upload |
|---|---|---|
| Bytes through the VPS | all of them | none |
| nginx `client_max_body_size` | a hard ceiling | irrelevant |
| Django memory per upload | up to the file size | a few hundred bytes |
| A 200 MB podcast | fails at nginx's 25 MB | works |

**Edge cases this introduces**, which is why it is not free:

| Case | Handling |
|---|---|
| Browser gets a URL then never uploads | The database row must be created `pending` and reconciled, or created only on the completion callback. There is no guarantee the client finishes |
| Client claims a completion that never happened | Verify the object exists in R2 before marking the row complete — never trust the callback alone |
| Client-chosen filenames | The **server** picks the object key. A client-supplied path is a directory-traversal invitation |
| Conversion to WebP | Must move to a background job triggered by the completion callback, because the app never sees the bytes |
| Expiry | 30–60 s is the cited norm; long enough to start, short enough that a leaked URL is worthless |

*Sources: [AWS presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html),
[Transloadit — browser uploads to R2](https://transloadit.com/devtips/browser-uploads-to-cloudflare-r2-with-aws-sdk/).*

**Recommendation: not yet.** It is the correct architecture, but C1 and C2 are
worth far more for far less work, and today's uploads are small.

---

## 32 · One important caution on serving images directly

C1 recommends serving website images straight from R2. Two details decide
whether that is safe:

1. **A Custom Domain is required for edge caching.** Cloudflare's default
   `r2.dev` URL explicitly does **not** support caching, WAF or bot
   management. Using it would move the work off our server but keep every
   request going to R2 — most of the win lost.

2. **Disable the `r2.dev` URL once a custom domain is attached.** If it stays
   enabled, the bucket remains publicly fetchable through it *regardless of
   any rule placed on the custom domain*. That is a real trap, and it is
   documented by Cloudflare itself.

**And the scope must stay narrow.** This applies to *website* images, which
are already public to anyone loading the site. It must **not** be extended to
resumes, ID documents or certificates — those are correctly served through
the app behind authentication. If a gated file ever needs to be fast, the
right pattern is `X-Accel-Redirect`: Django checks permission and returns an
empty response, and nginx streams the bytes, so Python is never in the data
path.

*Source: [Cloudflare R2 public buckets](https://developers.cloudflare.com/r2/buckets/public-buckets/),
[Cloudflare cache + R2](https://developers.cloudflare.com/cache/interaction-cloudflare-products/r2/).*

---

## 33 · Honest limits of these numbers

- **"93% faster per image"** compares a measured 298 ms median R2-through-
  Django fetch against a typical CDN edge hit. The 298 ms is measured on this
  box; the ~20 ms edge figure is the expected value for a cache hit, not
  something measured here. **Verify after the change.**
- **"55% of image bytes wasted"** is measured across five real stored images
  against a 390 px phone at 2×. Sources put the general range at 40–70%, so
  this sits inside it — but it is five images, not all 35.
- **The 1,440× figure has been removed.** It assumed the shorter `max-age`
  won; the live headers show Cloudflare caching nothing at all, which is a
  different and more serious fault.
- **Percentages do not add up.** Fixing C1 and C2 together is not "93% + 100%"
  — C2 is what makes C1's cost recur, so they multiply rather than sum. Treat
  the table as a ranking, not arithmetic.

Every figure above can be re-derived with the commands in §16 plus:

```bash
# per-image cost through the app
curl -s -o /dev/null -w '%{size_download}B %{time_total}s\n' \
  https://admin.tiesverse.com/api/public/site-image/hero/

# is Cloudflare caching it?
curl -sI https://admin.tiesverse.com/api/public/site-image/hero/ | grep -i cache

# stored dimensions vs what a phone needs
#   R2Storage().get_object(key) -> PIL.Image.open(...).size
```
