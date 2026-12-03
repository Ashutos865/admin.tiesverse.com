"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from oauth2_provider.urls import metadata_urlpatterns
from oauth2_provider.views import TokenView, RevokeTokenView
from mail_app.mcp_login import MailAuthorizationView, mail_mcp_sign_in
from accounts_app.meet_creation import MeetingCreationIssueView, MeetingCreationRedeemView, MeetingCreationLoginView, MeetingCreationLogoutView
from accounts_app.token_security import RevocableTokenRefreshView
from accounts_app.views import (
    CustomTokenObtainPairView, MobileTokenObtainPairView,
    PortalSessionActivityView, PortalSessionLogoutView, SettingViewSet,
    PublicFeaturedView, PublicEmailTemplateView,
)
from tiesverse_app.media_views import MediaUploadView, CloudinaryImageListView, DocumentUploadView
from tiesverse_app.research_views import (
    public_research_page, public_research_reports, public_research_report_detail,
)
from config.certificate_proxy import certificate_generator_proxy
from config.wordpress_proxy import wordpress_proxy
from config.article_seo import article_seo_review
from config.wordpress_authors import wordpress_authors
from config.newsroom import (
    public_newsroom_nav, public_newsroom_articles,
    public_events_feed, public_guests_feed, public_tech_products, public_brands, public_site_images,
    public_site_image, public_media_feed,
)
from config.certificate_workflow import (
    certificate_import_records,
    certificate_import_pdf,
    certificate_import_rows,
    certificate_mark_emailed,
    certificate_records,
    certificate_records_csv,
    certificate_render,
    certificate_send_emails,
    certificate_sources,
    verify_certificate,
    verify_certificate_photo,
)
from config.data_sources import list_data_sources, data_source_rows
from config.tech_stats import technical_stats
from analytics_app.views import collect_event, analytics_summary, analytics_people
from rest_framework.routers import DefaultRouter

router = DefaultRouter()
router.register(r'settings', SettingViewSet, basename='setting')

from tiesverse_app.podcast_views import public_podcasts, public_podcast_audio
from tiesverse_app.contact_views import contact_submit
from tiesverse_app.talent_views import public_talent_pool, public_talent_logo
from tiesverse_app.otp_views import otp_send, otp_verify, otp_verify_token
from tiesverse_app.rsvp_pass import (rsvp_pass_qr, rsvp_check_in, rsvp_guest_list,
                                     rsvp_waitlist_decide, rsvp_record)
from tiesverse_app.gallery_views import (
    gallery_asset, gallery_photo_detail, gallery_photos, gallery_reorder, public_gallery,
)
from tiesverse_app.blog_views import public_blog_list, public_blog_detail
from roadmap_app.views import public_roadmap
from webinar_app.share_card import public_city_event_share_card
from tiesverse_app.data_api import (
    data_schema, data_records, data_record_detail, data_sequence, data_upload,
    data_capacity,
)

mail_oauth_patterns = ([
    path('authorize/', MailAuthorizationView.as_view(), name='authorize'),
    path('token/', TokenView.as_view(), name='token'),
    path('revoke_token/', RevokeTokenView.as_view(), name='revoke-token'),
], 'oauth2_provider')

urlpatterns = [
    path('api/public/roadmap/', public_roadmap, name='public-roadmap'),
    path('api/roadmap/', include('roadmap_app.urls')),
    path('api/visitor-analytics/events/', collect_event, name='visitor-analytics-events'),
    path('api/visitor-analytics/summary/', analytics_summary, name='visitor-analytics-summary'),
    path('api/visitor-analytics/people/', analytics_people, name='visitor-analytics-people'),
    path('', include(metadata_urlpatterns)),
    path('o/', include(mail_oauth_patterns)),
    path('mail-mcp/sign-in/', mail_mcp_sign_in, name='mail-mcp-sign-in'),
    path('admin/', admin.site.urls),
    # ── Standalone Data API (cross-domain, API-key auth) ──
    path('api/data/v1/<str:slug>/schema/', data_schema, name='data-schema'),
    path('api/data/v1/<str:slug>/records/', data_records, name='data-records'),
    path('api/data/v1/<str:slug>/records/<int:pk>/', data_record_detail, name='data-record-detail'),
    path('api/data/v1/<str:slug>/sequence/', data_sequence, name='data-sequence'),
    # How many seats are left. Public, and says nothing until the event is busy.
    path('api/data/v1/<str:slug>/capacity/', data_capacity, name='data-capacity'),
    path('api/data/v1/uploads/<int:store_id>/<str:name>/', data_upload, name='data-upload'),
    path('api/public/featured/', PublicFeaturedView.as_view(), name='public-featured'),
    path('api/public/newsroom/nav/', public_newsroom_nav, name='public-newsroom-nav'),
    path('api/public/newsroom/articles/', public_newsroom_articles, name='public-newsroom-articles'),
    path('api/public/events/', public_events_feed, name='public-events-feed'),
    path('api/public/event-share-card/<slug:slug>.jpg', public_city_event_share_card, name='public-event-share-card'),
    path('api/public/guests/', public_guests_feed, name='public-guests-feed'),
    path('api/public/tech-products/', public_tech_products, name='public-tech-products'),
    path('api/public/media-posts/', public_media_feed, name='public-media-posts'),
    path('api/public/research-page/', public_research_page, name='public-research-page'),
    path('api/public/research-reports/', public_research_reports, name='public-research-reports'),
    path('api/public/research-reports/<slug:slug>/', public_research_report_detail, name='public-research-report'),
    path('api/public/blog/', public_blog_list, name='public-blog-list'),
    path('api/public/blog/<slug:slug>/', public_blog_detail, name='public-blog-detail'),
    path('api/public/brands/', public_brands, name='public-brands'),
    path('api/public/verify-certificate/', verify_certificate, name='verify-certificate'),
    path('api/public/verify-certificate/photo/', verify_certificate_photo, name='verify-certificate-photo'),
    path('api/public/site-images/', public_site_images, name='public-site-images'),
    path('api/public/contact/', contact_submit, name='public-contact'),
    path('api/public/rsvp-pass.png', rsvp_pass_qr, name='rsvp-pass-qr'),
    path('api/rsvp/check-in/', rsvp_check_in, name='rsvp-check-in'),
    path('api/rsvp/guests/', rsvp_guest_list, name='rsvp-guests'),
    # The waiting list: one booking approved or rejected, and the whole of
    # what somebody filled in.
    path('api/rsvp/decide/', rsvp_waitlist_decide, name='rsvp-decide'),
    path('api/rsvp/record/<int:pk>/', rsvp_record, name='rsvp-record'),
    path('api/public/event-gallery/<slug:event_slug>/', public_gallery,
         name='public-event-gallery'),
    path('api/public/event-gallery/<slug:event_slug>/asset/<uuid:asset_id>/<str:variant>.webp',
         gallery_asset, name='event-gallery-asset'),
    path('api/event-gallery/<slug:event_slug>/photos/', gallery_photos,
         name='event-gallery-photos'),
    path('api/event-gallery/<slug:event_slug>/photos/<int:pk>/', gallery_photo_detail,
         name='event-gallery-photo-detail'),
    path('api/event-gallery/<slug:event_slug>/reorder/', gallery_reorder,
         name='event-gallery-reorder'),
    path('api/public/otp/send/', otp_send, name='public-otp-send'),
    path('api/public/otp/verify/', otp_verify, name='public-otp-verify'),
    path('api/public/otp/verify-token/', otp_verify_token, name='public-otp-verify-token'),
    path('api/public/talent-pool/', public_talent_pool, name='public-talent-pool'),
    path('api/public/talent-logo/<str:name>', public_talent_logo, name='public-talent-logo'),
    path('api/public/podcasts/', public_podcasts, name='public-podcasts'),
    path('api/public/podcast-audio/<str:name>', public_podcast_audio, name='public-podcast-audio'),
    path('api/public/site-image/<str:key>/', public_site_image, name='public-site-image'),
    # Same view, extension form. Cloudflare caches by file extension, so the
    # slash form is never edge-cached; the feed hands out this one. The old
    # route stays because it is already in cached pages and sent emails.
    path('api/public/site-image/<str:key>.webp', public_site_image,
         name='public-site-image-webp'),
    path('api/public/email-template/<str:key>/', PublicEmailTemplateView.as_view(), name='public-email-template'),
    path('api/token/', CustomTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/session/activity/', PortalSessionActivityView.as_view(), name='portal_session_activity'),
    path('api/session/logout/', PortalSessionLogoutView.as_view(), name='portal_session_logout'),
    path('api/meet-create/issue/', MeetingCreationIssueView.as_view()),
    path('api/meet-create/redeem/', MeetingCreationRedeemView.as_view()),
    path('api/meet-create/sign-in/', MeetingCreationLoginView.as_view()),
    path('api/meet-create/sign-out/', MeetingCreationLogoutView.as_view()),
    path('api/mobile/token/', MobileTokenObtainPairView.as_view(), name='mobile_token_obtain_pair'),
    path('api/token/refresh/', RevocableTokenRefreshView.as_view(), name='token_refresh'),
    # Unsubscribe links are printed in every marketing email, so they get a
    # short public path of their own rather than /api/accounts/... — it reads
    # better in a footer and says nothing about the admin app behind it.
    path('api/mail/', include(('accounts_app.mail_urls', 'mail'), namespace='mail')),
    path('api/accounts/', include('accounts_app.urls')),
    path('api/landing/', include('tiesverse_app.urls')),
    path('api/career/', include('career_app.urls')),
    path('api/form-portal/', include('career_app.form_portal_urls')),
    path('api/webinar/', include('webinar_app.urls')),
    path('api/learn/', include('learn_app.urls')),
    path('api/docs/', include('docs_app.urls')),
    path('api/nimble/', include('nimble_app.urls')),
    path('api/mail/', include('mail_app.urls')),
    path('api/content/', include('content_app.urls')),
    path('api/finance/', include('finance_app.urls')),
    path('api/media/upload/', MediaUploadView.as_view(), name='media_upload'),
    path('api/media/upload-file/', DocumentUploadView.as_view(), name='media_upload_file'),
    path('api/media/images/', CloudinaryImageListView.as_view(), name='media_images'),
    path('api/certificates/proxy/<path:remote_path>', certificate_generator_proxy, name='certificate_generator_proxy'),
    path('api/article-seo/review/', article_seo_review, name='article_seo_review'),
    path('api/wordpress/<path:remote_path>', wordpress_proxy, name='wordpress_proxy'),
    path('api/wordpress-authors/', wordpress_authors, name='wordpress_authors'),
    path('api/certificates/sources/', certificate_sources, name='certificate_sources'),
    path('api/certificates/import-rows/', certificate_import_rows, name='certificate_import_rows'),
    path('api/certificates/import-records/', certificate_import_records, name='certificate_import_records'),
    path('api/certificates/records/', certificate_records, name='certificate_records'),
    path('api/certificates/records/csv/', certificate_records_csv, name='certificate_records_csv'),
    path('api/certificates/records/mark-emailed/', certificate_mark_emailed, name='certificate_mark_emailed'),
    path('api/certificates/records/send-emails/', certificate_send_emails, name='certificate_send_emails'),
    path('api/certificates/render/', certificate_render, name='certificate_render'),
    path('api/certificates/import-pdf/', certificate_import_pdf, name='certificate_import_pdf'),
    path('api/data-sources/', list_data_sources, name='data_sources'),
    path('api/data-sources/<str:source_id>/rows/', data_source_rows, name='data_source_rows'),
    path('api/technical/stats/', technical_stats, name='technical_stats'),
    path('api/', include(router.urls)),
]
