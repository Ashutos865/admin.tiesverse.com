# Sending a notification by hand

**For: the founder. What this is, what it can and cannot do, and why.**

---

## What you asked for

A place in the admin panel where a superadmin writes a title and a message and
sends it to whoever they choose, whenever they want. Nobody else can reach it.

## What it will look like

A new page in the sidebar, **Notifications**, under Content. Only a superadmin
sees it; it does not appear for anybody else.

The page has three parts.

**Who it goes to.** A list of every person who has the app installed, with the
phone they are using. Tick the people you want, or tick everybody. Somebody
without the app cannot be selected — there is nowhere to send to — and the page
says so rather than pretending.

**What it says.** A title and a message. The title is what shows in bold on the
lock screen; the message is the line under it. Both are counted as you type,
because Android trims a long title to about forty characters and a long message
to about a hundred and eighty.

**Send.** One button. Before anything leaves, it says plainly: *"This will send
to 12 phones. It cannot be recalled."* You confirm, and it goes.

Underneath, a record of everything sent by hand: when, by whom, to how many
phones, and how many arrived.

---

## What it cannot do, deliberately

**It cannot be recalled.** A notification is on the phone the moment it is
delivered. There is no unsend. That is why the confirmation names the number of
people.

**It cannot reach somebody without the app.** Notifications go to a phone, not
to a person. Somebody who has not installed the app has no address to send to.
For those people, email remains the way.

**It cannot be used by anyone else.** The page is superadmin-only in the
sidebar, and the endpoint checks again on the server. Hiding a button is not
security; the server refusing the request is.

**It is not for anything urgent enough to matter.** A phone may be off, out of
signal, or have notifications muted. Firebase accepting a message means Google
has it, not that a person has seen it. Anything that must be received needs a
call.

---

## How it works, in plain terms

The panel already knows which phones exist, because the app registers each one
when somebody switches notifications on. Sending by hand uses exactly the same
path as an automatic notification: same server, same Firebase, same tone, same
per-person switches.

One deliberate difference. The automatic notifications respect a person's
choices — somebody who has turned off "when somebody comments" does not hear
about comments. A notification sent by hand is treated as its own kind, so it
is not silently suppressed by a switch meant for something else. Somebody who
has turned off notifications for the app entirely still hears nothing, which is
right: that is Android's decision and theirs.

---

## What gets recorded

Every send is written down: who sent it, when, the title and message, how many
phones were addressed, and how many Firebase accepted. Sending to everybody's
phone is not a small act, and it should be possible to see afterwards who did
it and what it said.

---

## The steps to build it

1. **A record of what was sent** — a small table holding the sender, the time,
   the title, the message, and the counts.
2. **The endpoint** — superadmin only, checked on the server. Takes a title, a
   message, and a list of people. Sends, writes the record, returns the counts.
3. **The recipient list** — an endpoint that says who has the app, so the page
   is not asking anyone to guess.
4. **The page** — the three parts above, plus the history.
5. **The sidebar entry** — superadmin only.

Nothing existing changes. The automatic notifications, the calendar and the app
are untouched; this adds a way in beside them.

---

## Checks before it is used on real people

- A non-superadmin is refused by the server, not merely hidden from the page.
- An empty title or message is refused.
- Sending to nobody is refused.
- A person with no phone cannot be selected.
- One test to a single phone before anything goes to everybody.
