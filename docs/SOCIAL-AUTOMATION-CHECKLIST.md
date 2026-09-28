# Instagram to YouTube implementation checklist

Date: 28 September 2026.

The username sources, AI metadata, and timing controls are deployed. The limited worker is running, but publishing remains disabled with no connected accounts or AI key. See [the deployment record](2026-09-28-SOCIAL-AUTOMATION-RELEASE.md).

## Tasks in order

- [x] Read the existing connections, queue, scheduler, worker, and release record.
- [x] Research Instaloader, OpenRouter free-model limits, YouTube upload OAuth, and comment permissions using primary documentation.
- [x] Add a username/profile URL source needing no Meta app key, with the official API retained as an option.
- [x] Fetch public captions, IDs, dates, and ordered media. Bound public access to a 45-second child process and check the post owner before downloading.
- [x] Add encrypted OpenRouter settings, an editable system prompt, route voice instructions, and per-post visual context.
- [x] Generate a title, two alternatives, description, tags, hashtags, and first-comment draft. Validate before upload.
- [x] Restrict AI selection to free models. Add daily caps and waiting on capacity failures, with no paid fallback.
- [x] Preserve default delivery of new posts. Add optional starts/delays, gaps, end dates, pending-date recalculation, and individual dates.
- [x] Preserve separate routes between multiple sources/channels and the unique post/destination rule.
- [x] Add automatic/manual approval, visibility, audience, audio policy, and optional first comments.
- [x] Move discovery, AI, rendering, and uploads into one worker outside web requests and the mail scheduler.
- [x] Add a worker lock, bounded FFmpeg work, upload caps, and handling for uncertain uploads/comments.
- [x] Finish new regression tests, targeted frontend lint, and desktop/mobile browser checks. 48 distinct backend tests passed; real FFmpeg rendered the photo test; Playwright passed at 1440 and 390 pixels.
- [x] Record results and publish scoped source changes to the existing admin GitHub branch.
- [x] Deploy, apply migration 0015, install FFmpeg/Instaloader, and start one limited worker. Main-site checks passed before and after release.
- [ ] Connect real accounts/key; test one private Reel, photo, and carousel.
- [ ] Measure representative VPS memory, CPU, disk, and processing times before unattended publishing.

## Confirmed requirements

Ten days and five hours are editable examples, not fixed presets. Custom timing is optional. Routes normally pick up only posts newer than activation, check Instagram every five minutes, and upload after required metadata/approval are ready. Five to ten minutes is a normal low-volume target, not a guaranteed deadline.

The operator creates a Google OAuth client, enters its ID/secret in the admin, and authorizes each channel through Google. A Google API key alone cannot upload into a channel. The operator enters the OpenRouter key directly into the admin's password field.

Setup steps, the revised prompt, limits, and release procedure are in [SOCIAL-AUTOMATION-GUIDE.md](SOCIAL-AUTOMATION-GUIDE.md).

## Source publication

Implementation commit `e97882c` and its documentation follow-up `e6605d9` were pushed to `TiesVerse/admin.tiesverse.com`, branch `sync/local-updates-20260927`. The feature-only production release is now deployed. Unrelated Career/MyWork edits and local credential helpers were not included. The workspace-level plan remains local.
