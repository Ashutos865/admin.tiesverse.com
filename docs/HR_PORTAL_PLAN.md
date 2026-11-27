# HR Portal — what is wrong, and what I plan to fix

**File location:** `admin/docs/HR_PORTAL_PLAN.md`

**Status: nothing has been built yet.** This is a plan for you to read first. Tell me what
to change, answer the questions at the end, and then I start.

Written 9 September 2026. Everything here was checked against the real system and the real
data, not guessed.

---

## First, an apology and a promise

Twice today something went out wrong to real people. A summary email arrived with blank
spaces where the title and speakers should be. Then 28 certificates printed with an empty
event name and date.

**Why it happened, simply:** the system has two ways of sending. A quick way used by the
Test button, and a slower way used for real sends to many people. They were filling in the
blanks differently. My test used the good one. Your members got the bad one.

**What I did about it:** the system now does a dress rehearsal before every real send. It
builds the first person's email and certificate exactly as they will really go out, looks
at them, and **refuses to send if anything would be blank**. I tested this by replaying both
of today's failures through it. Both are now stopped, with a message naming the empty
fields.

This plan extends that same safety net to member certificates, which do not have it yet.

---

## Part 1 — Why HR people cannot see the HR Portal

### The problem in one line

Arya Tripathi is in the HR team but cannot see the HR Portal. Sidhi Luthra is in the same
team and can.

### Why

Every member has **two separate things** on their record, and people assume they are the
same thing. They are not.

| | Arya | Sidhi |
|---|---|---|
| **Which team she is in** | HR | HR |
| **Her access level** | Member | HR |

The portal only looks at the **access level**. The team is just a label on her profile; it
opens no doors.

Think of it like an office building. Being on the HR team is like having "HR" printed on
your business card. The access level is the keycard. Arya has the business card but a
visitor's keycard, so the HR floor stays locked.

### It gets worse for new joiners

There are three ways someone becomes a member. Only one is broken, and it is the one you
use most:

| How they join | Do they get an access level? |
|---|---|
| HR adds them by hand | Yes, HR picks it |
| They sign up and HR approves | Yes, HR picks it |
| **Interview → onboarding → verify** | **No. It is never asked for.** |

When HR checks someone's Aadhaar and photo and presses **Verify**, that screen only sends
the departments and the notes. It never asks which access level to give them. So everyone
hired through interviews starts with a blank access level and quietly ends up as an
ordinary member.

The system is already able to accept an access level on that exact screen. The screen just
never asks. That is the whole bug.

### One strange side effect

Because of an old rule, putting someone in the HR team today gives them the **Careers**
portal instead of the **HR** portal. Exactly backwards.

### What I will do

**1a. Ask for the access level on the Verify screen.**
Add two dropdowns next to the departments: *Access level* and *Employment type*, already
filled in with a sensible guess. Verifying will not be possible without choosing one. Small
change; the system already understands it.

**1b. Make "being in the HR team" actually mean something.**
Give the HR Portal the same permission system the Careers and Webinar portals already have:

- everyone in the HR team automatically gets **view** access, so they can see the portal
  and the directory without anyone remembering to change a setting;
- the HR team lead automatically gets everything;
- stronger powers (verifying people, offboarding, issuing certificates) are handed out
  deliberately on a new **HR → Portal Access** page, exactly like the Careers one you
  already use;
- the change takes effect at their next login.

This is copying something that already works twice in this system, not inventing anything.

**1c. Fix the backwards Careers access — but carefully.**
The obvious move is to stop the HR team automatically getting the Careers portal. I checked
who that would hurt before proposing it:

| Person | Where their Careers access comes from today |
|---|---|
| Arya Tripathi | A direct grant — safe |
| **Sidhi Luthra** | **Only the HR team rule — she would lose it** |
| Aditya Singh | Superuser — safe |
| Abhishek Upadhyay | Advisory role — safe |

So the order matters: **first** give Sidhi a proper Careers grant matching what she has now,
**then** change the rule. Nobody loses anything. If you would rather I leave this alone
entirely, say so; the main HR fix does not depend on it.

**1d. Repair the 70 existing members.**
A one-time cleanup. **I will show you the full list of proposed changes first and change
nothing until you approve it.**

**Nobody loses access at any point.** Only superusers can create superusers, as now.

---

## Part 2 — The role someone applied for, and making interns interns

### What you asked for

When HR is selecting someone, show which role that person applied for, ask HR to approve
it, and warn if HR picks a different role. Then make interns automatically interns, send
the internship offer letter automatically, and keep the certificate numbers in order.

### The good news

The role people applied for is **already saved and already shown** on the verify screen, as
a coloured badge: "Content Writer", "Designer", "Tech Role (Developer)". Four of the five
people waiting for verification right now have it filled in.

So the label already exists. What is missing is the decision around it.

### The bad news, from the live data

- **Not one of the 70 members is formally marked an intern.** That box is empty for all of
  them.
- **68 of 70 are recorded as "Employee"**, even though 27 of them have an intern role. The
  two records disagree with each other.
- **Nobody has an internship end date**, so the internship tracking you asked for earlier
  has nothing to work with.
- Internship certificates have gone out 5 times, all typed by hand.

### What I will do

**2a. A clear approval line on the Verify screen:**

> **Applied for: Content Writer** — approve this, or choose a different role.

Two buttons: **Approve this role** (one click, the normal case) and **Assign a different
role**. If HR chooses something different, a plain message appears:

> This person applied for **Content Writer**. You are assigning **Social Media Manager**.
> They will be told the role they are joining as.

Not a blocker. Just a visible check so it never happens by accident.

**2b. Interns become interns properly.**
Intern is pre-selected for everyone joining, and the screen fills in the matching employment
type, identity and internship length together, so the three records finally agree. HR can
change any of it before verifying. *(Full detail in Part 3b, which covers the countdown and
what happens when the term ends.)*

*Checked while writing this:* the system already knows Intern means intern, and already
knows how to set an internship length. The verify screen just never tells it to. So this is
mostly connecting pieces that already exist.

**2c. The internship offer letter, sent automatically, once.**
When an intern is verified, their offer letter is created and emailed automatically, with
its number saved on their record. It cannot go out twice, even if the page is
double-clicked. If it fails, the person is still verified and HR sees a clear "offer letter
not sent — retry" button instead of silence.

**2d. Certificate numbers kept in order.**
Every document a member receives (offer letter, internship certificate, recommendation
letter, NOC) gets one number, stored in one place, visible together, never issued twice.

---

## Part 3 — Removing people, finishing internships, and terminating

### What you asked for

HR should be able to offboard someone who never applied. There should be options to
complete onboarding, initiate onboarding, and terminate. When an internship finishes it
should be handled automatically, and someone should be asked whether to give a
recommendation letter.

### The good news

**Termination already exists and is well built.** There is already a one-step action that
ends someone's engagement and cuts their access together, requires HR to type the person's
name to confirm, refuses to let you remove yourself, and keeps their record and Crew ID
rather than deleting the person.

The problem is it is buried where nobody finds it.

### What I will do

**3a. One clear "Member actions" menu** on the member card, replacing the lone Remove
option:

- Initiate onboarding
- Complete onboarding
- Mark internship complete
- Offboard — resignation
- **Terminate — remove access** (in red, at the bottom, with the name confirmation it
  already has)

The dangerous ones are separated and red so they cannot be clicked by mistake.

**3b. Internship completion, prepared for you.**
When an internship is ending, that person appears in a **Completing this week** list with
one button: **Mark internship complete**. Pressing it opens a short form:

- Internship certificate: **Issue** (already ticked) or skip
- **Letter of Recommendation: Yes / No** — your question, asked at the right moment
- Last working day

Everything is prepared automatically. A person confirms.

*I am proposing "prepared automatically, confirmed by a human" rather than fully automatic,
because a wrong certificate cannot be taken back — as today proved twice. If you want it
fully automatic, say so and I will build that instead.*

**3c. End of probation** gets the same treatment: the person appears in a list with
Confirm, Extend or Release. That already works underneath; it needs showing.

---

## Part 3b — Everyone starts as an intern, with a visible countdown

### What you asked for

Anyone joining should always start as an intern. The team directory should show a countdown
of days remaining. At the end, a mail goes out saying this person's last day is tomorrow.
Then access is revoked automatically and the certificate goes out. But HR can extend it,
make them a member, change their role, or update their access instead.

### Where things stand today

| | Today |
|---|---|
| Everyone starts as an intern | **No.** 68 of 70 are recorded as "Employee". Nobody is marked an intern. |
| Countdown in the team directory | **No.** It shows an end date like "Internship until 12 Dec", not "23 days left". |
| Countdown on the Probation & Terms page | **Yes**, this one already says how many days are left. |
| Warning mail before the last day | **Partly.** The team lead is mailed 7 days before. Nothing on the last day. |
| Access revoked at the end | **No. This is the big gap.** The reminder repeats every 3 days forever and the intern keeps full access until a human acts. |
| Certificate at the end | **No.** Nothing is issued automatically. |
| HR can extend, or make them a member | Extend yes. Making them a member means editing on a different screen. |

So the honest summary: the reminders exist, the ending does not.

### What I will do

**3b-1. Everyone joins as an intern.**
On the Verify screen, Intern is pre-selected: access level Intern, employment type Intern,
identity Intern, and an internship length (3 months by default). HR can change it before
verifying, but the default is intern for everyone. That is one consistent starting point
instead of today's mismatch.

**3b-2. A real countdown in the team directory.**
Instead of "Internship until 12 Dec", each member card will show:

> **Intern · 23 days left**

turning amber in the last week and red on the final days. The same countdown appears on the
member's own view, so they know where they stand. The Probation & Terms page keeps its
list view.

**3b-3. The day-before mail.**
On the evening before the last day, an email goes to the team lead and HR:

> **Tomorrow is Priya Sharma's last day as an intern.**
> Decide by tomorrow, or her access ends automatically and her internship certificate is
> issued.
> **Extend** · **Make them a member** · **Let it end**

Three buttons, one click each, straight into the panel. The member is told separately and
politely.

**3b-4. What happens if nobody acts.**
On the last day the system does it for you:

- access is switched off,
- the internship certificate is issued and emailed,
- the record and Crew ID are kept, exactly as with any other exit,
- the lead and HR are told what happened.

**This is the part that does not exist at all today**, and it is the one I want your clearest
confirmation on, because it ends someone's access without a human pressing anything.

**3b-5. What HR can do instead, at any time before that:**

| Action | What happens |
|---|---|
| **Extend** | Pick a new length. The countdown restarts. Nothing is issued. |
| **Make them a member** | Intern becomes Member, employment type and identity updated together, countdown removed, certificate issued for the internship they completed. |
| **Change their role** | Any access level, including team lead or HR. |
| **Update access** | Portal permissions, same as the access page. |
| **Let it end** | The automatic ending above, done now rather than waiting. |

All five sit in one place on the member card, so nobody has to hunt across screens.

### Two safety rules I will build in

1. **Nothing ends silently.** Access is never cut without the day-before warning having gone
   out first. If that mail fails, the ending is postponed and HR is alerted instead.
2. **The certificate is checked before it is sent** by the same guard as Part 5. If any field
   would print blank, the certificate is not sent and HR is told, rather than an empty
   certificate going out.

---

## Part 4 — Certificates showing the team and the team lead

You asked for the certificate to show which team the person is joining and who their lead
is.

The system **already knows how to find someone's team lead** — it uses it today to send
probation reminder emails. It has simply never been connected to certificates.

So: the team and the lead's name become available to every certificate, filled in
automatically. They will also be shown on screen before sending, so whoever presses Issue
sees exactly what will be printed, and in the certificate report so you can see which team
each one belongs to.

---

## Part 5 — No blank certificates, anywhere

Today's safety net covers big sends: webinar emails, webinar certificates, newsletters.

Member certificates (internship, recommendation letter, NOC) are made one at a time and
**do not go through it**. The screen checks for empty boxes; the server does not. Nobody has
been bitten by this yet. I would rather close it before someone is.

- The server will refuse to make a member certificate with an empty field, naming the field.
- An automatic test will fail the build if any sending path ever skips this check again.
- **Before anything reaches a real person, I show you the finished result and wait.** No
  exceptions, no "the test looked fine".

---

## Part 6 — Five bugs I found while looking, that you did not ask about

I found these while reading the code and **checked every one against the live system**. They
exist right now. I am not touching them without your say-so, but you should know.

**1. New members are put in the wrong group.** *(affecting people today)*
Two parts of the system disagree about what to do when someone has no access level. One
says "treat them as an intern", the other says "treat them as a member". So people verified
through interviews land in the Interns group while their record shows nothing at all, and HR
has to open a second screen to fix it. Small, safe fix.

**2. Removing someone leaves their powers intact.**
Offboarding switches off their login, which does stop them getting in. But their permission
group, and for a superuser the superuser flag, are **never removed**. If that account is
ever switched back on, a former admin is instantly a full admin again with nobody
approving it.

**3. Nobody ever gets the laptop back.**
The offboarding screen lists the equipment a person holds, but nothing acts on it. After
they leave they stay the registered holder of that laptop forever, and nothing warns anyone
at the time.

**4. A team lead can cut someone's access with no confirmation.**
When HR removes someone, they must type the person's name. When a team lead releases
someone at the end of probation, there is **no confirmation at all** — one click ends their
access. The weaker check is on the more junior role.

**5. "Mark as issued" makes a certificate nobody can verify.**
Ticking a certificate as issued saves **no number and no verification record**. If anyone
scans that certificate's QR code, it will say the certificate is not valid. This is the same
family as today's problem, so I have grouped it with Part 5.

---

## Part 7 — The order I will build it in

Each step is finished, checked on the live site, and confirmed working before the next
starts. Each is separately reversible.

1. **The certificate safety net** — protection first, so everything after is safe.
2. **HR access** — the parts that only *give* access, so nobody can lose any. Then the
   cleanup of existing members, dry run shown to you first.
3. **The Verify screen** — intern by default, role approval. No automatic sending yet.
4. **The countdown** in the team directory and the member's own view. Display only, nothing
   acts on it yet, so you can watch the numbers for a few days and confirm they are right.
5. **The day-before warning mail**, with the Extend / Make member / Let it end buttons.
   Still nothing automatic: at this stage a human always decides.
6. **The automatic ending** — access off and certificate issued. Last, deliberately, because
   it is the only step that acts on a real person without anyone pressing a button. I will
   run it in a "would have done this" mode first and show you exactly who it would have
   affected, before it is allowed to do anything.
7. **The automatic offer letter**, the member actions menu, and team and lead on
   certificates.

At every step: nobody's existing access is removed, every certificate is checked before it
goes anywhere, anything reaching a real person is shown to you first.

---

## Part 8 — What files change

For your records; skip this if it is not useful.

| Area | What changes |
|---|---|
| HR access | New permission system, login token, sidebar, new HR Portal Access page |
| Verify screen | Role approval, warning, intern defaults, automatic offer letter |
| Offboarding | Member actions menu, internship completion with the LOR question |
| Certificates | Team and lead added, blank-field refusal on the server |
| Existing members | One-time cleanup script, dry run first |

---

## Part 9 — Five questions I need you to answer

1. **Automatic ending (Part 3b-4) — the most important one.** When an internship reaches its
   last day and nobody has decided, should the system really switch off their access and
   issue the certificate by itself? Or should it hold, keep reminding, and wait for a human?

   My recommendation: **let it end automatically, but only if the day-before warning was
   delivered.** That gives you the automation you asked for without anyone being cut off by
   surprise. Say the word and I will instead make it wait for a human every time.

2. **Default internship length:** 3 months, or something else?
3. **HR team access:** should *everyone* in the HR team automatically see the HR Portal and
   the member directory? Or only the HR lead automatically, and everyone else granted one
   by one?
4. **The 70 existing members:** shall I prepare the cleanup list for you to approve?
5. **The five bugs in Part 6:** fix them as part of this work, or leave them for now?
