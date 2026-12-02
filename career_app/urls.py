from django.urls import path, include
from .birth_date_api import MemberBirthDateView, MemberBirthDatePreviewView

from .cert_slot_views import (
    CertificateSlotCheckView, CertificateSlotListView, CertificateSlotUpdateView,
)
from .views import (
    form_response_stage, form_response_interview, form_response_interview_host,
    panel_portal_access, panel_portal_access_detail,
                    panel_form_shares)
from rest_framework.routers import DefaultRouter
from .views import PositionViewSet, EnrollmentViewSet, OfferLetterViewSet, HRDepartmentViewSet, PolicyViewSet, PersonalNoteViewSet
from .views import (
    FormViewSet, public_form_view, public_form_submit,
    public_form_response_edit, public_form_response_update,
)
from .project_views import (
    ProjectViewSet, ProjectChecklistViewSet, ProjectMessageViewSet,
    DirectMessageViewSet, ProjectNotificationViewSet,
    ProjectTeamViewSet, ProjectMilestoneViewSet, ProjectAttachmentViewSet,
    TaskStepViewSet,
)
from .work_sessions import (
    WorkSessionCheckInView, WorkSessionCheckOutView, WorkSessionActiveView,
    WorkSessionListView, WorkLeaderboardView, AttendanceRowsView, WorkSessionApproveView,
)
from .views import (
    CandidateListView, CandidateDetailView, FormGateView, ResumeDownloadView, SendOfferLetterView,
    InitiateOnboardingView, OnboardingListView, OnboardingDetailView,
    OnboardingVerifyView, OnboardingDocView, ManualAddMemberView,
    OnboardingPublicInfoView, OnboardingPublicUploadView,
    CertificateIssueView, CertificateNumberView, SendCertificateEmailView, DocumentAuditLogListView,
    MeView, DirectorySearchView, ArticleAccessManagementView,
    MemberIdentityClassView, MemberAccountStatusView, MemberIdentityHistoryView,
    MyNotificationPrefsView,
    MemberCrewIdView, CrewReportingView,
    AttendanceListView, AttendanceCheckInView, AttendanceCheckOutView,
    AttendanceApproveView, AttendanceDetailView,
    LeaveListView, LeaveDetailView, LeaveReviewView,
    OffboardingListView, OffboardingDetailView, OffboardingReviewView, OffboardingCertificateView,
    OffboardingRevokeView, OffboardingReactivateView,
    OffboardingTerminateView,
    AssetListView, AssetDetailView, AssetAssignView,
    TaskListView, TaskDetailView,
    AdvisoryTaskOversightView, AdvisoryDailyUpdatesView, WeeklyUpdateView,
    WeeklyUpdateCommentView,
    PublicSignupView, VerifySignupOtpView, SignupListView, ApproveSignupView, TenureListView, TenureActionView, CareerMyAccessView, CareerAccessAdminView, InterviewersView, RejectSignupView,
    ResendCredentialsView,
)

router = DefaultRouter()
router.register(r'positions', PositionViewSet)
router.register(r'enrollments', EnrollmentViewSet, basename='enrollment')
router.register(r'offer-letters', OfferLetterViewSet)
router.register(r'hr-departments', HRDepartmentViewSet)
router.register(r'policies', PolicyViewSet, basename='policy')
router.register(r'my-notes', PersonalNoteViewSet, basename='my-note')
router.register(r'forms', FormViewSet, basename='form')
router.register(r'projects', ProjectViewSet, basename='project')
router.register(r'project-checklist', ProjectChecklistViewSet, basename='project-checklist')
router.register(r'project-messages', ProjectMessageViewSet, basename='project-message')
router.register(r'project-dms', DirectMessageViewSet, basename='project-dm')
router.register(r'project-notifications', ProjectNotificationViewSet, basename='project-notification')
router.register(r'project-teams', ProjectTeamViewSet, basename='project-team')
router.register(r'project-milestones', ProjectMilestoneViewSet, basename='project-milestone')
router.register(r'project-attachments', ProjectAttachmentViewSet, basename='project-attachment')
router.register(r'task-steps', TaskStepViewSet, basename='task-step')

urlpatterns = [
    # forms.tiesverse.com management, from inside the panel
    path('form-portal-access/', panel_portal_access, name='form-portal-access'),
    path('form-portal-access/<int:pk>/', panel_portal_access_detail, name='form-portal-access-detail'),
    path('forms/<int:pk>/portal-shares/', panel_form_shares, name='form-portal-shares'),
    # Public form fill (no login) — MUST precede the router so `forms/public/…`
    # is not swallowed by the `forms/<pk>/` detail route.
    path('form-responses/<int:pk>/stage/', form_response_stage,
         name='form-response-stage'),
    path('form-responses/<int:pk>/interview/', form_response_interview,
         name='form-response-interview'),
    path('form-responses/<int:pk>/interview/host/', form_response_interview_host,
         name='form-response-interview-host'),
    path('forms/public/<str:token>/', public_form_view, name='public-form'),
    path('forms/public/<str:token>/submit/', public_form_submit, name='public-form-submit'),
    path('forms/public/<str:token>/edit/<str:edit_token>/', public_form_response_edit, name='public-form-edit'),
    path('forms/public/<str:token>/edit/<str:edit_token>/save/', public_form_response_update, name='public-form-edit-save'),

    path('', include(router.urls)),
    # Current member identity + scope
    path('me/', MeView.as_view(), name='career-me'),
    path('me/notifications/', MyNotificationPrefsView.as_view(), name='my-notifications'),
    path('article-access/', ArticleAccessManagementView.as_view(), name='article-access-manage'),
    # Crew ID identity management
    path('members/<int:pk>/identity-class/', MemberIdentityClassView.as_view(), name='member-identity-class'),
    path('members/<int:pk>/account-status/', MemberAccountStatusView.as_view(), name='member-account-status'),
    path('members/<int:pk>/identity-history/', MemberIdentityHistoryView.as_view(), name='member-identity-history'),
    path('members/<int:pk>/crew-id/', MemberCrewIdView.as_view(), name='member-crew-id'),
    path('crew-reporting/', CrewReportingView.as_view(), name='crew-reporting'),
    # Master directory — unified people search
    path('directory/', DirectorySearchView.as_view(), name='career-directory'),
    path('candidates/', CandidateListView.as_view(), name='career-candidates'),
    path('candidates/<int:pk>/', CandidateDetailView.as_view(), name='career-candidate-detail'),
    path('form-gates/', FormGateView.as_view(), name='career-form-gates'),
    path('resume/<int:pk>/', ResumeDownloadView.as_view(), name='career-resume'),
    path('send-offer/', SendOfferLetterView.as_view(), name='career-send-offer'),

    # ── Onboarding — public (token-based, no JWT) ──────────────────────────
    path('onboarding/public/<str:token>/', OnboardingPublicInfoView.as_view(), name='onboarding-public-info'),
    path('onboarding/public/<str:token>/upload/', OnboardingPublicUploadView.as_view(), name='onboarding-public-upload'),
    path('birth-date/', MemberBirthDateView.as_view(), name='member-birth-date'),
    path('birth-date/preview/', MemberBirthDatePreviewView.as_view(), name='member-birth-date-preview'),

    # ── Onboarding — HR admin (JWT required) ──────────────────────────────
    path('onboarding/initiate/', InitiateOnboardingView.as_view(), name='onboarding-initiate'),
    path('onboarding/manual-add/', ManualAddMemberView.as_view(), name='onboarding-manual-add'),
    path('onboarding/', OnboardingListView.as_view(), name='onboarding-list'),
    path('onboarding/<int:pk>/', OnboardingDetailView.as_view(), name='onboarding-detail'),
    path('onboarding/<int:pk>/verify/', OnboardingVerifyView.as_view(), name='onboarding-verify'),

    # Certificate Automation — which design each automated document uses.
    # Superadmin only; the views enforce it, the route is merely reachable.
    path('cert-slots/', CertificateSlotListView.as_view(), name='cert-slots'),
    path('cert-slots/<str:key>/', CertificateSlotUpdateView.as_view(), name='cert-slot-update'),
    path('cert-slots/<str:key>/check/', CertificateSlotCheckView.as_view(), name='cert-slot-check'),
    path('onboarding/<int:pk>/doc/<str:doc_type>/', OnboardingDocView.as_view(), name='onboarding-doc'),

    # ── Certificates & Audit Logs ─────────────────────────────────────────
    path('onboarding/<int:pk>/certificate/', CertificateIssueView.as_view(), name='certificate-issue'),
    path('onboarding/<int:pk>/certificate-number/', CertificateNumberView.as_view(), name='certificate-number'),
    path('onboarding/<int:pk>/send-certificate/', SendCertificateEmailView.as_view(), name='certificate-send'),
    path('onboarding/<int:pk>/audit-log/', DocumentAuditLogListView.as_view(), name='document-audit-log'),

    # ── Attendance ─────────────────────────────────────────────────────────
    path('attendance/', AttendanceListView.as_view(), name='attendance-list'),
    path('attendance/rows/', AttendanceRowsView.as_view(), name='attendance-rows'),
    path('attendance/<int:pk>/', AttendanceDetailView.as_view(), name='attendance-detail'),
    path('attendance/<int:pk>/approve/', AttendanceApproveView.as_view(), name='attendance-approve'),
    path('attendance/member/<int:member_id>/checkin/', AttendanceCheckInView.as_view(), name='attendance-checkin'),
    path('attendance/member/<int:member_id>/checkout/', AttendanceCheckOutView.as_view(), name='attendance-checkout'),

    # ── Work sessions (multi check-in/out per day) + weekly leaderboard ─────
    path('work-sessions/', WorkSessionListView.as_view(), name='work-sessions'),
    path('work-sessions/checkin/', WorkSessionCheckInView.as_view(), name='work-session-checkin'),
    path('work-sessions/checkout/', WorkSessionCheckOutView.as_view(), name='work-session-checkout'),
    path('work-sessions/active/', WorkSessionActiveView.as_view(), name='work-session-active'),
    path('work-sessions/<int:pk>/approve/', WorkSessionApproveView.as_view(), name='work-session-approve'),
    path('work-leaderboard/', WorkLeaderboardView.as_view(), name='work-leaderboard'),

    # ── Leave Management ───────────────────────────────────────────────────
    path('leave/', LeaveListView.as_view(), name='leave-list'),
    path('leave/<int:pk>/', LeaveDetailView.as_view(), name='leave-detail'),
    path('leave/<int:pk>/review/', LeaveReviewView.as_view(), name='leave-review'),

    # ── Offboarding ────────────────────────────────────────────────────────
    path('offboarding/', OffboardingListView.as_view(), name='offboarding-list'),
    # Before <int:pk>: a literal segment must not be captured as an id.
    path('offboarding/terminate/', OffboardingTerminateView.as_view(), name='offboarding-terminate'),
    path('offboarding/<int:pk>/', OffboardingDetailView.as_view(), name='offboarding-detail'),
    path('offboarding/<int:pk>/review/', OffboardingReviewView.as_view(), name='offboarding-review'),
    path('offboarding/<int:pk>/certificate/', OffboardingCertificateView.as_view(), name='offboarding-certificate'),
    path('offboarding/<int:pk>/revoke/', OffboardingRevokeView.as_view(), name='offboarding-revoke'),
    path('offboarding/<int:pk>/reactivate/', OffboardingReactivateView.as_view(), name='offboarding-reactivate'),

    # ── Asset Management ───────────────────────────────────────────────────
    path('assets/', AssetListView.as_view(), name='asset-list'),
    path('assets/<int:pk>/', AssetDetailView.as_view(), name='asset-detail'),
    path('assets/<int:pk>/assign/', AssetAssignView.as_view(), name='asset-assign'),

    # ── Task Management ────────────────────────────────────────────────────
    path('tasks/', TaskListView.as_view(), name='task-list'),
    path('tasks/<int:pk>/', TaskDetailView.as_view(), name='task-detail'),

    # ── Advisory oversight + weekly team-lead updates ──────────────────────
    path('advisory/task-oversight/', AdvisoryTaskOversightView.as_view(), name='advisory-task-oversight'),
    path('advisory/daily-updates/', AdvisoryDailyUpdatesView.as_view(), name='advisory-daily-updates'),
    path('weekly-updates/', WeeklyUpdateView.as_view(), name='weekly-updates'),
    path('weekly-updates/<int:pk>/comments/', WeeklyUpdateCommentView.as_view(), name='weekly-update-comments'),

    # ── Self-service signup (public hashed link -> OTP) + HR review ─────────
    path('signup/<str:link_hash>/', PublicSignupView.as_view(), name='public-signup'),
    path('signup/<str:link_hash>/verify/', VerifySignupOtpView.as_view(), name='verify-signup-otp'),
    path('signups/', SignupListView.as_view(), name='signup-list'),
    path('signups/<int:pk>/approve/', ApproveSignupView.as_view(), name='signup-approve'),
    path('tenure/', TenureListView.as_view(), name='tenure-list'),
    path('my-access/', CareerMyAccessView.as_view(), name='career-my-access'),
    path('interviewers/', InterviewersView.as_view(), name='career-interviewers'),
    path('access/', CareerAccessAdminView.as_view(), name='career-access'),
    path('tenure/<int:pk>/', TenureActionView.as_view(), name='tenure-action'),
    path('signups/<int:pk>/reject/', RejectSignupView.as_view(), name='signup-reject'),
    path('signups/resend-credentials/', ResendCredentialsView.as_view(), name='signup-resend-credentials'),
]
