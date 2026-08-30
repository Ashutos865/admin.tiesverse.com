# Share nudge — "invite a friend" after registering

*Step 04 of the Registration Funnel in the go-to-market plan. This document
analyses what already exists, designs the feature around it, and lists every
connection and edge case. **Nothing is implemented — this is for approval.***

---

## 1 · What I found before designing anything

I scanned the registration flow end to end rather than assume. The good news
is that **most of the tracking machinery already exists** — this feature does
not need a new system, it needs to ride the rails already there.

| Piece | Status | Where |
|---|---|---|
| Attribution capture (UTM + referrer) | ✅ **Built and working** | `website/src/data/attribution.js` |
| First-touch persistence across pages | ✅ Built — `sessionStorage`, first touch wins | same file |
| UTMs sent with every registration | ✅ Built — `...getAttribution()` in both register calls | `EventDetail.jsx:325, 385` |
| Backend stores them | ✅ 5 columns: `utm_source/medium/campaign/content`, `referrer` | `webinar_app/views.py:395` |
| Admin reports by source | ✅ Grouping, filtering, CSV export | `WebinarsWorkshops.jsx`, `MasterSheet.jsx` |
| Post-registration success screen | ✅ Exists — `RegistrationReceipt`, animated ticket with a `complete` stage | `RegistrationReceipt.jsx` |
| **A share button anywhere** | ❌ **Does not exist** | — |
| **Per-person referral tracking** | ❌ Does not exist | — |

**Conclusion: we are ~80% of the way there.** The missing pieces are the
share UI itself and a way to tell *which registrant* a share came from.

### One important existing detail

The `source` column already contains values like `TIES crew (CRW-A-0041)`.
That is **not** referral tracking — it is the free-seat comp for staff. The
share feature must not overload that field, or crew comps and referrals will
be impossible to tell apart in reports.

---

## 2 · The design

### 2.1 · What the person sees

After the ticket finishes printing on the success screen, one quiet block
appears beneath it — not a popup, not a blocker:

```
┌────────────────────────────────────────────────┐
│  You're in. Know someone who'd want this seat? │
│                                                │
│  [ WhatsApp ]  [ LinkedIn ]  [ X ]  [ Copy ]   │
│                                                │
│  3 people have joined through your link         │
└────────────────────────────────────────────────┘
```

The last line only appears once the count is ≥ 1 — an eager "0 people" reads
as failure.

### 2.2 · The link they share

```
https://tiesverse.com/webinars/<slug>?utm_source=attendee&utm_medium=share&utm_campaign=<event_id>&utm_content=<ref_code>
```

Every part is deliberate:

| Part | Value | Why |
|---|---|---|
| `utm_source` | `attendee` | separates attendee shares from `LinkedIn`/`Instagram` posts we make ourselves |
| `utm_medium` | `share` | so reports can group all peer sharing |
| `utm_campaign` | the event id | per-event totals for free |
| `utm_content` | an 8-char `ref_code` | **the only new concept** — identifies the sharer |

**This is the key design decision:** by expressing the referral as UTM
parameters, it flows through `attribution.js` → the register call → the
existing `utm_*` columns → the existing admin reports **with no new pipeline**.
The only genuinely new field is `ref_code`.

### 2.3 · Why a code and not the email address

Putting `?ref=priya@gmail.com` in a shared link would publish a registrant's
email to everyone who sees the message — a privacy leak and a spam gift.
A short opaque code (`a7f3k2m9`) reveals nothing and is meaningless without
the database row it points to.

---

## 3 · Tracking — "how many users shared"

You asked that all sharing be tracked. There are **two different numbers**,
and conflating them is the usual mistake:

| Metric | Meaning | How captured |
|---|---|---|
| **Shares started** | someone pressed a share button | a `POST /share-click/` when the button is pressed |
| **Registrations referred** | someone actually registered through the link | `utm_content = ref_code` on the new registration |

A share button press is *intent*, not reach — WhatsApp cannot tell us whether
the message was sent. Both numbers are worth having: intent shows whether the
nudge is compelling; referred registrations show whether it works.

### What the admin sees (new "Referrals" panel on the event)

| | |
|---|---|
| Shares started | 47 (from 31 people) |
| Registrations referred | 12 |
| Conversion | 26% of shares brought someone |
| By channel | WhatsApp 28 · Copy 11 · LinkedIn 6 · X 2 |
| Top referrers | Priya (4) · Rahul (3) · Anjali (2) |

All of it derives from two things: the `share_events` rows and the existing
`utm_content` on registrations. **No new reporting engine** — this extends
the answers-analytics work already shipped.

---

## 4 · Connection checklist — every piece that must line up

### 4.1 · Database

| # | Change | Where | Notes |
|---|---|---|---|
| D1 | `ref_code` column on `registrations` | remote Turso | 8 chars, unique, indexed; generated at registration |
| D2 | New `share_events` table | `turso_db` (local) | `id, ref_code, event_id, channel, created_at, ip` |
| D3 | Backfill `ref_code` for the 83 existing rows | one-off | so past registrants can also share |

`share_events` deliberately lives in the **local** turso_db, not remote
Turso: it is high-volume, low-value telemetry and must never slow the
registration write path.

### 4.2 · Backend

| # | Endpoint | Auth | Purpose |
|---|---|---|---|
| B1 | `GET /api/webinar/my-referral/?email=&event_id=` | public, throttled | returns the registrant's `ref_code` + referred count |
| B2 | `POST /api/webinar/share-click/` | public, throttled | records channel + ref_code |
| B3 | `GET /api/webinar/referrals/?event_id=` | **JWT + `manage_registrations`** | the admin panel |
| B4 | Registration write | existing | mint `ref_code`; store `utm_content` (already stored) |

### 4.3 · Website

| # | Change | File |
|---|---|---|
| W1 | Share block in the receipt | `RegistrationReceipt.jsx` |
| W2 | Fetch `ref_code` after success | `EventDetail.jsx` |
| W3 | Share intents (WhatsApp/LinkedIn/X/Copy) + `navigator.share` on mobile | new `ShareNudge.jsx` |
| W4 | Nothing — attribution already captures the incoming UTMs | ✅ no change |

**W4 is the point of the whole design.** The receiving side needs no work
because `captureAttribution()` already runs on boot and `getAttribution()` is
already attached to both registration calls.

### 4.4 · Admin panel

| # | Change | File |
|---|---|---|
| A1 | "Referrals" tab on the event | `WebinarsWorkshops.jsx` |
| A2 | Add `utm_content` to the CSV export | same |
| A3 | Show "referred by" on a registration row | `Registrations.jsx` |

---

## 5 · Edge cases — checked, with the decision for each

### Sharing

| Edge case | Decision |
|---|---|
| Browser has no `navigator.share` (desktop) | fall back to the four explicit buttons — always render those |
| Pop-up blocked | copy-link button always present as the reliable path |
| `navigator.clipboard` unavailable (http, old browser) | fall back to a selectable text input |
| User shares the link to themselves and re-registers | already-registered path returns cleanly (`already_registered`); must **not** count as a referral |
| Same person clicks share 20 times | count share *events*, but report **unique sharers** separately so one person cannot inflate the headline |
| Share button pressed but message never sent | unknowable — this is why "shares started" and "registrations referred" are reported as two numbers, never one |

### Referral attribution

| Edge case | Decision |
|---|---|
| Friend clicks the link, registers **3 days later** | `sessionStorage` is per-session, so attribution is lost. **Accepted limitation** — documented, not hidden. A 30-day cookie would fix it but is a privacy/consent decision for you |
| Friend clicks two different people's links | **first touch wins** — existing `attribution.js` behaviour, unchanged |
| Friend clicks a share link then a LinkedIn ad | first touch wins → credited to the friend |
| `ref_code` in the URL does not exist (typo/tampering) | store the raw value, resolve to "unknown" in reports; **never** error the registration |
| Someone forges a `ref_code` to farm credit | there is no prize attached, so the incentive is nil. If rewards are ever added, this needs rate limiting + review |
| Registration fails after the share click | share event is already recorded; harmless, and the two-number design makes it visible |

### Privacy

| Edge case | Decision |
|---|---|
| Does the link expose the sharer's email? | **No** — opaque 8-char code only |
| Can the friend see who referred them? | No — the code is meaningless client-side |
| Can a registrant see who they referred? | **Only a count**, never names or emails |
| GDPR/consent | no new personal data is collected; `share_events` stores a code and a channel, not an identity |
| Does the sharer's email leak into `utm_content`? | explicitly not — that is the whole reason for the code |

### Data integrity

| Edge case | Decision |
|---|---|
| `ref_code` collides | unique constraint + regenerate, exactly like the certificate-ID standard already in use |
| Event deleted | `share_events` rows orphan harmlessly; reports filter by event |
| Registrant deleted/refunded | their `ref_code` stays valid for already-referred rows; the count is historical |
| Two events shared by the same person | `utm_campaign` carries the event id, so counts stay separate |

---

## 6 · What must NOT break — the safety checklist

This is the part I would test hardest, because registration is the one flow
where a bug costs real money and real attendees.

| Risk | Guard |
|---|---|
| **The share block breaks the success screen** | It renders *after* `stage === 'complete'`, in its own component, wrapped so a failure cannot blank the receipt. A registrant must always see their confirmation, even if sharing is broken. |
| **`my-referral` call fails or is slow** | The share block renders with a plain link and no count. It must **never** block or delay the receipt. |
| **Extra endpoints get abused** | Both public endpoints throttled (`share: 20/min` per IP), matching the existing `public_form` pattern. |
| **`share_events` grows unbounded** | It is telemetry: 90-day retention in the same nightly purge lane proposed as Item 8. |
| **The registration write gets slower** | `ref_code` generation is one short random string + a uniqueness check — measured pattern already used for certificate IDs. `share_events` writes go to the *local* database, never the remote Turso call on the critical path. |
| **Existing UTM reports change meaning** | Attendee shares arrive as `utm_source=attendee`, a new value. Existing sources (`LinkedIn`, `Instagram`, `Email from TIES`) are untouched. Reports gain a row; they do not shift. |
| **Crew comp confusion** | `source = "TIES crew (CRW-…)"` is left completely alone. Referrals live in `utm_content`. Two different columns, two different meanings. |
| **Email/WhatsApp reminders affected** | Not touched at all. |

---

## 7 · Build order

| # | Step | Effort | Depends on |
|---|---|---|---|
| 1 | `ref_code` column + backfill 83 rows | 1 h | — |
| 2 | Mint `ref_code` on registration | 30 min | 1 |
| 3 | `GET my-referral` endpoint | 1 h | 2 |
| 4 | `ShareNudge` component + receipt integration | 3 h | 3 |
| 5 | `share_events` table + `POST share-click` | 2 h | 1 |
| 6 | Admin "Referrals" panel | 3 h | 5 |
| 7 | Edge-case tests + deploy | 2 h | all |

**Roughly a day and a half.** Steps 1–4 alone deliver a working share nudge
with referred-registration tracking; 5–6 add the "how many pressed share"
half and the admin view.

### A cheaper first version, if you want to test the idea first

Steps 1–4 only, skipping `share_events`: people can share, referrals are
tracked through the existing UTM columns, and the existing source report
shows `attendee / share` rows immediately. **About half a day**, and it
answers "does anyone actually share?" before we build the analytics for it.

---

## 8 · The one open question for you

**How long should a referral stay credited?**

Today attribution lives in `sessionStorage` — it survives clicking around the
site but is lost when the browser tab closes. So a friend who clicks the link
on Monday and registers on Thursday is recorded as untracked.

| Option | Credit window | Trade-off |
|---|---|---|
| **A — leave as is** | one browsing session | zero privacy questions; undercounts real referrals |
| **B — 30-day cookie** | 30 days | accurate; a first-party cookie, likely needs a line in the privacy policy |
| **C — 7-day cookie** | 7 days | middle ground; covers the typical "I'll sign up later" gap |

**My recommendation: C.** Webinar decisions are usually made within a week,
and it avoids a long-lived tracking cookie. But this is your call — it is a
privacy decision, not a technical one.

---

**Nothing here is implemented. Tell me which build option you want (full, or
the half-day version), and your answer on the credit window, and I will build
it one step at a time with tests at each stage.**

---

# 9 · Crew vs public sharers — per-person attribution

*Added after your requirement: when someone shares from the post-registration
screen, check whether that email is CREW; if so, credit the referral to that
person by name and link it to their Master Sheet record.*

## 9.1 · Confirming I understood you correctly

What I understood you to be asking for:

1. Someone registers, then shares from the success screen
2. The system checks **their email** against the crew list
3. **If crew** → their referrals are attributed to them **by name** in
   analytics, with their own section
4. That section **links to that person's Master Sheet record**
5. **If not crew** → tracked as an ordinary attendee referral

In other words: crew sharing stops being anonymous. Instead of *"12
registrations came from attendee shares"* you get *"Kartik Dahiya
(CRW-A-0010) brought 12 registrations"* — and you can click through to
everything else known about that person.

**If that is not what you meant, stop me here** — the rest of this section
assumes it.

## 9.2 · It connects cleanly — verified, not assumed

I checked every join this needs against live data before designing it.

| Question | Answer |
|---|---|
| Does a crew lookup by email already exist? | ✅ `webinar_app/crew_comp.py` — `crew_free_access(email)` |
| Does it already run during registration? | ✅ Yes, to grant free seats (`views.py:581`) |
| What does it return? | `crew_id`, `name`, `employment_type` |
| How does Master Sheet key a person? | **lowercase email** — the same key |
| Is crew data clean enough to attribute by name? | ✅ **72 active crew, 72 have a crew_id, 72 have an email, 0 duplicate emails** |
| Have crew already registered for events? | ✅ 19 of 65 unique registrant emails are crew |

Sample of the live join, run on the server:

```
pruthvirajytube@gmail.com        -> CRW-A-0003  Pruthavirajsingh Rajput
kartikdahiya.ties@gmail.com      -> CRW-A-0010  Kartik Dahiya
aditishukla.ties@gmail.com       -> CRW-A-0015  Aditi Shukla
```

**Everything you asked for is joinable today.** No new identity system, no
manual mapping.

## 9.3 · One correction to the existing code

`crew_free_access()` returns `crew_id`, `name` and `employment_type` — but
**not the member's row `id`**. The crew_id is a stable public identifier and
is enough to attribute by name, but for a reliable click-through to the
Master Sheet / member record it is better to carry the row id too.

**Change:** add `'id': member.id` to the returned dict, and add `'id'` to the
existing `.only(...)`. Two words, no behaviour change to free-seat comping.

## 9.4 · What gets stored

The `ref_code` minted at registration already identifies the sharer's
registration row. Crew status is then resolved from the email:

| Field | Where | Example |
|---|---|---|
| `ref_code` | `registrations` | `a7f3k2m9` |
| `sharer_kind` | `share_events` | `crew` or `public` |
| `sharer_crew_id` | `share_events` | `CRW-A-0010` (blank if public) |
| `sharer_member_id` | `share_events` | `42` (blank if public) |

**Crew status is resolved server-side, never trusted from the browser** — the
same rule the free-seat check already follows. The browser sends an email; it
does not get to declare itself crew.

**Important:** crew status is stamped **at share time**, not looked up later.
If someone leaves the team in November, their October referrals still show as
crew referrals — which is correct, because that is what was true when they
shared.

## 9.5 · What the analytics screen shows

### Section A — Crew referrals *(the new thing you asked for)*

| Crew member | Crew ID | Shares | Registrations brought | |
|---|---|---|---|---|
| Kartik Dahiya | CRW-A-0010 | 8 | **5** | → Master Sheet |
| Aditi Shukla | CRW-A-0015 | 6 | **3** | → Master Sheet |
| Pruthavirajsingh Rajput | CRW-A-0003 | 4 | **1** | → Master Sheet |
| **Crew total** | | **18** | **9** | |

Each name links to that person's record — Master Sheet by email, or the
member profile by id.

### Section B — Public attendee referrals

| | |
|---|---|
| People who shared | 23 |
| Shares started | 29 |
| Registrations brought | 7 |

Kept **separate on purpose**: crew sharing is team advocacy you can recognise
and reward; public sharing is organic reach. Averaging them into one number
would hide both.

## 9.6 · Edge cases — crew-specific

| Edge case | Decision |
|---|---|
| Crew member's email in registration differs from their HR email | The lookup is on the registration email. If they register with a personal address not on their HR record, they count as **public**. Worth a note in the UI: *"matched by email"* |
| Crew member leaves after sharing | Referrals stay attributed to them, stamped at share time (§9.4). Historical truth, not current status |
| Crew member is SUSPENDED/EXPIRED | `crew_free_access` only matches `ACTIVE`, so they count as public. **This matches the free-seat rule already in force** — one definition of "current crew", not two |
| Two crew rows share an email | Cannot happen today (**0 duplicates measured**), and the lookup already picks the ACTIVE one, ordered `-id` |
| Crew member has no `crew_id` | Cannot happen today (72/72 have one). Fallback: attribute by member id, show the name |
| Crew shares but nobody registers | Shows in "Shares" with 0 registrations — visible effort, honest result |
| Crew refers another crew member | Counts normally. Worth flagging in the UI so internal cross-registration is not mistaken for outreach |
| Someone forges a crew_id in the URL | Impossible to exploit: crew status is resolved **server-side from the email**, never read from the link |
| A crew member registers for 3 events | One `ref_code` per registration, so per-event totals stay separate; the crew panel can also roll them up |

## 9.7 · What this adds to the build

On top of §7's plan:

| # | Step | Effort |
|---|---|---|
| 1b | Add `id` to `crew_free_access()` return | 5 min |
| 5b | Resolve + store `sharer_kind` / `sharer_crew_id` / `sharer_member_id` on share | 45 min |
| 6b | Crew referrals section + Master Sheet links | 2 h |

**About 3 hours on top of the main plan.** It cannot be done in the
half-day version, because it needs the `share_events` table (step 5) which
that version skips.

**Revised recommendation:** if crew attribution matters to you — and it
sounds like it does — build the **full version**, not the half-day one. Total
about two days.

## 9.8 · Question back to you

**Should crew referrals be visible to the crew themselves?**

The design above puts crew referral counts in the **admin analytics** only.
A different option is to show a crew member their own number when they log
into the portal — *"you've brought 5 registrations this month"* — which turns
it into gentle recognition rather than only management reporting.

| Option | Who sees it |
|---|---|
| **A** — admin only *(as designed)* | HR / Advisory |
| **B** — admin + the crew member sees their own | adds a line to their portal |
| **C** — B plus a visible leaderboard | everyone sees everyone's |

**C is the one to think carefully about.** Leaderboards drive sharing, but
they also turn outreach into a competition, and someone in a non-outreach
role will always be at the bottom of a list they never opted into. **A or B**
would be my recommendation, with **B** if you want the recognition effect.

---

# 10 · Non-crew sharers — their own analytics section

*You clarified: the section in §9 covers crew, and this is the **not-crew**
case — outside attendees who share. They get their own section in the
analytics, connected to their registration record the same way.*

## 10.1 · Why this deserves a separate section, not a footnote

§9 reports crew referrals **by name** because crew are known people with a
Crew ID and an HR record. My first draft reported everyone else as a single
lump — *"23 people shared, 7 registrations"* — which loses the most
commercially interesting fact in the whole feature: **which outside person is
bringing you an audience.**

Checking the live data, that lump is hiding a lot:

| | Count |
|---|---|
| Unique registrants | 65 |
| Crew | 19 |
| **Non-crew (outside people)** | **46** |
| Non-crew who registered more than once (repeat attendees) | 4 |
| **Non-crew who have paid** | **35** |
| Non-crew with an organisation recorded | 43 of 46 |
| Non-crew with a country recorded | 43 of 46 |

**46 outside people, 43 of them with an organisation on file.** That is a
real audience, and a non-crew person who brings five registrations is worth
knowing about by name — they are an advocate, a potential partner, or someone
worth inviting to speak.

## 10.2 · What the non-crew section shows

### Section B — Attendee (non-crew) referrals

| Person | Organisation | Shares | Brought | Their history | |
|---|---|---|---|---|---|
| Ahalya M | Jinvara | 6 | **4** | 2 regs · 2 paid | → Master Sheet |
| Sumantra Choudhury | Tezpur University | 3 | **2** | 2 regs · 1 paid | → Master Sheet |
| Yellanki Jyothirmai | St Xavier's University | 2 | **1** | 2 regs · 1 paid | → Master Sheet |
| **Non-crew total** | | **29** | **7** | | |

Each row links to that person's **Master Sheet** record — the same
click-through as the crew section, and it works identically because the
Master Sheet already groups **everyone** by lowercase email, not just crew.

### Why organisation is on this table

It is the one column that turns a name into a decision. *"Someone brought 4
registrations"* is a statistic; *"someone at Tezpur University brought 4
registrations"* tells you where your audience actually is, and whether an
institutional relationship is worth pursuing.

43 of 46 non-crew registrants already have it recorded, so the column will
be populated, not mostly empty.

## 10.3 · The two sections side by side

| | §9 · Crew | §10 · Non-crew |
|---|---|---|
| Who | 19 people, current TIES crew | 46 people, outside attendees |
| Identified by | Crew ID + name | Name + organisation |
| Resolved from | `crew_free_access(email)` → HR record | the registration row itself |
| Links to | Master Sheet **and** member profile | Master Sheet |
| What it means | team advocacy — recognise it | organic reach — cultivate it |
| Extra data available | department, role, employment type | organisation, country, city, paid history |

**They are deliberately not merged.** A crew member sharing is doing their
job; an outside attendee sharing is unpaid advocacy. One number covering both
would let strong crew performance hide weak organic reach, or the reverse.

## 10.4 · Perfect-registration analytics *(the "perfect registration" point)*

You asked that this also feed the registration analytics properly. The
non-crew section is where the funnel actually closes, so it carries the
quality measures too:

| Measure | Meaning | From |
|---|---|---|
| Referred registrations | signed up through someone's link | `utm_content` |
| **Referred and paid** | the referral produced revenue | `payment_status` |
| **Referred and attended** | they actually turned up | `attended` |
| Referral → paid rate | quality of referred traffic vs other sources | both |

This matters because **a referral that never pays or never attends is not a
win**, and today the funnel cannot tell the difference.

**Payment data is solid** — 35 of 46 non-crew have paid, so "referred and
paid" can be a headline number immediately.

**Attendance data is not, and this is a finding in its own right.** Checking
every event:

```
Water, War and Words: Pakistan's Indus Hydro...   69 regs   attended = 0
A Japanese Perspective for India ...               3 regs   attended = 0
The Bharat Age: UPSC Strategy Meetup               1 reg    attended = 0
Test                                               1 reg    attended = 1
```

The **only** row ever marked attended is one literally titled "Test". A
69-person webinar records zero attendance. The `attended` column exists and
is wired, but **nobody is marking it** — so attendance is not being captured
for any real event.

**Recommendation:** report *referred registrations* and *referred + paid* as
the two headline numbers. **Do not** show *attended* until it is actually
being recorded — every referral would look like a failure, and the number
would be wrong rather than merely missing.

**Separate from this feature:** the attendance gap is worth fixing on its own.
It affects certificates (who earned one), the funnel (did anyone turn up), and
any future no-show follow-up. Worth raising as its own task.

## 10.5 · Edge cases — non-crew specific

| Edge case | Decision |
|---|---|
| A sharer has no organisation recorded (3 of 46) | show "—", never blank the row |
| Same person, two email addresses | they appear as two people. Master Sheet has the same limitation today; the audit already lists this as known |
| A test row (`test@example.com` is in the live data) | filter obvious test addresses out of the leaderboard, keep them in raw exports |
| A non-crew person later joins as crew | future shares attribute as crew; past ones stay non-crew (stamped at share time, §9.4) |
| Someone shares but never pays for their own seat | still counted — they brought someone. Their own payment status is separate |
| A person brings 20 registrations | genuinely valuable; flag them for outreach rather than hiding them behind a "top 5" cut-off |
| Refunded referral | count the registration, but exclude it from "referred and paid" so revenue is not overstated |
| Privacy | this section shows people who registered **to TIES staff only** — the same data already on the Master Sheet, no new exposure and no new consent question |

## 10.6 · What this adds to the build

| # | Step | Effort |
|---|---|---|
| 6c | Non-crew referral table + Master Sheet links | 1.5 h |
| 6d | Paid / attended columns on both sections | 1 h |

**About 2.5 hours** on top of §9.7. It reuses the same `share_events` query
and the same Master Sheet link — only the grouping and two extra columns are
new.

Revised total for the full build: **roughly two and a half days**.

## 10.7 · Still open — the questions I need answered before building

1. **Referral credit window** (§8): session-only, 7-day cookie, or 30-day?
   *My recommendation: 7-day.*
2. **Should crew see their own count?** (§9.8): admin-only, self-visible, or
   leaderboard? *My recommendation: admin-only or self-visible; a public
   leaderboard makes outreach a competition someone in a non-outreach role
   never opted into.*
3. **Build scope:** full (~2.5 days, both sections + tracking) or the
   half-day version first (sharing works, referrals tracked through existing
   UTM reports, no per-person sections)?

**Nothing is implemented. Answer those three and I will build it step by
step, testing each stage before moving to the next.**
