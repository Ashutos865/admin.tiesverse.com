from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    DepartmentViewSet, TeamMemberViewSet, TeamMemberSocialViewSet,
    EventViewSet, EventSpeakerViewSet, EventRegistrationViewSet, MediaPostViewSet,
    WebinarListingViewSet, TechProductViewSet, BrandViewSet,
)
from .views import site_images_admin, site_image_upload
from .podcast_views import podcasts_admin, podcast_detail, podcast_audio_upload
from .contact_views import contact_messages, contact_message_detail
from .talent_views import talent_admin, talent_detail, talent_logo_upload
from .research_views import research_page_admin, research_reports_admin, research_report_admin_detail
from .blog_views import blog_access, blog_posts, blog_post_detail, blog_grants, blog_authors
from .data_api import (
    data_stores, data_store_detail, data_store_records, data_keys, data_key_detail,
)

router = DefaultRouter()
router.register(r'departments', DepartmentViewSet)
router.register(r'team_members', TeamMemberViewSet)
router.register(r'team_member_socials', TeamMemberSocialViewSet)
router.register(r'events', EventViewSet)
router.register(r'event_speakers', EventSpeakerViewSet)
router.register(r'media_posts', MediaPostViewSet)
router.register(r'event_registrations', EventRegistrationViewSet)
router.register(r'webinars', WebinarListingViewSet)
router.register(r'tech-products', TechProductViewSet, basename='tech-product')
router.register(r'brands', BrandViewSet, basename='brand')

urlpatterns = [
    path('site-images/', site_images_admin, name='site-images-admin'),
    path('talent-pool/', talent_admin, name='talent-admin'),
    path('research-page/', research_page_admin, name='research-page-admin'),
    path('research-reports/', research_reports_admin, name='research-reports-admin'),
    path('research-reports/<int:pk>/', research_report_admin_detail, name='research-report-admin-detail'),
    # Blogs (Advisory + admin-granted members). See blog_views.py.
    path('blog/access/', blog_access, name='blog-access'),
    path('blog/posts/', blog_posts, name='blog-posts'),
    path('blog/posts/<int:pk>/', blog_post_detail, name='blog-post-detail'),
    path('blog/grants/', blog_grants, name='blog-grants'),
    path('blog/authors/', blog_authors, name='blog-authors'),
    path('talent-pool/<int:pk>/', talent_detail, name='talent-detail'),
    path('talent-pool/<int:pk>/logo/', talent_logo_upload, name='talent-logo-upload'),
    path('contact-messages/', contact_messages, name='contact-messages'),
    path('contact-messages/<int:pk>/', contact_message_detail, name='contact-message-detail'),
    path('podcasts/', podcasts_admin, name='podcasts-admin'),
    path('podcasts/<int:pk>/', podcast_detail, name='podcast-detail'),
    path('podcasts/<int:pk>/audio/', podcast_audio_upload, name='podcast-audio-upload'),
    path('site-image-upload/', site_image_upload, name='site-image-upload'),
    # ── Data API management (Advisory only) ──
    path('data-stores/', data_stores, name='data-stores'),
    path('data-stores/<int:pk>/', data_store_detail, name='data-store-detail'),
    path('data-stores/<int:pk>/records/', data_store_records, name='data-store-records'),
    path('data-stores/<int:pk>/keys/', data_keys, name='data-keys'),
    path('data-stores/<int:pk>/keys/<int:key_pk>/', data_key_detail, name='data-key-detail'),
    path('', include(router.urls)),
]
