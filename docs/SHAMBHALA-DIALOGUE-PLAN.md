# The Śambhala Dialogue — build plan

*IWT Dialogue is cancelled. Śambhala replaces it, on the same platform.
**Nothing is built yet — this is the plan for you to approve or change.***

---

## 1 · The thing that matters most, before any code

**286 real people are registered for IWT. 60 of them are already approved.**

| | |
|---|---|
| Registrations in the live store | **289** (286 unique emails) |
| Already approved | 60 |
| Still "received" | 229 |
| Students | 214 · Academics 38 · Media 10 · Other 9 · Policy 8 · Industry 7 · Diplomats 3 |
| Most recent | **27 August 2026** — people were still signing up days ago |

The site is live and accepting registrations right now.

**So the first question is not technical.** Those 286 people applied for a
dialogue on the Indus Waters Treaty. Three things have to be decided by you,
not by me:

| # | Decision | Options |
|---|---|---|
| **1a** | Do these 286 people get told IWT is cancelled? | Yes, an email — **strongly recommended**; 60 were told they were approved |
| **1b** | Are they invited to Śambhala instead? | Carry them over as invitees / ask them to re-register / neither |
| **1c** | What happens to their data? | Keep (they may attend Śambhala) / archive / delete on request |

**My recommendation:** one honest email to all 286 saying IWT will not take
place and introducing Śambhala on the same date, with a one-click link to
register. Silence is the worst option — 60 people are holding an approval for
an event that will not happen, and some may be planning travel.

**I have not sent anything and will not without your word.**

---

## 2 · What I found in the codebase

I read the IWT project rather than assume. Two findings changed this plan:

### 2.1 · Registration is already what you asked for

You said: simple, no file uploads, no multi-step. **It already is.** The
comment at the top of `Register.jsx` says a previous build was replaced:

> *"This replaced a category picker leading to a seven-branch, multi-step
> wizard that asked for documents and a category-specific essay before anyone
> had been accepted."*

What exists today: **one form, one screen, six fields** — name, designation,
organisation, country, email, phone — plus a category dropdown and in-place
email verification. **Zero file-upload fields** (I checked: `type: 'file'`
appears 0 times in the schemas).

**So there is nothing to simplify.** That work is already done and is worth
keeping exactly as it is.

### 2.2 · The rest of the platform is reusable as-is

| Piece | Reuse |
|---|---|
| Express server, routes, services | as-is |
| Email OTP verification | as-is |
| QR pass + status lookup | as-is |
| Admin panel (agenda, speakers, blog, registrations) | as-is |
| Data API storage + JSON fallback | as-is, new store |
| Content in one file (`summit.js`) | **rewrite** — this is where Śambhala lives |
| Tailwind theme | **new palette** |
| Pages | keep shells, replace copy; add two new pages |

---

## 3 · Replace in place, or stand up fresh?

Since IWT is cancelled, there are two honest routes:

| | **A — Replace in place** *(recommended)* | **B — New site, retire IWT** |
|---|---|---|
| Domain | reuse `iwtdialogue.tiesverse.com`, add `shambhala.tiesverse.com` pointing to it | new domain, IWT left up with a cancellation notice |
| Registrations | one store; IWT's 289 stay readable | separate stores |
| Effort | lower — one service, one deploy | higher |
| Risk | the old URL serves the new event — needs a redirect and a notice | IWT keeps running unattended |
| Best when | Śambhala genuinely replaces IWT | you want IWT's record kept public |

**Recommendation: A.** IWT's domain already has search presence and inbound
links from the 286 registrants' confirmation emails. Redirecting is kinder
than a dead link. `iwtdialogue.tiesverse.com` would serve a short cancellation
notice and link to the new site.

**But the registration IDs must change** — new prefix `SD26-…`, new counter.
Mixing `IWT26-STU-00214` with new sign-ups in one sequence would make the
status page ambiguous.

---

## 4 · Pages

Your concept note is richer than IWT's, so the structure follows it:

| # | Page | Content |
|---|---|---|
| 1 | **Home** | Sandhikāl framing, the name, date/venue, 7 pillars as a grid, register CTA, countdown |
| 2 | **Why Śambhala** | *New page.* The philosophical core — Śambhala as the geopolitical archetype of *Dharma*, Lord Kalki, the Kālacakra, the baseline of harmony |
| 3 | **The Saptāṅga Framework** | *New page.* Chanakya's Arthaśāstra, the state as an organic whole, how it becomes the 7-pillar architecture |
| 4 | **The Seven Pillars** | One page, seven anchored sections — title, core themes, full paragraph |
| 5 | **Agenda** | Admin-driven, empty until you enter it |
| 6 | **Speakers** | Empty, honest "to be announced" |
| 7 | **Partners** | Hidden until there is a real one |
| 8 | **Register** | **Unchanged** — the simple one-screen form |
| 9 | Success / Verify / StatusCheck | Re-branded only |
| 10 | Media, Contact, Privacy, Terms, Code of Conduct | Copy re-worded |
| — | ~~LogoStory~~ | **Removed** — no logo page, per your instruction |

**Seven pillars, one page** — each pillar is a single substantial paragraph;
seven separate pages would read as empty and split the SEO seven ways. Anchors
(`/pillars#cognitive-sovereignty`) still give shareable per-pillar links.

---

## 5 · Registration categories

Current seven: Diplomat, Policy & Government, Academic, Student, Media,
Industry, Other.

Śambhala's pillars are heavily defence, maritime and deep-tech, and those
people do not fit "Industry / Corporate" well. I would add two:

| Category | Prefix |
|---|---|
| Armed Forces / Veteran | `DEF` |
| Technology & Deep-Tech | `TEC` |

**Or keep the seven exactly as they are** — say which. Everything else about
the form stays untouched.

---

## 6 · Colour — simple and vibrant

IWT is teal-on-ink, drawn from the Indus mark. Its palette documents measured
contrast (brand teal is decorative at 3.40:1; buttons use a darker step at
4.89:1 so white text is legible). Whatever we pick is held to that standard.

| Direction | Palette | Reasoning |
|---|---|---|
| **A — Saffron & deep indigo** *(recommended)* | warm saffron accent, indigo-black ink, bone ground | Bharatiya without being literal; furthest from IWT's teal; vibrant and already in the Tiesverse family |
| **B — Kālacakra gold & obsidian** | antique gold on near-black | Ceremonial; heavier, and dark-first needs care in email and print |
| **C — Himalayan blue & copper** | glacial blue, copper accent | Nods to the Himalayan setting; closest to IWT's blue-teal, so weakest separation |

---

## 7 · Assets

| Asset | Status | Until then |
|---|---|---|
| **Logo** | You will send | Wordmark in type, one swap point |
| **Backgrounds** | You will send | Flat colour + a geometric chakra/mandala motif drawn in SVG |
| Speaker portraits | Later | "To be announced" |
| Share card | Needs the logo | Typographic card from the palette |
| Partner logos | Later | Section hidden |

**No invented visuals.** IWT's own content file records that an earlier build
shipped twelve fictional sessions and seven unfounded partner names — exactly
what not to repeat.

---

## 8 · SEO

| Element | Value |
|---|---|
| Title | *The Śambhala Dialogue — Indic Statecraft for a Multipolar Order* |
| Description | One sentence naming Sandhikāl, the Saptāṅga framework, the date |
| Structured data | `Event` schema |
| Diacritics | *Śambhala* in display text; `shambhala` in URLs, keywords, filenames |
| **IWT's existing SEO** | 301 redirect from the old pages, so the ranking is inherited rather than lost |

**One honest limit:** "Shambhala" is contested (Buddhist institutions, a US
music festival, Tibetan organisations). Ranking on the bare word is not
realistic. The winnable terms are *"Shambhala Dialogue"*, *"Saptanga
statecraft"*, *"Indic statecraft summit"*, *"cognitive sovereignty India"* —
long-tail and genuinely ours. Page titles should be built on those.

---

## 9 · Edge cases

Drawn from what has actually gone wrong on these systems:

| Case | Handling |
|---|---|
| Diacritics (Ś, ā, ṅ) in IDs, slugs, filenames | ASCII everywhere machine-readable — *this is the apostrophe-in-a-slug bug that bit us twice this week* |
| Old `IWT26-…` IDs on the status page | Still resolve, and say the event was cancelled |
| Someone opens an old confirmation link | Redirect to the notice, not a 404 |
| Mail to IWT's 286 vs new sign-ups | **Event-scoped template keys** — a shared key is exactly what collapsed a 3,703-person audience to 11 last week |
| Long Sanskrit terms on a phone | Tested at 390px |
| Screen readers | `lang` attributes on Sanskrit terms, plain-English gloss on first use |
| Empty agenda/speakers at launch | Honest empty states, never fake data |
| Data API unreachable | JSON fallback, already built |

---

## 10 · Build order

| # | Step | Effort |
|---|---|---|
| 0 | **Decide §1** — what the 286 are told | *your call, blocks the rest* |
| 1 | Branch the code, strip IWT content, new theme tokens | half day |
| 2 | `shambhala.js` — all copy from your note | half day |
| 3 | Home, Why Śambhala, Saptāṅga, Pillars | 1 day |
| 4 | Registration: new ID prefix, categories, email copy | 3 hours |
| 5 | SEO, share card, redirects from IWT URLs | 3 hours |
| 6 | Deploy + cancellation notice on the old path | 3 hours |
| 7 | Edge cases, responsive at 390/844/1440 | half day |
| 8 | Logo + backgrounds swapped in when you send them | 2 hours |

**About 3 days** — one less than before, because registration needs no rebuild.

---

## 11 · What I need from you

1. **The 286 registrants** — tell them? invite them to Śambhala? *(§1)*
2. **Domain** — reuse `iwtdialogue.tiesverse.com` with a redirect, or a new one?
3. **Colour** — A, B or C? *(§6)*
4. **Categories** — add the two, or keep seven? *(§5)*
5. **Date & venue** — still 19 September 2026 at Bharat Mandapam?
6. **Paid or free?**

Answer 1 and 2 and I can start; the rest can follow while I build.

---

*Nothing has been built. IWT is still live and untouched — including its 289
registrations.*
