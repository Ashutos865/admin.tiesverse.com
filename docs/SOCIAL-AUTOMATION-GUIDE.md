# Instagram to YouTube automation guide

Date: 28 September 2026.

Social Publishing, including username sources, AI metadata, and timing controls, is deployed at `https://admin.tiesverse.com/content/social`. The limited worker is running. Publishing remains disabled with no connected accounts or AI key. See [the current release record](2026-09-28-SOCIAL-AUTOMATION-RELEASE.md) and [the implementation checklist](SOCIAL-AUTOMATION-CHECKLIST.md).

## Pipeline

A route connects one Instagram source to one YouTube destination. One source can feed several channels, and one channel can receive from several sources. Discovery reads each source once per pass and creates independent destination jobs. Only posts newer than activation are eligible. Connecting an account does not import historical posts.

The worker discovers posts, generates metadata, fetches fresh media when due, renders photos/carousels or normalizes videos with FFmpeg, and uploads through Google OAuth. It records the returned YouTube ID. Paused/disconnected routes stop uploads. A pause skips pending rows, preserving the earlier feature's behavior; re-enabling sets a new-post cutoff at that time.

FFmpeg converts media; it does not scrape Instagram. Instaloader reads public profiles and post metadata. Public access can fail because Instagram requires login, blocks the server IP, rate limits requests, or makes an account private. The admin shows that failure. No paid downloader, proxy service, CAPTCHA bypass, or Instagram password store is included. The official API remains an option for accounts needing authorized access. [Instaloader module documentation](https://instaloader.github.io/as-module.html).

## First setup in the admin

1. Open Content Calendar > Social Publishing > Connections & routes as a superuser.
2. Enter an Instagram username/profile URL in the public-source form. It is marked not checked until a worker successfully reads it. Alternatively, configure Meta and connect an owned professional account through the official API.
3. Configure Google OAuth below, then connect each intended YouTube channel.
4. Add a route. Open its clock control. Set niche/voice, AI choice, visibility, and automatic or manual approval. Confirm publishing and retained-audio rights before automatic approval.
5. Leave Custom timing off for delivery after detection/preparation. The check interval defaults to five minutes. For optional timing, set an absolute start or editable delay, a gap in hours, and an optional end. Enter dates in the displayed browser timezone; the server stores UTC.
6. Under Automation, enter the OpenRouter key and choose `openrouter/free` or a specific `:free` model. Save the prompt and usage caps. Enable automation after the server worker and accounts are ready.
7. Enable the route and test privately. Inspect the actual video, correct channel, metadata, and audio in Studio before unattended publishing.

Add further accounts/routes the same way. Editing timing does not change the new-post cutoff. Recalculate times for queued posts replaces existing pending dates with the new sequence. Otherwise, recorded dates stay and the worker enforces the route start/end and actual upload gap.

Approval, AI, audio, audience, and visibility choices apply to newly discovered jobs. Existing rows keep their recorded policy and can be reviewed separately. The explicit pending-date recalculation updates their dates, not their publishing permissions.

## Get Google/YouTube credentials

1. Sign in to [Google Cloud Console](https://console.cloud.google.com/) and create/select the dedicated OAuth project.
2. In APIs & Services > Library, enable **YouTube Data API v3**. No unrelated paid service is needed.
3. In Google Auth Platform, set branding, support/developer contacts, and audience. For external Testing, add the channel owner's Google account as a test user. Testing tokens for these scopes can expire after seven days; sustained operation needs the appropriate production/verification setup.
4. Configure `https://www.googleapis.com/auth/youtube.upload` and `https://www.googleapis.com/auth/youtube.readonly`. For first comments, also configure `https://www.googleapis.com/auth/youtube.force-ssl`. [Google web-server OAuth](https://developers.google.com/identity/protocols/oauth2/web-server), [comment permissions](https://developers.google.com/youtube/v3/docs/commentThreads/insert).
5. Create an OAuth client of type **Web application**. Register the exact Authorized redirect URI shown in the admin's Google / YouTube app settings. Production should show `https://admin.tiesverse.com/api/content/social/oauth/youtube/callback/`. For local testing, register that instance's exact backend callback too. Scheme, hostname, port, path, and trailing slash must match.
6. Enter the **Client ID** and **Client secret** in Connections & routes > OAuth app settings > Google / YouTube. Save. A normal API key or service account cannot authorize a channel upload.
7. Click YouTube to connect. If comments are wanted, check Include comment access first. Sign in to Google, select the intended channel/Brand Account, and grant access. The server checks for one channel and stores its refresh token encrypted.
8. Repeat for further channels. Check each displayed name/ID before creating routes. A channel connected without comment permission must be reconnected with that option for first-comment publishing.
9. Check quotas and Google's upload restriction. New unaudited upload projects can be restricted to private videos even when Public is requested. OAuth consent verification and upload compliance audit are separate. Enable `SOCIAL_YT_PUBLIC_ALLOWED=1` only after that restriction is lifted. [YouTube upload documentation](https://developers.google.com/youtube/v3/docs/videos/insert).

Changing an OAuth app disconnects its OAuth accounts and pauses their routes. Public Instagram sources need no Meta app and are unaffected by Meta app changes.

## Enter the free AI key

1. Sign in to [OpenRouter](https://openrouter.ai/) and create a key under [API keys](https://openrouter.ai/settings/keys).
2. Enter it in Social Publishing > Automation > OpenRouter metadata > API key. It is encrypted with the existing server key. The API never returns the secret.
3. Use `openrouter/free`, or an available model ending in `:free`. Specific models are checked against current listed prices. Paid IDs are rejected. No paid fallback model, tool, browsing plugin, or image request is sent.
4. Set the daily cap to the actual account allowance. Defaults are twenty AI attempts/day and twenty upload attempts/month. Failed provider requests still count against the local attempt budget.
5. Free capacity, availability, and quotas vary. A 402/429/server failure waits, normally fifteen minutes. The local daily cap waits until the next UTC day. Invalid keys/malformed outputs go to review. Check the live account allowance. [OpenRouter limits](https://openrouter.ai/docs/api_reference/limits), [API quickstart](https://openrouter.ai/docs/quickstart).

OpenRouter is the implemented provider. Another provider needs its own adapter and a confirmed no-cost policy. The design requires no new subscription/server; existing VPS bandwidth and storage still count toward its hosting plan.

## Metadata prompt

The supplied creator prompt is a useful editorial starting point. The worker uses JSON instead of labeled prose so fields can be mapped reliably. It uses `needs_review` instead of asking an interactive question, accepts optional visual context, and avoids forcing irrelevant tags/long hashtag lists. Titles cannot guarantee clicks or ranking.

YouTube says titles, thumbnails, and descriptions matter more for discovery than tags. Tags mainly help with misspellings. Hashtags should relate directly to the video; the three-to-five limit here is an editorial choice, not a platform requirement. The prompt therefore favors accurate opening lines and topic relevance over filling a quota. [Tag guidance](https://support.google.com/youtube/answer/146402?hl=en), [hashtag guidance](https://support.google.com/youtube/answer/6390658?hl=en).

The default prompt is in `content_app/social_prompts.py`, editable under Automation. Keep these keys:

```json
{
  "needs_review": false,
  "review_reason": "",
  "title": "Primary title under 60 characters",
  "alternate_titles": ["Alternative one", "Alternative two"],
  "description": "Three short factual paragraphs, without source links or hashtags",
  "tags": ["broad relevant phrase", "specific search phrase"],
  "hashtags": ["#RelevantTopic", "#SpecificTopic"],
  "first_comment": "An optional short question or observation"
}
```

The prompt keeps simple language, banned phrases, no invented facts, and no em dashes. Route niche/voice are separate instructions. Captions and visual summaries are source data. The model does not see the video/images; vague captions need operator context. A one-line summary in the queue goes into the next generation request.

Generated titles/alternatives must be shorter than sixty characters. Tags fit YouTube's 500-character total, including separators/quoted multiword tags. Up to five relevant hashtags are accepted. The application appends hashtags and one source link to a UTF-8-bounded description. Manual editing is available before approval. Tags are sent to `snippet.tags`, not just visible text. [YouTube video metadata](https://developers.google.com/youtube/v3/docs/videos).

First-comment posting is optional and requires separate permission. Private/made-for-kids uploads retain the draft. Uncertain comments are never retried automatically; a comment failure does not undo a recorded video. Comment pinning is not implemented.

## Timing and reliability

- Default: check every five minutes, generate required metadata, and process approved posts. The 5-10-minute low-volume target depends on access, account count, backlog, AI, rendering, and YouTube. It is polling, not an Instagram upload webhook.
- Discovery: check up to two sources per pass, then rotate to other due sources. Recent successful checks wait for the configured interval. Failed sources wait at least fifteen minutes unless an operator explicitly requests a check.
- Delay: start after an editable delay or at an absolute date. Discovery can collect eligible posts while uploads wait. An end time closes the upload window.
- Gap: reserve route slots and enforce spacing after the last actual successful upload. Overdue posts do not upload in a burst on that route. Routes have independent gaps, even when sharing a channel.
- Individual dates: schedule a review/approved post separately. Route boundaries/gaps still apply. Pending-date recalculation intentionally replaces existing unuploaded dates.
- AI: required-AI posts wait until validated output is ready. Missing context goes to review. Capacity failures stay within the free-only policy.
- Uploads: after a YouTube insert begins, automatic re-upload is blocked. Check Studio and resolve with its existing video ID. A worker file lock prevents two workers on the same host.

## CPU, RAM, and media

OpenRouter runs the model, so the VPS does not allocate a local language model. The worker sleeps when idle, handles one media job at a time, bounds public scraping to forty-five seconds, and limits FFmpeg to one video/filter thread. The mail scheduler no longer performs Instagram discovery.

Each media download has a ninety-second elapsed limit and network timeouts. Rendering has a twenty-minute job budget, with at most ten minutes per FFmpeg command. Google HTTP calls time out after sixty seconds, and upload chunks have an overall fifteen-minute budget checked between calls. A stalled upload requires Studio reconciliation, not a second insert.

Output is 720 x 1280 H.264, preserving the whole source frame with padding. Images last four seconds. Caps: 300 MiB input/job, 200 MiB output, three-minute combined duration, and at least 2 GiB free disk. Audio retention needs configuration/rights confirmation; mixed carousels currently render silently. Temporary files are cleaned after success/failure. Fresh URLs are obtained when due rather than stored for a ten-day wait.

RAM/CPU depend on source dimensions, duration, carousel size, and FFmpeg build. The earlier VPS snapshot showed 2 vCPU/about 8 GiB RAM; it is not a benchmark of this extension. Start with one worker. The example service limits it to 80% of one CPU and 1200 MiB RAM. An OS memory limit can terminate a large job; it does not prove every input fits. Measure representative posts before choosing final limits.

Fan-out is not free processing: one Instagram post sent to three channels creates three metadata requests and upload jobs, with separate route policies. They run sequentially. Larger account/channel sets can exceed daily AI caps or the five-to-ten-minute target even though Instagram discovery is shared by source.

## Server release and worker

1. Back up source, frontend, and SQLite databases. Install updated requirements and FFmpeg/FFprobe on the existing VPS.
2. Keep the existing `SOCIAL_TOKEN_ENCRYPTION_KEY` unchanged. It encrypts OAuth credentials and the AI key. Keep `SOCIAL_YT_PUBLIC_ALLOWED=0` for private tests.
3. Apply `python manage.py migrate content_app 0015 --database=turso_db`. Fields/config are additive. No secrets are copied or printed.
4. Build/upload the complete admin frontend. Upload hashed assets before replacing entry HTML. Check desktop/phone. Restart admin and scheduler services after the backend update.
5. Install one social worker service under the existing admin's non-root user/group. Replace `ADMIN_USER`/`ADMIN_GROUP` and confirm the venv. The project lives at `/opt/admin`.

```ini
[Unit]
Description=Tiesverse social publishing worker
After=network-online.target

[Service]
Type=simple
User=ADMIN_USER
Group=ADMIN_GROUP
WorkingDirectory=/opt/admin
EnvironmentFile=/opt/admin/.env
ExecStart=/opt/admin/venv/bin/python manage.py run_social_worker
Restart=on-failure
RestartSec=30
Nice=10
CPUQuota=80%
MemoryHigh=768M
MemoryMax=1200M
TasksMax=64
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

6. Confirm service startup while automation is off. Configure accounts/key and enable one private route. Inspect Studio and measure `MemoryCurrent`, `MemoryPeak`, and `CPUUsageNSec` with `systemctl show SERVICE`, plus process monitoring while rendering. Check disk/bandwidth too.
7. Test a rights-cleared Reel, photo, and carousel. Stop automation in the admin for unexpected behavior. Public mode still requires Google's confirmed audit flag.

Local verification:

```powershell
cd admin
.\venv\Scripts\python.exe manage.py test content_app.test_social content_app.test_social_automation --noinput
.\venv\Scripts\python.exe manage.py migrate content_app 0015 --database=turso_db
.\venv\Scripts\python.exe manage.py run_social_worker --once
cd frontend
npm run build
```

Tests use isolated databases/mocked providers and real local FFmpeg where installed. They cannot establish anonymous access, OAuth approval, AI output quality, or live uploads without the accounts/key.

## Local verification results

- 47 focused backend tests passed, followed by the added settings/worker-state regression test, which also passed. This covers 48 distinct tests.
- The real local FFmpeg photo test produced an MP4 from two photos.
- Django system checks and migration drift check passed. Migration 0015 was applied locally only.
- Targeted social-page ESLint and the production frontend build passed. The build still reports an existing large admin bundle warning.
- Playwright checked 1440-pixel desktop and 390-pixel phone layouts with mocked providers. Public-source entry, AI generation request, editable ten-day delay/five-hour gap, route controls, and clearing the AI-key field after save passed. No page errors or horizontal document overflow were detected.
- The local worker command exited with no publication processed while automation was disabled. No live provider credentials or accounts were used.
- Local URL: `http://127.0.0.1:5181/content/social`, using the existing local admin login.

Representative VPS media measurements and end-to-end private provider uploads remain separate steps.

Production release is now complete. All 48 backend tests also passed on the staged VPS source, including the real FFmpeg photo render. The live admin UI passed authenticated desktop/phone checks. Main-site checks passed 44 times before and 44 times after promotion, and 11 shared public APIs remained healthy. The idle worker used about 80 MiB RAM, with a 50% quota on one CPU and a 1200 MiB hard memory limit. Representative live media benchmarks and private provider uploads still need the actual accounts/key.

The installed service is versioned at `deploy/tiesverse-social-worker.service`. It uses `/opt/admin/.venv` and currently matches the existing admin service's root owner, with capability removal and filesystem restrictions. The non-root example above is a future hardening target, not the current installed owner. Moving ownership requires a separate database/lock permission migration.
