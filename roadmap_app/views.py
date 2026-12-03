from django.views.decorators.cache import never_cache
from rest_framework import viewsets
from rest_framework.decorators import api_view, permission_classes
from django.db import transaction
from rest_framework.permissions import AllowAny, DjangoModelPermissions, IsAuthenticated
from rest_framework.response import Response

from .models import RoadmapItem, RoadmapSettings
from .serializers import RoadmapItemSerializer, RoadmapSettingsSerializer


class RoadmapPermissions(DjangoModelPermissions):
    perms_map = {
        'GET': ['%(app_label)s.view_%(model_name)s'],
        'HEAD': [], 'OPTIONS': [],
        'POST': ['%(app_label)s.add_%(model_name)s'],
        'PUT': ['%(app_label)s.change_%(model_name)s'],
        'PATCH': ['%(app_label)s.change_%(model_name)s'],
        'DELETE': ['%(app_label)s.delete_%(model_name)s'],
    }


class RoadmapItemViewSet(viewsets.ModelViewSet):
    queryset = RoadmapItem.objects.all().order_by('-updated_at')
    serializer_class = RoadmapItemSerializer
    permission_classes = (IsAuthenticated, RoadmapPermissions)

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user, updated_by=self.request.user)

    def perform_update(self, serializer):
        serializer.save(updated_by=self.request.user)


@api_view(['GET', 'PUT'])
@permission_classes([IsAuthenticated])
def admin_settings(request):
    if not request.user.has_perm('roadmap_app.change_roadmapsettings') and not request.user.is_superuser:
        return Response({'error': 'You do not have permission to manage the roadmap cover.'}, status=403)
    settings, _ = RoadmapSettings.objects.get_or_create(pk=1)
    if request.method == 'GET':
        return Response(RoadmapSettingsSerializer(settings).data)
    serializer = RoadmapSettingsSerializer(settings, data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def import_legacy(request):
    if not request.user.has_perm('roadmap_app.add_roadmapitem') and not request.user.is_superuser:
        return Response({'error': 'You do not have permission to import roadmap items.'}, status=403)
    rows = request.data
    if not isinstance(rows, list) or len(rows) > 500:
        return Response({'error': 'Choose a roadmap JSON export with up to 500 items.'}, status=400)
    prepared = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), int) or row['id'] < 1 or row['id'] in seen:
            return Response({'error': 'The export contains a missing or repeated item ID.'}, status=400)
        seen.add(row['id'])
        payload = {
            'title': row.get('title', ''), 'description': row.get('description', ''),
            'kind': row.get('kind', 'Feature'), 'status': row.get('status', 'Ideas'),
            'priority': row.get('priority', 'Medium'), 'target_date': row.get('target') or None,
            'is_published': False,
        }
        serializer = RoadmapItemSerializer(data=payload)
        if not serializer.is_valid():
            return Response({'error': f'Item {row["id"]} has invalid fields.', 'details': serializer.errors}, status=400)
        prepared.append((row['id'], serializer.validated_data))
    count = 0
    with transaction.atomic():
        for legacy_id, data in prepared:
            _, created = RoadmapItem.objects.get_or_create(
                legacy_id=legacy_id,
                defaults={**data, 'created_by': request.user, 'updated_by': request.user},
            )
            count += int(created)
    return Response({'imported': count, 'already_present': len(prepared) - count})


@never_cache
@api_view(['GET'])
@permission_classes([AllowAny])
def public_roadmap(request):
    items = RoadmapItem.objects.filter(is_published=True).order_by('target_date', '-created_at')
    cover = RoadmapSettings.objects.filter(pk=1).values_list('cover_url', flat=True).first() or ''
    response = Response({'cover_url': cover, 'items': RoadmapItemSerializer(items, many=True).data})
    response['Cache-Control'] = 'public, max-age=30'
    return response
