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
from urllib.request import urlopen

logger = logging.getLogger(__name__)

COMBINED_CAP = 20 * 1024 * 1024


def fetch_url_attachments(metas):
    out, total = [], 0
    for m in (metas or []):
        url = str((m or {}).get('url') or '').strip()
        if not url:
            continue
        fname = str((m or {}).get('filename') or '').strip() or os.path.basename(url.split('?')[0]) or 'attachment'
        try:
            with urlopen(url, timeout=25) as resp:
                blob = resp.read()
        except Exception as exc:  # noqa: BLE001
            logger.warning('attachment %s could not be fetched: %s', fname, exc)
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
