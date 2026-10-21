# Tiesverse HQ — Android app

**File:** `admin/docs/CONTENT_CALENDAR_APP.md`
**Code:** `tiesverse02/mobile/` — a separate project, sharing no code with the admin panel.

Updated 10 September 2026.

---

## Where this stands

| Part | What it is | Status |
|---|---|---|
| **Part 1** | The app: sign in, see the calendar, move items, comment | **Done and tested** |
| **Part 2** | Notifications: told on your phone when something needs you | **Done and live** |
| **Part 3** | The APK: signed, downloadable from the panel | **Done** — 4.3 MB, on the Content Calendar |

**All three are finished.** The app can be downloaded today from the Content
Calendar, top right, and notifications are live.

### Version 1.1 — 10 September 2026

Three changes on top of the first build:

**It is called `.ties`, and wears the `.ties` icon.** The launcher icon is the
same orange mark as the website's favicon, rendered at every size Android
asks for. The name on the home screen is `.ties`, nothing more.

**Signing in works.** Version 1.0 could be installed but not logged into: every
attempt came back 403. The cause was the Cloudflare captcha on the login
endpoint. Capacitor makes *native* HTTP calls rather than browser requests,
and a native call carries no `Origin` header, so the existing exemption for
our own pages could never match — while the app has no way to show a captcha
in the first place. The app now identifies itself with a shared secret header
that the server checks in constant time. The password is still the real
factor, the login throttle still counts every attempt, and the admin panel's
own login is untouched: it has the widget and must still pass it.

**It tells you when there is a newer version.** On launch, the app asks the
panel which version is published. If that is newer than the one installed, it
offers to download it. It never blocks — the calendar works on either version
— and it asks only once per version, so "Not now" is respected.

### The Firebase key was rotated

The original key was pasted into a chat window, so it was treated as exposed
and replaced on 10 September 2026. The new key was verified to mint a token
before the swap, and the old one should be deleted from Google Cloud if that
has not already been done. Notifications never stopped during the change.

---

## Part 1 — the app itself ✅ DONE

### What was built

A separate Android app at `tiesverse02/mobile`, alongside `admin` and `website`.
It talks to the same server the website talks to, over the same secure
connection, using the same account. It shares no code with the panel, so nothing
in it can break the panel.

**What a person sees:**

1. Open the app → the Tiesverse sign-in.
2. Sign in with the same email and password as the panel. **Once** — it
   remembers them after that.
3. The content calendar, and nothing else. No sidebar, no other portals.
4. The seven stages run along the top with a count each. Swipe between them.
5. Tap an item → a sheet slides up from the bottom with the brand, who is on it,
   the release date, buttons to move it to another stage, and comments.

**Deliberately not included:** creating or deleting items, and editing every
field. Planning belongs at a desk; a phone is for moving work along and talking
about it.

### Proof it works

Tested on a Pixel 7 profile against the live server, with real data:

| Checked | Result |
|---|---|
| The seven stages, with counts | Idea 1 · Scripting 0 · Design 7 · Editing 0 · Review 7 · Scheduled 1 · Published 2 |
| Real items on the board | 18, with the brand pill and real profile photos |
| Opening an item | Brand ".TIES", assignees "Jyoti, Ahan Sardar, Nirjhar Chakraborty" |
| Moving stages | Buttons for all six other stages |
| Comments | Tab and text box both work |
| Errors | None |

### Two blockers found by testing, not by reading

Both would have stopped the app dead on day one. Both were configuration, not
code, and both are fixed.

**1. Login was refused.** The website's sign-in is protected by a Cloudflare
captcha. The app has no way to show that widget, so every login came back
"Human verification failed."

The captcha module already had a documented way to exempt a client — it is how
docs.tiesverse.com and mail.tiesverse.com already sign in — but the setting it
reads was **never defined**, so the list could not be extended. One line added.

**2. Every request was blocked.** The server only answers browsers from a known
list of addresses, and the app was not on it. Added to the list.

### Your website is not affected

Checked directly after the change:

- admin.tiesverse.com, tiesverse.com and career.tiesverse.com **still refuse a
  login with no captcha**. The protection is untouched.
- docs and mail keep the exemption they already had.
- Only two addresses are exempt, both belonging to the app, neither reachable
  from the internet.
- All five sites returned 200; all four services running.

**One line of admin code changed**, and it is a line that should already have
existed.

### The files

```
mobile/src/lib/api.js            talking to the server: tokens, refresh, errors
mobile/src/screens/Login.jsx     sign in once
mobile/src/screens/Board.jsx     the stages, swipeable
mobile/src/screens/ItemSheet.jsx one item: date, move, comments
mobile/src/styles.css            the look, and the phone-specific rules
mobile/README.md                 how to run it and how to build the APK
```

---

## Part 2 — notifications ✅ DONE AND LIVE

### The point of it

Without this, people only see a change when they happen to open the app. With
it, the phone tells them: *"Damini commented on your Delimitation item."*

### It costs nothing

| Thing | Cost |
|---|---|
| Sending notifications (Firebase Cloud Messaging) | **Free. No limit, no card.** |
| The Firebase account | **Free** — a Google account is all it needs |
| The "device token" | Not a purchase. Just an identifier saying which phone to deliver to |

Firebase's console also sells a database and file storage. **We will not use
them.** Your data stays on your own server exactly as it is now.

### How one notification travels

1. On first sign-in the app asks Android for permission and receives a device
   identifier, which it sends to your server.
2. Something happens — an item is assigned, or somebody comments.
3. Your server asks Google to deliver a message to that identifier.
4. It arrives in a second or two, even with the app closed.
5. Tapping it opens that exact item.

### What is built and live now

The server half is done and deployed, **switched off**, so it changes nothing
until you decide otherwise:

| Built | Where |
|---|---|
| The sending code | `content_app/push.py` — new file |
| A place to remember phones | New `PushDevice` table — nothing existing altered |
| The endpoint the app calls | `/api/content/push/device/` — register, set switches, sign out |
| Three triggers in the calendar | Assigned · commented · published |
| The daily "due tomorrow" job | Runs 09:15, sends nothing while off |

**Proof nothing broke**, checked on the live server after deploying:

- The board still returns all 18 items.
- A real comment still saves and returns 201, with the notification code on
  that exact path. (The test comment was removed afterwards.)
- The new endpoint correctly reports `enabled: false` and lists the five
  switches.
- The daily job reports 0 to send.

**Still to do for Part 2:** a Firebase account (free), the key in the server's
settings, and the app's own side — asking Android for permission and showing
the five switches. About a day, once you want it on.

### What was built



| Piece | What it does | Time |
|---|---|---|
| 1. A place to remember phones | One new table. One row per phone per person | 2 h |
| 2. The app registers and de-registers | Sends its identifier on sign-in, removes it on sign-out | 3 h |
| 3. The sending function | One function everything else calls, so there is one place to fix | 4 h |
| 4. The five triggers | One added line at each of five points in the calendar code | 4 h |
| 5. Housekeeping | Remove identifiers when Google says a phone is gone | 2 h |
| 6. The settings screen | Five switches, so people can turn any of it off | 4 h |
| 7. Testing on real phones | With the app closed and the screen locked | 4 h |

**Total: 2 to 3 days.**

### What we send, and what we never send

| When | Who is told |
|---|---|
| An item is assigned to you | The person assigned |
| Somebody comments on your item | The assignees — never the commenter |
| Your item is due tomorrow | The assignees |
| Your item is moved to Published | The assignees |
| Your signup is approved | That person |

**Never sent:** anything you did yourself, every small edit, anything on items
you are not part of, or thirty buzzes because HR reassigned thirty items.

**Each person can switch any of these off.** That setting is the difference
between an app people keep notifications on for and one they mute in week two.

### Nothing that works today may break

- **New files and one new table only.** No existing table is altered.
- Each trigger is **one added line, wrapped** so that if the notification fails,
  the calendar action still succeeds. Assigning somebody must never fail because
  a phone was unreachable.
- **One switch turns it all off** if anything misbehaves, and the panel carries
  on as though the app never existed.
- The panel is untouched: anyone using the website sees no difference at all.

---

## Part 3 — the APK and the download ✅ DONE

### How to install it

Open the admin panel on the phone, go to the main dashboard, and tap
**Download app** in the dashboard header. The file downloads, and tapping it
installs.
Android will ask once whether to allow installing from the browser; that is
normal for an app that does not come from the Play Store.

Only people who can sign into the panel can download it.

### How to update a phone that already has it

**If the app is already installed, just open it.** It checks on launch and,
when a newer version is published, keeps the workspace locked while the update
downloads and is verified. Follow the Android installation prompt to continue.

If you would rather not wait, download it again from the Content Calendar and
open the file. Android recognises it as the same app and offers **Update**
rather than a fresh install.

Either way:

- **Do not uninstall first.** There is no need, and uninstalling would sign
  you out and drop the phone's notification registration.
- **You stay signed in.** Your session, notification switches, and everything
  else survive the update.
- Installing over the top works because every build is signed with the same
  key. That is why the key matters so much.

### The signing key

Every APK is signed with `mobile/tiesverse-release.keystore`. **Keep it backed
up somewhere off this machine and off the server.** Lose it and no future
version can install over the current one: everybody would have to uninstall
and start again. It is deliberately not in git.

### Things to know before you hand it out

- **Android warns on install.** "This type of file can harm your device" is the
  normal warning for any app not from the Play Store. Your team needs a one-line
  note telling them to expect it, or half of them will stop there.
- **Every update means reinstalling**, unless you go to the Play Store, which
  updates silently. Fine while it is one screen; tiring later. That alone may
  push you to the Play Store within a few months.
- **A short privacy line** is needed once notifications exist, saying you store a
  device identifier to send them.

---

## Who can see the calendar — already handled

The server decides, exactly as it does for the website. Someone outside the
Content team gets a plain message, not an empty screen:

> **The Content Calendar is for the Content team.** Speak to HR if you need
> access.

Checked against your live accounts: of 70 members, **29 are refused outright**.
Arya (HR) is refused; Damini sees the board. If HR moves somebody out of
Content, they lose the app at the same moment — nothing separate to remember.

Your existing crew need **no signup and no approval**. They already have
accounts; they just sign in.

---

## Connecting it to the panel — the last step

Once Part 3 is done, the panel gets a **Download the app** page: a short
explanation, the install warning, and the file. Members sign in, download,
install. That is the only change the website needs, and it is additive — a new
page, nothing existing touched.

---

## What I need from you

1. **Build Part 2 now, or go straight to Part 3** and get it on phones first?
   My suggestion: Part 3 first. Get it on five or six phones for a week, then
   add notifications knowing what people actually want to be told about.
2. **Fingerprint unlock on opening the app?** Half a day.
3. **Anything on the calendar that should not be on phones?**
