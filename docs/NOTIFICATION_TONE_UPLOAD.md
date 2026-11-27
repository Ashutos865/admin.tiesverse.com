# Changing the notification sound from the panel

**For: the founder. What this does, and the one Android rule that shapes it.**

---

## What you asked for

Today the notification sound is built into the app. Changing it means I rebuild
the app and everybody installs a new version. You want to upload a sound from
the admin panel instead, and have phones pick it up on their own.

That is possible, and it is worth doing.

## The one rule that shapes everything

Android decides a notification channel's sound **when the channel is first
created**, and ignores every change afterwards. It cannot be talked out of
this. It is why each new tone so far has needed a new channel name.

So the app cannot simply "swap the sound". What it can do is notice the sound
has changed, create a **new channel** for it, and delete the old one. The person
sees nothing: the notification settings screen still shows one entry.

## How it will work

**In the panel.** A short section on the Notifications page: the current sound,
a play button to hear it, and Upload to replace it. Superadmin only, like the
rest of that page.

**On the server.** The uploaded file is converted to the format Android wants,
checked, and stored. A version number goes up each time.

**On the phone.** Each time the app opens it asks "what is the current sound
version?". If it differs from what the phone has, it downloads the file, saves
it, creates a channel pointing at the new file, and removes the previous one.
Next notification uses it.

**When it takes effect.** The next time each person opens the app. Not
instantly, and not while their phone is in a pocket. A sound is not urgent
enough to justify waking every phone to fetch it.

---

## What it will not do

**It will not change instantly on everybody's phone.** Each phone picks it up
the next time the app is opened.

**It will not work on phones running an older app.** The version that can
download sounds has to be installed first. Everyone is on 2.4 or older today,
so this needs one more update — the last one, and after 2.4 the update button
works, so it is a tap rather than a manual install.

**It will not accept any file.** Notification sounds must be short. Anything
over about five seconds is refused, and the file is converted to mono at a
sensible volume automatically, as I have been doing by hand.

---

## Steps

1. **Store the sound** — a small table holding the file, who uploaded it, when,
   and a version number.
2. **Two endpoints** — one for the panel to upload (superadmin only), one for
   the app to ask what the current version is and fetch it. The app's one is
   signed-in only, like the rest.
3. **Panel section** — current sound, play, upload. On the Notifications page.
4. **App side** — check the version at startup, download when it differs,
   create the new channel, delete the old.
5. **One new app version**, then no more rebuilds for a sound change.

---

## Checks before it is used

- A non-superadmin cannot upload.
- A file that is not audio is refused.
- A file that is too long is refused.
- The current sound can be played in the panel before anybody's phone gets it.
- One phone hears the new sound before it reaches the team.
