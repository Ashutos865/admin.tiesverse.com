from django.urls import path
from rest_framework.routers import SimpleRouter

from .app_download import app_download, app_info
from .broadcast import PushBroadcastView, PushRecipientsView
from .push_diag import PushDiagView
from .views import (
    ContentAccessAdminView, ContentMyAccessView,
    ContentActivityView, ContentArchiveView, ContentBoardView,
    ContentWorkloadView, ContentCategoryViewSet,
    ContentItemViewSet, ContentPublishMediaView,
    ContentMoveView, ContentRescheduleView,
    PushDeviceView,
    WhatsAppStatusView,
)

# trailing_slash=True to match the admin's apiClient (withSlash appends a slash).
router = SimpleRouter(trailing_slash=True)
router.register(r'items', ContentItemViewSet, basename='content-item')
router.register(r'categories', ContentCategoryViewSet, basename='content-category')

urlpatterns = [
    path('board/', ContentBoardView.as_view(), name='content-board'),
    # Who is assigned how much, by track. Read-only.
    path('workload/', ContentWorkloadView.as_view(), name='content-workload'),
    # Who may do what on the board. my-access/ is what the page reads to decide
    # which controls to show; access/ is the grant screen (leads + admins).
    path('my-access/', ContentMyAccessView.as_view(), name='content-my-access'),
    path('access/', ContentAccessAdminView.as_view(), name='content-access'),
    # The phone app registering itself for notifications. Nothing on the
    # website calls this.
    path('push/device/', PushDeviceView.as_view(), name='content-push-device'),
    # The app reporting what happened when it tried to set up notifications.
    # Read with: journalctl -u tiesverse-admin | grep PUSHDIAG
    path('push/diag/', PushDiagView.as_view(), name='content-push-diag'),
    # Sending a notification by hand. Superadmin only, enforced in the view.
    path('push/recipients/', PushRecipientsView.as_view(), name='content-push-recipients'),
    path('push/broadcast/', PushBroadcastView.as_view(), name='content-push-broadcast'),
    # The phone app itself, for the crew to install. Signed in only.
    path('app/info/', app_info, name='content-app-info'),
    path('app/download/', app_download, name='content-app-download'),
    path('whatsapp/', WhatsAppStatusView.as_view(), name='content-whatsapp'),
    path('items/<int:pk>/move/', ContentMoveView.as_view(), name='content-move'),
    path('items/<int:pk>/reschedule/', ContentRescheduleView.as_view(), name='content-reschedule'),
    path('items/<int:pk>/activity/', ContentActivityView.as_view(), name='content-activity'),
    path('items/<int:pk>/archive/', ContentArchiveView.as_view(), name='content-archive'),
    path('items/<int:pk>/publish-media/', ContentPublishMediaView.as_view(), name='content-publish-media'),
    *router.urls,
]
