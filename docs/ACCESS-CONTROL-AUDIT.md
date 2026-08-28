# TIES Platform — Access-Control (RBAC) Audit

Audited 29 Aug 2026, from the real gate code; **fixes for R1, R2 and R5
implemented, tested and DEPLOYED the same day** (R4 verified already wired;
only R3 remains — see §4/§6). Companion to
[INTEGRATION-AUDIT.md](INTEGRATION-AUDIT.md) (feature wiring) and
[SECURITY-AUDIT.md](SECURITY-AUDIT.md) (attackers).

The question here is the one you observed: **when someone is given a role —
content, webinar, finance, lead, anything — does that one action correctly
change what they can do EVERYWHERE it should?** The honest answer today:
usually yes, but through six different mechanisms that behave differently.
Three of them had real traps; after the 29 Aug fixes, one design gap (R3)
remains.

---

## 1. The six sources of truth (this is the root of the problem)

| # | Mechanism | Example | How a gate reads it |
|---|---|---|---|
| 1 | `portal_role` on the member | member / intern / team_lead / hr / admin / advisory / contractual / superuser | synced into a Django **Group** + the `is_superuser` flag by `_sync_member_group` |
| 2 | Django Groups + default permissions | "Admins", "HR", "Advisory"… get defaults from `role_permissions.py` | `user.has_perm(...)` — now Redis-cached, signal-fresh |
| 3 | `assigned_departments` (a JSON list of names) | ["Content", "Webinar"] | each gate reads it LIVE and compares strings |
| 4 | `HRDepartment.lead` / `co_lead` **links** (since 29 Aug; the *_name text fields remain the editor's input and auto-resolve to links on save) | link → member | `led_department_names` reads the LINK first; the old name match survives only as fallback for never-linked rows |
| 5 | Per-feature grant tables | `WebinarAccess` capabilities, `MailAdmin` / `Mailbox` / `MailboxGrant`, per-user `can_publish_articles` etc. | queried directly by that feature's gate |
| 6 | `is_superuser` | checked in **67 places** | consistent only because mechanism 1 keeps the real flag in sync |

One person's total access = the union of all six. That is why "I gave the
role but the thing didn't connect" happens: **each feature listens to a
different subset of these six.**

## 2. Who listens to what — the consumer map

| Feature / gate | Listens to | File |
|---|---|---|
| HR data scope (all/team/self) | 1 + 2 + 4 | `career_app/access.py get_access_scope` |
| Articles/Reports (publish vs draft) | 6, perm `can_publish_articles`, **lead-of-Content via 4**, dept membership via 3 | `access.get_article_access` |
| Content Calendar | article gate + org-wide via 1 OR 2 (dual path) | `access.get_content_calendar_access` |
| Finance | 6, dept "finance" via 3, `portal_role=='advisory'` via 1 — **HR deliberately excluded** | `access.get_finance_access` |
| TIES Mail portal | 6 + grant tables (5) only — deliberately role-free | `access.get_mail_access` |
| Webinar/Workshop portal | 6, org roles via 1/2, dept lead via 4, dept member via 3 (view-only), **capability grants** via 5 | `webinar_app/webinar_access.py` |
| Nimble monitor | dept "nimble" via 3 + lead via 4 | nimble gates in access.py |
| Docs pages (per-team) | departments via 3 | `docs_app/views.py` |
| Projects row-scoping | scope from 1/2/4 | `project_views.py` |

## 3. The lifecycle matrix — what propagates when you act

| You do this in the panel | What actually happens | Verdict |
|---|---|---|
| Set/replace someone's **portal_role** (Team Directory) | `_sync_member_group`: removes every other role group, adds the right one, flips `is_superuser` for the superuser role; demotions genuinely strip. Group m2m fires the cache-flush signals → effective **instantly** | ✅ properly connected (verified this session) |
| Edit someone's **departments** | Gates read the JSON live → next request sees it | ✅ connected — with trap R2 below |
| Make someone a **department lead** | You type their NAME; the save-signal resolves it to a member LINK (unique match; ambiguity keeps the old fallback so nothing narrows) | ✅ since 29 Aug (was trap R1) |
| **Rename a member** (marriage, spelling fix) | the links hold their powers, and the displayed lead names update themselves | ✅ since 29 Aug — proven live on a real lead |
| Create a **new department** in HR | It exists as data — but **no gate knows it**: Content, Finance, Nimble, Webinar are hard-coded names in code. A new "Design" dept grants nothing anywhere until a developer writes a gate | ❌ **R3** |
| Grant **webinar capabilities** (WebinarAccess) | gate honours them, and the portal entry appears on the person's next app load (profile serializer translates capabilities to sidebar codenames) | ✅ verified 29 Aug (R4 was already wired) |
| Grant `can_publish_articles` / other per-user perms | user_permissions m2m → cache-flush signal → instant | ✅ |
| Grant a **mailbox** | gate honours it instantly (fixed this session) | ✅ |
| **Offboard** someone | user inactive → every token dies next request; all six mechanisms moot | ✅ (verified live) |
| Run `sync_role_permissions` after editing defaults | ADDITIVE only, by design — and the drift is now visible: `--report-drift` lists every group's extras | ✅ since 29 Aug (R5) |

## 4. The gaps, named and ranked

### R1 ✅ FIXED 29 Aug — leadership is now a LINK (deployed + proven live: renamed a real lead, powers survived, display followed; 11 depts backfilled, 0 ambiguous; regression across all 70 members: zero unintended changes)

#### The original finding
`led_department_names` compares `member.candidate_name` to
`HRDepartment.lead_name` **as lower-cased strings**. A rename, a trailing
space, "Md." vs "Mohammed" — and the person silently stops being a lead:
loses team scope, content publishing, webinar-lead powers, Nimble lead
access. Nothing errors; things just stop appearing. **This is almost
certainly the class of bug you have been noticing.**
**Fix:** make the lead a real link — `lead` ForeignKey → OnboardingSubmission
(keep the name fields as display-only). One migration, update
`led_department_names` to read the FK, backfill by matching once. Every gate
downstream is already reading through that one function, so one fix heals
all of them.

### R2 ✅ FIXED 29 Aug — team scope + webinar lead check normalized; the webinar gate now resolves through access.py (one source of truth). Real repair surfaced: the CONTENT/Content split had silently shrunk one lead's team from 28 to 7

#### The original finding
Content/Finance/Nimble gates compare **case-insensitively**; the webinar
portal's `PORTAL_DEPTS` uses **exact spellings** ('Webinar', 'Workshop',
'Workshops', 'Webinars' — the tuple itself shows the workaround). A member
put in dept "webinars " (lower/extra space) passes some gates and fails
others.
**Fix:** one `normalize_dept()` helper used by every gate; even better, R3.

### R3 ❌ Departments are data, but access is code — DECISION-READY (researched 29 Aug)
HR can create any department; only the hard-coded ones mean anything.
There is no place to say "this new department grants access to X".

#### What your 12 real departments get TODAY (researched against the gates)

| Department (as in HR) | Feature access it grants today | Via |
|---|---|---|
| CONTENT | Articles (draft) + Content Calendar | hard-coded `content` match (case-insensitive → works) |
| Webinar / WORKSHOP | Webinar portal (view) | hard-coded portal list |
| NIMBLE | Nimble monitor | hard-coded `nimble` match |
| FINTIES | nothing — **CORRECT, ruled by the user 29 Aug**: FINTIES and Finance are different departments, so FINTIES must not grant the finance tier. The finance gate's `finance` department name is reserved for a real (restricted) Finance department if one is ever created; until then, finance access is role/superuser-based on purpose |
| FOREIGN POLICY INDIA · THE BHARAT AGE · SOCIAL MEDIA · Linkedin · GRAPHIC · Tech · HR | no feature gate (Docs-page visibility only) | — |

#### The decisions that are yours (Q1 answered 29 Aug)
1. ~~FINTIES → finance?~~ **Answered: NO — different departments.** Recorded
   in the table above; no code change needed, the gate was right all along.
2. Should any of the currently-gateless departments grant a feature — and
   which? Today Tech, SOCIAL MEDIA, THE BHARAT AGE, FOREIGN POLICY INDIA,
   Linkedin, GRAPHIC and HR-the-department grant nothing beyond Docs-page
   visibility. Options per department: keep as-is / grant an existing
   feature tier / needs a new feature.
3. When R3's mapping table is built, who may edit a department's access —
   superadmin only (recommended; mirrors how WebinarAccess grants work), or
   HR as well?
4. (New, follows from Q1) Should a real restricted **Finance** department
   row ever be created so the finance gate's department path becomes live —
   or does finance stay role/superuser-only forever? Either is fine; saying
   it out loud prevents a future dev "fixing" the unused path.

#### Implementation sketch (unchanged, ready when you answer)
A small `DepartmentAccess` table (department → feature, tier), edited in the
panel, consulted by the gates before the legacy hard-coded names — the
`WebinarAccess` capability table already proves the pattern here.

### R4 ✅ ALREADY WIRED (verified 29 Aug) — capability grants surface through the profile serializer's codename translation; the person sees the portal on next app load. The audit's claim was based on a memory note predating that fix

#### The original finding
The grant is honoured by the API, but the person sees no entry until the
bridge step runs; to the granting admin it looks broken.
**Fix:** on WebinarAccess save, trigger/ensure the bridge automatically, or
surface "pending first login" in the grant UI so it stops looking broken.

### R5 ✅ FIXED 29 Aug — `sync_role_permissions --report-drift` lists every role group's extras beyond defaults (report-only, strips nothing)

#### The original finding
Removing a permission from a role's defaults never removes it from members
who already have it. Deliberate (protects hand-granted extras) but nowhere
stated in the panel.
**Fix:** document in the panel UI + a `--strict` flag on the sync command
that reports (not strips) drift.

### R6 (observation, not a bug) Six mechanisms is three too many
Every new feature must choose which mechanisms to honour, and each choice is
another chance for "role given but not connected." The direction that ends
this class of bug: **every gate goes through `access.py`** (most already
do), leads become FKs (R1), departments get their mapping table (R3), and
feature grants keep the WebinarAccess capability pattern (already the best
design in the codebase).

## 4b. `sync_role_permissions` — proper reference (researched 29 Aug)

What the command actually does, so nobody has to re-derive it from code:

- **Additive by design**: grants each role group its defaults; **never strips**
  — hand-granted per-user extras and deliberate group extras survive re-runs.
- **When it runs**: at member provisioning, on role edits in the Team
  Directory, and manually via `manage.py sync_role_permissions`.
- **`--report-drift`** (added 29 Aug): lists what each group holds beyond its
  defaults, changing nothing. Current known drift: Advisory/Admins +92 —
  the deliberate Media-Showcase grants from 28 Aug.

The role → default-permission sets (from `role_permissions.py`):

| Group | Defaults |
|---|---|
| Interns / Members / Contractual | `view_project` only — self-service needs no permissions (gated by scope) |
| Team Leads | HR view set + manage own team's attendance & tasks + create/manage own-team projects |
| HR | HR view set + manage members, leave, offboarding, assets, tasks, departments — **no** project creation, **no** advisory oversight |
| Advisory | everything HR has + org-wide project ownership; advisory-only views additionally gate on the role itself |
| Admins | same defaults as Advisory; real power comes from `is_superuser`, set separately by the superuser role |

Row-scoping (who sees WHICH rows) is not in these permissions — it comes from
`access.get_access_scope` (all / team / self), so two people with identical
permissions still see different data.

## 5. Target shape (one picture)

```mermaid
flowchart LR
  TD[Team Directory edit] --> PR[portal_role] --> G[Django Group + is_superuser\n_sync_member_group ✅]
  TD --> DEP[assigned_departments]
  HRD[Department editor] --> LEADFK[lead = FK (R1 fix)\nnot a name string]
  HRD --> DACC[DepartmentAccess map (R3)\ndept → feature tier]
  GR[Grant screens] --> CAP[capability tables\nWebinarAccess · Mailbox · perms]
  G & DEP & LEADFK & DACC & CAP --> AC[access.py — the ONE resolver]
  AC --> ALL[every feature gate]
  AC -.cached in Redis,\nsignal-flushed ✅.- ALL
```

## 6. Implementation status (updated 29 Aug)

**R1, R2, R5 implemented, tested and deployed; R4 verified as already wired.** Nine live edge tests pass (rename survival, ambiguity → fallback preserved, lowercase portal dept, link clearing, cleanup); before/after snapshot across all 70 members shows zero unintended access changes. **Remaining: R3 only** (departments-as-data access mapping) — a design feature needing product decisions on which department grants what; the WebinarAccess capability table is the pattern to copy. Suggested order when
resuming: R1 (FK leads — heals the silent-loss class everywhere at once) →
R2 (normalize, trivial) → R4 (grant visibility) → R3 (department mapping,
a design step) → R5 (documentation + report flag).
