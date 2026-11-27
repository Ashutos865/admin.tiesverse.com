"""Recipients for confidential HR and task-escalation notices."""

from django.contrib.auth import get_user_model
from django.db.models import Q

from accounts_app.account_status import account_access_allowed
from .access import get_member_for_user
from .models import MemberAccount, OnboardingSubmission


def hr_notice_recipients():
    """Return active super admins and verified HR members, never advisory."""
    hr_ids = list(MemberAccount.objects.filter(
        is_active=True, submission__portal_role='hr',
        submission__status=OnboardingSubmission.STATUS_VERIFIED,
    ).values_list('user_id', flat=True))
    users = (get_user_model().objects.filter(is_active=True)
             .filter(Q(is_superuser=True) | Q(pk__in=hr_ids))
             .exclude(email='').distinct().order_by('pk'))
    recipients = []
    seen = set()
    for user in users:
        if not account_access_allowed(user):
            continue
        member = get_member_for_user(user)
        if member is not None and member.status != OnboardingSubmission.STATUS_VERIFIED:
            continue
        email = user.email.strip().lower()
        if not email or email in seen:
            continue
        seen.add(email)
        recipients.append((user.get_full_name() or user.get_username(), email))
    return recipients
