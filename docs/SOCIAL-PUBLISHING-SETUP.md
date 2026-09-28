# Instagram to YouTube: local setup and launch gates

For the new username-source, free AI metadata, and editable timing extension, use [SOCIAL-AUTOMATION-GUIDE.md](SOCIAL-AUTOMATION-GUIDE.md). Those additions are local and awaiting their own release; this document records the earlier OAuth-only deployment.

**Status (28 September 2026):** The admin UI and API are deployed, and the feature code is pushed to GitHub. Server-side credential encryption is configured and migrations through `0014` are applied. Publishing remains disabled; no provider accounts are connected, the VPS does not yet have FFmpeg/FFprobe, and no real provider authorization or upload has been tested. Do not enable discovery or start the worker until the launch checks below pass. See [the release record](2026-09-28-SOCIAL-PUBLISHING-RELEASE.md).

## How it works

- The superuser-only `/content/social` page has a review queue and a Connections & routes tab. One or more Instagram professional accounts and YouTube channels can be connected through their providers' OAuth consent screens. No Instagram or Google password is entered into Tiesverse.
- A route is one Instagram source to one YouTube destination. The same source can have several destinations and a destination can receive from several sources. Each route is disabled until explicitly enabled. Discovery fetches each source once, then creates a separate queue row for every enabled destination.
- Enabling or re-enabling a route sets its start time to *now*. Posts from before that time are not imported. Disabling/disconnecting pauses affected routes and skips unuploaded queue rows. Uploaded history remains visible. A pair cannot be added twice.
- Tokens and OAuth client secrets are encrypted server-side using `SOCIAL_TOKEN_ENCRYPTION_KEY`. The admin API never returns their values. OAuth state expires after ten minutes and can be used once. Instagram long-lived tokens are renewed when nearing expiry; a revoked/expired token needs reconnection. The YouTube refresh token stays server-side.
- Discovery is a short scheduler lane; rendering/uploading is a separate one-job worker. A scheduler pass checks at most two Instagram sources by default, one page (up to 25 posts) each, and rotates fairly by last-check time. `SOCIAL_SYNC_ACCOUNTS_PER_RUN` can be set to 1-4 after measuring the VPS and API latency. More accounts mean a longer detection delay, not an unbounded scheduler run. The worker verifies that the source, destination, and route are still connected before upload. Each Instagram post/channel pair has a unique key. An interrupted upload is held for manual YouTube Studio reconciliation, never blindly repeated.
- Images and carousels are rendered as bounded 720 x 1280 MP4 slideshows with FFmpeg. Videos are normalized. Original audio is removed unless the operator confirms cross-platform rights. Private is the default; public uploads are gated by a separate post-audit flag. A global monthly upload cap and input/output size limits bound work on the existing VPS.

## Required server configuration

1. Back up the admin databases. Install `requirements.txt` and FFmpeg/FFprobe on the existing worker host. Do not start a second worker. Check the host's CPU, RAM, disk, bandwidth, and overage terms before enabling this feature; no new paid service is part of the design.
2. Generate a Fernet key *once*, on the server or a trusted local machine, with `venv/Scripts/python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` (Windows) or the equivalent server venv command. Put the value only in the protected server environment as `SOCIAL_TOKEN_ENCRYPTION_KEY`. Back it up securely: losing or changing it makes stored credentials unusable. Never put it in the frontend, Git, or chat.
3. Set `ADMIN_PORTAL_URL` to the exact admin frontend origin (for example, `https://admin.tiesverse.com`). The OAuth callback sends a result to that origin; a wrong value makes the connection popup appear to finish without updating the screen. Production callbacks must be HTTPS. The API must be publicly reachable at its configured hostname, and its proxy must send `X-Forwarded-Proto: https`.
4. Apply migrations through `0014_socialaccount_last_synced_at` on `turso_db` before exposing the updated admin API. Leave `SOCIAL_PUBLISHING_ENABLED=0`, `SOCIAL_AUTO_APPROVE=0`, and `SOCIAL_YT_PUBLIC_ALLOWED=0` for setup and private testing.

## Provider apps and account connections

1. Create a Meta app with **Instagram API with Instagram Login** for Business/Creator accounts. Request `instagram_business_basic` and register the exact Instagram redirect URI shown in Content > Social publishing > Connections & routes > OAuth app settings. This integration reads only media owned by the connected account, not arbitrary Instagram profiles. A linked Facebook Page is not required for this login route. Meta may require app review or tester roles for accounts outside the app's own roles. [Meta's official Instagram workspace](https://www.postman.com/meta/instagram/folder/6raa77c/instagram-api-with-instagram-login).
2. Create a dedicated Google Cloud **Web application** OAuth client, enable YouTube Data API v3, configure the consent screen, and register the exact YouTube redirect URI shown in the same admin panel. The app requests `youtube.upload` and `youtube.readonly` with offline access. Authorize a single intended channel each time; the callback refuses an ambiguous channel result. Google consent-screen Testing mode can produce short-lived refresh-token access, so verify sustained authorization before unattended operation. [Google web-server OAuth](https://developers.google.com/identity/protocols/oauth2/web-server), [YouTube channel identity](https://developers.google.com/youtube/v3/docs/channels/list).
3. Enter each provider's client ID and secret in the superuser-only OAuth app settings, then use the Connect buttons. Select the correct Instagram account or YouTube channel in the provider popup. Replacing an OAuth app configuration disconnects its accounts and pauses its routes; reconnect afterwards. Never send client secrets, refresh tokens, or passwords in chat.
4. Add the desired Instagram-to-YouTube pairs under Publishing routes. Check both account identities, then enable each route. Repeated syncs do not duplicate a source/channel pair. New routes pick up only future posts. There is no automatic historical backfill.

## Local verification

```powershell
cd admin
.\venv\Scripts\python.exe manage.py check
.\venv\Scripts\python.exe manage.py test content_app.test_social
cd frontend
npm run build
```

The current tests cover duplicate prevention, many-to-many fan-out, new-post cutoff, token encryption, one-use OAuth state, superuser-only secret controls, and route pause/disconnect behavior. They do not prove that Meta/Google will approve these specific apps, that live API fields match the test fixtures, or that the VPS can handle representative media. Run a private live test for one Reel, one photo, and one carousel before a production rollout.

After connection and only with operator approval: set `SOCIAL_PUBLISHING_ENABLED=1`, run `sync_instagram_posts`, review a rights-cleared queue item, and run `run_social_worker --once`. The default video is private. The scheduler only discovers; the uploader must be run as one restricted service with CPU/memory/disk limits. Stop it and disable the flag immediately if there is unexpected load or a provider error.

## Known limits and launch decisions

- YouTube API projects may be restricted to private uploads until Google's required audit. Do not set `SOCIAL_YT_PUBLIC_ALLOWED=1` until that restriction is actually lifted for this project. [YouTube `videos.insert`](https://developers.google.com/youtube/v3/docs/videos/insert).
- The upload quota and the existing hosting plan must be checked with real account/project usage. The default app cap is 20 attempted uploads per month across all routes; the design does not buy quota or extra hosting.
- A YouTube upload interrupted after it starts needs human reconciliation in Studio. The worker does not persist a resumable session across restarts. Rendered MP4 previews and explicit backfill are future work.
- An Instagram token may expire or be revoked; renewal is attempted shortly before expiry, with manual reconnect if it fails. Google revocation also requires reconnect. Account connection status is based on stored credentials, not a continuous live health probe.
- Check music, footage, faces, and sponsor rights separately for YouTube. A license inside Instagram does not automatically transfer. Keep auto-approval off until a documented rights policy exists.
- The existing `get_youtube_refresh_token.py` was for the old single-account local setup. The admin OAuth connection flow supersedes it; do not use its output for the new account store.
