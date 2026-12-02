"""Issuing an HR document: the offer letter, the completion certificate, the LOR.

One place, because these three differ only in which design they use and what
the covering email says. Every one of them:

  * takes its design from the certificate registry, never from code;
  * is refused rather than sent blank, by the same preflight the panel uses;
  * must carry a certificate number, so it can be verified afterwards;
  * is recorded on the member and on the public verify page;
  * never raises. A document that fails must not take down the thing that
    triggered it — verifying somebody's account has to succeed even if their
    offer letter does not.

The caller gets (certificate_id, error). An error is a sentence meant for the
person who has to act on it.
"""
import logging

from django.utils import timezone

from . import cert_slots

logger = logging.getLogger(__name__)


def _member_values(sub, extra=None):
    """What a design can ask for about this person.

    Both spellings of the common fields are supplied — a design written with
    `position` and one written with `role` should both work without anybody
    editing a template.
    """
    dept = ', '.join(sub.assigned_departments or []) or ''
    role = sub.role_offered or (sub.portal_role or 'Intern').title()
    lead = ''
    try:
        from . import tenure
        pairs = tenure.leads_for(sub)
        lead = pairs[0][0] if pairs else ''
    except Exception:  # noqa: BLE001 — a missing lead name is not worth failing over
        lead = ''
    values = {
        'name': sub.candidate_name or sub.candidate_email,
        'department': dept,
        'role': role,
        'position': role,
        'date': timezone.localtime().strftime('%d %B %Y'),
        'joining_date': sub.joining_date.strftime('%d %B %Y') if sub.joining_date else
                        timezone.localtime().strftime('%d %B %Y'),
        'r_name': lead,
        'reporting_to': lead,
        'email': sub.candidate_email or '',
    }
    values.update(extra or {})
    return values


def issue(sub, slot_key, doc_label, email_template='certificate_issue',
          cert_field=None, extra_values=None, actor='system', resend=False):
    """Send the configured document once; retry failures with its original ID."""
    try:
        key = cert_field or 'offer_letter'
        saved = (sub.certificate_delivery or {}).get(key) or {}
        if saved.get('template_id'):
            tid, id_var = saved['template_id'], saved.get('id_var', '')
        else:
            tid, id_var, err = cert_slots.template_for(slot_key)
            if err:
                return '', err
        from .certificate_delivery import send_document
        result = send_document(
            sub, key, template_id=tid, id_var=id_var or '',
            values=_member_values(sub, extra_values),
            email_template=email_template, actor=actor, resend=resend,
        )
        if result.get('code') == 'already_sent':
            return result.get('certificate_id', ''), ''
        return result.get('certificate_id', ''), result.get('error', '')
    except Exception as exc:  # noqa: BLE001
        logger.exception('%s failed for %s', doc_label, getattr(sub, 'id', '?'))
        return '', f'{doc_label}: {exc}'

# ── the three documents ───────────────────────────────────────────────────────

def send_offer_letter(sub, actor='system', remark=''):
    """The offer letter, on verification. Once per member.

    `remark` is recorded in the audit log only. The candidate never sees it:
    it is HR's note about the decision, not part of the letter.
    """
    if (sub.certificate_delivery or {}).get('offer_letter', {}).get('status') == 'sent':
        return (sub.certificate_ids or {}).get('offer_letter', ''), ''
    cert_id, err = issue(sub, 'hr.offer_letter', 'Offer Letter',
                         email_template='offer_letter',
                         cert_field='offer_letter', actor=actor)
    if cert_id and remark:
        try:
            from .models import DocumentAuditLog
            DocumentAuditLog.objects.create(
                submission=sub, doc_type='offer_letter',
                action=DocumentAuditLog.ACTION_ISSUED,
                performed_by_name=actor,
                note=f'HR remark (internal): {remark}'[:500])
        except Exception:  # noqa: BLE001
            pass
    return cert_id, err


def send_internship_certificate(sub, actor='system', resend=False):
    """The completion certificate, when a term genuinely ends.

    It is worded he or she, so the design follows the gender recorded on the
    member. Somebody with nothing recorded gets the neutral design rather than
    a guess — the certificate still goes out, correctly worded, which matters
    more than which of three designs carried it.
    """
    slot = cert_slots.completion_slot(getattr(sub, 'gender', ''))
    saved = (sub.certificate_delivery or {}).get('internship_cert') or {}
    tid, _idv, err = cert_slots.template_for(slot) if not saved.get('template_id') else (saved['template_id'], saved.get('id_var', ''), '')
    if err and slot != 'hr.internship_cert':
        # A gendered design was chosen but is unusable. Fall back to the neutral
        # one rather than sending nothing: a finished intern should not go
        # without their certificate because one design was left unset.
        logger.warning('completion design %s unusable (%s); using the neutral one', slot, err)
        slot = 'hr.internship_cert'
    return issue(sub, slot, 'Internship Certificate',
                 cert_field='internship_cert', actor=actor, resend=resend)


def send_lor(sub, actor='system'):
    """A letter of recommendation. Only ever because somebody chose to send it."""
    return issue(sub, 'hr.lor', 'Letter of Recommendation',
                 cert_field='lor', actor=actor)
