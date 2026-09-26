# Webinar reminder release: 26 September 2026

## Participant send

- Event: The Indus Water Debate : Rewriting India's Story (event ID 23).
- Session start checked against production: 26 September 2026, 4:00 PM IST.
- Manual send finished at 2:45:42 PM IST.
- Audience: 20 distinct confirmed participants, comprising 5 paid seats and 15 confirmed free seats.
- Excluded: 5 pending registrations. No confirmed addresses were on the application or SES suppression lists.
- Messages sent individually with a one-second pause between recipients.
- Provider result: 20 SES acceptances, 20 message IDs, zero send failures.
- Audit context: `reminder_manual_20260926` in `EmailSendLog`.
- Subject: `Starting in about 75 minutes: The Indus Water Debate : Rewriting India's Story`.
- Button and visible URL: https://www.tiesverse.com/join/the-indus-water-debate-rewriting-india-s-story
- No direct Google Meet URL was included. Recipients are told to enter their registered email on the joining page.
- SES sending was enabled and account health was HEALTHY. DKIM and custom MAIL FROM status were SUCCESS.
- SES acceptance is not proof of Inbox placement. At verification, the application logs still reported `sent`, not independently confirmed delivery or Inbox placement.

## Newly deployed

1. Custom reminder date/time controls, scheduling, cancellation, and status history in Webinar Portal > Webinars & Workshops > event > Emails > Automation.
2. Approximate time remaining in reminder headlines and introductions.
3. Custom scheduler check every 60 seconds; standard reminder check every 600 seconds.
4. Custom reminders respect the event's pause setting and do not send for past events.
5. Reminder template with joining-page instructions, matching button label, and reply address.
6. `webinar_app.0008_webinarreminderschedule`, applied to both database aliases under the existing router.
7. Internal admin entry page's `noindex,nofollow,noarchive` metadata.
8. Frontend source synchronized with the published build, with a release snapshot retained.

The standard automatic 24-hour and 1-hour reminders remain enabled for event 23. No custom reminder was left queued by deployment testing.

## Correction to earlier inventory

Source-file differences alone did not establish whether a frontend feature was live. Before this release, the JavaScript reachable from production's entry page already contained the password-screen redesign, CPU display, and content workload view. The Razorpay paid-registration protection was already present in production backend source. These were preserved, not newly introduced by this release.

## Verification

- Nine focused tests passed in an isolated copy of production backend source, using temporary test databases and disabled dotenv loading.
- Tests cover joining-page URLs, approximate timing, skipping previously sent/suppressed recipients, schedule/cancel, duplicate rejection, paused/past events, invalid times, and authentication.
- Frontend production build passed with the production API URL.
- Production API returned 201 for schedule, 409 for a duplicate, and 200 for cancellation. The enclosing database transaction was rolled back; no test reminder remained.
- Authenticated production HTTP checks returned 200 for profile, webinar access, and reminder automation data.
- Playwright checked the published controls at 1440px and 390px: no page-level horizontal overflow or JavaScript exceptions. Password screens and public joining page also rendered.
- All 249 frontend build files were verified by SHA-256 after installation. Prior asset chunks were retained for existing browser tabs.
- Backend and scheduler services are active. The custom reminder scheduler reported zero errors after multiple runs.

## Operations and recovery

- Backend/source/database snapshots: `/opt/admin/.ops/20260926-release/before/`.
- Frontend build and source snapshots: `/opt/admin/.ops/20260926-release/frontend-build/` and `frontend-source/`.
- Send summary and rendered preview: `/opt/admin/.ops/20260926-reminders/`.
- Deployment scripts and manifests are retained in `/opt/admin/.ops/20260926-release/`.

Gunicorn preloads Django in its master process. A HUP reload initially retained the old model registry and caused API 500s when the new view imported `WebinarReminderSchedule`. A full `systemctl restart tiesverse-admin` resolved this; production browser and HTTP checks passed afterward. The deployment script now uses a full restart for this application. Do not use a worker-only reload for model changes in this setup.

Use retained source and frontend entry-point backups for a code rollback. Do not restore whole database snapshots over new registrations or send logs without reconciling subsequent writes.

DMARC reporting was not changed by this release. No email provider's Inbox placement is guaranteed by DNS authentication or template changes.
