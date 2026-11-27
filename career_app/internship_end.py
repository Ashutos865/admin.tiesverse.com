"""What happens when an internship reaches its last day and nobody decided.

The founder asked for this: the countdown runs, a warning goes out the evening
before, and then on the last day access ends and the internship certificate is
issued — unless HR extended the term, made them a member, or ended it by hand
first.

Cutting somebody's access with no human pressing anything deserves guardrails,
so there are four:

  1. NOTHING ENDS SILENTLY. The evening-before warning must have actually been
     delivered (internship_final_notice_at is set). If that mail never went,
     the ending is postponed and HR is told instead.
  2. A grace day. The term must be genuinely past, not merely due today, so a
     decision made on the last day always wins.
  3. The certificate is checked before it is sent, by the same guard that
     refuses a blank certificate anywhere else. A member never receives an
     empty certificate, and a failed certificate never silently skips.
  4. Preview mode. `--dry-run` reports exactly who would be affected and
     changes nothing, so the whole thing can be watched before it is trusted.

Turned off unless INTERNSHIP_AUTO_END is switched on, so it cannot act until
somebody decides it should.
"""
import logging

from django.conf import settings
from django.utils import timezone

from .models import DocumentAuditLog, OnboardingSubmission
from . import tenure

logger = logging.getLogger(__name__)

# The document this issues, and the label the certificate matrix uses.
CERT_KEY = 'internship_cert'
CERT_LABEL = 'Internship Certificate'


def _template_id():
    """Which certificate design to use.

    From the certificate registry, which a superadmin controls from the panel.
    The old environment variable is still honoured while no design has been
    chosen there, so nothing stopped working the moment the registry arrived.
    """
    try:
        from .cert_slots import template_for
        tid, _id_var, _err = template_for('hr.internship_cert')
        if tid:
            return tid
    except Exception:  # noqa: BLE001 — fall through to the old setting
        pass
    return (getattr(settings, 'INTERNSHIP_CERT_TEMPLATE_ID', '') or '').strip()


def _enabled():
    return bool(getattr(settings, 'INTERNSHIP_AUTO_END', False))


def due_today(today=None):
    """Interns whose term has genuinely passed and who nobody has decided on.

    'Past', not 'due': a term ending today is left alone for the whole of that
    day, so a decision made on the last day is never overtaken by the job.
    """
    today = today or tenure._today()
    return OnboardingSubmission.objects.filter(
        status=OnboardingSubmission.STATUS_VERIFIED,
        portal_role='intern',
        internship_status__in=[tenure.INT_ACTIVE, tenure.INT_AWAITING],
        internship_ends_on__lt=today,
    ).order_by('internship_ends_on')


def _issue_certificate(sub):
    """Generate, verify and email this intern's completion certificate.

    Returns (certificate_id, error). The certificate is refused rather than
    sent blank — the same rule every other issuing path follows.
    """
    tid = _template_id()
    if not tid:
        return '', 'No internship certificate template is configured.'
    from accounts_app.campaign_jobs import (generate_single_certificate,
                                            preflight_certificate_values)
    from config.email_templates import send_template_email
    from config.certificate_workflow import record_certificate

    values = {'name': sub.candidate_name or sub.candidate_email,
              'department': ', '.join(sub.assigned_departments or []),
              'role': sub.role_offered or 'Intern'}
    blank = preflight_certificate_values(tid, values, id_var='cert_id')
    if blank:
        return '', blank

    pdf, cert_id, err = generate_single_certificate(tid, values, id_var='cert_id')
    if pdf is None:
        return '', err or 'The certificate could not be generated.'
    if not cert_id:
        return '', 'The certificate carried no number, so it could not be verified.'

    ok = send_template_email(
        'certificate_issue', sub.candidate_email,
        {'name': sub.candidate_name or 'there', 'document': CERT_LABEL,
         'issued_by': 'Tiesverse HR', 'role': sub.role_offered or 'Intern',
         'department': ', '.join(sub.assigned_departments or []),
         'portal_url': f'https://tiesverse.com/verify?id={cert_id}',
         'certificate_id': cert_id},
        attachments=[(f'Internship Certificate - {sub.candidate_name}.pdf', pdf, 'pdf')],
        force=True)
    if not ok:
        return '', 'The certificate was generated but the email was refused.'

    # On record, so the public verify page can confirm it.
    try:
        record_certificate(cert_id, sub.candidate_name, CERT_LABEL,
                           source_type='hr', source_ref=str(sub.id),
                           person_email=sub.candidate_email, template_id=tid,
                           position=sub.role_offered or '',
                           extra={'doc_type': CERT_LABEL})
    except Exception as exc:  # noqa: BLE001 — the nightly reconcile backfills it
        logger.warning('internship certificate %s not recorded: %s', cert_id, exc)
    try:
        sub.set_certificate_id(CERT_KEY, cert_id)
        sub.cert_internship_issued_at = timezone.now()
        sub.cert_internship_issued_by = 'system (term ended)'
        sub.save(update_fields=['certificate_ids', 'cert_internship_issued_at',
                                'cert_internship_issued_by'])
    except Exception as exc:  # noqa: BLE001
        logger.warning('internship certificate stamp failed for %s: %s', sub.id, exc)
    return cert_id, ''


def _warn_hr(sub, why):
    """Tell HR that an ending was held back, and why. Better a late decision
    than an access cut nobody expected."""
    from config.email_utils import send_email
    from .notification_recipients import hr_notice_recipients
    from config.ties_mail_shell import build
    html = build(
        kicker='INTERNSHIP', title=f'{sub.candidate_name}’s term has ended',
        greeting='Hello,',
        paragraphs=[f'Their internship ended on {sub.internship_ends_on:%d %B %Y} and nobody has decided.',
                    f'Their access has <strong>not</strong> been ended, because {why}',
                    'Please extend the term, make them a member, or end it from the portal.'],
        rows=[('Member', sub.candidate_name or ''), ('Ended', sub.internship_ends_on.strftime('%d %b %Y'))],
        button='Decide now', button_url=tenure.portal_link(sub))
    sent = 0
    for _name, addr in hr_notice_recipients():
        try:
            if send_email(addr, f'Held back: {sub.candidate_name}’s internship ended', html, career_related=True):
                sent += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning('hold-back notice to %s failed: %s', addr, exc)
    return sent


def run(dry_run=False, today=None, say=print):
    """End the terms that are past, or say why each one was left alone."""
    today = today or tenure._today()
    counts = {'ended': 0, 'held_back': 0, 'skipped_no_warning': 0}
    if not _enabled() and not dry_run:
        say('INTERNSHIP_AUTO_END is off — nothing will be ended.')
        return counts

    for sub in due_today(today):
        label = f'{sub.candidate_name} (ended {sub.internship_ends_on:%d %b %Y})'

        # Guard 1: the evening-before warning must have gone out.
        if sub.internship_final_notice_at is None:
            counts['skipped_no_warning'] += 1
            say(f'  HELD BACK (no warning was sent) → {label}')
            if not dry_run:
                _warn_hr(sub, 'the day-before warning was never delivered.')
            continue

        if dry_run:
            counts['ended'] += 1
            say(f'  WOULD END + issue certificate → {label}')
            continue

        # Certificate first: if it cannot be issued, nobody is cut off.
        cert_id, err = _issue_certificate(sub)
        if err:
            counts['held_back'] += 1
            say(f'  HELD BACK ({err}) → {label}')
            _warn_hr(sub, f'their certificate could not be issued: {err}')
            continue

        tenure.release(sub, actor='system (internship term ended)',
                       reason='Internship term completed')
        sub.internship_status = tenure.INT_RELEASED
        sub.save(update_fields=['internship_status'])
        DocumentAuditLog.objects.create(
            submission=sub, doc_type=DocumentAuditLog.DOC_TENURE,
            action=DocumentAuditLog.ACTION_CHANGED, performed_by_name='system',
            note=f'Internship term ended; certificate {cert_id} issued and access closed.'[:500])
        counts['ended'] += 1
        say(f'  ENDED + certificate {cert_id} → {label}')

    return counts
