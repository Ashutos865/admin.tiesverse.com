from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from config import google_sheets

from . import content_access, sheet_sync


class ConnectInput(serializers.Serializer):
    share_with = serializers.EmailField(required=False, allow_blank=True)
    sheet_url = serializers.CharField(required=False, allow_blank=True, max_length=500)


class ContentSheetView(APIView):
    permission_classes = [IsAuthenticated]

    def _denied(self, request):
        if content_access.can_grant(request.user):
            return None
        return Response({'error': 'Only a superadmin or Content lead can manage the calendar sheet.'}, status=403)

    def get(self, request):
        denied = self._denied(request)
        if denied:
            return denied
        link = sheet_sync.get_link()
        return Response({'configured': google_sheets.is_configured(),
                         'connected': bool(link), 'url': (link or {}).get('url', '')})

    def post(self, request):
        denied = self._denied(request)
        if denied:
            return denied
        form = ConnectInput(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            return Response(sheet_sync.connect(**form.validated_data))
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        except google_sheets.SheetsError as exc:
            return Response({'error': str(exc)}, status=502)

    def put(self, request):
        denied = self._denied(request)
        if denied:
            return denied
        try:
            return Response(sheet_sync.export_if_changed(force=True))
        except google_sheets.SheetsError as exc:
            return Response({'error': str(exc)}, status=502)

    def delete(self, request):
        denied = self._denied(request)
        if denied:
            return denied
        sheet_sync.disconnect()
        return Response({'connected': False})
