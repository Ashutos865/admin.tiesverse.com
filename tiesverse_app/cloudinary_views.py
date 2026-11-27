import cloudinary
import cloudinary.api
import cloudinary.uploader
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status


def _can_manage_assets(user):
    return bool(user.is_authenticated and user.is_superuser)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def cloudinary_list_images(request):
    """
    List uploaded assets in the 'admin_assets' folder from Cloudinary library.
    """
    if not _can_manage_assets(request.user):
        return Response({"error": "Not authorized to manage assets."}, status=status.HTTP_403_FORBIDDEN)
    try:
        result = cloudinary.api.resources(
            type="upload",
            prefix="admin_assets/",
            max_results=100
        )
        resources = result.get('resources', [])
        return Response(resources)
    except Exception as e:
        return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def cloudinary_delete_image(request):
    """
    Delete an asset from Cloudinary using its public_id.
    """
    if not _can_manage_assets(request.user):
        return Response({"error": "Not authorized to manage assets."}, status=status.HTTP_403_FORBIDDEN)
    public_id = request.data.get('public_id')
    if not public_id:
        return Response({"error": "public_id is required"}, status=status.HTTP_400_BAD_REQUEST)
    if (not isinstance(public_id, str) or not public_id.startswith('admin_assets/')
            or len(public_id) > 255 or any(part in ('', '.', '..') for part in public_id.split('/'))):
        return Response({"error": "Invalid asset id."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        result = cloudinary.uploader.destroy(public_id)
        if result.get('result') == 'ok' or result.get('result') == 'not found':
            return Response({"success": True, "result": result})
        return Response({"error": f"Failed to delete image: {result}"}, status=status.HTTP_400_BAD_REQUEST)
    except Exception as e:
        return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
