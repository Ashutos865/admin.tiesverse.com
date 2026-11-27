# Content Pipeline Audit — Calendar · Tasks · Images · the Social-Media team

Audited 29 Aug 2026 from the real code, after the user reported: *"content
image, content calendar, and the social media team's thing — connected to
each other, not working properly."* Companion to
[INTEGRATION-AUDIT.md](INTEGRATION-AUDIT.md) and
[ACCESS-CONTROL-AUDIT.md](ACCESS-CONTROL-AUDIT.md).

**UPDATE 29 Aug: all three fixes SHIPPED, plus a fourth found on the way — see §3.**

---

## 1. How the pipeline is BUILT to work

```mermaid
flowchart LR
  IDEA[Calendar item\nidea → in-progress → done] --> ASSIGN[3 assignment tracks\nwriting · editing · graphics]
  ASSIGN --> TASKS[one Task PER assignee\nauto-created — shows in MyWork]
  ASSIGN -.should also.-> BELL[notification\n→ ❌ bell unmounted, gap G1]
  IDEA --> ASSETS[assets: finished images\n+ doc/posting links]
  ASSETS --> MEDIA[publish to public\nMedia page media_post_id]
  CAL[release_date drives\nthe calendar view] --- IDEA
```

The design is genuinely good: writing/editing/graphics are separate tracks
because they are different people; every assignee gets their own Task
(career_app Task.assigned_to is single-person, so three people = three
tasks); finished images ride the item into the public Media page.

## 2. What the analysis found — why it "doesn't work" for Social Media

### C1 ❌ An assignee outside the Content department cannot see their own work
`ContentPermission` admits only tier `full`/`member`, and
`get_content_calendar_access` gives `member` **only to Content-department
people**. So when a **SOCIAL MEDIA or GRAPHIC member is assigned** to an
item (editing track, graphics track, posting duty):

- opening the Content Calendar → **403 "You do not have access"**
- their only window into the work is the auto-created Task in MyWork —
  title and due date, but no brief, no doc link, no assets, no activity
- the object-permission code at `content_app/views.py:53-55` **already
  anticipates non-content assignees editing their items** — but the
  page-level gate slams the door before that code can ever run

This is precisely the reported symptom: the teams are *connected on paper*
(assignments, tasks) and *disconnected in practice* (the assigned person
cannot open the thing they were assigned to).

### C2 ❌ The assignee picker only offers Content-department members
`_members_qs()` filters the picker to the Content department — so a lead
cannot even *select* a Social Media or Graphic person on the graphics/editing
tracks the model explicitly built for them. Assignments to those teams
happen out-of-band (chat), which is why they feel "not connected."

### C3 ⚠️ Assignment notifications go nowhere a human looks
Assignment activity would surface through project notifications — whose bell
is **mounted nowhere** (integration audit gap G1, fix staged but not
deployed). Until G1 ships, "you've been assigned" reaches no one's eyes.

### What is NOT broken (checked, working)
- ✅ One Task per assignee is really created (`content_app/services.py:125`)
  and lands in each person's MyWork
- ✅ Members can only edit items they are actually on; leads/org-wide edit all
- ✅ Assets → Media-page publishing path (`media_post_id`) is wired
- ✅ WhatsApp notify plumbing exists for those who opted in
- ✅ Content-department case variants match (gate compares case-insensitively)

## 3. The fixes (awaiting your go — each small and testable)

| # | Fix | Status |
|---|---|---|
| F1 | Assignment = access, **scoped tighter than first proposed, per the user's ruling**: a dedicated `assignee` tier sees and updates ONLY its own items — never the board, never other teams' work — and cannot create or archive | ✅ SHIPPED 29 Aug |
| F2 | Pickers offer Content + Graphic + Social Media members | ✅ SHIPPED 29 Aug |
| F3 | Notifications bell mounted in the topbar (with the class-name issue fixed) | ✅ SHIPPED 29 Aug |
| F4 | **Found during implementation:** the archive endpoint accepted ANY authenticated user — all 76 accounts could clear the board. Sealed to the full tier | ✅ SHIPPED 29 Aug |

**Proof:** 17 live edge tests pass (own-item visibility and edits, other-item
denial, create/archive denial, picker contents, tier drops back to `none`
when the last assignment is removed, cleanup verified). Before/after tier
snapshot across all 76 users: exactly ONE change — a real, previously
locked-out assignee gaining access. G3 (joining-link reminders skipping
unsubscribed-but-paying attendees) shipped in the same deploy.

## 4. Finance side-note resolved during this audit
The finance question closed itself with live data: a **FINANCE** department
label exists and exactly two members carry it — **Nishu** and **Harsha
Bhadawar** — and both already resolve to the `finance` tier (verified by
running the real gate). FINTIES remains a different department granting
nothing, per the user's 29 Aug ruling. **No action needed.**
