"""Admin-uploaded files that ride on a mail — the same set to every recipient.

Uploads go to Cloudinary through /api/media/upload-file/ and come back as
{url, filename, bytes}. A send carries them as [{url, filename}]; this turns
that list into the (filename, bytes, subtype) tuples send_email wants. Runs
once per send, never per recipient. Files that fail to download are skipped
rather than failing the send; the combined size is capped so the mail stays
deliverable (Gmail clips around 25 MB).
"""
import logging
import os
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

COMBINED_CAP = 20 * 1024 * 1024


def _cloudinary_signed(url):
    """Cloudinary refuses plain delivery of raw PDFs (401) unless the account
    allows it; a signed private-download URL for the same public id works.
    .../raw/upload/v123/<public_id>  ->  signed download URL, or None."""
    m = re.search(r'res\.cloudinary\.com/[^/]+/raw/upload/(?:v\d+/)?(.+)$', url)
    if not m:
        return None
    try:
        import cloudinary.utils
        return cloudinary.utils.private_download_url(m.group(1), '', resource_type='raw', type='upload')
    except Exception as exc:  # noqa: BLE001
        logger.warning('signed cloudinary url failed: %s', exc)
        return None


def _download(url, fname):
    """The file's bytes, or None. A Cloudinary 401/403 is retried through a
    signed download URL before giving up."""
    for attempt, target in enumerate((url, None)):
        if target is None:
            target = _cloudinary_signed(url)
            if not target:
                return None
        try:
            with urlopen(Request(target, headers={'User-Agent': 'Mozilla/5.0 (Tiesverse mailer)'}), timeout=25) as resp:
                return resp.read()
        except HTTPError as exc:
            if attempt == 0 and exc.code in (401, 403) and 'res.cloudinary.com' in url:
                continue
            logger.warning('attachment %s could not be fetched: %s', fname, exc)
            return None
        except Exception as exc:  # noqa: BLE001
            logger.warning('attachment %s could not be fetched: %s', fname, exc)
            return None
    return None


def fetch_url_attachments(metas):
    out, total = [], 0
    for m in (metas or []):
        url = str((m or {}).get('url') or '').strip()
        if not url:
            continue
        fname = str((m or {}).get('filename') or '').strip() or os.path.basename(url.split('?')[0]) or 'attachment'
        blob = _download(url, fname)
        if blob is None:
            continue
        if not blob:
            continue
        total += len(blob)
        if total > COMBINED_CAP:
            logger.warning('attachments over the combined cap; %s and the rest are dropped', fname)
            break
        ext = (fname.rsplit('.', 1)[-1] if '.' in fname else '').lower()
        subtype = 'pdf' if ext == 'pdf' else 'octet-stream'
        out.append((fname, blob, subtype))
    return out


def clean_metas(raw, limit=5):
    """The stored/sent shape: [{url, filename, bytes}] — strings only, capped."""
    out = []
    for m in (raw or [])[:limit]:
        if not isinstance(m, dict):
            continue
        url = str(m.get('url') or '').strip()
        if not url.startswith('http'):
            continue
        out.append({'url': url[:500], 'filename': str(m.get('filename') or '')[:200] or 'attachment.pdf',
                    'bytes': int(m.get('bytes') or 0)})
    return out
