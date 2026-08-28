# TIES Platform — System Design & Optimization Plan

Written 28 Aug 2026 from live measurements on the VPS (187.127.171.246).
**This is a plan. Nothing here has been applied.** Companions:
[PERFORMANCE-AUDIT.md](PERFORMANCE-AUDIT.md) holds the raw evidence;
[CRON-AND-REDIS-DESIGN.md](CRON-AND-REDIS-DESIGN.md) details every cron job
case-by-case and the full Redis key/invalidation design for Cases A, B and D
(it also corrects one claim below: Redis is well used for *public* feeds —
it is the authenticated panel paths that bypass it).

---

## 1. Executive summary

The TIES stack (admin, mail, IWT, career, docs, campaign worker) serves ~50
people a day and uses under 1% of a week's CPU and ~1.5 GB of the 8 GB RAM.
It is not a heavy system; it is a light system running on starved hardware
(89% CPU steal) with several self-inflicted inefficiencies layered on top.

This plan removes the self-inflicted costs so the stack runs well even on a
small box, ranked by measured impact:

| # | Change | Saves | Effort |
|---|--------|-------|--------|
| 1 | One scheduler worker instead of 116 cron cold-starts/hour | ~3.7% of a core, sustained + kills SQLite lock storms | medium |
| 2 | Gunicorn: `--threads 8 --preload --max-requests 1000` | burst capacity 9→24 slots, −80–100 MB RAM | one line |
| 3 | Cache per-user permissions in Redis (already wired, unused) | biggest per-request DB cost on every panel click | small |
| 4 | Notification bell: poll 25s → 60s + ETag/304 | ~60% of the panel's own request traffic | small |
| 5 | Retire the duplicate searxng pair (only true duplicate) | ~200 MB RAM | small |
| 6 | Decide BaseCamp (dead 23h unnoticed) + add failure alerts | removes a crash-loop risk; nothing dies silently again | small |
| 7 | Frontend: lazy-load CertificateEditor + html2canvas | first login 5.3 MB → ~2 MB | small |
| 8 | 2 GB swap + journald/docker log caps | crash-safety, not speed | trivial |

What this plan deliberately does NOT try to fix: the 89% CPU steal. No code
change can recover CPU the host gives to other tenants. Items 1–8 make the
stack cheap enough that even the starved box copes; a dedicated-CPU plan
(see audit, Tier 1) remains the only fix for the steal itself.

---

## 2. Measured baseline (28 Aug 2026)

### Machine
- 2 vCPU (AMD EPYC 9354P), **steal 88–91% sustained** → ~0.25 effective cores
- RAM 7.9 GB total, ~1.5 GB used by the TIES stack, 0 swap configured
- Disk 19 / 96 GB (19%)

### Per-service footprint (X-Scraper excluded throughout)

| Service | RAM | CPU steady | Notes |
|---|---|---|---|
| admin: 3× gunicorn | 352 MB | ~1–2% | 9 request slots (3w × 3t) |
| admin: campaign worker | 97 MB | ~0.5% | durable queue, SES-bound |
| career backend (gunicorn ×2) | 136 MB | ~0% | near idle |
| IWT node + Ties-AI node | 210 MB | ~1% | |
| mailsite | 0 | 0 | static, nginx serves it |
| searxng ×2 stacks | 338 MB | 0% | **duplicate** |
| postgres (ties dbs) | ~300 MB | ~0% | mostly idle connections |
| redis ×3 | 17 MB | 1% | app cache barely used |
| BaseCamp (java) | 0 | 0 | **dead since 27 Aug 23:53, exit 143** |
| nginx + system + journald | ~400 MB | ~1% | journald 147 MB |

### Real load
- Unique IPs today across all subdomains: **15** — but IPs undercount people
  (an office WiFi is one IP). Per the user, the real population is **~50
  active people** of the 77 accounts; capacity math below uses 50
- Requests today: 6,265 — **3,657 of them are the admin panel itself**
  (mostly its own 25-second notification polling, not humans)
- Admin accounts: 77; real active population ~50
- Mail: SES-capped at 14/sec, 50k/day; largest campaign (3,741) was
  network-bound, CPU-irrelevant

### The two self-inflicted costs found today
1. **Cron cold starts:** 14 jobs, six of them every 1–15 min ⇒ **~116
   `manage.py` spawns/hour**, each importing all of Django:
   measured `wall=1.83s cpu=1.16s` per spawn ⇒ ~135 CPU-s/hour ≈ **3.7% of a
   core burned continuously doing nothing but importing**. Multiple spawns in
   the same minute also caused the 16 Aug "database is locked" incident.
2. **Panel self-traffic:** NotificationsBell polls every 25 s per open tab.
   A handful of tabs left open all day ⇒ thousands of requests serving mostly
   "nothing new".

---

## 3. Architecture today

```mermaid
flowchart LR
  subgraph Internet
    U[~50 users] --> CF_H[Hostinger\ntiesverse.com static]
    U --> N[nginx on VPS]
  end

  subgraph VPS["VPS · 2 vCPU (~0.25 effective) · 8 GB"]
    N -->|admin.| G[gunicorn ×3\n9 slots]
    N -->|mail.| MS[mailsite static] & G
    N -->|iwtdialogue.| IWT[node :4600]
    N -->|career api| CAR[gunicorn ×2]
    N -->|docs.| DOCS[static dist]

    G --> SQL[(SQLite ×2\nWAL)]
    G -.->|barely used| R[(Redis)]

    CRON[crontab\n116 cold starts/h] -->|spawn manage.py| SQL
    CW[campaign worker] --> SES[AWS SES]
    CW --> SQL

    BC[BaseCamp java\nDEAD 23h] -.-> PG[(postgres)]
    SX1[searxng #1] & SX2[searxng #2\nduplicate]
  end

  style BC fill:#8b1a1a,color:#fff
  style CRON fill:#8b5a1a,color:#fff
  style SX2 fill:#8b5a1a,color:#fff
```

Problems visible in the graph: the cron block hammering SQLite from cold
processes, Redis bypassed by the panel paths, a dead service, and a duplicate container.

---

## 4. Design principles for every change below

1. **Don't pay import tax repeatedly.** Django costs ~1.2 s CPU to wake; wake
   it once and keep it warm (workers), never 116×/hour (cron).
2. **Serve "nothing changed" for free.** Most panel requests return the same
   answer as 25 s ago; a 304/ETag or a Redis hit must answer them, not SQLite.
3. **One of everything.** One search engine, one scheduler, one source of
   truth per datum. Duplicates cost RAM and, worse, ambiguity.
4. **Nothing dies silently.** Every long-running unit gets an `OnFailure=`
   alert. BaseCamp being down 23 h unnoticed must be impossible.
5. **RAM is not the problem — don't optimize it at the cost of clarity.**
   5 GB is free. Only reclaim RAM where it is pure waste (duplicates, caps).

---

## 5. Case-by-case plan

### Case A — Cron → one scheduler worker (biggest CPU win)

**Now:** 14 crontab entries; `flush_mail_outbox` every minute,
`ingest_portal_mail` every 2 min, `poll_nimble` every 5, reminders every 10,
outreach/newsletter every 15 — each a full Django cold start (1.16 s CPU),
~116/hour, forever. Concurrent spawns fight over SQLite (the 16 Aug lock
incident; now mitigated with WAL + stagger, but the root cause remains).

**Plan:** a single long-running `tiesverse-scheduler.service` — a small
management command with an in-process loop:

```
every 60s   → flush_mail_outbox logic (call the function, not the command)
every 120s  → ingest_portal_mail
every 300s  → poll_nimble_monitor
every 600s  → send_webinar_reminders
every 900s  → iwt_outreach --sync, notify_subscribers
daily HH:MM → purge/finalize/escalate/reconcile/fx jobs
```

- Import once, run forever: ~97 MB RAM (like the campaign worker), ~0.1% CPU.
- Sequential by construction → SQLite never sees two batch writers at once.
- Each tick wrapped in try/except + a `last_ran` heartbeat row; the existing
  `flock` behaviour becomes unnecessary.
- Crontab shrinks to one safety line: restart the scheduler if dead.
- Rollout: move jobs over one at a time, watch a full day, then delete the
  cron line. Keep the management commands themselves — the scheduler calls
  their `handle()` internals, so manual runs still work.

**Saves:** ~135 CPU-s/hour → ~2 CPU-s/hour. On the starved box this is the
single largest recoverable CPU line.

### Case B — Admin panel request diet

**Now:** 3,657 requests/day are the panel polling itself. Endpoints touched
by every poll do full SQLite reads.

**Plan (in order of value):**
1. **NotificationsBell:** interval 25 s → 60 s, and only when the tab is
   visible (`document.visibilityState`); server side, compute a cheap
   `ETag` (e.g. max(notification id) for the user, from Redis) and answer
   `304 Not Modified` when unchanged — the common case becomes ~0 work.
2. **AnnounceButtons progress poll (5 s):** already only runs during an
   active broadcast — correct as is; just stop polling when
   `status ∈ {done, error, canceled}` (verify this today, keep it).
3. **Dashboard/home tiles:** each tile endpoint gets `cache.get_or_set`
   (Redis, 30–60 s). Fifteen users refreshing dashboards share one DB read.
4. **General rule:** any GET endpoint that is the same for all users (event
   lists, team directory, site content) gets a short Redis TTL; any GET that
   is per-user but rarely changes (profile, permissions) gets a per-user key.

### Case C — Gunicorn tuning (one line, do first)

**Now:** `--workers 3 --threads 3` = 9 slots, ~352 MB (three full copies of
Django because there is no preload).

**Plan:** `--workers 3 --threads 8 --preload --max-requests 1000
--max-requests-jitter 100`
- 24 slots: the 9:00-login stampede of every employee fits without queueing.
- `--preload` shares the imported-Django pages between workers via
  copy-on-write: **−80–100 MB RAM**.
- `--max-requests` recycles workers before slow leaks accumulate.
- Do **not** add workers: more processes on 2 contended cores queue worse.
- Same flags reviewed for career backend (2w × 4t is fine; add preload).

### Case D — Use the Redis that is already there

**Now:** `REDIS_URL` configured, RedisCache active, and almost nothing uses
it. Every panel request re-reads the user's groups/permissions from SQLite.

**Plan:**
1. **Permission/gate cache:** wrap the permission lookup used by DRF
   (`get_mail_access`, group membership, `tiesverse_app` model perms) in a
   60 s per-user Redis key, invalidated on any group/permission admin write.
   This is the hottest per-request query in the panel.
2. **Public feeds:** nginx already caches `/api/public/*` (2 min +
   stale-while-revalidate) — keep; add the same treatment to
   `public-events` variants that miss the prefix.
3. **Counting endpoints** (subscribers count, engagement stats): 30–60 s TTL.
4. Consolidate to **one Redis**: the three running redis-servers belong to
   different stacks; the TIES one stays, see Case F for the others.

### Case E — SQLite discipline (keep it, respect it)

SQLite at this scale is the right choice — 8.4 MB and 3.2 MB files that sit
in page cache; do not migrate to Postgres for load reasons. Plan:
- WAL stays on (done 16 Aug) for both DBs.
- All batch writers live in the scheduler/campaign worker (Cases A) — at
  most one batch writer at any moment, panel writes stay interactive.
- Nightly `VACUUM`/`PRAGMA optimize` + a dated `.backup` copy from the
  scheduler's daily lane; delete the four stale `_bak_*.sqlite3` files
  (Aug 2–4) after one final archive.
- Escalation trigger, written down now: if "database is locked" retries ever
  exceed ~1/day in logs, move **only** `EmailSendLog` + `EmailEngagement`
  (the append-heavy tables) to the already-running Postgres; leave the rest.

### Case F — Retire the duplicates and the dead

| Item | State | Plan |
|---|---|---|
| `ties-ai-searxng-1` + its redis (port 9080) | true duplicate, nothing queries it | retire → **−200 MB**. (Verified 28 Aug: Vyom's `SEARXNG_URL` points at `ties_searxng` on 8080 — that one **stays**) |
| `ties_redis` (6379) / `ties_postgres` (5432) | **NOT duplicates — load-bearing.** `ties_redis` IS the admin panel's `REDIS_URL` target; `ties_postgres` is Vyom's database | keep both; optionally add compose memory caps. (Corrects the first draft of this table) |
| Vyom / Ties-AI (node :3000, `app.vyomalabs.ai` → this box) | 210 MB, VyomaLabs' product ("Vyom"), uses searxng for retrieval | not TIES-admin scope; leave alone, count in RAM budget |
| **BaseCamp** | `failed` since 27 Aug 23:53 (exit 143), unnoticed 23 h | decision required, one of: (a) fix and revive — give the JVM `Xmx512m`, fix its postgres DSN, add `Restart=on-failure` with backoff; or (b) `systemctl disable` and archive. **A corpse in `failed` state is the only wrong option.** |
| journald | 147 MB resident | `SystemMaxUse=100M` cap |
| docker json logs | unbounded | `max-size: 10m, max-file: 3` in daemon.json |

### Case G — Frontend weight (first-login cost)

**Now:** 5.3 MB dist, 2.8 MB JS; `Admin-*.js` 489 KB, `CertificateEditor`
353 KB, `html2canvas` 195 KB ship to everyone; routes are already lazy.

**Plan:**
- Dynamic-import `CertificateEditor` (and with it html2canvas) only when the
  certificate screen opens; same for the heaviest admin sub-screen in
  `Admin-*.js` (audit its imports — likely a chart or editor lib).
- Build with `build.target: 'es2019'`+ and `rollupOptions.manualChunks` to
  keep vendor stable across deploys (better browser caching).
- Outcome: first login ~2 MB; repeat logins unchanged (cached).
- Panel is behind login → no SEO concern; skip prerendering here.

### Case H — Mail pipeline (leave it alone, add one guard)

The campaign worker is already correct: durable queue, batching, resumable,
SES-rate aware, ~0.1 core while sending. CPU/RAM are not factors; SES's
14/sec cap is the ceiling. Only addition: the scheduler (Case A) pings a
heartbeat for the worker too, so a hung broadcast alerts instead of stalling
silently (we have seen "still running, 2,666/3,741" states worth noticing).

### Case I — Safety rails (RAM is fine; crashes are not)

- **2 GB swapfile, `swappiness=10`:** today an OOM would kill processes with
  no warning; swap converts that into graceful slowdown. Not a performance
  feature — insurance.
- **`OnFailure=alert@%n.service`** on: tiesverse-admin, campaign-worker,
  scheduler (new), iwtdialogue, career-api, basecamp (if kept). The alert
  unit sends one email via the existing SES utility. This is the direct fix
  for "BaseCamp died and nobody knew for 23 hours."
- **MemoryMax caps** on the non-critical units (searxng 400M — already set,
  Ties-AI node 512M) so a leak can never take the box down.

---

## 6. Target architecture

```mermaid
flowchart LR
  subgraph Internet
    U[users] --> CF_H[Hostinger\ntiesverse.com]
    U --> N[nginx\n+ public-feed cache]
  end

  subgraph VPS["VPS · same box, self-inflicted load removed"]
    N -->|admin. / mail. api| G[gunicorn ×3 · 24 slots\npreload, recycled]
    N -->|iwtdialogue.| IWT[node]
    N -->|career| CAR[gunicorn]
    N -->|mail. / docs. static| ST[static dists]

    G -->|hot reads| R[(Redis\nperms · tiles · etags)]
    G -->|misses + writes| SQL[(SQLite WAL ×2\nnightly vacuum+backup)]

    SCHED[scheduler worker\nwarm, sequential\nreplaces 116 spawns/h] --> SQL
    SCHED --> SES[AWS SES]
    CW[campaign worker] --> SES
    CW --> SQL

    SX[searxng ×1] --- PG[(postgres\nkept for BaseCamp/Ties-AI\n+ escalation target)]
    AL[OnFailure → email alert] -.watches.- G & SCHED & CW & IWT & CAR
  end

  style SCHED fill:#1a5c1a,color:#fff
  style R fill:#1a4c6b,color:#fff
  style AL fill:#5c5c1a,color:#fff
```

### Request flow after the change (a panel click)

```mermaid
sequenceDiagram
  participant B as Browser tab
  participant NG as nginx
  participant GU as gunicorn (24 slots)
  participant RD as Redis
  participant DB as SQLite

  B->>NG: GET /api/... (If-None-Match: etag)
  NG->>GU: proxy (public feeds already cached at nginx)
  GU->>RD: perms:user:42? tile:events?
  alt cache hit (common case)
    RD-->>GU: cached value
    GU-->>B: 200 (or 304 for bell)
  else miss
    GU->>DB: one read
    GU->>RD: set(ttl 30–60s)
    GU-->>B: 200
  end
  Note over B: bell polls at 60s, only when tab visible
```

---

## 7. Budgets — before vs after (this plan only, same hardware)

### RAM

| Line | Before | After |
|---|---|---|
| admin gunicorn | 352 MB | ~260 MB (preload) |
| campaign worker | 97 MB | 97 MB |
| scheduler (new) | — | ~95 MB |
| cron spawn transients | 0–300 MB spikes | ~0 |
| searxng (keep Vyom's, drop the 9080 duplicate) | 338 MB | ~170 MB |
| journald | 147 MB | ≤100 MB |
| other services | ~750 MB | ~750 MB |
| **TIES stack total** | **≈1.9 GB** | **≈1.6 GB (+ no spikes, no duplicates)** |

RAM was already fine; the win is removing spikes and duplicates, not the total.

### CPU (the one that matters on this box)

| Line | Before | After |
|---|---|---|
| cron cold starts | ~3.7% of a core, sustained | ~0.1% |
| bell + dashboard polling | continuous small churn, all hitting SQLite | mostly 304s / Redis hits |
| per-request permission reads | every click | Redis, 60 s |
| burst behaviour (all-hands login) | queues at 9 slots | absorbed at 24 slots |
| **sustained self-load** | **~5–6% of a core** | **≈1%** |

On honest cores these percentages are trivia; on a 0.25-effective-core box,
cutting 5% → 1% is the difference between "always slightly busy" and "idle".

---

## 8. What NOT to do

- **No more gunicorn workers** — processes queue worse than threads on 2
  contended cores.
- **No Postgres migration of the main DBs** — 8 MB SQLite files in page
  cache are faster than a socket round-trip; only the append-heavy mail
  tables move, and only if the lock-retry trigger in Case E fires.
- **No Kubernetes / queue brokers / microservices** — this is a ~50-user
  system; every added moving part costs more than it returns.
- **No RAM crusade** — 5 GB is free; only pure waste (duplicates, caps) goes.
- **No SES config-set changes** — engagement tracking is now correctly off;
  link tracking lives on mail.tiesverse.com. Leave it.
- **Nothing in this file fixes CPU steal.** Only the hosting change does
  (audit, Tier 1). This plan makes the stack cheap; the host makes it fast.

---

## 9. Rollout order (when approved — nothing applied yet)

**Phase 0 — one evening, config only, all reversible**
1. Gunicorn flags (Case C) → restart, measure login burst
2. Bell 25→60 s + visibility gate (Case B.1 frontend half)
3. Swap + journald/docker caps (Case I)
4. `OnFailure` alerts on all units (Case I)
5. BaseCamp: decide revive-or-retire (Case F)

**Phase 1 — the scheduler (Case A)**
6. Build `run_scheduler`, move `flush_mail_outbox` + `ingest_portal_mail`
   first (the two noisiest), soak 48 h, then migrate the rest, empty crontab.

**Phase 2 — caching (Cases B server half, D)**
7. Permission cache + ETag bell + dashboard tiles; verify with the
   engagement/redis hit-rate numbers after a week.

**Phase 3 — consolidation (Cases F, G)**
8. Single searxng, retire idle containers, lazy-load heavy frontend chunks.

**Phase 4 — hosting (from the audit, the real fix)**
9. Dedicated-CPU plan; optionally X-Scraper to its own box. Everything above
   still pays off afterwards — it is all per-request cost, not steal cost.

### Verification per phase
- Before/after: `vmstat 2 6`, `ps` RAM totals, nginx req/day split,
  p50/p95 of `/api/auth/login/` and one dashboard endpoint (5 curls each),
  Redis `INFO stats` hit rate, journal size, and a full-panel click-through.
- Success criteria: sustained self-load ≤1% core, login p95 <300 ms on a
  quiet minute, zero "database is locked" in logs over a week, no unit in
  `failed` state without an email having been sent.
