# Letting an assignee report progress

**For: the founder. What is missing, what is already there, and what will change.**

---

## The problem

Somebody is given a task. They do the work. They have nowhere to say what they
did, link what they produced, or show how far along they are.

The only control on their task card is a status dropdown — To Do, In Progress,
Done. So a lead asking "where is this?" gets a single word, and the person who
did the work has no way to hand over a link to the draft, the design, or the
sheet they made.

## What already exists (and is unused)

Nothing needs to be invented. The task record already carries:

| Field | What it is for | Used today |
|---|---|---|
| `completion_note` | What the person did, in their words | Never written |
| `progress` | 0–100 percent | Only set automatically at checkout |
| `TaskStep` | An ordered checklist on a task | Not shown on My Work |
| `actual_hours` | Summed from work sessions | Shown elsewhere |

The API already returns all of these to the assignee, and the PATCH endpoint
already allows the assignee to write them. This was confirmed against a real
task on the live server, signed in as the person it belongs to.

**So this is a missing screen, not a missing capability.** No new field, no new
endpoint, and no permission change is needed to let somebody report progress.

## What is being added

**Two views on My Work → Tasks:** *Assigned to me*, and *I assigned*.

The second is the one a lead or an editor was missing. The API has always been
able to answer "what did I hand out and how far has it got" — nothing in the
panel ever asked it — so the only way to learn somebody's progress was to go and
ask them. That view lists every task you gave somebody, with their name, their
percentage and whatever update they have written. It is read-only: their work is
theirs to report.

On each task, the person doing the work gains:

- **An update box.** Free text: what was done, what is left, anything the lead
  should know. Saved to `completion_note`.
- **Links.** Pasted URLs in that box become clickable wherever the note is read,
  using the same renderer the brief already uses, so a draft or a design is one
  click from the task.
- **A progress slider**, 0–100, so "half done" can be said as a number rather
  than implied by a status.
- **The existing checklist**, if the task has steps, with the ability to tick
  them off.

The note is shown to the lead in the places tasks are already listed, so the
answer to "where is this?" is on the card rather than in a message.

## A pre-existing problem found while checking this

While testing what an assignee is permitted to change, I found that **an
assignee can currently un-assign their own task and change its priority.**

The task serializer exposes every field for writing (`fields = '__all__'`), and
the permission check only asks *whether* this person may touch this task, not
*which parts* of it. Signed in as a real member on the live server, a single
request removed their own assignment and set the task to urgent. Both values
were restored immediately and nothing was left changed.

This is not caused by the work described above — it is true today — but
inviting people to use that endpoint makes it worth closing. So the same change
limits what a self-scope member may write to the fields that are genuinely
theirs:

    status, progress, completion_note, and their own task's steps

Everything else — who it is assigned to, its priority, its due date, its project
— continues to be writable by a lead or an admin exactly as before.

## What is deliberately NOT changed

- **Leads and admins keep every permission they have.** The restriction applies
  only to a member acting on their own task.
- **No existing field is removed or renamed**, and no task's data is rewritten.
- **The status dropdown stays**, and keeps working the way it does now.
- **Work sessions, checkout, and the automatic progress update are untouched.**
- **The overdue escalation is untouched.**

## A second problem found while testing

`?assigned_by=None` reached the database and raised, so an ordinary request
answered with a **500**. The same was true of any non-numeric id on the member,
project and team filters. An unreadable id now matches nothing instead of
failing the request.

## Checks before it is used

- An assignee can save a note, and read it back.
- A link in a note is clickable.
- An assignee can set progress, and status stays in step with it.
- An assignee can NOT reassign their own task, or change its priority.
- A lead can still do both.
- A member cannot touch a task that is not theirs.
- Nothing about the existing status dropdown changes.
