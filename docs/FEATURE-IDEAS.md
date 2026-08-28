# TIES Platform — The Big Feature & Improvement List

Written 29 Aug 2026. **Ideas only — nothing here is committed or implemented.**
Researched against the real stack (what exists, what data is already there)
and the wider ecosystem (MCP servers, self-hosted tools).

## The budget rule (read first)

Every idea below carries a **Cost** line: RAM / CPU / build effort. The house
philosophy stays: ~50 users, 2 cores, 8 GB — boring tech, warm processes,
Redis for hot reads, nothing that needs babysitting. An idea that would break
that budget says so honestly. Effort sizes: **XS** = under an hour ·
**S** = an evening · **M** = a weekend · **L** = a week+ · **XL** = a project.

---

## 1 · Tier XS — small details that punch above their weight

| # | Idea | Where | How / Why | Cost |
|---|---|---|---|---|
| 1 | **Last-login column** in Team Directory | admin | User.last_login already stored; show it. Instantly answers "who actually uses the panel" (77 accounts vs ~50 active) | zero |
| 2 | **"Copy Crew ID" button** on member rows | admin | one click instead of manual selection; IDs get pasted into certs/mails daily | zero |
| 3 | **Unsaved-changes guard** on long forms (member editor, event editor) | admin | `beforeunload` prompt; prevents the classic lost-half-hour | zero |
| 4 | **Keyboard palette (⌘K) entries for actions**, not just pages | admin | "New webinar", "Broadcast media #17" from anywhere | zero |
| 5 | **Env badge in the navbar** ("LIVE") in red for superusers | admin | prevents "I thought I was on staging" mistakes forever | zero |
| 6 | **Click-to-call/mail** on phone/email everywhere | admin | `tel:`/`mailto:` links; HR lives in these lists | zero |
| 7 | **Empty-state guidance** ("No registrations yet — share this link") with the copyable link | admin | turns dead screens into next actions | zero |
| 8 | **Webinar page: "Add to calendar" (.ics)** button for registrants | public | one generated file; fewer no-shows | zero |
| 9 | **Auto-favicon badge with unread count** (now that the bell exists) | admin | `document.title = (3) TIES…`; visible from any tab | zero |
| 10 | **Broadcast confirm shows the real audience number** ("Send to 3,741?") | admin | the number exists; surfacing it prevents accidental sends | zero |
| 11 | **`?ref=` capture on the careers page** like UTM on the site | public | know which posting channel brings applicants | zero |
| 12 | **Certificate verify page: "report a problem" mailto** | public | trust signal for third parties checking certs | zero |
| 13 | **Stale-data toast** if a panel tab was hidden > 30 min ("Data may be old — refresh") | admin | pairs with the visibility-gated polling we shipped | zero |
| 14 | **Scheduler status one-liner in the admin footer** for superusers ("18 lanes · 0 errors · 02:31 backup ok") | admin | reads the existing status JSON; the G4 health page's little sibling | ~0 |

## 2 · Tier S — an evening each

| # | Idea | Where | How / Why | Cost |
|---|---|---|---|---|
| 15 | **G2 fix: webinar registrants → master sheet** (the one open audit gap) | admin | clone the IWT sync lane for all events; audience stops leaking | zero RAM · S |
| 16 | **System-health card** (G4): load, steal %, RAM, disk, lane scoreboard | admin | one superadmin endpoint reading /proc + status JSON; ends SSH-only ops | ~0 · S |
| 17 | **Steal/load history sparkline** (store the 5-min samples the steal-watch already takes) | admin | answers "how bad was yesterday" with data; tiny table, 7-day retention | <1 MB · S |
| 18 | **Campaign history page shows opens/clicks** (the item rows already do) | admin | same engagement API, one more consumer; marketing sees what worked | zero · S |
| 19 | **Registration row ↔ master-sheet status cross-view** | admin | show "in master sheet ✓ / unsubscribed / bounced" on each registrant | zero · S |
| 20 | **Digest mode for the bell**: daily 6 pm email of unread notifications | admin | scheduler lane + existing mail utils; reaches people who never open the panel | zero · S |
| 21 | **Offer-letter / certificate e-sign flow** (sign in the browser, hash stored) | admin+public | canvas signature + PDF stamp with the existing cert PDF pipeline | zero · S |
| 22 | **Public status page** (status.tiesverse.com): green/amber per service | public | static page written by a scheduler lane; builds trust during incidents | ~0 · S |
| 23 | **Member self-service profile photo + phone update** with lead approval | admin | cuts HR ticket noise; approval keeps data clean | zero · S |
| 24 | **Webinar waitlist** when capacity hits | public | one flag + table; converts overflow into the next event's audience | zero · S |
| 25 | **"Send test to myself" on every mail template** (not just announce) | admin | the announce pattern, generalized; catches template breakage early | zero · S |
| 26 | **Export buttons (CSV) audit**: every list view gets one, consistent | admin | half exist; finish the set — HR/finance ask constantly | zero · S |
| 27 | **Security S2/S3 fixes** (SNS signature on bounce webhook; throttle subscribe) | admin | from the security audit, pre-approved effort sizes | zero · S |

## 3 · Tier M — a weekend each

| # | Idea | Where | How / Why | Cost |
|---|---|---|---|---|
| 28 | **Attendance heat-map + streaks** per member and team | admin | data fully exists (AttendanceRecord/DailyWorkSummary); leads see patterns, members see streaks | zero · M |
| 29 | **Content Calendar "assets in" → auto-publish queue to Media page** with preview/approve | admin | closes the loop the model already sketches (media_post_id) | zero · M |
| 30 | **Drip onboarding sequence** for new members (day 0/2/7 mails) | admin | scheduler lane + templates; every joiner gets the same good start | zero · M |
| 31 | **Per-event landing pages with own OG images** auto-generated from the poster | public | share.php already does crawler cards; add per-event image compositing (Pillow) | ~0 · M |
| 32 | **Certificates: batch issue from a registration filter** ("all attended → issue") | admin | exists half-manually; make it one reviewed action with the collision-checked IDs | zero · M |
| 33 | **Finance: monthly auto-report mail** (payments in, refunds, FX applied) | admin | Razorpay + fx data already stored; Nishu/Harsha get it without asking | zero · M |
| 34 | **Search across the panel** (members, events, mail contacts, content) — one box | admin | SQLite FTS5 virtual tables; no new service, instant | +few MB · M |
| 35 | **WhatsApp notifications for assignments/reminders** (plumbing already exists!) | admin | `notify_whatsapp` fields are in the models; wire assignment + 24h-reminder events | zero · M |
| 36 | **Role-based landing dashboards** (HR sees people ops; Content sees calendar; Advisory sees org KPIs) | admin | same data, tier-routed home; the panel feels "for me" | zero · M |
| 37 | **Recorded-webinar library page** with gated links for registrants | public | recordings exist post-event; registrants re-engage; upsell for non-registrants | zero · M |
| 38 | **Dead link checker lane** for tiesverse.com + docs | admin | weekly lane crawling own sitemap; broken links caught before visitors | ~0 · M |

## 4 · Tier L — a week or more

| # | Idea | Where | How / Why | Cost |
|---|---|---|---|---|
| 39 | **R3 department-access mapping UI** (parked by policy — revisit only if the "no dept features" ruling changes) | admin | the WebinarAccess pattern generalized | zero · L |
| 40 | **Event check-in system**: QR on the joining mail, scan page for hosts, auto-attendance | admin+public | closes registration→attendance→certificate into one chain | zero · L |
| 41 | **Mail composer v2**: drag blocks, template gallery, per-block click stats | admin | builds on the engagement tracker; marketing independence | zero · L |
| 42 | **Member growth ledger**: certificates, projects, attendance, contributions on one profile timeline — exportable as a "TIES transcript" PDF | admin+public | all data exists; becomes a real perk of membership | zero · L |
| 43 | **Push-instead-of-poll completion** (Task 10): SES→SNS inbound mail, YouTube WebSub for Nimble | admin | mail in ~1 s; API quotas stop mattering | zero · L |
| 44 | **Public API v1 (read-only, keyed)** for events + research metadata | public | partners/press embed your data; DataApiKey model already exists as the seed | ~0 · L |
| 45 | **Non-root service user migration** (security S5) | infra | blast-radius reduction; the one big hardening left | zero · L |

## 5 · Tier XL — strategic

| # | Idea | Why it could be worth a project | Cost note |
|---|---|---|---|
| 46 | **TIES mobile app (thin PWA first)** | attendance, bell, chat, joining links in pockets; PWA = the existing panel + manifest + push, no new backend | server ~0 · XL |
| 47 | **Vyom × Admin bridge** | your own AI product answering over your own ops data ("draft a summary of this week's registrations") — differentiator no competitor copies | GPU/API costs · XL |
| 48 | **Alumni network module** | offboarded ≠ gone: opt-in directory, mentorship, event invites; the Crew-ID-forever design was built for this | zero · XL |
| 49 | **Grant/CSR reporting pack** | one button: impact numbers (events, reach, members, hours) formatted for funders — data all exists | zero · XL |

---

## 5b · Proposed by the user (29 Aug): recruitment-data retention — "after the interview, the CV goes"

**Status: PROPOSAL ONLY — design below, nothing implemented.**

### The idea in one line
Once a hiring decision is made, a candidate's CV file and their answered
questions should not sit in the panel and database forever; they get
cleaned up on a schedule, automatically.

### What actually holds this data (researched, both systems)
| Store | What | Where it physically lives |
|---|---|---|
| admin `career_app` | `resume` FileField | files under `resumes/` on the VPS disk + a DB row |
| admin `FormResponse.answers` | every answered application/interview question | JSON in the DB |
| career-site backend (separate service) | its own `resume` FileField + `resume_name` | files under `resumes/` + rows in ITS database |

So a real cleanup must delete **files in two places, rows in two databases**
— deleting only the panel row would leave orphaned CV files on disk, which
is worse (data you hold but can no longer see).

### Proposed policy (the decisions — yours to confirm)
1. **Hired** → their application data becomes the member record's history:
   keep (it is now employee data, different retention).
2. **Rejected / withdrawn / ghosted** → keep for a **grace window of 90
   days** after the decision (re-consideration, "why was I rejected"
   queries), then purge automatically.
3. **What survives the purge (the skeleton):** name, email, position,
   applied/decided dates, outcome, and an optional one-line note (e.g.
   "strong, re-approach next cycle"). Enough for "have they applied
   before?" and rehire flags — no CV, no answers.
4. **Purge = real deletion:** the file from disk, the DB rows, and the
   answers JSON — in BOTH systems. Not a hidden flag.
5. **Manual "purge now" button** per candidate for explicit requests
   ("please delete my data") — superuser/HR-lead only, logged.

### How it would work (fits the house patterns exactly)
- One **scheduler lane**, daily, next to `purge_expired_project_chats` —
  which is already the codebase's own precedent for exactly this idea.
- **Dry-run first** (like every risky command here): "would purge 34
  candidates, 31 files, 34 response rows" printed before the first live run.
- Career-site backend gets the same lane or an API call from the admin lane.

### The honest caveats
- **Backups:** purged data still exists in the 7 nightly DB backups for up
  to a week after purge — state this in the policy rather than pretend
  otherwise. (Files under `resumes/` are NOT in the DB backups at all —
  worth noting they currently have no backup either.)
- **Mail traces:** interview scheduling emails in EmailSendLog keep the
  candidate's address; the skeleton row makes that consistent.
- **Legal hold:** a per-candidate "do not purge" flag for any dispute.
- **Why bother at all:** privacy hygiene (India's DPDP Act thinking), a
  smaller attack surface (the security audit counts every stored CV as
  breach material), and a genuinely honest claim to candidates:
  "your data is deleted 90 days after a decision."

**Cost:** zero RAM · effort **S–M** (the lane is an evening; the career-site
half and the skeleton migration push it toward M).
**Decision needed from you:** the grace window (90 days proposed — could be
30 or 180) and whether "hired = keep forever" is right.

## 6 · MCP servers — what they are and how they'd help TIES

**MCP (Model Context Protocol)** is the standard that lets an AI (Claude)
securely use *tools*: read your systems, act on them, with permissions. You
already live half in this world — this very session uses your Gmail, Google
Calendar, Drive and Canva connectors.

### 6a. The one worth building: a custom **TIES-Ops MCP server**
A small (~100 MB, one process) server exposing safe, read-mostly tools over
your admin API. Then anyone authorized can literally ask Claude:

- "How many registrations came in today, and from which channel?"
- "Draft a broadcast for research #21 and show me the audience count"
- "Which scheduler lanes errored this week?" / "Who hasn't marked attendance?"
- "Create a content item for Monday assigned to the Graphic team"

**Why it beats more dashboards:** every question becomes answerable without
building a screen for it. **Guardrails:** read-only by default; the few write
tools (create item, queue TEST mail) behind explicit per-tool approval; auth
via a scoped token — this is the security audit's rules applied to AI.
Cost: ~100 MB RAM · effort M–L.

### 6b. Existing MCP servers / connectors to simply switch on
| Server | TIES use | Notes |
|---|---|---|
| **Google Drive / Docs** (have it) | Claude reads concept notes → drafts event pages, summaries | already connected |
| **Google Calendar** (have it) | "book the 1h reminder review", team scheduling | already connected |
| **Gmail** (have it) | triage partnerships@ style flows, draft replies | already connected |
| **Canva** (have it) | generate poster drafts for events straight from the event data | already connected |
| **GitHub MCP** | "what changed in admin since Monday" in plain language | free |
| **Slack/Discord MCP** | if the team ever adopts one, summaries + alerts land in chat | pairs with #52 |
| **Notion MCP** | only if you adopt Notion — your Docs site already covers wikis | probably skip |

### 6c. Caution (the honest paragraph)
MCP = capability. A server that can read your member list is a breach
surface. Same rules as everything else here: least privilege, scoped tokens,
no write-tools without approval prompts, and the TIES-Ops server sits behind
the same auth the panel uses. Never connect a third-party MCP to production
data you wouldn't email to that third party.

## 7 · Ecosystem tools (self-hosted, light, each earns its RAM)

| Tool | RAM | What it gives TIES | Verdict |
|---|---|---|---|
| **ntfy** | ~30 MB | push notifications to phones — your `[VPS ALERT]` mails become instant phone pushes; also "broadcast finished" pings | **top pick** |
| **Uptime Kuma** | ~128 MB | pretty uptime dashboard + public status page for all 6 sites; complements (not replaces) our alert mails | strong yes |
| **Vaultwarden** | ~60 MB | team password manager — directly fixes security-audit S7 (passwords pasted in chat) | **top pick** |
| **Beszel** | ~30 MB | tiny server-metrics dashboard (CPU/RAM/disk graphs) — G4 without building it | good |
| **Umami / Plausible** | ~150–256 MB | privacy-friendly website analytics — you famously have **no GA at all**; pairs with the UTM tags already emitted | strong yes |
| **Docuseal** | ~200 MB | self-hosted document e-signing (offer letters, MoUs with partners) | when needed |
| **n8n** | (Hostinger offers it in your hPanel already) | no-code automations for the *non-dev* team: "form → sheet → mail" without asking a developer | try free tier |
| **Gitea/Forgejo** | ~512 MB | only as a mirror/backup of GitHub — not a migration | optional |
| Kanboard / Vikunja / OpenProject | various | **skip** — you already built a better, integrated task/project system | skip |
| Grafana+Prometheus stack | 1 GB+ | overkill for 2 cores; Beszel + our lanes cover it | skip |

All four "yes" tools together: **≈ 500 MB** — fits the current 4 GB headroom
with room to spare.

## 8 · The crazy-ideas shelf (asked for — delivered)

1. **WhatsApp ops console**: text the bot "status" → lane scoreboard; "regs
   today" → number. The WhatsApp plumbing exists; the scheduler answers.
2. **Auto-generated Weekly TIES Report**: every Monday a lane compiles
   registrations, mail engagement, content shipped, attendance — one email to
   leadership. Zero meetings harmed in the making.
3. **Member XP / quests**: attendance streaks, shipped content, webinar help
   → points on the profile; Crew IDs become identities people invest in.
4. **"TIES Analyst" on the website**: Vyom, restricted to YOUR research
   corpus, answering visitor questions with citations to your own reports —
   marketing that demonstrates the product.
5. **Auto-poster generator**: event created → Pillow/Canva-API composes three
   poster drafts from the title/speaker photo → lead picks one. Kills the
   "no poster uploaded" blank-card class of problem forever.
6. **Interactive org map**: the public "universe map" as a living page —
   brands, teams, live counts (events held, reports published) from the API.
7. **Dead-man content insurance**: if a scheduled post's assignee hasn't
   moved the card 24 h before release, auto-escalate to the lead (the
   escalation lane pattern, applied to content).
8. **Certificate wall**: public, searchable gallery of issued certificates
   (holder-consented) — every certificate becomes a backlink + trust page.
9. **Voice standup**: Meet recording → transcript → lane summarizes into the
   project chat. The meeting *is* the documentation.
10. **Sponsor packs on demand**: pick an event → one click → PDF with reach
    stats, audience splits, past-event photos, pulled live from the data.

## 9 · The anti-list (what NOT to build, so the list stays honest)

- No Kubernetes, no microservices, no message brokers — the ~50-user rule.
- No second project-management tool — the built one is integrated with
  attendance/certs; imports beat migrations.
- No feature that duplicates a connector Claude already has (calendar
  scheduling UI, doc editors).
- Nothing that polls when it can push, after Task 10.
- Nothing without an owner: a feature nobody owns is a future audit finding.
