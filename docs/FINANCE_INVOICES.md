# Invoices and payment details

**For: the founder. What is being added, what is not changing, and why.**

---

## What you asked for

When a purchase is paid, record where the invoice lives and how the money
actually left: if it went by UPI, who paid; if by card, who paid and which card.
All of it editable afterwards, because these details are usually known later
than the payment itself.

## What already exists

The purchase record already has three fields: an invoice link, an invoice
number, and the date paid. They are filled in when Finance marks something paid.

Nothing about them changes. The new fields sit alongside.

## What is being added

**Where the invoice lives.** There is now an **Upload to Drive** button: pick
the file, and it goes into the organisation's Google Drive and fills the link in
for you. Pasting a link by hand still works exactly as it did.

The files land in the Drive of **hello@tiesverse.com** — the account the server
already uses for Calendar and Sheets, so there is no new login to manage — in a
folder called **Tiesverse Finance Invoices**, created the first time somebody
uploads.

A short label sits beside the link, because a column of Drive URLs tells you
nothing about which is which.

**Viewing an invoice.** Uploaded files are **never shared publicly**. The panel
shows one by having the server fetch it with the organisation's own credentials
and pass it to a signed-in person who already has finance access. An invoice
carries account numbers and addresses, and a public "anyone with the link" URL
is public to anybody who ever sees it.

The server's access to that Drive is limited to files this panel itself created.
Everything else in hello@tiesverse.com's Drive is out of reach of this code.

**Replacing one.** Uploading again points the record at the new file and leaves
the old one in Drive, on purpose: a finance record should not quietly lose the
document it was justified by.

**How it was paid.** A choice: UPI, card, bank transfer, cash, or other. Blank
until somebody says, because a payment recorded quickly should not be blocked on
a detail nobody has yet.

**Who paid.** A free-text name. Often it is not the person who raised the
request — somebody else's card, somebody else's phone — and that is exactly what
needs recording.

**Card details, when it was a card.** The card's last four digits and its label,
for example "HDFC corporate". Four digits is enough to tell two cards apart on a
statement.

**UPI details, when it was UPI.** The UPI id the money left from, and the
transaction reference from the app.

## What is deliberately NOT stored

**A full card number, expiry, or CVV.** Never. Storing those brings obligations
this system is not built to meet, and the last four digits answer the question
that actually gets asked, which is "which card was this on". The field is
limited to four characters so a full number cannot be entered by mistake.

## Editable afterwards

Every one of these can be changed later, from the same place, without
re-marking anything paid. Details arrive after the fact and the record has to
be correctable. Every edit is written to the finance audit log — who changed
what and when — so correctable does not mean untraceable.

## What is not touched

- No existing field is removed, renamed or cleared.
- No existing row changes: the new columns are blank on everything already
  recorded, and blank means "not stated", not "none".
- Approval, rejection, and the money calculations are untouched.
- Who may see finance data is unchanged.

## The steps

1. ~~**Six new columns** on the purchase record, all optional.~~ Done.
2. ~~**A migration** that adds them, changing nothing existing.~~ Done.
3. ~~**Save them** where payment is recorded, and a way to edit them
   afterwards.~~ Done.
4. ~~**The panel**: the fields on the paid form, with card and UPI boxes
   appearing only when that method is chosen, and an Edit option on a paid
   row.~~ Done.
5. ~~**An audit entry** on every edit.~~ Done.
6. ~~**Upload to Drive** from the panel, with the file kept private and shown
   back through the server.~~ Done.

All of it is live.

## Checks before it is used

- An existing paid request still reads correctly, with the new fields blank.
- Marking something paid without any of the new details still works.
- A full card number is refused.
- An edit is recorded in the audit log with the old and new values.
- Somebody without finance access still cannot reach any of it.
- An uploaded file is private in Drive, and opens for someone who may see it.
- A file that is not a PDF or an image is refused.

All were checked against the live server on 12 September 2026, including a real
upload to the real Drive, which was deleted afterwards.
