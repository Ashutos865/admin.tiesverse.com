"""Authoritative linked-member revocation checks shared by authentication paths."""

REVOKED_STATUSES = {'SUSPENDED', 'EXPIRED', 'OFFBOARDED', 'ARCHIVED', 'CANCELLED'}


def account_access_allowed(user):
    if not user or not getattr(user, 'is_authenticated', False) or not user.is_active:
        return False
    from career_app.models import MemberAccount, OnboardingSubmission

    linked = MemberAccount.objects.filter(user_id=user.pk).values(
        'is_active', 'submission__account_status', 'submission__status').first()
    if linked:
        if not linked['is_active']:
            return False
        lifecycle = linked['submission__account_status']
        status = linked['submission__status']
    else:
        # Preserve the legacy email mapping only when there is no explicit link.
        members = list(OnboardingSubmission.objects.filter(candidate_email__iexact=user.email)
                       .values('account_status', 'status')[:2]) if user.email else []
        if len(members) > 1:
            return False
        member = members[0] if members else None
        if not member:
            return True  # Standalone back-office accounts retain their own grants.
        lifecycle, status = member['account_status'], member['status']
    # Legacy verified rows can still have the old default PENDING lifecycle.
    # Explicit revocation always wins over Django groups and permission grants.
    return lifecycle not in REVOKED_STATUSES and status not in {'rejected', 'offboarded'}
