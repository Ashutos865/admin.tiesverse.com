# Tiesverse HQ Android updates

The Android client checks for an update on every signed-in app launch. When the
server advertises a higher `version_code`, the client does not render the
workspace. It shows a full-screen required-update flow with live bytes and
percentage downloaded, verifies the APK, and opens Android's installer.

## Server setup

Set this once in the service environment:

```text
APP_APK_PATH=/opt/admin/releases/tiesverse-hq.apk
```

`APP_APK_MANIFEST_PATH` is optional. By default it is
`/opt/admin/releases/tiesverse-hq.apk.json`.

The release directory must be readable by the Django service account. The OTA
manifest and its versioned download require the same bearer token as the rest
of the app. A separate stable public URL exists for installing the latest build
on a device that does not have a portal session yet.

## Publish a release

Upload a release-signed APK to a temporary server path, then run:

```bash
cd /opt/admin
.venv/bin/python manage.py publish_mobile_app \
  --apk /tmp/tiesverse-hq-1.2.0.apk \
  --version-name 1.2.0 \
  --version-code 10002 \
  --release-notes "Mandatory updater with verified download progress."
```

The command validates that the input is a non-empty APK/ZIP, copies it to a
temporary file, flushes it, and atomically replaces the live APK. It then
atomically writes the sidecar manifest. The server reads that file on every
update check, so publishing does not require a Django restart.

The authenticated endpoints are:

- `GET /api/content/app/update/`
- `GET /api/content/app/update/download/`

The public bootstrap endpoint is:

- `GET /api/content/app/latest.apk`

It always serves the current signed APK with a SHA-256 checksum, ETag, and
`Cache-Control: no-store`. Do not publish debug-signed builds to this path.

The manifest contains an exact byte size and SHA-256 checksum. The app also
checks the package name, version code, and signing certificate before invoking
Android's installer. A bad or unreachable update server fails closed: the app
shows Retry and does not expose the workspace.

## Release rule

Every update must have a higher integer `version_code` and must be signed by
the same release key as the installed app. Never publish a debug-signed APK.
Roll forward with a newer version code instead of trying to downgrade.
