"""One-time date-of-birth collection for existing, verified members."""

import hashlib

from django.core import signing

from .models import MemberAccount, OnboardingSubmission


SALT = 'career.member.birth-date.v1'
LINK_MAX_AGE_SECONDS = 7 * 24 * 60 * 60


def eligible_member(member):
    if (
        member.status != OnboardingSubmission.STATUS_VERIFIED
        or member.account_status != 'ACTIVE'
        or member.date_of_birth is not None
        or not (member.candidate_name or '').strip()
        or not (member.candidate_email or '').strip()
    ):
        return None
    email = member.candidate_email.strip().casefold()
    if OnboardingSubmission.objects.filter(candidate_email__iexact=email).count() != 1:
        return None
    account = MemberAccount.objects.filter(submission=member).first()
    if not account or not account.is_active or not account.user.is_active:
        return None
    if (account.user.email or '').strip().casefold() != email:
        return None
    return account


def issue_birth_date_token(member):
    account = eligible_member(member)
    if account is None:
        raise ValueError('Member is not uniquely eligible for a birth-date request.')
    return signing.dumps({
        'member': member.pk,
        'account': account.pk,
        'email_hash': hashlib.sha256(member.candidate_email.strip().casefold().encode()).hexdigest(),
    }, salt=SALT)


def member_from_birth_date_token(token):
    if not isinstance(token, str) or len(token) > 512:
        return None
    try:
        payload = signing.loads(token, salt=SALT, max_age=LINK_MAX_AGE_SECONDS)
        member = OnboardingSubmission.objects.get(pk=payload['member'])
    except (signing.BadSignature, KeyError, TypeError, ValueError, OnboardingSubmission.DoesNotExist):
        return None
    account = eligible_member(member)
    if account is None or account.pk != payload.get('account'):
        return None
    email_hash = hashlib.sha256(member.candidate_email.strip().casefold().encode()).hexdigest()
    if payload.get('email_hash') != email_hash:
        return None
    return member
