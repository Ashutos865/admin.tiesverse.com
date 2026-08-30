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
