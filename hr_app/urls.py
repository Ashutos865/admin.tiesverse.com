from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    HRCertificateViewSet, InternVolunteerViewSet, OfferLetterLogViewSet,
    OfferTemplateViewSet, RecruitmentCandidateViewSet, dashboard,
    policies, policy_detail, public_document_request, public_document_submit,
    public_document_upload, mail_templates, mail_template_detail,
)

router = DefaultRouter()
router.register('recruitment', RecruitmentCandidateViewSet)
router.register('interns-volunteers', InternVolunteerViewSet)
router.register('certificates', HRCertificateViewSet)
router.register('offer-templates', OfferTemplateViewSet)
router.register('offer-letters', OfferLetterLogViewSet)

urlpatterns = [
    path('dashboard/', dashboard, name='hr-dashboard'),
    path('policies/', policies, name='hr-policies'),
    path('policies/<str:policy_id>/', policy_detail, name='hr-policy-detail'),
    path('mail-templates/', mail_templates, name='hr-mail-templates'),
    path('mail-templates/<str:template_key>/', mail_template_detail, name='hr-mail-template-detail'),
    path('public/document-request/<str:token>/', public_document_request, name='hr-public-document-request'),
    path('public/document-request/<str:token>/upload/', public_document_upload, name='hr-public-document-upload'),
    path('public/document-request/<str:token>/submit/', public_document_submit, name='hr-public-document-submit'),
    path('', include(router.urls)),
]
