"""Superadmin-only controls for the Instagram to YouTube review queue."""

import re

from django.utils import timezone
from django.db.models import Count
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import SocialPublication
from .social_sync import SocialConfigError, connection_status, social_settings, sync_owned_media


class IsSocialAdmin(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_superuser)


def _row(item):
    return {
        'id': item.pk,
        'instagram_media_id': item.instagram_media_id,
        'instagram_account_id': item.instagram_account_id,
        'instagram_account_name': (item.route.source.display_name if item.route else item.instagram_account_id),
        'youtube_channel_id': item.youtube_channel_id,
        'youtube_channel_name': (item.route.destination.display_name if item.route else item.youtube_channel_id),
        'route_id': item.route_id,
        'route_enabled': bool(item.route and item.route.enabled
                              and item.route.source.connected and item.route.destination.connected),
        'instagram_url': item.instagram_url,
        'media_type': item.media_type,
        'instagram_caption': item.instagram_caption,
        'source_timestamp': item.source_timestamp,
        'youtube_title': item.youtube_title,
        'youtube_description': item.youtube_description,
        'youtube_privacy': item.youtube_privacy,
        'made_for_kids': item.made_for_kids,
        'keep_original_audio': item.keep_original_audio,
        'rights_confirmed': item.rights_confirmed,
        'status': item.status,
        'youtube_video_id': item.youtube_video_id,
        'youtube_url': ('https://www.youtube.com/watch?v=' + item.youtube_video_id
                        if item.youtube_video_id else ''),
        'upload_started': item.upload_started,
        'error': item.error,
        'attempts': item.attempts,
        'created_at': item.created_at,
    }


class SocialQueueView(APIView):
    permission_classes = [IsSocialAdmin]

    def get(self, request):
        status = request.query_params.get('status', 'review')
        if status not in dict(SocialPublication.STATUS_CHOICES):
            return Response({'error': 'Unknown publication status.'}, status=400)
        try:
            page = int(request.query_params.get('page', '1'))
        except ValueError:
            return Response({'error': 'Invalid page.'}, status=400)
        if page < 1:
            return Response({'error': 'Invalid page.'}, status=400)
        counts = {row['status']: row['count'] for row in SocialPublication.objects.values('status').annotate(count=Count('id'))}
        per_page = 30
        total = counts.get(status, 0)
        pages = max(1, (total + per_page - 1) // per_page)
        if page > pages:
            return Response({'error': 'Page not found.'}, status=404)
        start = (page - 1) * per_page
        items = SocialPublication.objects.select_related('route__source', 'route__destination').filter(
            status=status)[start:start + per_page]
        return Response({'connection': connection_status(),
                         'counts': counts, 'status': status, 'page': page, 'pages': pages,
                         'items': [_row(item) for item in items]})


class SocialSyncView(APIView):
    permission_classes = [IsSocialAdmin]

    def post(self, request):
        try:
            result = sync_owned_media()
        except (SocialConfigError, ValueError) as exc:
            return Response({'error': str(exc)}, status=400)
        except Exception:
            return Response({'error': 'Instagram sync failed. Check the worker logs and account connection.'}, status=502)
        return Response(result)


class SocialItemView(APIView):
    permission_classes = [IsSocialAdmin]

    def post(self, request, pk, action):
        item = SocialPublication.objects.select_related('route__source', 'route__destination').filter(pk=pk).first()
        if item is None:
            return Response({'error': 'Post not found.'}, status=404)
        if action == 'approve':
            if (not item.route or not item.route.enabled or not item.route.source.connected
                    or not item.route.destination.connected):
                return Response({'error': 'Connect and enable this route before approval.'}, status=409)
            if item.upload_started or item.status not in ('review', 'failed'):
                return Response({'error': 'This post cannot be approved again.'}, status=409)
            title = str(request.data.get('title') or '').strip()
            description = str(request.data.get('description') or '').strip()
            if (not title or len(title) > 100 or len(description.encode('utf-8')) > 5000
                    or '<' in title or '>' in title or '<' in description or '>' in description):
                return Response({'error': 'Title/description exceed YouTube limits or contain unsupported characters.'}, status=400)
            privacy = str(request.data.get('youtube_privacy') or 'private')
            if privacy not in ('private', 'unlisted', 'public'):
                return Response({'error': 'Choose Private, Unlisted, or Public.'}, status=400)
            if privacy == 'public' and not social_settings()['public_allowed']:
                return Response({'error': 'Public API uploads are locked until the YouTube audit is complete.'}, status=403)
            if request.data.get('rights_confirmed') is not True:
                return Response({'error': 'Publishing rights must be confirmed.'}, status=400)
            keep_audio = request.data.get('keep_original_audio') is True
            if keep_audio and request.data.get('audio_rights_confirmed') is not True:
                return Response({'error': 'Confirm cross-platform rights to the original audio.'}, status=400)
            item.youtube_title = title
            item.youtube_description = description
            item.youtube_privacy = privacy
            item.made_for_kids = request.data.get('made_for_kids') is True
            item.keep_original_audio = keep_audio
            item.rights_confirmed = True
            item.approved_by_admin = request.user
            item.approved_at = timezone.now()
            item.status = 'approved'
            item.error = ''
            item.save()
        elif action == 'skip':
            if item.upload_started or item.status not in ('review', 'failed', 'approved'):
                return Response({'error': 'An upload may already exist. Check YouTube Studio.'}, status=409)
            item.status = 'skipped'
            item.save(update_fields=['status', 'updated_at'])
        elif action == 'retry':
            if item.status != 'failed' or item.upload_started:
                return Response({'error': 'Check YouTube Studio before resolving an attempted upload.'}, status=409)
            item.status = 'approved' if item.rights_confirmed else 'review'
            item.error = ''
            item.save(update_fields=['status', 'error', 'updated_at'])
        elif action == 'resolve':
            video_id = str(request.data.get('youtube_video_id') or '').strip()
            if not item.upload_started or item.status != 'failed' or not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
                return Response({'error': 'Confirm the existing 11-character YouTube video ID in Studio.'}, status=400)
            item.youtube_video_id = video_id
            item.status = 'uploaded_private'
            item.error = ''
            item.save(update_fields=['youtube_video_id', 'status', 'error', 'updated_at'])
        else:
            return Response({'error': 'Unknown action.'}, status=404)
        return Response(_row(item))
