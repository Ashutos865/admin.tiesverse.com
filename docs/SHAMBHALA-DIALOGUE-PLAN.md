# The Śambhala Dialogue — build plan

*A second summit site, built the way IWT Dialogue was, with its own identity,
agenda and registrations. **Nothing is built yet — this is the plan for you to
approve or change.***

---

## 1 · What I studied before planning

I read the whole IWT project rather than assume it could simply be copied.
It is a complete platform, not a brochure:

| Piece | What exists |
|---|---|
| **Pages** | 18 — Home, About, Agenda, Speakers, Partners, Register, Success, Verify, StatusCheck, Media, Blog + BlogPost, Notice, Contact, LogoStory, CodeOfConduct, Privacy, Terms, admin |
| **Registration** | Multi-step wizard, 7 categories, per-category fields, file uploads, review step |
| **Identity** | Email OTP verification, QR pass card, status lookup by ID |
| **Server** | Node/Express — registrations, verify, blog, content, downloads, admin |
| **Storage** | TiesVerse Data API, with local JSON fallback if it is unreachable |
| **Email** | `mailService` for OTP, confirmations, status changes |
| **Admin** | Agenda, speakers, partners, blog and registrations, all editable live |
| **Deploy** | `/opt/iwtdialogue`, node on :4600, nginx + certbot, own systemd service |
| **Docs** | `DEPLOY.md` written for someone with no history on the project |

**The important find:** content is centralised. `client/src/content/summit.js`
(314 lines) is the single source for public copy, and the agenda already lives
in the admin panel rather than in code — a previous build had two copies and
the code one silently won. That mistake is already fixed, and the new site
should inherit the fix, not the old shape.

### The colour system is not casual

IWT's palette is documented with measured contrast ratios — brand teal
`#159B98` is used decoratively because it measures 3.40:1, and buttons use
`#117E7B` at 4.89:1 so white text is legible. Śambhala should be **simple and
vibrant** as you asked, but held to the same standard: every colour that
carries text must clear 4.5:1.

---

## 2 · The one decision I need from you first

**You said the date is the same. IWT is 19 September 2026 at Bharat Mandapam.**

Two summits on one day is possible, but it changes the plan, so I have not
guessed:

| Option | Meaning | Consequence |
|---|---|---|
| **A — Same day, same venue** | Śambhala runs alongside IWT | Both sites must cross-link; one person may register for both; the shared audience needs care so invitations do not clash |
| **B — Same day, different venue** | Two parallel events | Independent sites, but mail sends must not double-hit the same contacts on the same morning |
| **C — I misread; different date** | Śambhala has its own date | Simplest — fully independent |

**Everything below assumes the sites are independent** (true in all three
cases). Where the answer matters, it is flagged.

---

## 3 · Architecture — reuse the machine, not the content

### 3.1 · What gets copied, what gets rewritten

| Layer | Decision |
|---|---|
| Server (Express, routes, services, repositories) | **Copy as-is** — proven code, only config differs |
| Registration wizard, OTP, QR pass, status check | **Copy as-is** — these are event-agnostic |
| `summit.js` content file | **Rewrite entirely** — this is where Śambhala lives |
| Tailwind theme | **New palette** — the whole visual difference sits here |
| Pages | **Copy the shells, replace the copy**; three pages change structure (§4) |
| Logo / LogoStory | **Omit for now** — you are providing the logo later (§7) |
| Backgrounds / imagery | **Placeholders with honest empty states** until you send assets |

### 3.2 · Keeping the two summits genuinely separate

This is the part I would get wrong if I rushed it, and it is the same class of
bug we just fixed on the webinar mailer — two things sharing a channel that
should not.

| Thing | IWT | Śambhala | Why it matters |
|---|---|---|---|
| Registration ID prefix | `IWT26-DEL-00001` | **`SD26-…`** | A shared prefix would collide and make status lookup ambiguous |
| Data API store | its own | **its own store id** | Registrations must never mix |
| systemd service | `iwtdialogue.service` | **`shambhala.service`** | Restarting one must not stop the other |
| Port | 4600 | **4610** | |
| Path | `/opt/iwtdialogue` | **`/opt/shambhala`** | |
| Domain | iwtdialogue.tiesverse.com | **shambhala.tiesverse.com** *(confirm)* | |
| Admin password | its own | **its own** | |
| QR secret | its own | **its own** | A shared secret would let one event's pass validate at the other |
| Mail template keys | `iwt_*` | **`shambhala_*`** | Same lesson as the webinar fix: shared keys merge two audiences |

---

## 4 · The pages, and what goes on each

Your concept note is rich enough that the structure should follow it rather
than mirror IWT's. Mapping your text to pages:

| # | Page | Content | Source |
|---|---|---|---|
| 1 | **Home** | Sandhikāl framing, the name, date/venue, the 7 pillars as a grid, register CTA, countdown | Your opening + pillar titles |
| 2 | **Why Śambhala** | The philosophical core — the geopolitical archetype of *Dharma*, Lord Kalki, the Kālacakra, the baseline of harmony | Your "Philosophical & Theological Core" — this is the page IWT does not have, and it is the heart of this one |
| 3 | **The Saptāṅga Framework** | Chanakya's Arthaśāstra, the state as an organic whole, and how it becomes the 7-pillar architecture | Your "Saptang Framework" section |
| 4 | **The Seven Pillars** | One section per pillar: title, core themes, the full paragraph | Your pillars 1–7 verbatim |
| 5 | **Agenda** | Admin-driven, empty until you enter it | Same pattern as IWT — one source of truth |
| 6 | **Speakers** | Empty with an honest "to be announced" | Never invent names |
| 7 | **Partners** | Empty until real | Same |
| 8 | **Register** | Wizard, categories tuned for this audience (§5) | |
| 9 | Success / Verify / StatusCheck | Copied, re-branded | |
| 10 | **Media** | Press kit, share card, logo pack (once supplied) | |
| 11 | Blog | Optional — can be disabled at launch | |
| 12 | Contact, Privacy, Terms, Code of Conduct | Copied, re-worded for this event | |
| — | ~~LogoStory~~ | **Omitted** — no logo page, per your instruction |

**Pillars: one page or seven?** My recommendation is **one page with seven
deep sections** plus anchor links, not seven separate pages. Each pillar is
one substantial paragraph — seven thin pages would feel empty and split the
SEO weight seven ways. Anchors (`/pillars#cognitive-sovereignty`) still give
you shareable per-pillar links.

---

## 5 · Registration — what changes

IWT's seven categories are Diplomat, Policy & Government, Academic, Student,
Media, Industry, Invited. For Śambhala I would propose:

| Category | Prefix | Note |
|---|---|---|
| Diplomat / Strategic Community | `DIP` | |
| Policy & Government | `POL` | |
| Academic / Researcher | `ACA` | |
| Armed Forces / Veteran | `DEF` | **new** — pillars 6 and 7 are defence and maritime |
| Technology & Industry | `TEC` | **new** — pillars 1, 4 and 5 are tech-heavy |
| Student | `STU` | |
| Media | `MED` | |
| Other (Invited) | `INV` | |

Two additions, because half your pillars are defence and deep-tech and those
audiences do not fit "Industry / Corporate" cleanly. **Tell me if you would
rather keep IWT's seven exactly.**

---

## 6 · Colour — simple and vibrant, as asked

IWT is teal-on-ink, drawn from the Indus. Śambhala needs its own identity that
cannot be mistaken for it. Three directions, all of which I would build to the
same contrast standard:

| Direction | Palette | Reasoning |
|---|---|---|
| **A — Saffron & deep indigo** *(my recommendation)* | warm saffron accent, indigo-black ink, bone-white ground | Reads as Bharatiya without being literal; maximum distance from IWT's teal; saffron is vibrant and already in the Tiesverse family |
| **B — Kālacakra gold & obsidian** | antique gold on near-black, ivory text | Ceremonial and distinct; heavier, and dark-first sites need care in print/email |
| **C — Himalayan blue & copper** | glacial blue, copper accent | Nods to Śambhala's Himalayan setting; closest to IWT's blue-teal, so weakest separation |

**Whichever you choose, the rule stands:** any colour carrying text clears
4.5:1, and I will publish the measured ratios in the theme file as IWT does.

---

## 7 · Assets — what I need from you, and what I will do meanwhile

| Asset | Status | Placeholder until then |
|---|---|---|
| **Logo** | You will supply | Wordmark set in type, single swap point — no logo page |
| **Background images** | You will supply | Flat colour + a geometric mandala/chakra motif drawn in SVG (no stock photos, no AI images presented as real) |
| **Speaker portraits** | Later | Honest "to be announced" |
| **Share card (og:image)** | Needs the logo | Typographic card generated from the palette |
| **Partner logos** | Later | Section hidden until there is one |

**I will not invent visuals that imply something real** — no fake partner
logos, no invented speaker photos. IWT's own content file records that a
previous build shipped twelve fictional sessions and seven unfounded partner
names; that is precisely what to avoid repeating.

---

## 8 · SEO — its own, not IWT's

| Element | Value |
|---|---|
| Title | *The Śambhala Dialogue — Indic Statecraft for a Multipolar Order* |
| Description | One sentence naming Sandhikāl, the Saptāṅga framework and the date |
| `og:image` | Own share card, absolute URL |
| Canonical | Own domain |
| Structured data | `Event` schema — name, date, location, organiser |
| Sitemap + robots | Own, listing the real pages only |
| **Diacritics** | Title uses *Śambhala*; keywords and URLs use `shambhala` so search and typing both work |

**One SEO risk worth naming:** "Shambhala" is a heavily contested search term
(Buddhist institutions, a US music festival, Tibetan organisations). Ranking on
the bare word is unrealistic. The winnable terms are
*"Shambhala Dialogue"*, *"Saptanga statecraft"*, *"Indic statecraft summit"*,
*"cognitive sovereignty India"* — long-tail and genuinely ours. I would build
the page titles around those rather than the single word.

---

## 9 · Edge cases I would handle from the start

Drawn from what has actually gone wrong on these systems:

| Case | Handling |
|---|---|
| Diacritics (Ś, ā, ṅ) in IDs, filenames, slugs | ASCII everywhere machine-readable; diacritics only in display text. *This is the same apostrophe-in-a-slug bug we hit twice this week* |
| Two events, one person | Separate stores, separate IDs; the same email may register for both |
| A pass from one event scanned at the other | Different QR secrets, so it fails cleanly |
| Mail to a shared contact list | Event-scoped template keys, so one summit's send never suppresses the other's |
| Data API unreachable | JSON fallback, already built |
| Someone registers twice | Existing duplicate handling reused |
| Long Sanskrit terms on a phone | Tested at 390px — IWT's own hero needed this |
| Screen readers | Sanskrit terms get `lang` attributes and a plain-English gloss on first use |
| Empty agenda/speakers at launch | Honest empty states, never placeholders that look like data |

---

## 10 · Build order

| # | Step | Output | Effort |
|---|---|---|---|
| 1 | Scaffold from IWT, strip content, rename everything (§3.2) | Site runs locally, IWT untouched | half day |
| 2 | Theme + tokens with measured contrast | The visual identity | half day |
| 3 | `shambhala.js` content from your note | All copy in one file | half day |
| 4 | Home, Why Śambhala, Saptāṅga, Pillars | The substance | 1 day |
| 5 | Registration categories + email templates | Working sign-up | half day |
| 6 | SEO, share card, sitemap, structured data | Findable | 3 hours |
| 7 | Deploy: `/opt/shambhala`, :4610, nginx, certbot, service | Live | 3 hours |
| 8 | Edge-case tests + responsive pass at 390/844/1440 | Verified | half day |
| 9 | Logo + backgrounds swapped in when you send them | Final | 2 hours |

**About 4 days**, with a viewable site after step 4.

---

## 11 · What I need before starting

1. **The date question (§2)** — same day as IWT, or different?
2. **Domain** — `shambhala.tiesverse.com`? *(shambhaladialogue.tiesverse.com is
   also free of confusion but longer)*
3. **Colour direction (§6)** — A, B or C?
4. **Registration categories (§5)** — my eight, or IWT's seven?
5. **Venue** — Bharat Mandapam, or elsewhere?
6. **Is registration paid or free?** IWT's flow supports both; it changes the
   wizard.

Answer those and I will start at step 1 and show you the site after step 4,
before writing any of the registration or deploy work.

---

*Nothing has been built. IWT is untouched.*
