from django.urls import path
from rest_framework.routers import SimpleRouter

from .app_download import app_download, app_info, app_latest_download
from .broadcast import PushBroadcastView, PushRecipientsView
from .push_diag import PushDiagView
from .sheet_views import ContentSheetView
from .tone import ToneAdminView, ToneCurrentView, ToneDownloadView
from .social_views import SocialItemView, SocialQueueView, SocialSyncView
from .social_config_views import SocialAutomationSettingsView, SocialPublicAccountView
from .social_connection_views import (
    SocialAccountDisconnectView, SocialConnectionsView, SocialOAuthAppView,
    SocialOAuthCallbackView, SocialOAuthStartView, SocialRouteDetailView,
    SocialRouteListView,
)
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
    path('sheet/', ContentSheetView.as_view(), name='content-sheet'),
    path('social/', SocialQueueView.as_view(), name='social-queue'),
    path('social/sync/', SocialSyncView.as_view(), name='social-sync'),
    path('social/settings/', SocialAutomationSettingsView.as_view(), name='social-settings'),
    path('social/public-accounts/', SocialPublicAccountView.as_view(), name='social-public-account'),
    path('social/connections/', SocialConnectionsView.as_view(), name='social-connections'),
    path('social/apps/<str:provider>/', SocialOAuthAppView.as_view(), name='social-oauth-app'),
    path('social/oauth/<str:provider>/start/', SocialOAuthStartView.as_view(), name='social-oauth-start'),
    path('social/oauth/<str:provider>/callback/', SocialOAuthCallbackView.as_view(), name='social-oauth-callback'),
    path('social/routes/', SocialRouteListView.as_view(), name='social-routes'),
    path('social/routes/<int:pk>/', SocialRouteDetailView.as_view(), name='social-route-detail'),
    path('social/accounts/<int:pk>/disconnect/', SocialAccountDisconnectView.as_view(), name='social-disconnect'),
    path('social/<int:pk>/<str:action>/', SocialItemView.as_view(), name='social-item'),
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
    # Superadmins change the sound from tone/. Signed-in phones read current/
    # and download/. Keeping those concerns separate prevents a phone from
    # ever gaining access to the administrative upload or audit history.
    path('push/tone/', ToneAdminView.as_view(), name='content-push-tone'),
    path('push/tone/current/', ToneCurrentView.as_view(), name='content-push-tone-current'),
    path('push/tone/download/', ToneDownloadView.as_view(), name='content-push-tone-download'),
    # The phone app itself, for the crew to install. Signed in only.
    path('app/info/', app_info, name='content-app-info'),
    path('app/download/', app_download, name='content-app-download'),
    # Stable OTA endpoints used by the native app. The older paths remain for
    # the web panel and previously distributed builds.
    path('app/update/', app_info, name='content-app-update'),
    path('app/update/download/', app_download, name='content-app-update-download'),
    # Public bootstrap download for devices that do not have a portal session.
    path('app/latest.apk', app_latest_download, name='content-app-latest-download'),
    path('whatsapp/', WhatsAppStatusView.as_view(), name='content-whatsapp'),
    path('items/<int:pk>/move/', ContentMoveView.as_view(), name='content-move'),
    path('items/<int:pk>/reschedule/', ContentRescheduleView.as_view(), name='content-reschedule'),
    path('items/<int:pk>/activity/', ContentActivityView.as_view(), name='content-activity'),
    path('items/<int:pk>/archive/', ContentArchiveView.as_view(), name='content-archive'),
    path('items/<int:pk>/publish-media/', ContentPublishMediaView.as_view(), name='content-publish-media'),
    *router.urls,
]
