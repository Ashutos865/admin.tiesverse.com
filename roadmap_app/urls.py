from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import RoadmapItemViewSet, admin_settings, import_legacy

router = DefaultRouter()
router.register('items', RoadmapItemViewSet, basename='roadmap-item')

urlpatterns = [
    path('settings/', admin_settings, name='roadmap-settings'),
    path('import/', import_legacy, name='roadmap-import'),
    path('', include(router.urls)),
]
