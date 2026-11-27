"""Durable confirmation notices for completed account email changes."""

import logging
from datetime import timedelta, timezone as datetime_timezone
from html import escape

from django.db.models import Q
from django.utils import timezone

from config.email_utils import render_email, send_email

from .models import AccountEmailHistory


logger = logging.getLogger(__name__)
LOGO_URL = 'https://www.tiesverse.com/brand-logo.png'
SETTINGS_URL = 'https://admin.tiesverse.com/accounts/settings'
SUPPORT_EMAIL = 'support@tiesverse.com'


def render_change_notice(history, *, previous_inbox):
    old = escape(history.previous_email)
    new = escape(history.new_email)
    changed_at = history.changed_at.astimezone(datetime_timezone.utc).strftime('%d %B %Y at %I:%M %p UTC')
    if previous_inbox:
        subject = 'Your Tiesverse account email was changed'
        paragraphs = [
            f'The email address for your Tiesverse account changed on {changed_at}. '
            'This confirmation was sent to your previous inbox.',
            f'Your account now uses {new}. The previous address, {old}, is no longer used '
            'for sign-in or account notices.',
            f'If you did not make this change, contact {SUPPORT_EMAIL} immediately.',
        ]
    else:
        subject = 'Your new Tiesverse account email is active'
        paragraphs = [
            f'Your Tiesverse account email changed on {changed_at}. '
            'This confirmation was sent to your new inbox.',
            f'You can now sign in using {new} or your username. Account and task notices '
            'will use this new address.',
            f'If you did not make this change, contact {SUPPORT_EMAIL} immediately.',
        ]
    html, plain = render_email(
        'Your account email has changed',
        paragraphs,
        button_label='Open account settings',
        button_url=SETTINGS_URL,
        info_rows=[('Previous email', old), ('New email', new)],
        footer_note='This is a security confirmation. No action is needed if you made this change.',
        preheader=subject,
        logo_url=LOGO_URL,
    )
    return subject, html, plain


def send_change_notices(history_id):
    """Claim one history row and retry only notices not accepted by SES."""
    now = timezone.now()
    claimed = AccountEmailHistory.objects.filter(pk=history_id).filter(
        Q(previous_notice_sent_at__isnull=True) | Q(new_notice_sent_at__isnull=True),
    ).filter(
        Q(notice_claim_until__isnull=True) | Q(notice_claim_until__lte=now),
    ).update(notice_claim_until=now + timedelta(minutes=2))
    if not claimed:
        return 0, 0

    sent = failed = 0
    try:
        history = AccountEmailHistory.objects.get(pk=history_id)
        for previous_inbox, address, field in (
            (True, history.previous_email, 'previous_notice_sent_at'),
            (False, history.new_email, 'new_notice_sent_at'),
        ):
            if getattr(history, field):
                continue
            subject, html, plain = render_change_notice(history, previous_inbox=previous_inbox)
            try:
                result = send_email(
                    address, subject, html, text_body=plain, detailed=True,
                    reply_to=SUPPORT_EMAIL,
                )
            except Exception:
                logger.exception('Email-change confirmation send failed for history %s', history_id)
                result = {'ok': False}
            if result.get('ok'):
                sent += 1
                AccountEmailHistory.objects.filter(pk=history_id).update(**{field: timezone.now()})
            else:
                failed += 1
                logger.warning('Email-change confirmation not accepted for history %s', history_id)
    finally:
        remaining = AccountEmailHistory.objects.filter(pk=history_id).filter(
            Q(previous_notice_sent_at__isnull=True) | Q(new_notice_sent_at__isnull=True),
        ).exists()
        AccountEmailHistory.objects.filter(pk=history_id).update(
            notice_claim_until=timezone.now() + timedelta(minutes=5) if remaining else None,
            notice_last_error='One or more confirmation emails are awaiting retry.' if remaining else '',
        )
    return sent, failed
