# TIES Platform — Integration Audit (is everything actually connected?)

Audited 29 Aug 2026 by reading the real wiring in code — every claim below
names the file that proves it. Companion to [MASTER-PLAN.md](MASTER-PLAN.md)
and [SECURITY-AUDIT.md](SECURITY-AUDIT.md).

The question this answers: **when something happens in one feature, does
every other feature that should react actually react?** A system can be
secure and fast and still be "disconnected" — a registration that never
reaches the mailing list, a notification nobody ever sees.

Legend: ✅ connected & verified · ⚠️ connected with a caveat · ❌ broken/missing

---

## 1. The member lifecycle — hire to exit

```mermaid
flowchart LR
  A[Onboarding\nsubmission] --> B[MemberAccount\n+ Django user]
  B --> C[Group assignment\n_sync_member_group]
  C --> D[Permissions\nRedis-cached,\nsignal-invalidated]
  B --> E[Crew ID\npermanent CRW-A-NNNN]
  F[Offboarding\napproved] --> G[Nightly revoke\n00:50 IST lane]
  G --> H[user.is_active=False\n→ tokens die instantly]
  G --> I[member status +\naccount_status OFFBOARDED]
  E -.Crew ID kept\nfor rejoin.- G
```

| Seam | Status | Proof |
|---|---|---|
| Onboarding → user account + role group | ✅ | `career_app/views.py _sync_member_group` |
| Group/permission change → takes effect | ✅ instant | cached_perms signals, tested live (grant/revoke immediate) |
| Offboarding approved → access ends | ✅ since 29 Aug | nightly lane, watched firing 00:50:01; before that the job existed but never ran |
| Revocation → JWT already issued | ✅ | tested: deactivated user's valid token → 401 on next request |
| Revocation → TIES Mail portal | ✅ transitively | mail portal needs a login; inactive user cannot obtain one |
| Revocation → Crew ID | ✅ by design | ID never freed (rejoin recovers it), only `account_status` flips — `offboarding.py:25` |
| Revocation → master mailing sheet | ⚠️ decision needed | an ex-member keeps receiving newsletters (they may want to; nobody decided). One line either way once you choose |

## 2. The audience pipeline — how a person becomes mailable

```mermaid
flowchart LR
  S[Website subscribe form] -->|newsletter.py| MC[(MailContact\nmaster sheet)]
  IWT[IWT registrants] -->|daily sync lane| MC
  WR[Regular webinar\nregistrants] -.->|❌ NO PATH| MC
  SEED[one-time seed\n4 Aug] --> MC
  MC --> BC[campaign worker\nbroadcasts]
  MC --> AN[per-item announce\nTest + Broadcast]
  UNS[unsubscribe link] -->|signed| MC
  SES[SES bounce/complaint\nwebhook] -->|suppress| MC
  BC --> ENG[engagement\nclicks/opens on own domain]
  ENG --> ROW[numbers on the item's\nadmin row]
```

| Seam | Status | Proof |
|---|---|---|
| Subscribe form → master sheet (tagged) | ✅ | `newsletter.py` |
| IWT registrants → master sheet | ✅ daily | `iwt_webinar_outreach --sync` lane |
| **Regular webinar registrants → master sheet** | **❌ GAP G2** | `webinar_app/views.py` only *reads* MailContact for audience counts; nothing writes registrants in. Everyone who registered for any non-IWT webinar since the 4 Aug seed is **missing from the master sheet** unless they also subscribed |
| Unsubscribe → excluded from broadcasts | ✅ | `announce.subscribers()` filters ACTIVE only |
| Bounce/complaint → stop mailing that address | ✅ | `SESNotificationView` marks the contact undeliverable (views.py ~:67–74) — though the webhook itself is unauthenticated, see SECURITY S2 |
| Broadcast → engagement → visible on the item row | ✅ | clicks.py + AnnounceButtons, verified end-to-end earlier |
| New publication → newsletter record | ✅ | `notify_subscribers` covers blog/research/media/tech/article (sending off by design) |

### ❌ G2 — the biggest disconnection found
**Every non-IWT webinar registrant since 4 Aug is absent from the master
sheet.** The IWT flow got a sync lane because it was asked for explicitly;
the general case never did. Fix: one scheduler lane (or a post-save hook on
EventRegistration) that upserts registrants into MailContact tagged with
their event — the exact pattern `iwt_webinar_outreach` already implements.
Effort: small; the template code exists.

## 3. The event pipeline — webinar from creation to certificate

```mermaid
flowchart LR
  EV[Event created] --> REG[Registrations\n+ Razorpay]
  RZ[Razorpay webhook] --> REG
  AS[autosync 6h lane\nbackstop] --> REG
  REG --> CONF[confirmation mail]
  EV --> MEET[ONE Meet link\nreschedule, never duplicate]
  MEET --> R24[24h reminder lane] & R1[1h reminder lane]
  NOLINK[no-link alert\nif Meet missing] -.-> R24
  EV -->|date passes| FLIP[hourly flip lane\n→ past + guests to website]
  REG --> CERT[certificates\n+ nightly reconcile]
```

| Seam | Status | Proof |
|---|---|---|
| Payment webhook missed → recovered | ✅ | autosync lane (3 real cases previously recovered) |
| Refunded / TEST registrations → excluded from reminders | ✅ | `joining_email.confirmed_attendees()` |
| Meet link missing at reminder time → alert, not silence | ✅ | `reminder_nolink_alert` context |
| Event ends → website guest list updated | ✅ | `flip_past_events` lane |
| Certificate IDs ↔ verify records | ✅ nightly | `reconcile_cert_records` lane |
| **Paid attendee who once unsubscribed → joining link** | **⚠️ GAP G3 — verify urgently** | `joining_email.py:303` builds its skip-list from **every non-active contact**, which includes people who merely unsubscribed from *marketing*. If confirmed, a paying attendee who ever clicked "unsubscribe" would silently not receive their Meet link. Transactional mail (tickets, joining links) must skip only bounced/complained, never unsubscribed |

## 4. Content → the public website

| Seam | Status | Proof |
|---|---|---|
| Admin site-images → website (incl. today's phone hero) | ✅ | slot map + R2, verified live today |
| Newsroom/articles/media/tech/brands → website feeds | ✅ | `config/newsroom.py`, Redis + nginx cached |
| Content team = draft-only; leads publish | ✅ server-enforced | `get_article_access` |
| Blog IWT-tagged posts excluded from tiesverse.com | ✅ | `?exclude=iwt` feed |
| Share previews for crawlers | ✅ | share.php + prerender |
| Contact form → someone actually notified | ✅ | `contact_views._notify` sends mail |

## 5. Inside the panel — people-facing plumbing

| Seam | Status | Proof |
|---|---|---|
| **Project events → notifications → a human EYEBALL** | **❌ GAP G1** | notifications are created and stored, mark-read API works, the bell endpoint now even answers 304s — **but the bell component is mounted nowhere** (tree-shaken out of the build). Mentions, DMs and project events are written to a table no one is shown. Fix: mount `NotificationsBell` in the Navbar — it is already modernised (60 s, visibility-gated, conditional) and waiting |
| Project chat / DMs | ✅ | 4 s poll while visible (gated 29 Aug) |
| Attendance → nightly summary → overdue escalation | ✅ | finalize + escalate lanes |
| Mail portal grants → sidebar entry appears | ✅ instant since 29 Aug | gate cache signal-invalidated, tested |

## 5b. Infrastructure & monitoring — are the meters themselves connected?

The server now measures a lot about itself. The question, same as everywhere
else: does each measurement REACH a human, and through what?

```mermaid
flowchart LR
  ST[steal-watch lane
CPU steal every 5 min] -->|>30% for 15 min| MAIL[email alert]
  LF[lane failures ×5] --> MAIL
  HG[hang watchdog] --> MAIL
  OF[service dies
OnFailure] --> MAIL
  SJ[scheduler-status.json
runs/errors per lane] -->|SSH only| NOBODY[❌ no panel page]
  CPU[load · RAM · disk] -->|SSH only| NOBODY
  BK[nightly DB backups] -->|same disk| DISK[⚠️ no off-box copy]
  ENG[mail engagement] --> ROWS[item rows ✅]
```

| Seam | Status | Notes |
|---|---|---|
| CPU steal returns → someone is told | ✅ | steal-watch lane → email, once/day max (added 29 Aug) |
| A job fails repeatedly / hangs / a service dies → someone is told | ✅ | three alert paths, all tested (the manual-test mail landed in the inbox) |
| **Server health → visible in the admin panel** | **❌ GAP G4** | load, steal %, RAM, disk, and the per-lane scoreboard exist only in `scheduler-status.json` + `/proc` — reachable by SSH alone. The panel has NO "system health" page; an admin cannot see CPU usage or lane status without a terminal. The natural fix: one superadmin-only endpoint that returns loadavg + steal + RAM + disk + the status JSON, and a small panel card to show it — every number is already being produced |
| Steal/load **history** | ⚠️ | the watch alerts on the current value but stores nothing; a week of 5-min samples (tiny) would let the panel show a trend and answer "how bad was yesterday?" |
| Backups → survive the disk dying | ⚠️ | nightly copies exist but live on the same disk (SECURITY S6 — weekly R2 copy is the cheap fix) |
| Mail engagement → humans | ✅ | on each item's row, verified end-to-end |

## 6. The verdict — three real disconnections

| # | Gap | Severity | Fix effort |
|---|---|---|---|
| G1 | Notifications exist; the bell showing them is mounted nowhere | HIGH (feature silently dead) | ~15 min — mount the component in Navbar, deploy |
| G2 | Regular webinar registrants never reach the master sheet | HIGH (audience loss, compounds daily) | small — clone the IWT sync pattern for all events |
| G3 | Joining-link mails may skip unsubscribed-but-paid attendees | HIGH — CONFIRMED in code | one-line filter change: skip bounced/junk only |
| G4 | Server health (CPU/steal/RAM/lanes) reaches SSH + email only — no panel page | MEDIUM (ops visibility) | small — one superadmin endpoint + one panel card; all numbers already produced |

## 6b. IMPLEMENTATION STATUS — exact, as of 29 Aug 2026 (work stopped on instruction)

UPDATE 29 Aug (evening): **G1 and G3 SHIPPED** in the content-access
deploy — the bell is mounted (class issue fixed) and joining-link reminders
skip only bounced/junk, never unsubscribed. Proofs in
[CONTENT-PIPELINE-AUDIT.md](CONTENT-PIPELINE-AUDIT.md). **G2 remains the one
open gap** (webinar registrants → master sheet).

| Gap | Implemented so far | Still needed before it is real |
|---|---|---|
| **G3** joining links skipped for unsubscribed-but-paid | **~70% — STAGED, NOT LIVE.** `webinar_app/joining_email.py` edited: suppression now lists only bounced/junk, with a comment explaining why unsubscribed must never be skipped for transactional mail | 1) commit; 2) scp to VPS; 3) restart scheduler (the reminder lane imports it); 4) prove with a dry-run: an unsubscribed-but-confirmed test attendee must appear in "to send" |
| **G1** notifications bell mounted nowhere | **~60% — STAGED, NOT LIVE.** `Navbar.jsx` edited: bell mounted in the topbar. Known issue already found: the wrapper uses class `portal-topbar-right` but the stylesheet styles `portal-topbar-actions` — must be corrected or the bell will sit unstyled | 1) fix the class name; 2) `npm run build`; 3) deploy dist to VPS + swap; 4) verify in a real browser: bell visible, unread badge counts, a mention actually rings it |
| **G2** webinar registrants → master sheet | **0% — NOT STARTED.** Design settled only: clone the `iwt_webinar_outreach --sync` upsert pattern for all events, run as a scheduler lane | 1) write the sync (EventRegistration → MailContact, tagged per event, dedup by email); 2) `--dry-run` against live data to see the backfill count; 3) backfill once; 4) add as a lane; 5) verify a fresh registration appears in the master sheet |

Also decided-but-not-started (from §7 backlog): all five improvement items —
none touched.

### Priority order when work resumes
G3 first (a paying customer can be harmed **today** if a reminder lane fires
for an unsubscribed attendee), then G2 (audience loss compounds daily), then
G1 (dead feature, but harming no one while dead).

## 7. Improvement backlog (connected, but could be better)

1. **Campaign history page** could show the engagement numbers (opens/clicks)
   the item rows already get — same API, one more consumer.
2. **Offboarding → mailing list**: decide the policy (keep ex-members as
   newsletter subscribers or auto-unsubscribe); either is one line.
3. **Contact-form messages** could also create a panel notification (they
   currently only email) — once G1 makes notifications visible.
4. **MailContact ↔ EventRegistration cross-view**: on a registration row,
   show whether the person is in the master sheet and their mail status —
   the data exists on both sides, no join is ever shown.
5. **`crew_alerts` findings** land only in a log file; after G1, surface
   series-capacity warnings as a panel notification too.

## 8. What was NOT audited (honesty)
Vyom, X-Scraper, BaseCamp (out of scope by instruction); the career site's
internal flows beyond access/offboarding; the docs site's per-team
encryption (verified conceptually in memory, not re-tested today); WordPress
(ties.tiesverse.com) internals.
