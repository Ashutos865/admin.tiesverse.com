# The Ganges Dialogue — SEO strategy and domain research

Researched 28 Aug 2026. Findings from live domain registries, search results, and
crawler tests against our own existing sites.

> **Note on the brief:** the pasted content for The Ganges Dialogue did not come
> through — only the name arrived. Everything below is the strategy, keyword
> research, domain findings and technical plan, all of which stand on their own.
> The one section I cannot write without the paste is the page-by-page copy
> review (exact H1s, meta descriptions, word counts). Send the concept note and
> that gets added.

## Headline findings

1. **Every sensible domain is available.** Verified against the live RDAP
   registry, not a reseller's search box. `gangesdialogue.com` is free.
2. **Nobody owns the phrase "Ganges Dialogue."** Zero events, zero organisations,
   zero competing brands. The term is unclaimed.
3. **The timing is unusually good.** The 1996 Ganges Water Sharing Treaty
   **expires December 2026** — about four months away. Search interest for this
   topic will rise sharply between now and then and peak at expiry.
4. **A warning from our own data:** the IWT Dialogue site is technically correct
   in every respect and still does not appear in search results. Technical SEO is
   necessary but nowhere near sufficient. The section "Why IWT is invisible"
   explains what is actually missing, because Ganges will hit the same wall.

## 1. Domain availability (verified via RDAP)

All confirmed **available** on 28 Aug 2026:

| Domain | Status | Recommendation |
|---|---|---|
| **gangesdialogue.com** | available | **First choice** |
| thegangesdialogue.com | available | Buy as a redirect |
| gangesdialogue.org | available | **Buy — .org suits a foundation** |
| gangesdialogue.in | available | **Buy — India signal** |
| gangadialogue.com | available | Buy as a redirect (Indian spelling) |
| gangadialogue.org / .in | available | Optional |
| gangesdialogue.net / .co / .info | available | Skip |
| gangesdialogue2026.com | available | **Skip — see below** |
| gangatreaty.com | available | Tempting, but see the caution below |

### Recommendation

Register **gangesdialogue.com** as the primary, plus **.org** and **.in**
defensively, and **gangadialogue.com** to capture the Indian spelling. Point all
of them at the .com with 301 redirects. Roughly $40-60/year in total.

**Do not put the year in the domain.** `gangesdialogue2026.com` means the domain
is dead weight in 2027 and every link earned is stranded. Put the year in the
page title instead, where it can be edited.

**Caution on `gangatreaty.com`:** an unaffiliated organisation owning what looks
like an official treaty domain can read as impersonating a government process.
The subject is a live India-Bangladesh diplomatic negotiation. Stay clearly
branded as a convener: "The Ganges Dialogue, convened by Tiesverse Foundation."

### Ganges or Ganga?

**Use "Ganges" in the domain and title, and "Ganga" throughout the body text.**
International press, treaty documents and academia say Ganges; Indian press and
domestic audiences say Ganga. Both are searched. The name is Ganges, the writing
naturally uses both, and gangadialogue.com redirects in. No keyword is lost.

## 2. The keyword landscape

Who currently ranks for this subject:

| Competitor | Type | Difficulty |
|---|---|---|
| Outlook India, Business Standard, Down To Earth, Deccan Herald, Tribune | national press | very hard |
| ISAS (NUS Singapore), IMPRI, ORF, Stimson | think tanks | hard |
| GKToday, InsightsOnIndia, ShankarIAS, TheIAShub | UPSC exam sites | hard, high volume |
| waterdiplomat.org, eco-business, Think Global Health | specialist | **beatable** |

**Do not chase "Ganga Water Treaty" or "Ganges Water Sharing Treaty."** Those are
owned by national newspapers and UPSC factories with years of authority. We
cannot outrank Outlook India on a news term, and trying wastes the whole effort.

### Where we can actually win

**Tier A — own these outright (near-zero competition):**
- `Ganges Dialogue` / `The Ganges Dialogue` — our brand, uncontested
- `Ganges Dialogue 2026`, `Ganga Dialogue Tiesverse`
- `Ganges Dialogue speakers / agenda / register`

**Tier B — winnable long-tail with genuine analysis (the real opportunity):**
- `Ganges treaty renewal India position`
- `what happens if Ganga treaty is not renewed`
- `Farakka barrage water sharing explained`
- `Ganga treaty guarantee clause Bangladesh`
- `Ganges treaty 2026 expiry what next`
- `Ganga treaty vs Indus Waters Treaty comparison` — **our unique angle: we
  convene both dialogues. Nobody else can write this credibly.**

**Tier C — aspirational, only after authority is built:**
- `Ganga Water Treaty renewal`, `Ganges Water Sharing Treaty`

Rule of thumb: **write for Tier B, and Tier C arrives on its own.** Ranking for
twenty specific questions beats failing to rank for one broad term.

## 3. Why the IWT Dialogue site is invisible — and how Ganges avoids it

I tested our own IWT site as Googlebot. The technical work is **correct**:

```
title served      : Indus Waters Treaty Dialogue 2026 | Bharat Mandapam, New Delhi
h1 served         : Blood and Water cannot flow together
text to crawler   : 11,135 characters   <- real prerendered content, not a JS shell
robots.txt        : correct, AI crawlers explicitly welcomed
sitemap.xml       : present, HTTP 200
response time     : 0.25s
```

And yet a search for "Tiesverse Foundation Indus Waters Treaty Dialogue" returns
**nothing from us** — only ORF, Chatham House, the World Bank and Stimson.

**The reason is not technical. It is that nobody links to us.** Google ranks
pages largely on who vouches for them. A new domain with excellent markup and
zero inbound links from respected sites is, to a search engine, an unknown.

**What this means for Ganges:** budget effort as roughly **30% technical, 70%
content and outreach.** The technical checklist below is a few days of work and
then it is done forever. The other 70% is what actually produces rankings.

Concretely, that means: publish genuine analysis nobody else has, get the event
listed by partner institutions and universities, issue a real press release when
speakers are confirmed, and ensure every speaker's own institution links to their
session page. Ten links from think tanks and universities will outperform any
amount of further meta-tag polishing.

## 4. Technical SEO plan

Reuse the IWT stack — it is correct and already proven to serve crawlers properly.

### Must have before launch

- [ ] **Prerendered HTML.** Every public route must serve real text to crawlers,
      as IWT does. A React shell with an empty `<div id="root">` ranks for
      nothing. This is the single most important technical item.
- [ ] **One H1 per page**, containing the target phrase naturally.
- [ ] **Unique title and meta description per page.** Titles under ~60
      characters, descriptions 140-160.
- [ ] **`og:image` as an absolute URL**, 1200x630, **JPEG or PNG — never WebP**
      (WhatsApp will not render WebP; we hit this exact bug on the blog).
- [ ] **`robots.txt` + `sitemap.xml`**, copied from IWT including the explicit
      welcome to AI crawlers (GPTBot, ClaudeBot, PerplexityBot). Increasingly
      these drive real referral traffic.
- [ ] **Canonical tags** on every page, pointing at the .com.
- [ ] **301 redirects** from all secondary domains to the primary.
- [ ] **HTTPS + certbot**, grey-cloud DNS, matching the IWT deployment.

### Structured data (JSON-LD) — high value, often skipped

Add **`Event`** schema to the homepage: name, startDate, location, organizer,
offers. This is what produces the rich event card in Google results and can be
the difference between being seen and being scrolled past.

Add **`Organization`** schema for Tiesverse Foundation, **`FAQPage`** on an FAQ
page (earns expandable answers directly in results), and **`Article`** with
author on every analysis piece.

### Performance

Note the finding in `PERFORMANCE-AUDIT.md`: the VPS has ~89% CPU steal time.
Core Web Vitals are a ranking factor, so **host the Ganges site as static files
behind Cloudflare** rather than as a Node app on the contended box. A static site
sidesteps the CPU problem entirely.

## 5. Content plan — the part that actually decides rankings

### Launch with these pages
Home · About · Agenda · Speakers · Register · Contact · Blog/Analysis ·
Code of Conduct · Privacy · Terms

(Mirrors the IWT structure, which already works.)

### Then publish analysis — one piece a week until the event

Suggested, each targeting a Tier B phrase:

1. **What the 1996 Ganges Treaty actually says** — a plain-English explainer with
   the primary text linked. Evergreen, and the natural link target.
2. **What happens on 12 December 2026 if there is no renewal** — high-interest,
   directly tied to the expiry.
3. **Farakka: why one barrage decides the dispute** — explanatory, with a map.
4. **Bangladesh's guarantee clause: what it asks for** — genuinely current, from
   the 19 August 2026 parliamentary committee reporting.
5. **Indus and Ganges: two treaties, two futures** — **the strongest piece we can
   publish.** We convene both dialogues; no other organisation can write this
   with the same standing. Cross-links to the IWT site, and both sites benefit.
6. **Who decides: the Joint Rivers Commission explained.**
7. **What the treaty ignores: climate and the dry season.**

Each piece: 1,200+ words, a named author with a real bio and photo (the author
system built for the blog already supports this), primary sources hyperlinked in
the text rather than pasted as raw URLs, and internal links to the event pages.

**This is not filler.** Each article is a doorway from a specific question into
the event, and the accumulating body of work is what earns the links that make
Tier C terms reachable later.

### On timing — act now

The treaty expires in December 2026 and press coverage is already building
(Business Standard, 19 Aug 2026: Bangladesh seeking a guarantee clause). New
pages take **weeks to months** to rank. Publishing in November means arriving
after the peak. **Publishing in September means being established when interest
crests.**

## 6. Measurement

Set up on day one, because none of it works retroactively:

- **Google Search Console** — verify the domain, submit the sitemap. This is the
  only way to see real queries and impressions. **Not currently set up for
  tiesverse.com or iwtdialogue, and it should be.**
- **Bing Webmaster Tools** — same, five minutes, feeds ChatGPT search.
- **Analytics.** Note the finding from the mail work: **Google Analytics is not
  installed on tiesverse.com at all.** Install something (GA4 or Plausible) on
  the Ganges site from launch, or we will again be unable to answer "how many
  people came from this."

Review monthly: impressions, average position, which articles earn links.

## 7. Recommended sequence

**This week**
1. Register gangesdialogue.com + .org + .in + gangadialogue.com
2. Point DNS, provision HTTPS
3. Set up Search Console and Bing Webmaster Tools

**Next two weeks**
4. Build the site on the IWT template with prerendering
5. Event + Organization JSON-LD
6. Publish Home/About/Agenda with real content, plus the first two analysis pieces

**Ongoing to December**
7. One analysis piece a week
8. Outreach: partner institutions, speaker affiliations, water-policy publications
9. Press release when speakers are confirmed
10. Cross-link with the IWT site

## What I could not assess

The pasted Ganges Dialogue content did not arrive, so this covers strategy,
keywords, domains and technical setup, but not a review of your actual copy.
Send the concept note or page text and I will add: H1 and title recommendations
per page, meta descriptions written to length, keyword placement in the existing
copy, internal linking, and a readability pass.
