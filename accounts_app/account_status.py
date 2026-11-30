"""Authoritative linked-member revocation checks shared by authentication paths."""

REVOKED_STATUSES = {'SUSPENDED', 'EXPIRED', 'OFFBOARDED', 'ARCHIVED', 'CANCELLED'}


def member_record_allows_access(user):
    """HR membership is authoritative even when a Django login flag is stale."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    from career_app.models import MemberAccount, OffboardingRequest, OnboardingSubmission

    linked = MemberAccount.objects.filter(user_id=user.pk).values(
        'is_active', 'submission_id', 'submission__account_status', 'submission__status').first()
    if linked:
        if not linked['is_active']:
            return False
        lifecycle = linked['submission__account_status']
        status = linked['submission__status']
        member_id = linked['submission_id']
    else:
        # Preserve the legacy email mapping only when there is no explicit link.
        members = list(OnboardingSubmission.objects.filter(candidate_email__iexact=user.email)
                       .values('id', 'account_status', 'status')[:2]) if user.email else []
        if len(members) > 1:
            return False
        member = members[0] if members else None
        if not member:
            return True  # Standalone back-office accounts retain their own grants.
        lifecycle, status = member['account_status'], member['status']
        member_id = member['id']
    # Legacy verified rows can still have the old default PENDING lifecycle.
    # Explicit revocation always wins over Django groups and permission grants.
    if lifecycle in REVOKED_STATUSES or status != OnboardingSubmission.STATUS_VERIFIED:
        return False
    return not OffboardingRequest.objects.filter(member_id=member_id, status='completed').exists()


def account_access_allowed(user):
    return bool(user and getattr(user, 'is_active', False) and member_record_allows_access(user))
