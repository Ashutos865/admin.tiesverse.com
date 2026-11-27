from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .gallery_service import (
    GalleryImageError,
    create_gallery_photo,
    delete_gallery_assets,
    local_asset_path,
)
from .models import EventGalleryPhoto
from .rsvp_pass import _is_staff


EVENT_NAMES = {
    'brics-2026': "After the Summit: India's BRICS Presidency in Review",
}


def _staff_required(request):
    """Use the same access boundary as the BRICS registration workspace."""
    if _is_staff(request.user):
        return None
    return Response({'error': 'Not permitted.'}, status=status.HTTP_403_FORBIDDEN)


def _asset_url(request, photo, variant):
    stored = photo.thumbnail_url if variant == 'thumbnail' else photo.image_url
    if stored:
        return stored
    path = (f'/api/public/event-gallery/{photo.event_slug}/asset/'
            f'{photo.asset_id}/{variant}.webp')
    return request.build_absolute_uri(path)


def _serialize(request, photo):
    image_url = _asset_url(request, photo, 'display')
    if photo.storage_backend == 'cloudinary' and '/upload/' in image_url:
        download_url = image_url.replace('/upload/', '/upload/fl_attachment/', 1)
    else:
        separator = '&' if '?' in image_url else '?'
        download_url = f'{image_url}{separator}download=1'
    return {
        'id': photo.id,
        'original_filename': photo.original_filename,
        'caption': photo.caption,
        'alt_text': photo.alt_text,
        'width': photo.width,
        'height': photo.height,
        'original_bytes': photo.original_bytes,
        'image_bytes': photo.image_bytes,
        'thumbnail_bytes': photo.thumbnail_bytes,
        'thumbnail_url': _asset_url(request, photo, 'thumbnail'),
        'image_url': image_url,
        'download_url': download_url,
        'sort_order': photo.sort_order,
        'is_visible': photo.is_visible,
        'is_featured': photo.is_featured,
        'created_at': photo.created_at.isoformat(),
        'updated_at': photo.updated_at.isoformat(),
    }


@api_view(['GET'])
@permission_classes([AllowAny])
def public_gallery(request, event_slug):
    photos = EventGalleryPhoto.objects.filter(
        event_slug=event_slug, is_visible=True).order_by('sort_order', 'id')
    response = Response({
        'event': {
            'slug': event_slug,
            'name': EVENT_NAMES.get(event_slug, event_slug.replace('-', ' ').title()),
        },
        'photos': [_serialize(request, photo) for photo in photos],
    })
    response['Cache-Control'] = 'public, max-age=60, stale-while-revalidate=300'
    return response


@api_view(['GET'])
@permission_classes([AllowAny])
def gallery_asset(request, event_slug, asset_id, variant):
    if variant not in ('display', 'thumbnail'):
        raise Http404
    photo = get_object_or_404(
        EventGalleryPhoto, event_slug=event_slug, asset_id=asset_id,
        storage_backend='local')
    path = local_asset_path(photo, variant)
    if path is None:
        raise Http404
    response = FileResponse(path.open('rb'), content_type='image/webp')
    response['Cache-Control'] = 'public, max-age=31536000, immutable'
    if request.GET.get('download') == '1':
        response['Content-Disposition'] = f'attachment; filename="{photo.asset_id}.webp"'
    return response


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def gallery_photos(request, event_slug):
    denied = _staff_required(request)
    if denied:
        return denied

    if request.method == 'GET':
        photos = EventGalleryPhoto.objects.filter(event_slug=event_slug)
        return Response({'event': event_slug,
                         'photos': [_serialize(request, photo) for photo in photos]})

    uploads = request.FILES.getlist('files') or request.FILES.getlist('file')
    if not uploads:
        return Response({'error': 'Choose at least one image.'},
                        status=status.HTTP_400_BAD_REQUEST)

    created, errors = [], []
    for upload in uploads:
        content_type = (upload.content_type or '').lower()
        if content_type and not content_type.startswith('image/'):
            errors.append({'filename': upload.name, 'error': 'Only image files are allowed.'})
            continue
        try:
            created.append(create_gallery_photo(upload, event_slug))
        except GalleryImageError as exc:
            errors.append({'filename': upload.name, 'error': str(exc)})
        except Exception:
            errors.append({'filename': upload.name, 'error': 'The image could not be stored.'})

    if not created:
        return Response({'error': 'No images were uploaded.', 'errors': errors},
                        status=status.HTTP_400_BAD_REQUEST)
    original = sum(photo.original_bytes for photo in created)
    stored = sum(photo.image_bytes + photo.thumbnail_bytes for photo in created)
    return Response({
        'photos': [_serialize(request, photo) for photo in created],
        'errors': errors,
        'summary': {
            'count': len(created),
            'original_bytes': original,
            'stored_bytes': stored,
            'saved_percent': max(0, round((1 - stored / original) * 100)) if original else 0,
        },
    }, status=status.HTTP_201_CREATED)


@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def gallery_photo_detail(request, event_slug, pk):
    denied = _staff_required(request)
    if denied:
        return denied

    photo = get_object_or_404(EventGalleryPhoto, event_slug=event_slug, pk=pk)
    if request.method == 'DELETE':
        try:
            delete_gallery_assets(photo)
        except Exception:
            return Response({'error': 'The stored image could not be deleted.'},
                            status=status.HTTP_502_BAD_GATEWAY)
        photo.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    data = request.data if isinstance(request.data, dict) else {}
    changed = []
    for field in ('caption', 'alt_text'):
        if field in data:
            setattr(photo, field, str(data[field] or '')[:400])
            changed.append(field)
    for field in ('is_visible', 'is_featured'):
        if field in data and isinstance(data[field], bool):
            setattr(photo, field, data[field])
            changed.append(field)

    requested_hidden = data.get('is_visible') is False
    requested_featured = data.get('is_featured') is True
    if requested_hidden:
        photo.is_featured = False
        if 'is_featured' not in changed:
            changed.append('is_featured')
        photo.save(update_fields=[*set(changed), 'updated_at'])
    elif requested_featured or photo.is_featured:
        photo.is_visible = True
        if 'is_visible' not in changed:
            changed.append('is_visible')
        with transaction.atomic():
            EventGalleryPhoto.objects.filter(
                event_slug=event_slug, is_featured=True).exclude(pk=photo.pk).update(
                    is_featured=False)
            photo.save(update_fields=[*set(changed), 'updated_at'])
    else:
        if changed:
            photo.save(update_fields=[*set(changed), 'updated_at'])
    return Response({'photo': _serialize(request, photo)})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def gallery_reorder(request, event_slug):
    denied = _staff_required(request)
    if denied:
        return denied

    ids = request.data.get('ids') if isinstance(request.data, dict) else None
    if not isinstance(ids, list) or not all(isinstance(value, int) for value in ids):
        return Response({'error': 'ids must be an ordered list of photo IDs.'},
                        status=status.HTTP_400_BAD_REQUEST)

    photos = list(EventGalleryPhoto.objects.filter(event_slug=event_slug))
    by_id = {photo.id: photo for photo in photos}
    if len(ids) != len(set(ids)) or set(ids) != set(by_id):
        return Response({'error': 'The order must include every gallery photo exactly once.'},
                        status=status.HTTP_400_BAD_REQUEST)
    for order, photo_id in enumerate(ids):
        by_id[photo_id].sort_order = order
    EventGalleryPhoto.objects.bulk_update(photos, ['sort_order'])
    ordered = [by_id[photo_id] for photo_id in ids]
    return Response({'photos': [_serialize(request, photo) for photo in ordered]})
