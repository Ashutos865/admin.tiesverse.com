from django.urls import path, include
from .share_card import public_event_share_card
from .description_review import review_description
from rest_framework.routers import DefaultRouter
from .team_tasks import WebinarTeamTaskList, WebinarTeamTaskDetail, WebinarAssignmentDetail
from .views import (
    webinar_certificates,
    webinar_auto_certificates,
    webinar_certificate_preview,
    webinar_custom_reminders,
    join_info, join_check, join_click,
    webinar_registration_qr,
    WebinarEventViewSet, CalendarEventViewSet,
    register_for_event, list_registrations,
    create_payment_order, verify_payment, razorpay_webhook, payment_reminder,
    check_crew_access,
    master_sheet, sync_payments, source_analytics,
    master_sheet_audience_count,
    refund_registration, sync_registration_payment,
    coupons, coupon_detail, validate_coupon,
    form_questions, form_question_detail, reorder_form_questions,
    form_sections, form_section_detail, reorder_form_sections,
    mark_attended, list_registrations_extended, register_active_crew,
    event_certificate_link,
    list_public_events,
    share_click, share_analytics,
    webinar_broadcast, webinar_send_history, webinar_email_preview,
    generate_webinar_meeting, webinar_meeting_guests, webinar_meeting_guest_manage,
    webinar_revenue,
    webinar_my_access, webinar_access_admin,
    answers_summary,
)

router = DefaultRouter()
router.register(r'events', WebinarEventViewSet)
router.register(r'calendar-events', CalendarEventViewSet)

urlpatterns = [
    path('description-review/', review_description, name='webinar-description-review'),
    path('team-tasks/', WebinarTeamTaskList.as_view(), name='webinar-team-tasks'),
    path('team-tasks/<int:pk>/', WebinarTeamTaskDetail.as_view(), name='webinar-team-task-detail'),
    path('team-tasks/<int:pk>/assignees/<int:member_id>/', WebinarAssignmentDetail.as_view(), name='webinar-task-assignment'),
    # Public endpoints (no auth required)
    path('public-events/', list_public_events, name='webinar-public-events'),
    path('share-card/<slug:slug>.jpg', public_event_share_card, name='webinar-share-card'),
    # Share nudge: one row per share button press, split crew vs public.
    path('share-click/', share_click, name='webinar-share-click'),
    path('share-analytics/', share_analytics, name='webinar-share-analytics'),
    path('register/', register_for_event, name='webinar-register'),
    path('registrations/', list_registrations, name='webinar-registrations'),
    path('answers-summary/', answers_summary, name='answers-summary'),
    path('registrations-full/', list_registrations_extended, name='webinar-registrations-full'),
    path('register-active-crew/', register_active_crew, name='webinar-register-active-crew'),

    # Coupons
    path('coupons/', coupons, name='webinar-coupons'),
    path('coupons/<int:coupon_id>/', coupon_detail, name='webinar-coupon-detail'),
    path('validate-coupon/', validate_coupon, name='webinar-validate-coupon'),

    # Paid flow
    # Display-only lookup: is this email current crew? The price decision
    # itself is made server-side in create-order/.
    path('check-crew/', check_crew_access, name='webinar-check-crew'),
    path('create-order/', create_payment_order, name='webinar-create-order'),
    path('verify-payment/', verify_payment, name='webinar-verify-payment'),
    path('payment-reminder/', payment_reminder, name='webinar-payment-reminder'),
    path('razorpay-webhook/', razorpay_webhook, name='razorpay-webhook'),
    # One row per person, and a manual recovery for payments the webhook missed.
    path('master-sheet/', master_sheet, name='webinar-master-sheet'),
    path('sync-payments/', sync_payments, name='webinar-sync-payments'),
    path('source-analytics/', source_analytics, name='webinar-source-analytics'),
    path('master-sheet-audience/', master_sheet_audience_count,
         name='webinar-master-sheet-audience'),
    path('refund/', refund_registration, name='webinar-refund'),
    path('sync-payment/', sync_registration_payment, name='webinar-sync-payment'),

    # Form questions (custom registration fields per event/webinar)
    path('form-questions/', form_questions, name='webinar-form-questions'),
    path('form-questions/<int:pk>/', form_question_detail, name='webinar-form-question-detail'),
    path('form-questions/reorder/', reorder_form_questions, name='webinar-form-questions-reorder'),
    path('form-sections/', form_sections, name='webinar-form-sections'),
    path('form-sections/<int:pk>/', form_section_detail, name='webinar-form-section-detail'),
    path('form-sections/reorder/', reorder_form_sections, name='webinar-form-sections-reorder'),

    # Attendee tracking
    path('mark-attended/', mark_attended, name='webinar-mark-attended'),

    # Paid-webinar revenue (advisory/admin only)
    path('revenue/', webinar_revenue, name='webinar-revenue'),

    # Certificate link
    path('event-certificate/', event_certificate_link, name='webinar-event-certificate'),

    # Per-webinar mail automation + send analytics
    path('broadcast/', webinar_broadcast, name='webinar-broadcast'),
    path('email-preview/', webinar_email_preview, name='webinar-email-preview'),
    path('send-history/', webinar_send_history, name='webinar-send-history'),
    path('certificates/', webinar_certificates, name='webinar-certificates'),
    path('auto-certificates/', webinar_auto_certificates, name='webinar-auto-certificates'),
    path('certificate-preview/', webinar_certificate_preview, name='webinar-certificate-preview'),
    path('custom-reminders/', webinar_custom_reminders, name='webinar-custom-reminders'),
    # The public Join Page: info, seat check, Join Now (records attendance).
    path('join/<slug:slug>/', join_info, name='webinar-join-info'),
    path('join/<slug:slug>/check/', join_check, name='webinar-join-check'),
    path('join/<slug:slug>/join/', join_click, name='webinar-join-click'),

    # Meeting (one Google Meet per event)
    path('generate-meeting/', generate_webinar_meeting, name='webinar-generate-meeting'),
    path('meeting-guests/', webinar_meeting_guests, name='webinar-meeting-guests'),
    path('meeting-guests/manage/', webinar_meeting_guest_manage, name='webinar-meeting-guest-manage'),

    # Registration QR (PNG) for posters and slides
    path('registration-qr/', webinar_registration_qr, name='webinar-registration-qr'),

    # Granular access control
    path('my-access/', webinar_my_access, name='webinar-my-access'),
    path('access/', webinar_access_admin, name='webinar-access'),

    path('', include(router.urls)),
]
