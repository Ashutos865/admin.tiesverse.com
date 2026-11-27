# Certificate automation, and an intern's lifecycle

**For: the founder. What is being built, what already works, and what happens
when something goes wrong.**

---

## The problem being solved

Four automated documents already exist or are wanted, and each one picks its
design a different way:

| Document | How its template is chosen today |
|---|---|
| Internship certificate | A server environment variable. Changing it needs a developer and a deploy. |
| Offer letter | Nothing. It is built in the browser and refused by the server for having no verifiable ID. |
| Letter of Recommendation | Nothing. |
| Webinar certificate | Chosen per event, in the webinar portal. This one already works. |

So two of the four cannot be changed without a deploy, one does not work at
all, and there is nowhere to see the set of them together.

---

## What is being built

### 1. A registry of every automated certificate

One table of **slots**. A slot is one automated document, and it says which
template that document uses.

```
slot key             label                      template            state
─────────────────────────────────────────────────────────────────────────
hr.offer_letter      Offer Letter               Letter of Appoint…  ready
hr.internship_cert   Internship Certificate     TECH completion     ready
hr.lor_male          Letter of Recommendation   FOR HIM             ready
hr.lor_female        Letter of Recommendation   FOR SHE             ready
webinar.default      Webinar Certificate        Webinar Certificate ready
```

**Super Admin only.** Nobody else in the panel can change these — not HR, not
a team lead, not an admin. It decides what document reaches a person's
permanent professional record, so it sits with the fewest possible hands.

**It is built to grow.** A future automation registers a slot key and appears
on this page by itself. No new screen, and no deploy to change its template.

### 2. A render check on every slot

A **Check** button that runs the same preflight the real send runs, and says
plainly what would happen:

```
✓ renders name, department, date · carries a verifiable ID
✗ r_name would print blank
✗ this template has no ID field — it cannot be sent
```

A template that fails this cannot be saved as live. A blank or unverifiable
certificate never reaches a person.

### 3. The offer letter, sent on verification

When HR verifies someone's uploaded documents, the offer letter generates from
its slot, is checked, emailed, recorded so the QR and `/verify` page work, and
stamped on the member's record. Once only: a second verification never sends a
second letter.

The remark HR types is an **internal audit note**. The candidate never sees it.

### 4. The end of a term

The lead is asked seven days before, and again the evening before. Then:

| Decision | What happens |
|---|---|
| **Extend** | New end date. **No certificate.** An "internship extended" email, which did not exist before. |
| **Convert to member** | Internship term cleared, role changed, Crew ID and record kept. **No completion certificate by default** — they are staying, not finishing — with a checkbox for the case where one is deserved. |
| **End / release** | Access ends. Completion certificate issues. Then: **"Does this person need an LOR?" Yes / No.** No means none is sent. |

### 5. Gender, for the two LOR designs

There are two designs, FOR HIM and FOR SHE, so the system has to know which.

- A gender field is added to the **signup form** and the **career application**.
- It is **never guessed from somebody's name.** Indian names are frequently
  ambiguous, and a wrong guess prints the wrong document into somebody's
  professional record permanently.
- For the ~80 people already in the system with nothing recorded, the release
  screen **asks once and saves the answer**, so it is never asked again.
- It is confirmed at account creation, so a missing value is caught early
  rather than at the moment a certificate is due.

---

## The escalation chain

Seven days before a term ends, the lead is asked. The evening before, a final
warning naming every choice. After that, if nobody has decided:

```
lead  →  HR  →  founders        (repeating every 3 days)
```

HR is a new step in the middle; today it goes straight from lead to founders.

---

## Fallbacks — what happens when something fails

| If | Then |
|---|---|
| A slot has no template set | The automation refuses and tells HR which slot is empty. Nothing half-sent. |
| A template would render a blank field | Refused by preflight. Nobody receives an incomplete certificate. |
| A template has no ID field | Refused. Every document must be verifiable. |
| The certificate generates but the email is refused | Reported as a failure. The document is not recorded as issued. |
| Recording for `/verify` fails | The send still counts. The nightly reconcile backfills it. |
| The offer letter fails on verification | **The verification still succeeds.** HR is warned separately. A failed letter never blocks somebody's account. |
| Gender is missing at release | HR is asked once, and the answer is saved. |
| A term ends and nobody decides for a full grace day | Access ends and the completion certificate issues, as today. It will not act if the warning email never arrived, or if the certificate would be blank — it warns HR instead. **No LOR is ever sent this way,** because nobody chose. |
| The old environment variable is still set | Kept as a fallback, so nothing breaks while the registry is filled in. |

---

## What is deliberately NOT changed

- **Webinar certificates keep working exactly as they do** — chosen per event.
  The registry only supplies a default when an event names no template.
- **The LOR is never automatic.** It is a recommendation; it is sent because
  somebody decided to send it.
- **Extending never issues a certificate.**
- No existing record, Crew ID, or issued certificate is altered.

---

## Checks before it is used

- A slot with no template refuses, naming the slot.
- A template with a blank variable refuses, naming the variable.
- A template with no ID field refuses.
- Verifying somebody twice sends one offer letter, not two.
- Extending sends an email and no certificate.
- Converting sends no certificate unless the box is ticked.
- Releasing with LOR "No" sends no LOR.
- A release with no gender on file asks, and remembers the answer.
- A failed offer letter does not fail the verification.
- Somebody who is not a Super Admin cannot open or change the registry.
