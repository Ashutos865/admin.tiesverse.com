# Cron jobs & Redis — case-by-case analysis and target design

Written 28 Aug 2026 from the actual command sources and the live crontab.
**Plan only — nothing here has been applied.** Companion to
[SYSTEM-DESIGN.md](SYSTEM-DESIGN.md) (Case A = the scheduler this feeds,
Case D = the caching this specifies).

---

## Part 1 — Every cron job: what it is, the case it serves, its verdict

Frequencies are from the live crontab; purposes from each command's own code.

### The noisy lane (every 1–15 minutes — 112 of the 116 spawns/hour)

| Job | Every | The case it serves | Needed? | Verdict in the new design |
|---|---|---|---|---|
| `flush_mail_outbox` | 1 min | TIES Mail: send scheduled mail whose time has come; the undo-send window; tidy abandoned drafts | **Yes** — this is what makes "schedule send" and "undo" real | Scheduler lane, **10 s tick** — a warm loop makes the undo window *more* accurate than cron's 60 s granularity, at ~zero cost |
| `ingest_portal_mail` | 2 min | Inbound *@mail.tiesverse.com: SES drops mail in S3, this pulls it into the portal | **Yes** — it is how mail arrives | Scheduler lane, 60–120 s. **Modern replacement (Phase 2): SES → SNS push notification to an HTTPS endpoint** — mail appears in ~1 s and polling drops to a 10-min safety sweep. We already run public HTTPS endpoints; this removes the S3 list-poll entirely |
| `poll_nimble_monitor` | 5 min | Nimble dept: new videos from tracked competitor channels | Yes, but 5-min freshness for competitor videos is over-serving | Scheduler lane, **15 min**. Modern replacement worth researching: **YouTube WebSub push** (the Data API's channel-upload notifications) — YouTube calls us when a channel uploads; polling becomes a daily reconciliation sweep and the API quota stops being a worry |
| `send_webinar_reminders` | 10 min | The 24 h and 1 h joining-link reminders + the "no Meet link" alert | **Yes** — attendee-facing | Scheduler lane, keep 10 min (the 1 h ± 5 min window needs it) |
| `iwt_webinar_outreach --sync` | 15 min | IWT registrants → master contact sheet | **Currently pointless**: IWT registrations are CLOSED (postponement, POST returns 503) — it has been re-syncing an unchanging list every 15 min | Drop to **daily** now; restore 15 min only when registrations reopen. Note in the command's docstring so this is remembered |
| `notify_subscribers` | 15 min | Record what the site published, for the newsletter (SENDING IS OFF — `--send` flag required) | Recording yes; every 15 min while sending is off, no | Scheduler lane, **hourly** while sending stays off; 15 min again if ever re-enabled |

### The daily lane (fine as designed — just moves into the scheduler)

| Job | When | The case it serves | Needed? | Verdict |
|---|---|---|---|---|
| `finalize_work_day` | 00:20 | Lock each member's day into DailyWorkSummary; close forgotten sessions | Yes — attendance integrity | Keep, daily lane |
| `escalate_overdue_tasks` | 00:30 | Advisory digest of blown deadlines (each task escalated once) | Yes — ops discipline | Keep, daily lane |
| `reconcile_cert_records` | 00:45 | Certificate VERIFY records ↔ IDs on members kept in sync | Yes — public verification depends on it | Keep, daily lane |
| `purge_expired_project_chats` | 03:00 | Erase chats/DMs of projects ended > N days | Yes — retention/privacy promise | Keep, daily lane |
| `send_project_deadline_reminders` | 09:00 | 3-day / 1-day / day-of project reminders | Yes | Keep, daily lane |
| `fetch_exchange_rates` | 21:30 | ECB rates stored so INR conversion never needs a live call | Yes — cheap and correct design | Keep, daily lane |
| `flip_past_events` | every 30 min | Webinars → 'past' after their date; publish their guests | The *state* could be computed at read time (`date < now`), but the guest-publishing side effect justifies a job | Scheduler lane, **hourly** is plenty (an event goes "past" once) |
| `autosync_payments` | every 6 h | Recover Razorpay payments the webhook missed (3 real cases found before) | Yes — the webhook-plus-backstop pattern is the correct modern design; keep both | Keep, 6 h lane |

### ⚠ Finding: two commands built for cron were NEVER scheduled

Both say "run daily from cron" in their own docstrings, and neither is in
the crontab:

| Missing job | What silently isn't happening |
|---|---|
| **`revoke_expired_offboarding`** | Members whose approved last working day has passed **keep portal access** until someone runs this by hand. This is an access-control gap, not a performance one — the most important finding in this file |
| **`crew_alerts`** | The daily Crew-ID lifecycle checks/reports never run |

Verdict: both go into the scheduler's daily lane on day one. (Also noted:
`reconcile_payments` exists alongside `autosync_payments` — the latter
supersedes it for scheduling; the former stays as a manual tool.)

### ⚠ Finding: `fix_stuck_attendance` is a documented no-op
Deprecated in its own docstring. Not in cron (good); candidate for deletion
so nobody runs it expecting an effect.

### Target scheduler layout (SYSTEM-DESIGN Case A, now with real lanes)

```mermaid
flowchart TB
  subgraph SCHED["tiesverse-scheduler.service — one warm Django process"]
    direction TB
    T10["10 s tick\nflush_mail_outbox\n(undo window)"]
    T60["60–120 s tick\ningest_portal_mail\n(until SNS push)"]
    T10m["10 min tick\nsend_webinar_reminders"]
    T15m["15 min tick\npoll_nimble_monitor\n(until WebSub push)"]
    T1h["hourly\nflip_past_events · notify_subscribers"]
    T6h["6-hourly\nautosync_payments"]
    TD["daily 00:20–09:00 · IST\nfinalize_work_day · escalate_overdue_tasks\nreconcile_cert_records · purge_expired_project_chats\nsend_project_deadline_reminders · fetch_exchange_rates\niwt_outreach(sync, while closed)\n+ revoke_expired_offboarding (NEW)\n+ crew_alerts (NEW)\n+ sqlite VACUUM & backup (NEW)"]
  end
  SCHED -->|"sequential ticks,\none batch writer ever"| SQL[(SQLite WAL)]
  SCHED --> HB[(heartbeat row per lane\n→ OnFailure alert if stale)]
  SNS[SES SNS push] -.->|Phase 2 replaces| T60
  WS[YouTube WebSub] -.->|Phase 2 replaces| T15m
```

Every tick: `try/except` + heartbeat write; a lane that hasn't heartbeat
within 3× its interval triggers the alert mail (SYSTEM-DESIGN Case I). Cron
shrinks to one line that restarts the scheduler if it is down.

---

## Part 2 — Redis: what is actually true, and the target design

### Correction to SYSTEM-DESIGN Case D

"Wired but unused" was overstated. The real picture from the code:

**Redis IS used, correctly, for the public/anonymous side:**

| Cached today | TTL | Where |
|---|---|---|
| public nav, articles, events, guests, media, tech, brands, site images | 60–300 s | `config/newsroom.py` (+ nginx cache in front) |
| featured feed | 60 s | `accounts_app/views.py` |
| email template resolution | 300 s | `accounts_app/views.py` |
| tech stats | 60 s | `config/tech_stats.py` |
| password-change OTP + attempt counter | 600 s | `accounts_app/views.py` — correct use of cache as short-lived state |

**Redis is NOT used for anything an authenticated employee does.** Every
panel click re-reads from SQLite:

| Uncached hot path | Hit by | Cost today |
|---|---|---|
| user → groups → permissions resolution | **every authenticated request** (DRF permission classes, `get_mail_access` gate) | the single hottest query in the panel |
| notifications bell payload | every 25 s × every open tab | most of the panel's 3.6 k daily requests |
| dashboard tiles / counts | every dashboard view | repeated identical aggregates |
| profile (`/api/accounts/profile/`) | app boot + navigations | full row reads |
| webinar/IWT registration lists | staff pages, every visit | full-table reads with filters |

So the design gap is precise: **the public site got the cache treatment; the
admin panel never did.** That is why the panel feels DB-bound while Redis
sits at 1% CPU.

### Target key design

```
perm:v1:{user_id}          → {"groups":[...], "perms":[...], "is_super":bool}   TTL 300 s
gate:mail:v1:{user_id}     → access record                                       TTL 300 s
bell:v1:{user_id}          → {"etag": max_notification_id, "items":[...]}        TTL 60 s
tile:v1:{name}             → dashboard aggregate (shared, not per-user)          TTL 60 s
profile:v1:{user_id}       → serialized profile                                  TTL 300 s
```

Rules that make it "proper" rather than merely present:

1. **Versioned prefixes (`v1`)** — a deploy that changes a payload's shape
   bumps the version instead of hunting stale keys.
2. **Invalidation by signal, not by hope.** `post_save`/`m2m_changed` on
   User–Group–Permission ⇒ `cache.delete(perm:v1:{id})` for the affected
   users; notification create ⇒ delete that user's `bell:` key; admin writes
   to events/content ⇒ delete the matching `tile:` keys. TTLs are then only
   the backstop, so a permission revocation takes effect in seconds, not
   "up to five minutes".
3. **Stampede protection** on shared keys (`tile:`, public feeds):
   `cache.get_or_set` plus a short Redis lock (or serve-stale-while-one-
   worker-recomputes), so 24 threads returning from a quiet moment do not
   all recompute the same aggregate. At 15 users this is cheap insurance,
   not a need — but it is the difference between a design and a habit.
4. **The bell becomes an ETag flow** (SYSTEM-DESIGN Case B): client sends
   `If-None-Match: <etag>`; server compares against `bell:` in Redis and
   answers **304 with no body and no SQLite touch** in the common case.
5. **Rate limiting rides the same Redis**: DRF throttle scopes for the
   public endpoints (subscribe, register, click-tracking) — today they rely
   on goodwill; the cache backend already supports it for free.
6. **What must NEVER go in Redis:** anything durable (it is a cache, we run
   it without persistence guarantees), tokens beyond the OTP pattern already
   there, and per-recipient mail state (that is EmailSendLog's job).

### Request flow after (one authenticated click)

```mermaid
sequenceDiagram
  participant B as Panel tab
  participant G as gunicorn
  participant R as Redis
  participant S as SQLite
  B->>G: GET /api/... (JWT + If-None-Match)
  G->>R: perm:v1:42
  R-->>G: hit (300 s, signal-invalidated)
  alt bell request, etag matches
    G-->>B: 304 — zero DB work
  else data request
    G->>R: tile:/profile: key
    alt hit
      R-->>G: payload
    else miss
      G->>S: one read
      G->>R: set (TTL + version)
    end
    G-->>B: 200
  end
```

---

## Part 3 — "Latest things": the modern replacements, judged honestly

| Modern option | Replaces | Verdict for us |
|---|---|---|
| **SES → SNS push** for inbound mail | 2-min S3 polling | **Adopt** (Phase 2). Real latency win (mail in ~1 s), removes 30 spawns/h of S3 listing; endpoint + signature verification is a day's careful work |
| **YouTube WebSub push** for channel uploads | 5-min Nimble polling | **Adopt if Nimble matters long-term**; push + daily sweep is the correct shape. Otherwise just widen to 15 min |
| Razorpay webhook (already in place) + periodic backstop | — | Already the modern pattern; `autosync_payments` is the backstop. **Keep as is** |
| Celery / RQ / task brokers | scheduler + campaign worker | **Reject** — a broker adds a Redis-persistence dependency and a fleet of workers to babysit for a ~50-user system; our durable-queue worker already gives at-least-once sends |
| APScheduler / django-tasks libs | hand-rolled scheduler loop | **Optional** — the loop is ~100 lines and fully understood; a library adds config surface. Either is fine; prefer the loop for zero new deps |
| django-redis client (vs built-in backend) | current `RedisCache` | Only if we want the lock/stale helpers for stampede protection; built-in covers everything else. Decide at Phase-2 implementation |
| Read-time computed state (`is_past = date < now`) | `flip_past_events` | Partially adopt: compute state at read, keep the hourly job only for its guest-publishing side effect |

---

## Order of adoption (folds into SYSTEM-DESIGN §9)

1. **Phase 1 (scheduler):** lanes exactly as the diagram above — including
   the two never-scheduled jobs (`revoke_expired_offboarding`, `crew_alerts`)
   and the IWT sync demotion to daily. This fixes the access-control gap the
   same evening it ships.
2. **Phase 2 (cache):** perm/gate keys + signal invalidation first (hottest
   path, clearest win), then bell ETag, then tiles. Measure with
   `redis-cli INFO stats` hit-rate before/after a week.
3. **Phase 3 (push):** SES SNS inbound; YouTube WebSub if Nimble is staying.
4. Delete `fix_stuck_attendance`; docstring-note the IWT sync condition.

Success criteria: spawns/hour 116 → ~1 (the cron safety line), offboarded
members lose access the night their date passes, Redis hit rate > 80% on
`perm:`, bell answers ≥ 90% 304s, and the panel's own traffic no longer
dominates the access log.
