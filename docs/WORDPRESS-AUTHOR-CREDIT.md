# WordPress author credit

Updated 29 September 2026. The automatic-credit baseline was deployed on 28 September at `https://admin.tiesverse.com/wordpress/users`. The super-admin post-author override was deployed on 29 September at `https://admin.tiesverse.com/wordpress/posts`.

Release evidence and recovery steps: [28 September author-credit release](2026-09-28-WORDPRESS-AUTHOR-RELEASE.md), [29 September author-override release](2026-09-29-WORDPRESS-AUTHOR-OVERRIDE-RELEASE.md), and [29 September author-search release](2026-09-29-WORDPRESS-AUTHOR-SEARCH-RELEASE.md).

## What caused the shared byline

`config/wordpress_proxy.py` authenticates upstream requests with the shared server-side WordPress Application Password. The editor did not send the post's actual `author` field when creating content. WordPress therefore defaulted to the authenticated service account.

The old draft-only path added `tv_author_name` metadata and sometimes changed the excerpt to `Draft by ...`. That was not a WordPress user identity and did not correct the published author.

## How the connection works

1. An administrator creates the person's portal account through User Management, or HR provisions their member account through the existing onboarding workflow.
2. Articles & Reports > Authors lists the portal accounts in the operator's permitted directory.
3. The server matches the portal account's email against authenticated WordPress users. The match is exact and case-insensitive, not a display-name, username or partial search match.
4. If the same email already exists in WordPress, the connection appears automatically. No separate WordPress password is collected and no background synchronization is needed.
5. If it does not exist, a content lead or administrator can explicitly select Create author. The server creates a WordPress Contributor with the same email and a random password. It does not copy the portal password or create an Administrator/Editor role.
6. The writer creates their draft. The server sends that person's WordPress author ID.
7. A lead reviews and publishes the draft. An ordinary update omits `author`, preserving the original byline.
8. Writers, leads and ordinary administrators see read-only credit. Only super admins can explicitly choose an existing WordPress author for an article/report. Leaving the default choice unchanged preserves automatic credit on new posts and the original byline on edits. The server rejects non-superuser body overrides and all query-string author overrides.

Routes:

| Route | Purpose |
| --- | --- |
| `/wordpress/users` | Authors directory, create a missing Contributor profile, edit public author name |
| `/wordpress/posts` | Articles/report posts with automatic credit and an explicit super-admin-only override |
| `/accounts/users` | Portal identity, account status, email and permissions |
| `/api/wordpress-authors/` | Authenticated GET directory and scoped POST author actions |

The existing `/wordpress/users` URL stays valid. The navigation label is now Authors. Writers can see their own connection. Managers can create missing profiles or change public names. Portal-account CRUD remains administrator-only and is linked from Authors.

## Credit and permissions are separate

The shared server credential is still the integration's transport login. The credited `post.author` is the individual WordPress account. An author profile does not grant access to the Tiesverse admin or change the person's portal publishing permissions.

Content writers remain draft-only. They cannot publish, delete, select another author's identity, change another person's draft, or edit already published/private/scheduled posts. Publishing permission alone does not grant directory management. The Authors manager requires full article access plus a Content lead role, delegated access-management permission, or superuser status.

Non-admins cannot use the raw WordPress proxy to create administrators or read the full WordPress user directory. Exact route checks reject prefix/path traversal tricks and `rest_route`/`_method` query overrides.

Missing, duplicate or invalid portal emails and ambiguous WordPress matches prevent automatic credit on new publication. They never fall back to the shared integration account. A super admin can instead explicitly select an eligible existing WordPress author, even without their own connected profile. Existing edits that do not change a byline deliberately preserve it, even if its author is not currently in the active directory.

An administrator can edit account email only in User Management. The server verifies the email against WordPress again on each automatically credited new post and draft-writer update. A stale UI connection cannot bypass this check. Author-profile management alone does not allow selecting or changing a post's byline.

## Super-admin exception

The permission is the authenticated Django user's `is_superuser`, not `is_staff`, a browser/JWT role claim, publishing access, or the Authors directory's `can_manage` flag. The directory returns `can_select_author` and, only for super admins, a list of eligible WordPress authors with public ID, name, slug and link. Each directory member includes `problem_status` so the editor can distinguish an own-account identity problem (409) from a WordPress/provider failure (5xx) without parsing text. An explicit eligible author is independent of the super admin's own email and may be selected even when that email is invalid or duplicated; provider failures still block the override.

Only JSON writes to WordPress `posts` gain the exception. Pages, raw profile creation and other routes are unchanged. The selected ID must be a positive JSON integer. Each explicit selection uses a fresh authenticated edit-context WordPress user lookup and requires the `edit_posts` capability. Contributors without published posts and custom roles with that capability qualify. Subscribers, unknown IDs, stale permissions and malformed/provider-failed lookups cannot be forwarded as a post write.

The editor's default option sends no `author` field. A super admin's explicit choice sends the integer ID. Resetting the choice restores automatic credit or keeps the current byline. Missing automatic connections still block new posts until an explicit eligible author is selected or an administrator creates a profile in Authors. Nothing is bulk-created.

The super-admin picker displays public author names without WordPress slugs or numeric IDs next to them. A name search filters the choices, while retaining any current selection until the admin explicitly changes it. The selected value is still the WordPress user ID, not the display text. Pages and non-super-admin editors have no search or author selector.

Reassigning a draft also changes writer ownership: the new credited writer can edit it under the existing draft rules, and the old writer no longer can. Published/private/scheduled posts remain unavailable to draft-only writers. Changing a post's credited author does not alter either person's portal email, WordPress name, password, role or permissions.

Verification on 29 September: 113 Django tests pass across author credit and existing social publishing, both locally and in the isolated production candidate. Browser fixtures cover the editor in ten account/provider states at 1440, 390 and 320 px, including automatic defaults, explicit credit, unchanged legacy bylines, missing/invalid/duplicate own identities, failed directory loading, provider failures, read-only controls for non-superusers and compatibility with the old directory response for connected users. The Vite production build passes. Targeted lint on Posts.jsx still reports three errors present before this update: unused `articleAccess`, the existing load effect rule and unused `saved`. These are not new author-control errors. Live browser checks confirmed the Posts selector and read-only Pages credit at 1440 and 390 px. No live WordPress post or user was written during release verification.

The admin API was updated before the frontend bundle. The old editor ignores the new directory fields, while the new editor still permits automatic credit for connected users if it briefly receives an old directory response. The author selector appears only after the server returns the super-admin capability. Verify one rights-cleared draft with a real WordPress user before using the override on published content.

## Related profile security fix

The existing self-profile PUT endpoint used the administrator's full `UserSerializer`. An authenticated caller could submit email, password and privilege fields through that route. This also made an email-based author connection unsafe.

`SelfProfileUpdateSerializer` now accepts profile preferences and an unchanged account email only. It rejects permission, role, username, password and email-identity changes. Existing preferences still save. Password changes remain on the OTP-protected workflow, and administrators retain identity management through the superuser-only users API. The profile screen's email is read-only.

The profile security fix was deployed with the author-credit release.

## Deliberate limits

- WordPress core stores one primary author per post. This change provides that real account byline, not multiple coauthors or a separate public "Edited by" field.
- Calendar writer/editor assignments and draft-link handovers are unchanged. A task assignment does not establish authorship automatically. Multiple assignees make that inference ambiguous.
- Existing posts are not reassigned automatically. A super admin can explicitly correct individual bylines. Bulk corrections still require a separately reviewed migration. Old draft-name metadata is not treated as proof of identity.
- The separate Tiesverse Blog and structured Research Report systems have their own author models and are not replaced by this WordPress integration.
- WordPress themes must display their native author/byline. This change assigns the real WordPress identity but does not redesign the public website or guarantee that a theme shows it.
- Name changes affect the WordPress author's public identity across their old posts too. Existing WordPress email, roles, username and password are not changed by the rename action.
- Each author/profile request is interactive. There is no daemon, polling loop or new worker RAM allocation. Directory reads have bounded pagination and connection/read timeouts. No schema migration is required.
- WordPress account creation is an explicit external write and can run site-specific WordPress hooks. The interface requests confirmation. This implementation does not intentionally send portal credentials or announcement emails.

## Baseline verification, 28 September

- All 92 tests pass: 44 author/profile regression tests and 48 existing social-publishing tests. The author suite exercises real Django identity/permissions and HTTP handlers with a mocked WordPress transport. It does not publish to the live WordPress site.
- Local Playwright tests exercise manager and writer views at 1440 px and 390 px, including profile creation, rename, preserving the writer during lead publication, automatic read-only credit on new drafts, missing connections, provider errors and horizontal overflow.
- The new Authors component and WordPress API helper pass ESLint. Existing lint errors in Posts, ProfileSettings, UserManagement and Sidebar were compared against HEAD and are unrelated to this change.
- The frontend production build and Django system checks pass.
- A read-only live WordPress `users/me?context=edit` request returned HTTP 200 and confirmed `list_users`, `create_users`, `edit_users`, `edit_others_posts` and `publish_posts` capabilities for the integration account. No live user or post was created/updated during verification.
- The staged production candidate passed the same 92 tests and its frontend build. Both entry documents and 220 JavaScript assets were checked before promotion.
- Real authenticated live manager, connected-writer and unlinked-writer views passed at 1440 px and 390 px. The connected writer's name was filled automatically in the read-only editor. Unlinked writers could not save a new post. These checks made no WordPress writes.
- All 11 shared public API checks passed before and after deployment. Main-site browser checks covered 46 routes at two widths before and after, with no script failures or runtime errors. A separate repeat confirmed the full information-warfare report rendered at both widths.

## Administrator setup still required

The deployment check found 46 active portal users with article access. Only three had a usable same-email WordPress identity. The remaining 43 need profile setup or identity correction. Two article-access portal accounts share an email; the duplicate must be resolved in User Management before linking or creating their author profiles.

The user explicitly chose to leave profile creation to administrators. No WordPress users were bulk-created or renamed during deployment.

1. Open Articles & Reports > Authors.
2. Correct missing/invalid/duplicate account email problems in User Management, using the person's actual unique email. Do not edit another person's identity just to bypass a duplicate warning.
3. For an eligible writer with no matching WordPress user, select Create author and confirm creation of the same-email Contributor profile.
4. Existing same-email WordPress users connect automatically. Check the public name and correct it if necessary.
5. The writer can then create a draft. The server assigns their identity automatically; writers still have no author selector.

Run backend tests:

```powershell
venv/Scripts/python.exe manage.py test accounts_app.test_wordpress_authors content_app.test_social content_app.test_social_automation --noinput
```

Run focused frontend lint and build:

```powershell
npx eslint src/pages/WordPress/Authors.jsx src/pages/WordPress/wpApi.js
npm run build
```

Frontend preview: `http://127.0.0.1:5182/wordpress/users`. It requires the local API configured by `VITE_API_URL` and a local portal login. Local WordPress credentials are currently absent, so live author fetching from this machine is not configured. Browser fixtures used for the UI tests are test-only and are not installed as a login bypass. The production connection's permissions were verified separately without copying its credentials locally.

## Baseline release checklist, 28 September

- [x] Trace the shared-account attribution to the actual WordPress post author field.
- [x] Add same-email author matching and explicit Contributor creation.
- [x] Preserve the original author during lead review/publication.
- [x] Remove manual author selection and reject API author overrides for all roles.
- [x] Enforce writer ownership and prevent impersonation/admin-route bypasses.
- [x] Restrict self-profile writes so email matching cannot be forged through profile settings.
- [x] Test desktop/mobile workflows and existing social-publishing behavior.
- [x] Confirm production integration capabilities through read-only access.
- [x] Review portal email duplicates and writers missing a WordPress profile; record the administrator-managed setup decision.
- [x] Back up affected production source, databases and frontend entry documents/assets.
- [x] Deploy only the admin feature and profile security fix. Leave Hostinger website files, nginx, databases and social-worker configuration unchanged.
- [x] Install new assets before replacing entry documents and retain old hashed assets for existing tabs.
- [x] Fully restart the admin application and verify existing public API reads, event/join/form pages and social publishing.
- [ ] Administrators correct duplicate emails and create missing WordPress author profiles.
- [ ] On a rights-cleared test draft, verify its real WordPress author before and after lead publication. Clean up only that test draft with approval.
- [ ] Confirm the live WordPress theme displays the credited person's byline.

## WordPress references

- [Posts REST reference](https://developer.wordpress.org/rest-api/reference/posts/): native `author` IDs on create/update.
- [Users REST reference](https://developer.wordpress.org/rest-api/reference/users/): authenticated edit-context email, user creation and public name updates.

Source matching follows these APIs. Google indexing, reader engagement and editorial-credit policy are separate from assigning a WordPress author.
