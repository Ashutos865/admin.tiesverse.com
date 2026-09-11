"""Putting a file into the Tiesverse Google Drive.

Reuses the OAuth refresh token already configured for Calendar and Sheets, so
there is no second credential to manage and no service account whose quota and
ownership have to be reasoned about separately. Files land in the Drive of the
Google account that granted the token — hello@tiesverse.com.

About the scope. The token carries `drive.file`, which grants access only to
files this application itself created. That is deliberately narrower than it
first appears and it is the right choice: an invoice uploaded here can be
created, replaced and read back by us, while the rest of that Drive — every
document the organisation keeps in it — stays out of reach of this code
entirely. A wider scope would buy nothing and risk everything.

A consequence worth knowing: a folder made by hand in the Drive UI is not a
file this app created, so we cannot upload into it by id. The invoice folder is
therefore created by this code on first use and its id remembered in settings,
after which everything lands there.

Nothing here is required for Finance to work. When Google is not configured, or
Drive refuses, the panel still accepts a pasted link exactly as before — the
upload is a convenience over that, never a replacement for it.
"""
import io
import logging
import re

from django.conf import settings

logger = logging.getLogger(__name__)

# Only the scope we actually need. See the note above.
DRIVE_SCOPES = ['https://www.googleapis.com/auth/drive.file']

# What an invoice may be. A deliberately short list: these are the things an
# invoice actually arrives as, and refusing the rest keeps somebody from
# quietly using the finance record as general file storage.
ALLOWED_TYPES = {
    'application/pdf': '.pdf',
    'image/jpeg': '.jpg',
    'image/png': '.png',
    'image/webp': '.webp',
    'image/heic': '.heic',
}
MAX_BYTES = 15 * 1024 * 1024        # 15MB — generous for a scan or a photo


class DriveError(RuntimeError):
    """Raised with a message the person at the screen can act on."""


def is_configured():
    return bool(
        getattr(settings, 'GOOGLE_OAUTH_CLIENT_ID', '')
        and getattr(settings, 'GOOGLE_OAUTH_CLIENT_SECRET', '')
        and getattr(settings, 'GOOGLE_OAUTH_REFRESH_TOKEN', '')
    )


def _credentials():
    if not is_configured():
        return None
    from google.oauth2.credentials import Credentials
    return Credentials(
        token=None,
        refresh_token=settings.GOOGLE_OAUTH_REFRESH_TOKEN,
        client_id=settings.GOOGLE_OAUTH_CLIENT_ID,
        client_secret=settings.GOOGLE_OAUTH_CLIENT_SECRET,
        token_uri='https://oauth2.googleapis.com/token',
        scopes=DRIVE_SCOPES,
    )


def _readable(exc):
    """Turn a Google API error into something worth showing a person."""
    text = str(exc)
    lowered = text.lower()
    if ('invalid_scope' in lowered or 'insufficient' in lowered
            or 'ACCESS_TOKEN_SCOPE' in text):
        return ('Google has not granted Drive access to this account yet. '
                'Someone with server access needs to re-run '
                'get_google_refresh_token.py, approve Drive when the browser '
                'asks, and update GOOGLE_OAUTH_REFRESH_TOKEN in the admin .env. '
                'You can still paste a Drive link by hand meanwhile.')
    if 'storageQuotaExceeded' in text:
        return 'The Tiesverse Google Drive is full. Free some space and try again.'
    if 'notFound' in text or '404' in text:
        return 'That Drive folder no longer exists. The next upload will make a new one.'
    if 'permission' in lowered or '403' in text:
        return 'Google refused the upload for this account.'
    return f'Google Drive refused the upload: {text[:200]}'


def _service():
    creds = _credentials()
    if creds is None:
        raise DriveError('Google Drive is not set up on the server. '
                         'Paste the link by hand for now.')
    from googleapiclient.discovery import build
    try:
        return build('drive', 'v3', credentials=creds, cache_discovery=False)
    except Exception as exc:  # noqa: BLE001
        raise DriveError(_readable(exc)) from exc


def _folder_id(svc):
    """The folder invoices go into, made once and then reused.

    The id is cached on the settings module for the life of the process. If it
    has been deleted in the Drive UI since, the upload fails and the next one
    makes a fresh folder rather than leaving Finance stuck.
    """
    cached = getattr(settings, 'FINANCE_DRIVE_FOLDER_ID', '') or ''
    if cached:
        return cached

    name = getattr(settings, 'FINANCE_DRIVE_FOLDER_NAME', '') or 'Tiesverse Finance Invoices'
    # Only folders this app made are visible to us, so this finds the one we
    # created before rather than any same-named folder made by hand.
    try:
        found = svc.files().list(
            q=("mimeType='application/vnd.google-apps.folder' and trashed=false "
               f"and name='{name}'"),
            fields='files(id)', pageSize=1).execute().get('files', [])
    except Exception:  # noqa: BLE001 — a failed lookup just means we create one
        found = []
    if found:
        settings.FINANCE_DRIVE_FOLDER_ID = found[0]['id']
        return found[0]['id']

    try:
        made = svc.files().create(
            body={'name': name, 'mimeType': 'application/vnd.google-apps.folder'},
            fields='id').execute()
    except Exception as exc:  # noqa: BLE001
        raise DriveError(_readable(exc)) from exc
    settings.FINANCE_DRIVE_FOLDER_ID = made['id']
    return made['id']


def safe_name(text, fallback='invoice'):
    """A filename that will not surprise anyone, on any system."""
    cleaned = re.sub(r'[^\w\s.\-]', '', (text or '')).strip()
    cleaned = re.sub(r'\s+', ' ', cleaned)
    return (cleaned or fallback)[:120]


def upload_invoice(django_file, *, filename, folder_name=None):
    """Put one file in Drive and return {id, url, name}.

    `django_file` is the uploaded file as Django hands it over. Django spools
    anything over 2.5MB to disk, so the file object is passed straight to the
    uploader rather than being read into memory first — reading it would undo
    exactly the protection that spooling provides.
    """
    size = getattr(django_file, 'size', 0) or 0
    if size > MAX_BYTES:
        raise DriveError(f'That file is {size / 1e6:.1f}MB. '
                         f'The limit is {MAX_BYTES // (1024 * 1024)}MB.')
    if size == 0:
        raise DriveError('That file is empty.')

    content_type = (getattr(django_file, 'content_type', '') or '').split(';')[0].strip().lower()
    if content_type not in ALLOWED_TYPES:
        raise DriveError('An invoice should be a PDF or an image '
                         '(PDF, JPG, PNG, WEBP or HEIC).')

    svc = _service()
    parent = _folder_id(svc)

    from googleapiclient.http import MediaIoBaseUpload
    django_file.seek(0)
    media = MediaIoBaseUpload(django_file, mimetype=content_type,
                              resumable=size > 5 * 1024 * 1024)
    try:
        made = svc.files().create(
            body={'name': filename, 'parents': [parent]},
            media_body=media,
            fields='id, name, webViewLink').execute()
    except Exception as exc:  # noqa: BLE001
        # A cached folder id that has since been deleted: forget it so the next
        # attempt builds a new folder instead of failing forever.
        if 'notFound' in str(exc) or '404' in str(exc):
            settings.FINANCE_DRIVE_FOLDER_ID = ''
        raise DriveError(_readable(exc)) from exc

    return {
        'id': made['id'],
        'name': made.get('name') or filename,
        'url': made.get('webViewLink') or f'https://drive.google.com/file/d/{made["id"]}/view',
    }


def delete_file(file_id):
    """Remove a file we uploaded. Used only to undo our own mistake."""
    if not file_id:
        return False
    try:
        _service().files().delete(fileId=file_id).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning('could not delete drive file %s: %s', file_id, exc)
        return False


def fetch_file(file_id):
    """Read a file back out of Drive: (bytes, mime_type, name).

    This is how the panel shows an invoice without making anything public. The
    server fetches it with the organisation's own credentials and passes it to
    a signed-in person who is allowed to see it, so the file itself stays
    private in Drive — no 'anyone with the link' sharing anywhere.
    """
    svc = _service()
    try:
        meta = svc.files().get(fileId=file_id, fields='name, mimeType, size').execute()
        buf = io.BytesIO()
        from googleapiclient.http import MediaIoBaseDownload
        downloader = MediaIoBaseDownload(buf, svc.files().get_media(fileId=file_id))
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buf.getvalue(), meta.get('mimeType', 'application/octet-stream'), meta.get('name', 'invoice')
    except Exception as exc:  # noqa: BLE001
        raise DriveError(_readable(exc)) from exc
