# Handing work from the writer to the editor

**For: the founder. The problem that was actually hit, why it happens, and
what changes.**

---

## The problem

A writer finishes a draft and pastes the link on the content item. Then
nothing happens. The editor is not told, the board does not say a draft has
arrived, and the piece sits looking exactly as it did before.

So the handover happens in a WhatsApp message, or it does not happen at all
and the draft waits until somebody thinks to look.

## What was checked

Signed in on the live server as the real writer of a real item:

| Question | Answer |
|---|---|
| Can the writer open the item? | Yes |
| Can they paste a draft link? | **Yes — this already works** |
| Does the editor get told? | **No. Nothing at all.** |
| Does the board show a draft arrived? | No |
| Is it written in the item's history? | No |

Notifications exist on this board, but they fire **only when somebody is
assigned**. Nothing fires when the work itself is handed over — which is the
moment that actually matters to the next person.

## A second thing found while checking

The writer could also rewrite the brief. Signed in as them, one request
changed the item's **title** and its **release date**, and both were accepted.

The panel decides what to disable from the person's *tier* alone — it never
asks whether this person is on this item, or which parts of it are theirs. The
server then allows any field on any item they are on.

That is not what anybody intends by "the writer submits their draft". A writer
should be able to hand over their work; the brief, the schedule and who is on
the piece belong to whoever planned it.

---

## What changes

### 1. Submitting a draft tells the editor

When a link field changes — the draft, an extra link, or the posted URL —
everybody else on that piece is told, by push and by email, exactly as an
assignment is. The message names who submitted it and links straight to the
item.

The person who did it is never told about their own action, and a piece with
no editor on it notifies nobody rather than guessing.

### 2. It is written down

The change is recorded in the item's history — "Kanishk submitted a draft" —
so the trail shows when the work arrived, not only when the card moved.

### 3. A writer can hand over without rewriting the brief

A member on an item may now change the parts that are theirs:

    the links, the notes, the status, and the platforms

The **title, the dates, the priority, the brand and who is assigned** stay with
the people who plan the board — full-tier Content and admins, exactly as
before. Nothing is taken away from them.

The panel is told the same thing, so a field a person may not change is shown
as read-only rather than looking editable and failing on save.

---

## What is deliberately NOT changed

- **Full-tier Content members and admins keep every permission they have.**
- No field is removed, renamed, or cleared.
- The existing assignment notifications are untouched.
- The task ↔ calendar link built earlier is untouched.
- A failure to notify never blocks a save: the draft is submitted either way.

## Checks before it is used

- A writer can paste a draft link and save it.
- The editor is notified, by email and push, naming the writer.
- The writer is not notified about their own submission.
- The item's history records it.
- A writer can NOT change the title, the dates, or the assignees.
- A full Content member still can.
- An item with nobody else on it notifies nobody and does not error.
- A notification failure still leaves the link saved.
