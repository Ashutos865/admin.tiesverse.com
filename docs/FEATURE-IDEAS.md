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

## 0 · TIER ZERO — selected by the user for first implementation (SHIPPED)

> Chosen 29 Aug; **go given same day — 0.1, 0.2, 0.3 and the forms.tiesverse.com portal (incl. panel-side key management) ALL SHIPPED 29 Aug. See docs/FORM-PORTAL.md.**
> Proofs: webinar summary hand-recounted against real rows (61-answer radio
> matches per-option; country counts exact; 403/400 gates); forms summary
> proven with a known-answers fixture (12/12 checks incl. former-option
> bucketing, rating stats, heading exclusion, strict 403); responses now
> paginate at 50.

### 0.1 Google-Forms-style ANSWERS analytics — webinar registrations
**What:** inside Webinar Portal → Registrations, a new **"Answers analysis"**
view per event that summarizes what people ANSWERED in the custom form
fields — per question, per column — exactly the way Google Forms' "Summary"
tab does. Not registration counts; the content of the answers.

**Per question type (from the real `EventFormQuestion` schema):**
- `select` / `radio` → count + % per option, horizontal bar (and the table)
- `checkbox` (multi-pick) → per-option counts (one person can add to many)
- `text` / `textarea` → response count, "skipped" count, scrollable list of
  answers (latest first), and later optional theme grouping
- any numeric/date types → min · median · max + a simple distribution
- every question also shows **"skipped: N"** — non-answers are data too

**How (the engine — this is where the optimization lives):**
one endpoint `GET /api/webinar/answers-summary/?event_key=…` that
1. loads the event's questions (types + options),
2. makes **ONE pass** over the registrations' `custom_answers` JSON
   (handling the known slug-variant storage and label-keyed legacy answers),
3. returns a tiny aggregate JSON — **raw rows never ship to the browser**,
4. cached in Redis 60 s (the house pattern), gated by the existing
   `manage_registrations`/view capability, with a CSV export of the aggregate.

**Edge cases already thought through:** options edited AFTER people answered
→ an "other/unknown option" bucket rather than silent loss; commas inside
checkbox answers parsed safely; 1,000+ row events fine (single pass, ~ms);
events with zero custom questions show a clean empty state.

### 0.2 The same Summary tab for the internal Forms section
`FormResponse.answers` is `{field_id: value}` against the form's own schema —
same summary engine, second consumer: **Form detail → "Summary" tab** next to
the raw responses list. Charts identical to 0.1.

### 0.3 Optimization findings for these two sections (audited 29 Aug, bundled into this work)
| Finding | State today | Bundled fix |
|---|---|---|
| Forms → responses endpoint | **serializes EVERY response, no pagination** — the section's real weak spot | paginate (50/page) alongside the new Summary tab |
| Webinar registrations list | per-event fetch is fine; no-event fetch pulls everything | summary endpoint aggregates server-side so analytics never needs the full list |
| Both summaries | n/a | Redis 60 s cache; computed in one pass; charts drawn client-side from small JSON |

**Status: ✅ SHIPPED 29 Aug (all three together), zero new RAM as promised.**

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

## 8 · The crazy-ideas shelf — 25 of them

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

11. **Round-up donations at webinar checkout** (₹49 → "make it ₹60 to support
    free student seats?") — the Lyft round-up pattern; Razorpay supports it.
12. **30-day micro-missions campaign** for members: daily 5-minute tasks
    (share a post, verify a source, welcome a newcomer) with streak badges —
    the gamified-campaign pattern that lifts engagement ~50%.
13. **"Adopt a webinar" sponsorship tiles**: a person/company sponsors one
    event's student seats, name on the event page — micro-sponsorship without
    a sales team.
14. **Live subtitle + instant Hindi translation** of webinars (Whisper on a
    rented GPU hour) — reach beyond English without new staff.
15. **Yearly "TIES Wrapped"**: every member gets a personal year-in-review
    (events helped, posts shipped, attendance streak) — shareable card =
    recruitment marketing that writes itself.
16. **Print-on-demand certificate frames / merch hooks** on the verify page
    ("order a framed print") — zero inventory, small margin, real demand.
17. **Interactive treaty explainers** (IWT, Ganges) as scroll-stories with
    the maps already made — the content exists; the format goes viral in
    policy circles.
18. **Speaker green-room page**: private link with their session time, tech
    check, questions preview — speakers stop emailing "what's my link?"
19. **Auto-clip generator**: after each webinar, cut 3 shorts around the
    loudest audience-reaction timestamps (chat spikes) for Reels.
20. **Research bounty board**: publish open questions; students submit
    answers; best gets published with byline — content pipeline + talent
    scout in one.
21. **Postcard-from-the-data**: monthly auto-generated infographic (events,
    reach, new members) posted to socials by a lane — presence without
    designers.
22. **Ambassador QR kits**: per-campus QR posters with per-code analytics
    (the clicks tracker already exists) — measure which campus actually
    converts.
23. **Failure museum page** (internal): every incident writeup (the mail
    outage, the 89% steal day) — onboarding gold, culture statement.
24. **"Text TIES" WhatsApp micro-CRM**: prospects message a number, get the
    next-event card, land in the master sheet tagged 'whatsapp' — the
    plumbing exists.
25. **Silent-disco AMA**: after-webinar 15-min audio room with the speaker
    for attendees only — retention hook that costs one Meet link.

## 10 · Website & SEO growth (the public face)

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 50 | Google Search Console + Bing Webmaster on ALL properties | still not set up; the only way to see real queries; feeds AI search too | zero·XS |
| 51 | FAQPage + Event + Article JSON-LD site-wide | rich results; the SEO audit already specifies it | zero·S |
| 52 | Internal-link suggestions block under each blog post | "related reports" from tags; keeps readers 2+ pages deep | zero·S |
| 53 | Author pages with every author's pieces | E-E-A-T signal; the author system already stores bios/photos | zero·S |
| 54 | RSS + JSON feeds for blog/research | newsreaders, aggregators, and LLM crawlers pick you up free | zero·XS |
| 55 | hreflang-ready Hindi landing pages for flagship reports | opens the largest untapped audience; start with 3 pages | zero·M |
| 56 | 404 page that searches the sitemap and suggests | dead ends become journeys; one static page | zero·XS |
| 57 | Per-brand landing pages (FPI, Bharat Age…) with live feeds | brands get shareable homes; data already in the API | zero·M |
| 58 | "Cite this report" button (APA/BibTeX) on research | academics cite you → backlinks → rankings | zero·XS |
| 59 | Broken-backlink reclaim: monitor who links to dead URLs | a lane checking referrers in logs; redirect = free authority | ~0·S |
| 60 | Newsletter archive pages (public, indexed) | every past issue becomes a landing page | zero·S |
| 61 | Speed budget CI: build fails if bundle grows >10% | protects the 140 KB first-load forever | zero·S |
| 62 | Annual "State of X" flagship report page pattern | the linkable-asset strategy; one per brand per year | zero·L |
| 63 | Glossary hub (100 treaty/geopolitics terms) | long-tail magnet; interlinks every article | zero·M |
| 64 | Media kit page (logos, boilerplate, founder photos) | journalists self-serve; coverage friction drops | zero·XS |

## 11 · Webinars & events — beyond what exists

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 65 | Countdown timer on event pages + in reminder mails | urgency; trivial | zero·XS |
| 66 | One-click "invite a friend" with tracked ref | attendees recruit attendees; clicks tracker exists | zero·S |
| 67 | Post-event feedback form auto-sent +2h (lane) | NPS per event; templates exist | zero·S |
| 68 | Speaker one-pager generator (bio+topic+QR) for socials | Pillow compositing; every speaker shares their own card | zero·S |
| 69 | Certificates auto-offered in follow-up mail to attendees | the chain exists; close it | zero·S |
| 70 | "Watch trailer" 30-sec clip slot on event pages | conversion lift; upload slot only | zero·XS |
| 71 | Recurring series support (Ep.1/2/3 linked pages) | series retention; one parent field | zero·S |
| 72 | Group/campus registration (1 form, N seats, one payment) | colleges register classes; Razorpay amount×N | zero·M |
| 73 | Scholarship seat codes with dignity (no "FREE" shouting) | coupon system exists; add quiet tier | zero·XS |
| 74 | Live poll/Q&A page per event (no vendor) | one model + the chat pattern; host screen-shares it | zero·M |
| 75 | Auto no-show re-invite lane ("missed it? recording+next date") | recovers the biggest leak in webinars | zero·S |
| 76 | Time-zone smart display for international guests | IWT/Ganges audiences abroad; Intl API client-side | zero·XS |
| 77 | Dry-run mode for events (test everything, zero mails) | staff rehearse safely; a flag the mail layer respects | zero·S |

## 12 · Mail & marketing engine

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 78 | Preference center (topics: research/events/media) not just unsubscribe | halves list loss; MailContact tags exist | zero·S |
| 79 | Re-engagement lane: 90-days-cold contacts get one "still want us?" | list hygiene = deliverability; auto-archive silent ones | zero·S |
| 80 | Send-time optimization: per-contact best hour from opens history | engagement data exists; +10-20% opens typical | zero·M |
| 81 | A/B subject testing on broadcasts (10% split, winner to rest) | worker already batches; add the split | zero·M |
| 82 | Link-level heatmap in campaign view (which button won) | clicks_by_placement already stored; just chart it | zero·S |
| 83 | Bounce-reason breakdown page (mailbox full vs dead domain) | SES gives reasons; suppress smarter | zero·S |
| 84 | BIMI/logo in inboxes (needs DMARC quarantine first — S4) | brand mark beside every mail; trust at a glance | zero·S |
| 85 | Newsletter referral program ("share your link, unlock the annual PDF") | growth loop; clicks tracker = attribution | zero·M |
| 86 | Auto-plaintext quality pass (tables→lists) for accessibility | html_to_text exists; polish it | zero·XS |
| 87 | Campaign calendar view (what went out when, on the Content Calendar) | one feed join; marketing sees collisions | zero·S |
| 88 | Quiet-hours guard (no broadcasts 22:00–08:00 IST without override) | protects reputation from 2am mistakes | zero·XS |
| 89 | Postmaster dashboards (Google/Yahoo) wired + linked in admin | free deliverability telemetry everyone forgets | zero·XS |

## 13 · People, HR & member experience

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 90 | Org chart auto-drawn from departments+leads (now FK-true!) | the R1 fix made this reliable; one D3 page | zero·S |
| 91 | Birthday/anniversary lane (opt-in) to team chat | culture for free | zero·XS |
| 92 | Skills tags on profiles + "find me a video editor" search | staffing projects stops being tribal knowledge | zero·M |
| 93 | Leave calendar overlay (who's out this week) on team pages | leads plan without asking around | zero·S |
| 94 | Onboarding checklist page per newcomer (auto from role) | day-one clarity; the drip-mail's twin | zero·S |
| 95 | Exit interview form auto-sent on offboarding approval | learning from every exit; forms system exists | zero·XS |
| 96 | Kudos button (+1 with note) on profiles, monthly digest | recognition loop; one tiny model | zero·S |
| 97 | Work-session weekly summary mail to each member (their own hours) | transparency; data in WorkSession already | zero·S |
| 98 | Conflict-of-interest / dual-role flags on profiles | governance hygiene as you grow | zero·XS |
| 99 | Printable ID-card PDF per member (Crew ID + QR verify) | events/campus presence; cert-PDF pipeline reused | zero·S |
| 100 | Mentor pairing (senior↔new) with 3-prompt monthly check-in lane | retention; matches by dept+skills | zero·M |
| 101 | Policy acknowledgement tracking (read+accepted versioned docs) | "did everyone read the CoC?" answered forever | zero·M |

## 14 · Content & media operations

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 102 | Idea inbox → calendar triage queue (anyone submits, leads sort) | pipeline mouth widens; one status column | zero·S |
| 103 | Per-platform checklist on items (IG done / X done / LI done) | platforms JSON exists; render as checkboxes | zero·XS |
| 104 | Asset library page (all uploaded finals, searchable, rights-noted) | stop re-asking "where's that map?"; R2 list + tags | zero·M |
| 105 | Caption bank: approved boilerplates + hashtags per brand | consistency without leads rewriting | zero·S |
| 106 | Publish-time conflict warning (two brands, same hour) | calendar knows; just warn | zero·XS |
| 107 | Repost scheduler for evergreen hits (auto-suggest 90-day-old winners) | engagement data picks candidates | zero·M |
| 108 | Rights/consent field on media with expiry alerts | legal hygiene for faces/music | zero·S |
| 109 | Thumbnail A/B for YouTube via nimble data patterns | you already track competitors; learn from your own | zero·M |
| 110 | Content velocity dashboard (ideas→published lead time per team) | the ops metric that finds bottlenecks | zero·S |

## 15 · Research & publications

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 111 | DOI-like permanent IDs (TIES-2026-014) + redirect layer | citable forever even if URLs change | zero·S |
| 112 | Versioned reports (v1.1 with changelog) | corrections with integrity, not silent edits | zero·S |
| 113 | Peer-review workflow states (draft→review→revisions→published) | the article system grows up; states exist half-way | zero·M |
| 114 | Data appendix downloads (CSV) with each report | researchers love you; datasets get cited | zero·XS |
| 115 | Embargo mode: page live-but-noindex until date, press gets link | professional press ops | zero·S |
| 116 | Reading time + progress bar on longforms | completion rates up; trivial | zero·XS |
| 117 | Annual index: everything published, one page per year | institutional memory + SEO | zero·XS |
| 118 | Expert-quote request form ("journalist? ask our fellows") | media mentions pipeline | zero·S |

## 16 · AI & automation (beyond the MCP section)

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 119 | Meeting-notes lane: Meet transcript → summary + action items → project chat | the meeting IS the documentation; API cost only | api·S |
| 120 | First-draft ALT text for every uploaded image | accessibility + SEO in one pass | api·S |
| 121 | Auto-tagging content/research on upload (topics, region) | search + related-posts improve silently | api·S |
| 122 | Contact-form triage: classify (press/partnership/spam) + draft reply for approval | the email-triage pattern from the 2026 playbooks, self-hosted | api·M |
| 123 | Weekly anomaly note ("registrations 40% below trend") appended to Monday report | numbers that explain themselves | api·S |
| 124 | Broadcast pre-flight LLM check (broken links, tone, missing name-token) | catches the embarrassing 1% | api·S |
| 125 | Applicant CV summarizer (3 bullets per CV, original untouched) | screening hours halve; pairs with retention purge | api·S |
| 126 | Docs-site Q&A search ("how do I apply leave?") over your own docs | RAG on YOUR corpus; Vyom tech reused inward | api·M |
| 127 | Hindi/English mail variant generator (draft, human approves) | audience doubles per campaign | api·S |
| 128 | Webinar-question clustering live ("6 people asked about Article IX") | hosts answer themes not repeats | api·M |
| 129 | Auto-changelog from git for the team ("what changed this week" in plain words) | transparency without writing it | api·XS |
| 130 | Toxicity/PII guard on public form inputs before storage | trust + DPDP hygiene | api·S |
| 131 | Smart dedupe suggestions in master sheet (same human, two emails) | list quality; human confirms merges | api·S |
| 132 | Speaker-bio harvester: paste a LinkedIn URL → drafted bio card | event setup minutes not hours | api·S |
| 133 | "Explain this chart" alt-paragraphs for report figures | accessibility that reads like analysis | api·S |

## 17 · Revenue & sustainability (mission-safe)

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 134 | Supporter memberships (₹99/mo: early invites, member wall) | recurring > one-off; Razorpay subscriptions | zero·M |
| 135 | Donation round-up + impact meter on checkout | the 2026 nonprofit pattern; measurable lift | zero·S |
| 136 | Pay-what-you-want tier on recordings library | monetize the archive without paywalls | zero·S |
| 137 | Institutional access (colleges: bulk seats + certificates + invoice) | one B2B motion; invoicing exists in finance | zero·M |
| 138 | Sponsor marketplace page (inventory: events, newsletter slots, report covers) | inbound sponsors self-qualify | zero·S |
| 139 | Grant-deadline tracker lane (curated list → alerts to Advisory) | funding ops; a fetch lane + table | ~0·S |
| 140 | Merch drop-shipping (2 items max, print-on-demand) | identity > profit; zero inventory | zero·M |
| 141 | Course v1: "Reading Treaties 101" (5 mails + 1 live session + cert) | productize what you already do; infra 100% exists | zero·L |
| 142 | Transparent funding page (who funds us, live totals) | credibility moat for a policy org | zero·S |

## 18 · Community, students & alumni

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 143 | Campus chapters registry + chapter pages | scale via students; Crew-ID pattern extends | zero·M |
| 144 | Certificate wall (consented, searchable) | every cert = a public proof + backlink | zero·S |
| 145 | Discussion threads under reports (member-only, moderated) | community around content; chat pattern reused | zero·M |
| 146 | Annual member survey with published results | listening, visibly | zero·S |
| 147 | Volunteer hour letters (auto-PDF for college requirements) | huge student value, trivial for you | zero·S |
| 148 | Alumni "where are they now" opt-in map | the network compounds | zero·M |
| 149 | Open newsletter metrics page (subscribers, open rate) | radical transparency = differentiation | zero·XS |
| 150 | Reading circles: monthly report + guided discussion Meet | lightest possible community ritual | zero·S |

## 19 · Data & analytics

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 151 | UTM taxonomy doc + enforcement (reject unknown sources) | clean attribution forever; you emit UTMs already | zero·XS |
| 152 | Cohort view: do webinar-acquired contacts open more than subscribe-acquired? | strategy from data you have | zero·M |
| 153 | Funnel page: visit→register→pay→attend→cert per event | the one chart leadership needs | zero·M |
| 154 | Nightly metrics snapshot table (counts of everything) | trends without querying prod; tiny lane | <1MB·S |
| 155 | Search-terms log on the panel's new search (what people can't find) | roadmap fuel | zero·XS |
| 156 | Public dashboard embeds for the transparency page | Umami/own charts; credibility | zero·S |
| 157 | "Data dictionary" doc auto-generated from models | onboarding devs + your own audits speed up | zero·S |

## 20 · Infra & security extras

| # | Idea | How / Why | Cost |
|---|---|---|---|
| 158 | Off-box backup lane → R2 (S6) + resume files included | the disk-dies scenario covered; files currently unbacked | ~0·S |
| 159 | Quarterly restore drill (lane restores backup to /tmp, diffs schema) | backups you've never restored are hopes | zero·S |
| 160 | Secrets rotation calendar + owner per credential | the S7 fix made routine | zero·XS |
| 161 | Dependency audit lane (pip/npm audit weekly → mail if CVE) | the security audit's named follow-up | ~0·S |
| 162 | Login anomaly alerts (new country/device per superuser) | cheap intrusion tripwire | zero·S |
| 163 | Immutable audit log for permission changes (who granted what, when) | governance; signals already fire on these events | zero·S |
| 164 | Canary tokens in the DB (fake contact that alerts if ever mailed) | breach detection for the master sheet | zero·XS |

## 9 · The anti-list (what NOT to build, so the list stays honest)

- No Kubernetes, no microservices, no message brokers — the ~50-user rule.
- No second project-management tool — the built one is integrated with
  attendance/certs; imports beat migrations.
- No feature that duplicates a connector Claude already has (calendar
  scheduling UI, doc editors).
- Nothing that polls when it can push, after Task 10.
- Nothing without an owner: a feature nobody owns is a future audit finding.
