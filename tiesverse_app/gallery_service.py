import io
from pathlib import Path

import cloudinary.uploader
from django.conf import settings
from django.db.models import Max
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import EventGalleryPhoto


MAX_UPLOAD_BYTES = 30 * 1024 * 1024
DISPLAY_MAX_DIM = 2400
DISPLAY_TARGET_BYTES = 1536 * 1024
THUMB_MAX_DIM = 900
THUMB_TARGET_BYTES = 320 * 1024


class GalleryImageError(ValueError):
    pass


def _variant(source, max_dim, target_bytes, start_quality):
    image = source.copy()
    image.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    quality = start_quality

    while True:
        output = io.BytesIO()
        image.save(output, 'WEBP', quality=quality, method=4)
        if output.tell() <= target_bytes:
            break
        if quality > 58:
            quality -= 8
            continue
        if max(image.size) <= 480:
            break
        image.thumbnail((max(480, int(image.width * .82)),
                         max(480, int(image.height * .82))), Image.Resampling.LANCZOS)

    return output.getvalue(), image.width, image.height


def compress_gallery_image(upload):
    size = int(getattr(upload, 'size', 0) or 0)
    if size > MAX_UPLOAD_BYTES:
        raise GalleryImageError('Image is larger than the 30 MB upload limit.')

    try:
        upload.seek(0)
        with Image.open(upload) as raw:
            raw.load()
            image = ImageOps.exif_transpose(raw)
            if image.mode not in ('RGB', 'RGBA'):
                image = image.convert('RGB')
            elif image.mode == 'RGBA':
                background = Image.new('RGB', image.size, 'white')
                background.paste(image, mask=image.getchannel('A'))
                image = background
            else:
                image = image.copy()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise GalleryImageError('The selected file is not a readable image.') from exc

    display, width, height = _variant(
        image, DISPLAY_MAX_DIM, DISPLAY_TARGET_BYTES, start_quality=84)
    thumbnail, _, _ = _variant(
        image, THUMB_MAX_DIM, THUMB_TARGET_BYTES, start_quality=80)
    return display, thumbnail, width, height, size


def _local_root():
    return Path(settings.EVENT_GALLERY_LOCAL_ROOT).resolve()


def _write_local(event_slug, asset_id, display, thumbnail):
    relative_dir = Path(event_slug) / str(asset_id)
    target_dir = (_local_root() / relative_dir).resolve()
    if _local_root() not in target_dir.parents:
        raise GalleryImageError('Invalid gallery storage path.')
    target_dir.mkdir(parents=True, exist_ok=True)
    image_key = relative_dir / 'display.webp'
    thumbnail_key = relative_dir / 'thumbnail.webp'
    (_local_root() / image_key).write_bytes(display)
    (_local_root() / thumbnail_key).write_bytes(thumbnail)
    return str(image_key).replace('\\', '/'), str(thumbnail_key).replace('\\', '/')


def _upload_cloudinary(event_slug, asset_id, display, thumbnail):
    folder = f'{settings.CLOUDINARY_UPLOAD_FOLDER}/event-galleries/{event_slug}'
    common = {'folder': folder, 'resource_type': 'image', 'format': 'webp',
              'overwrite': True, 'invalidate': True}
    full = cloudinary.uploader.upload(
        io.BytesIO(display), public_id=f'{asset_id}-display', **common)
    try:
        thumb = cloudinary.uploader.upload(
            io.BytesIO(thumbnail), public_id=f'{asset_id}-thumbnail', **common)
    except Exception:
        cloudinary.uploader.destroy(full.get('public_id'), resource_type='image', invalidate=True)
        raise
    return (full.get('public_id', ''), thumb.get('public_id', ''),
            full.get('secure_url', ''), thumb.get('secure_url', ''))


def create_gallery_photo(upload, event_slug, *, sort_order=None, storage_backend=None,
                         caption='', alt_text=''):
    display, thumbnail, width, height, original_bytes = compress_gallery_image(upload)
    backend = storage_backend or settings.EVENT_GALLERY_STORAGE
    photo = EventGalleryPhoto(
        event_slug=event_slug,
        original_filename=Path(getattr(upload, 'name', '') or 'event-photo').name[:255],
        caption=caption[:400],
        alt_text=(alt_text or 'BRICS 2026 Policy Dialogue event photograph')[:400],
        storage_backend=backend,
        width=width,
        height=height,
        original_bytes=original_bytes,
        image_bytes=len(display),
        thumbnail_bytes=len(thumbnail),
    )
    if sort_order is None:
        highest = (EventGalleryPhoto.objects.filter(event_slug=event_slug)
                   .aggregate(value=Max('sort_order'))['value'])
        sort_order = (highest if highest is not None else -1) + 1
    photo.sort_order = sort_order
    photo.is_featured = not EventGalleryPhoto.objects.filter(event_slug=event_slug).exists()

    if backend == 'local':
        photo.image_key, photo.thumbnail_key = _write_local(
            event_slug, photo.asset_id, display, thumbnail)
    elif backend == 'cloudinary':
        (photo.image_key, photo.thumbnail_key,
         photo.image_url, photo.thumbnail_url) = _upload_cloudinary(
            event_slug, photo.asset_id, display, thumbnail)
    else:
        raise GalleryImageError(f'Unsupported gallery storage backend: {backend}')

    photo.save()
    return photo


def delete_gallery_assets(photo):
    if photo.storage_backend == 'cloudinary':
        for key in (photo.image_key, photo.thumbnail_key):
            if key:
                cloudinary.uploader.destroy(key, resource_type='image', invalidate=True)
        return

    root = _local_root()
    for key in (photo.image_key, photo.thumbnail_key):
        path = (root / key).resolve()
        if root not in path.parents:
            raise GalleryImageError('Invalid gallery storage path.')
        if path.is_file():
            path.unlink()
    directory = (root / photo.event_slug / str(photo.asset_id)).resolve()
    if root in directory.parents and directory.is_dir() and not any(directory.iterdir()):
        directory.rmdir()


def local_asset_path(photo, variant):
    key = photo.thumbnail_key if variant == 'thumbnail' else photo.image_key
    path = (_local_root() / key).resolve()
    if _local_root() not in path.parents or not path.is_file():
        return None
    return path
