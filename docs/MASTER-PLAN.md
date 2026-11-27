# TIES Server — Master Plan (the one file to read)

Written 28 Aug 2026. Simple language on purpose. Everything here is a PLAN —
nothing has been applied yet. Each task can be done alone, one by one, in the
order listed. The technical deep-dives live in
[PERFORMANCE-AUDIT.md](PERFORMANCE-AUDIT.md),
[SYSTEM-DESIGN.md](SYSTEM-DESIGN.md) and
[CRON-AND-REDIS-DESIGN.md](CRON-AND-REDIS-DESIGN.md) — this file is the
summary and the checklist.

---

## The situation in 5 lines

1. Our software is light: ~50 people, small databases, mail limited by AWS
   not by us. Two honest CPU cores would run everything comfortably.
2. The hosting is the real problem: the provider takes ~89% of our CPU time
   for other customers ("steal"). We effectively run on a quarter of a core.
3. On top of that we wasted some of what little we had: cron jobs restarted
   Django ~116 times every hour (fixed 29 Aug: one warm scheduler), and
   project chat polled every 4 s even from hidden tabs (fixed 29 Aug).
4. RAM and disk are fine. Do not spend effort there.
5. Fix order: stop the self-waste (cheap, this file) + move to dedicated-CPU
   hosting (the only fix for steal). Both together = proper and fast.

## The numbers that matter

| Fact | Value |
|---|---|
| CPU our own apps used in a whole week | under 1% of what we paid for |
| CPU the host stole since boot | 24.4 hours (≈89% sustained) |
| Requests per day | 6,265 — mostly the public website's content API (cached); the panel-polling claim was wrong, see corrections log |
| Real people | ~50 active of 77 accounts |
| Django cold-starts from cron | was ~116/hour → now ~0 (scheduler, 29 Aug) |
| RAM free | ~5 GB of 8 (fine) · Disk 19/96 GB (fine) |

---

## THE TASK LIST — one by one, easiest first

Legend: 🟢 = quick & safe · 🟡 = a real piece of work · 🔴 = decision needed

### Task 1 🟢 Two missing daily jobs (SECURITY) — ✅ DONE 29 Aug (cron 00:50 + 00:55; dry-run showed 0 currently due)
- **Problem:** two commands were written to run daily but were never put in
  cron. Because of that, **offboarded members keep portal access** after
  their last working day (`revoke_expired_offboarding`), and the daily Crew
  ID checks never run (`crew_alerts`).
- **Do:** add both as daily cron lines now (later they move into Task 7's
  scheduler).
- **Done when:** an offboarded test member loses access the night after
  their date passes.

### Task 2 🟢 Gunicorn one-liner — ✅ DONE 29 Aug (24 slots; RAM 378→231 MB; smoke-tested)
- **Problem:** the panel can only serve 9 requests at once; 50 people
  logging in at 9:00 queue up. Also 3 full copies of Django sit in RAM.
- **Do:** change the service line to
  `--threads 8 --preload --max-requests 1000 --max-requests-jitter 100`
  → 24 slots, ~100 MB RAM back, workers self-refresh.
- **Done when:** service restarts clean and a morning burst doesn't queue.

### Task 3 🟢 Calm the standing polls — ✅ DONE 29 Aug (see corrections log: real fix was chat 4s poll → visibility-gated; ETag added to notifications endpoint)
- **Problem:** every open tab asks "anything new?" every 25 s, all day, even
  overnight. That is most of our own traffic.
- **Do:** ask every 60 s instead, only when the tab is actually visible, and
  let the server answer "nothing changed" from memory (ETag/304) instead of
  reading the database each time.
- **Done when:** panel's own requests drop from ~3,600/day to a few hundred.

### Task 4 🟢 Safety rails — ✅ DONE 29 Aug (2G swap; journald 100M; OnFailure alerts on 4 services, test mail received in inbox)
- **Problem:** no swap (a memory spike would make Linux kill processes with
  no warning); logs grow without limits; and services can die silently —
  BaseCamp was dead for 23 hours before anyone noticed.
- **Do:** add a 2 GB swap file; cap journald at 100 MB and docker logs at
  10 MB×3; add an `OnFailure` email alert to every important service.
- **Done when:** killing a test service produces an alert email within a
  minute.

### Task 5 🔴 BaseCamp decision
- **Problem:** BaseCamp is stopped (since 27 Aug, 23:53). Before that it was
  crash-looping. Right now it costs nothing but does nothing.
- **Decide:** (a) revive it — fix its database connection, give the JVM a
  512 MB limit, restart-with-backoff; or (b) retire it — disable the service
  and archive. **Leaving a dead service in "failed" state is the only wrong
  option.** Your call.

### Task 6 🟢 Small cleanups — ✅ DONE 29 Aug (9080 searxng pair stopped reversibly, Vyom verified searching; stale DBs archived; no-op command deleted; IWT sync → daily 01:05)
- Retire the duplicate search engine (`ties-ai-searxng-1` + its redis, port
  9080 — nothing uses it): **~200 MB back**. Careful: `ties_searxng` (8080)
  is Vyom's live search and `ties_redis`/`ties_postgres` are load-bearing —
  those stay.
- Delete the 4 stale backup DB files in /opt/admin (after one archive copy).
- Delete the deprecated no-op command `fix_stuck_attendance`.
- Drop the IWT sync from every-15-min to daily (registrations are closed —
  it re-syncs an unchanging list 96×/day).

### Task 7 🟡 The scheduler — ✅ DONE 29 Aug (17 lanes live, 0 errors; crontab 16 lines → 1 safety line; nightly DB backups added; two edge cases caught pre-cutover: Django pins TZ to UTC so daily lanes are computed in IST explicitly, and systemd buffers stdout; daily lanes verified firing to the second at 00:45 and 00:50 IST)
- **Problem:** 14 cron jobs start a fresh Django ~116 times/hour; each start
  costs 1.16 s of CPU just to import Django. That is ~3.7% of a core burned
  continuously, and simultaneous starts caused the 16 Aug "database is
  locked" incident.
- **Do:** one always-on `tiesverse-scheduler` service that imports Django
  once and runs every job on an internal timer — mail outbox every 10 s
  (makes undo-send MORE accurate), inbound mail every 1–2 min, reminders
  every 10 min, the daily jobs at their usual times, plus Task 1's two jobs
  and a nightly database backup/VACUUM. Jobs run one after another, so the
  database never sees two batch writers at once. Cron shrinks to one line
  (restart the scheduler if it dies).
- **All 14 existing jobs were reviewed one by one — all are legitimate**;
  full table with each job's purpose and verdict is in
  [CRON-AND-REDIS-DESIGN.md](CRON-AND-REDIS-DESIGN.md) Part 1.
- **Done when:** crontab has 1 line, spawns/hour ≈ 1, all jobs show a fresh
  heartbeat, and a stale heartbeat triggers the Task-4 alert.

### Task 8 🟡 Use Redis for the panel — ✅ DONE 29 Aug (cached permission backend + signal invalidation, proven live: grant/revoke lands instantly, warm check ~1 ms; mail gate cached 120 s. Dashboard-tile caching SKIPPED deliberately: measured traffic showed no hot aggregates — public feeds already carry the load and are already cached)
- **Problem:** Redis already caches the public website nicely, but the admin
  panel never got the same treatment: every click re-reads the user's
  groups + permissions from the database, dashboards recount the same
  numbers per person, the bell reads the DB per poll.
- **Do:** cache in Redis: permissions per user (5 min, cleared instantly
  when an admin changes someone's rights — so security is never stale),
  dashboard tiles (60 s, shared by everyone), bell state (for Task 3's
  "nothing changed" answers), profile (5 min). Exact key names and the
  invalidation rules are written in CRON-AND-REDIS-DESIGN.md Part 2.
- **Done when:** Redis hit-rate >80% on permission keys and a permission
  revocation still takes effect within seconds.

### Task 9 🟡 Lighter first login — ✅ VERIFIED ALREADY SATISFIED 29 Aug (all 86 routes were lazy-loaded all along; measured cold first-load = ~140 KB gzipped of our JS; the certificate editor and html2canvas cost 0 bytes until their screen opens; the only heavy item is Cloudflare's bot-protection widget on the login form, which stays. The audit's "5.3 MB first login" counted the whole dist — wrong; see corrections log. No code changed: no surgery on a healthy patient)
- **Problem:** first login downloads 5.3 MB; two big libraries (certificate
  editor + screenshot tool, ~550 KB) ship to everyone but are used by
  almost no one.
- **Do:** load them only when the certificate screen opens; keep vendor
  chunks stable between deploys so browsers keep their cache.
- **Done when:** first login ≈ 2 MB, repeat logins unchanged.

### Task 10 🟡 Push instead of poll (modern upgrades, optional)
- Inbound mail: today we check S3 every 2 min. AWS can instead notify us
  the second mail arrives (SES → SNS webhook) — mail appears in ~1 s and
  the polling becomes a 10-min safety sweep.
- Nimble/YouTube: YouTube can push "channel uploaded" notifications
  (WebSub) instead of us polling every 5 min.
- Razorpay already works this way (webhook + 6-hourly backstop) — that one
  is already correct, keep it.

### Task 11 🔴 Hosting — DECLINED for now (no budget, 29 Aug) — free steal-watch added instead: the scheduler samples CPU steal every 5 min and emails if it stays over 30% for 15 min, max once/day. If those alerts start arriving regularly, that is the moment to revisit this task.
- **Problem:** 89% CPU steal cannot be fixed by any code. We pay for 2 cores
  and receive about a quarter of one.
- **Do:** move to a dedicated-CPU plan (4 vCPU, ~$25–50/month), and ideally
  put X-Scraper's browsers on their own cheap box so office tools never
  compete with scraping.
- **Result:** with Tasks 1–9 done, this box will idle at ~1% and feel
  instant for all 50 people, with room for 3–4× growth.

---

## Gaps found after Task 7 — and where they stand (29 Aug)

Moving 14 independent cron jobs into one sequential process bought the DB
safety and the CPU win, but created four trade-offs. Honest ledger:

| Gap | Status |
|---|---|
| A hung lane blocks the lanes behind it, silently | **CLOSED** — a watchdog thread mails once per incident when a lane overstays its timeout (proven with a fake hanging lane; kills nothing on purpose — a human decides) |
| Mailbox grants took up to 2 min to appear (cache TTL) | **CLOSED** — mailbox/grant/admin writes flush the affected gate keys; verified live: grant and revoke land instantly |
| One process instead of 14: scheduler death pauses all lanes | **ACCEPTED** — mitigated three ways (systemd restart in 5 s, OnFailure alert mail, cron safety line every 10 min); realistic worst case ≈ a 10-minute pause, with an email in your inbox |
| Nimble freshness 5 min → 15 min | **DEFERRED by choice** — revert is one line whenever the Nimble team wants it |

### How the system stays managed now
- **Scoreboard:** `/opt/admin/scheduler-status.json` — every lane, runs,
  errors, last start. Zero errors is the normal state.
- **Manual run of any job:** `manage.py run_scheduler --once <lane>` (the
  old commands also still work directly).
- **Who tells you when something is wrong:** lane fails 5× → email; lane
  hangs past its timeout → email; scheduler process dies → email + auto
  restart; any watched service fails → email. Silence means healthy.
- **Nightly:** both databases backed up (7 dated copies kept) at 02:30 IST.
- **Rollback:** the old crontab is at `/root/cron-backup-pre-scheduler-*.txt`
  — `crontab <file>` + `systemctl disable --now tiesverse-scheduler` restores
  the previous world in under a minute.

## What we will NOT do (so effort isn't wasted)

- No extra gunicorn **workers** (threads yes, workers no — workers make
  queueing worse on 2 contended cores).
- No RAM optimization crusade — 5 GB is free.
- No Postgres migration of the main databases — 8 MB SQLite files in memory
  are faster; only the append-heavy mail-log tables move, and only if lock
  errors ever exceed ~1/day.
- No Celery/Kubernetes/microservices — a ~50-user system doesn't earn their
  upkeep.
- No touching X-Scraper or Vyom — out of scope by request; Vyom
  (app.vyomalabs.ai, the node app + its searxng) stays exactly as is.

## Related work shipped after this plan (see its own doc for proofs)

- **29 Aug — Access control (RBAC):** department leadership became a real
  link (renames no longer strip lead powers), department-name comparisons
  normalized (one lead's team had silently shrunk 28 → 7), permission-drift
  report added. Details + edge-test proofs: [ACCESS-CONTROL-AUDIT.md](ACCESS-CONTROL-AUDIT.md).
- **29 Aug — Webinars page:** uploaded posters no longer hidden by a React
  state/key bug (details in the integration audit + commit 5b69e15).
- **29 Aug — tiesverse.com deploys:** SFTP port 65002 is the working path;
  full-dist deploys only (the partial-deploy incident and its rule are in
  the memory notes and INTEGRATION-AUDIT).

## Corrections log (things this plan got wrong first and fixed)

| Date | Correction |
|---|---|
| 28 Aug | "Redis is unused" → wrong. Public feeds/OTP are properly cached; it's the authenticated panel paths that bypass it. |
| 28 Aug | "Retire ties_postgres/ties_redis" → wrong. ties_redis IS the panel's cache; ties_postgres is Vyom's DB. Only the 9080 searxng pair is a true duplicate. |
| 28 Aug | "15 users" → measured unique IPs, undercounts NAT'd offices. Real population ~50; all capacity math updated and conclusions unchanged. |
| 29 Aug | "First login downloads 5.3 MB" → wrong: that was the whole dist across 86 lazy route chunks. Measured real cold first-load: ~140 KB gzipped of our JS; heavy screens load only when opened. |
| 29 Aug | "The panel polls itself 3,600×/day via the bell" → wrong twice. The bell component is mounted NOWHERE (tree-shaken dead code), and the admin host's traffic is mostly the public website's content API (already nginx-cached) plus broadcast-day testing. The real standing poll was project chat at 4 s even in hidden tabs — fixed (Task 3, done differently than planned). |

## Suggested order if doing one task per sitting

1 (security) → 2 → 4 → 6 → 3 → 5 (decision) → 7 → 8 → 9 → 10 → 11 (hosting).
Tasks 1–6 are each under an hour. 7 and 8 are an evening each. 11 is a
purchase plus a migration evening.
