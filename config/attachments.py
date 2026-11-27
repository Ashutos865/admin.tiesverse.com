"""Fetch documents uploaded through the admin's Cloudinary attachment endpoint."""
import logging
import os
import re
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

logger = logging.getLogger(__name__)
COMBINED_CAP = 20 * 1024 * 1024


class AttachmentError(ValueError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def _cloud_name():
    import cloudinary
    return str(cloudinary.config().cloud_name or '').strip()


def _approved_upload(url):
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    cloud = _cloud_name()
    folder = str(settings.CLOUDINARY_UPLOAD_FOLDER or '').strip('/')
    path = unquote(parsed.path)
    if (
        not cloud or not folder or parsed.scheme != 'https'
        or parsed.hostname != 'res.cloudinary.com'
        or parsed.username or parsed.password or port not in (None, 443)
        or parsed.fragment or '..' in path.split('/') or '\\' in path
        or '%' in path or not re.fullmatch(r'[a-zA-Z0-9_-]+', cloud)
    ):
        return False
    return bool(re.fullmatch(
        rf'/{re.escape(cloud)}/raw/upload/(?:v\d+/)?'
        rf'{re.escape(folder)}/attachments/[^/]+', path,
    ))


def _cloudinary_signed(url):
    path = unquote(urlsplit(url).path)
    match = re.fullmatch(
        rf'/{re.escape(_cloud_name())}/raw/upload/(?:v\d+/)?(.+)', path,
    )
    if not match:
        return None
    import cloudinary.utils
    return cloudinary.utils.private_download_url(
        match.group(1), '', resource_type='raw', type='upload',
    )


def _read_target(target, limit, signed=False):
    parsed = urlsplit(target)
    expected_host = 'api.cloudinary.com' if signed else 'res.cloudinary.com'
    if (parsed.scheme != 'https' or parsed.hostname != expected_host
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or (signed and parsed.path != f'/v1_1/{_cloud_name()}/raw/download')):
        raise AttachmentError('Attachment download target is not approved.')
    opener = build_opener(_NoRedirect)
    with opener.open(Request(target, headers={'User-Agent': 'Tiesverse mailer'}), timeout=15) as resp:
        blob = resp.read(limit + 1)
    if len(blob) > limit:
        raise AttachmentError('Attachments exceed the 20 MB combined limit.')
    return blob


def _download(url, limit):
    try:
        return _read_target(url, limit)
    except HTTPError as exc:
        if exc.code not in (401, 403):
            raise AttachmentError('Attachment could not be downloaded.') from exc
        signed = _cloudinary_signed(url)
        if not signed:
            raise AttachmentError('Attachment could not be downloaded.') from exc
        try:
            return _read_target(signed, limit, signed=True)
        except Exception as signed_exc:
            raise AttachmentError('Attachment could not be downloaded.') from signed_exc
    except AttachmentError:
        raise
    except Exception as exc:
        logger.warning('Attachment download failed: %s', type(exc).__name__)
        raise AttachmentError('Attachment could not be downloaded.') from exc


def fetch_url_attachments(metas):
    out, total = [], 0
    for meta in clean_metas(metas):
        if not isinstance(meta, dict) or not _approved_upload(str(meta.get('url') or '')):
            raise AttachmentError('Use a file uploaded through the admin attachment uploader.')
        url = str(meta['url'])
        fname = os.path.basename(str(meta.get('filename') or '')) or 'attachment'
        blob = _download(url, COMBINED_CAP - total)
        total += len(blob)
        ext = (fname.rsplit('.', 1)[-1] if '.' in fname else '').lower()
        out.append((fname, blob, 'pdf' if ext == 'pdf' else 'octet-stream'))
    return out


def clean_metas(raw, limit=5):
    """Validate saved attachment metadata before scheduling a send."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > limit:
        raise AttachmentError('Too many attachments.')
    out = []
    for meta in raw:
        if not isinstance(meta, dict) or not _approved_upload(str(meta.get('url') or '')):
            raise AttachmentError('Use a file uploaded through the admin attachment uploader.')
        if len(str(meta['url'])) > 500:
            raise AttachmentError('Attachment URL is too long.')
        out.append({
            'url': str(meta['url']),
            'filename': os.path.basename(str(meta.get('filename') or ''))[:200] or 'attachment',
            'bytes': int(meta.get('bytes') or 0),
            'display_name': re.sub(r'[\x00-\x1f\x7f]', '', str(meta.get('display_name') or '')).strip()[:100],
        })
    return out
