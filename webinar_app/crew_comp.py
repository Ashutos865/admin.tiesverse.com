"""
Free webinar/workshop access for current TIES crew.

A person on the team registering for a TIES event should not be charged. The
rule the secretariat asked for is deliberately narrow: CURRENT crew only —
anyone who has resigned, been terminated, suspended or whose engagement expired
pays like any other attendee.

Why account_status and not status
---------------------------------
OnboardingSubmission carries two lifecycle fields. `status` tracks the
onboarding paperwork (pending/submitted/verified/rejected/offboarded), while
`account_status` is the Crew ID Standard lifecycle
(PENDING/ACTIVE/SUSPENDED/EXPIRED/OFFBOARDED/ARCHIVED/CANCELLED).

career_app.offboarding.apply_offboarding sets BOTH, so either would catch a
clean resignation. account_status is used here because it is the only one that
distinguishes SUSPENDED and EXPIRED from ACTIVE — a suspended member still
reads as `verified` on the paperwork field, and would otherwise keep getting
free seats.

Rejoins are handled for free: reactivate_member restores ACTIVE, so a returning
crew member becomes eligible again with no extra work here.

This is a server-side check on purpose. The browser sends the email; nothing it
sends decides the price.
"""
import logging

logger = logging.getLogger(__name__)

# Only a fully active crew member is comped. Every other lifecycle state —
# including PENDING (onboarding incomplete) — pays.
ELIGIBLE_ACCOUNT_STATUS = 'ACTIVE'


def crew_free_access(email):
    """Return crew details if this email belongs to a CURRENT crew member.

    Returns a dict (truthy) for an eligible member, or None. Never raises: a
    lookup failure must fall through to normal paid registration rather than
    break checkout, and must never accidentally grant free access.
    """
    email = (email or '').strip().lower()
    if not email or '@' not in email:
        return None

    try:
        from career_app.models import OnboardingSubmission
    except Exception:  # noqa: BLE001 — career_app unavailable; charge normally
        logger.warning('[crew-comp] career_app not importable; charging normally')
        return None

    try:
        member = (
            OnboardingSubmission.objects
            .filter(candidate_email__iexact=email)
            # A rejoin reuses the same Crew ID on the same row, but a person
            # re-onboarded as a new row would leave two. Prefer an ACTIVE one.
            .order_by('-id')
            .only('id', 'candidate_name', 'candidate_email', 'crew_id',
                  'account_status', 'employment_type')
            .filter(account_status=ELIGIBLE_ACCOUNT_STATUS)
            .first()
        )
    except Exception as exc:  # noqa: BLE001 — DB/migration issue: charge normally
        logger.warning('[crew-comp] lookup failed for %s: %s', email, exc)
        return None

    if member is None:
        return None

    return {
        # The row id lets callers link straight to the member's record; crew_id
        # is the stable public identifier. Both are cheap and already loaded.
        'id': member.id,
        'crew_id': member.crew_id or '',
        'name': member.candidate_name or '',
        'employment_type': member.employment_type or '',
    }
