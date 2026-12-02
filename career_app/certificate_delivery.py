"""One immutable HR document per member and document type, with repeatable delivery.

The member keeps the number and private PDF after offboarding. A failed email
does not create a second certificate; a resend uses the stored PDF and number.
"""
import logging
import re
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts_app.campaign_jobs import (
    generate_single_certificate, generator_get_template, preflight_certificate_values,
)
from config.email_templates import get_template, render_tokens, resolve_from
from config.email_utils import send_email

from .models import DocumentAuditLog, OnboardingSubmission
from .providers import R2Storage

logger = logging.getLogger(__name__)

LABELS = {
    'offer_letter': 'Offer Letter',
    'internship_cert': 'Internship Certificate',
    'lor': 'Letter of Recommendation',
    'noc': 'No Objection Certificate',
}
STAMP_FIELDS = {
    'internship_cert': ('cert_internship_issued_at', 'cert_internship_issued_by'),
    'lor': ('cert_lor_issued_at', 'cert_lor_issued_by'),
    'noc': ('cert_noc_issued_at', 'cert_noc_issued_by'),
}
RESERVATION_TIMEOUT = timedelta(minutes=15)


def delivery_state(sub, key):
    meta = (sub.certificate_delivery or {}).get(key) or {}
    cert_id = (sub.certificate_ids or {}).get(key, '')
    return {'certificate_id': cert_id, 'status': meta.get('status') or
            ('issued_status_unknown' if cert_id or (key in STAMP_FIELDS and
             getattr(sub, STAMP_FIELDS[key][0], None)) else 'not_issued'),
            'sent_at': meta.get('sent_at'), 'last_error': meta.get('last_error', ''),
            'attempts': meta.get('attempts', 0)}


def _pdf_key(sub_id, key, cert_id):
    safe_id = re.sub(r'[^A-Za-z0-9_.-]', '_', cert_id)
    return f'hr-certificates/{sub_id}/{key}/{safe_id}.pdf'


def send_document(sub, key, *, template_id='', values=None, id_var='',
                  email_template='certificate_issue', email_values=None,
                  actor='system', actor_user=None, resend=False, filename=''):
    """Return {sent, certificate_id, resent, error?}. Never replace an ID.

    The reservation is committed before calling email. This prevents parallel
    requests from sending two copies and preserves the ID on any mail failure.
    A stale reservation may be retried with the same ID and PDF.
    """
    if key not in LABELS:
        return {'sent': False, 'error': 'Invalid certificate type.'}
    label = LABELS[key]
    now = timezone.now()
    try:
        with transaction.atomic():
            member = OnboardingSubmission.objects.select_for_update().get(pk=sub.pk)
            if not member.candidate_email:
                return {'sent': False, 'error': 'This member has no email address.'}
            all_meta = dict(member.certificate_delivery or {})
            meta = dict(all_meta.get(key) or {})
            cert_id = (member.certificate_ids or {}).get(key, '')
            if meta.get('status') == 'sent' and not resend:
                return {'sent': False, 'error': f'{label} already issued as {cert_id}. Use Resend.',
                        'certificate_id': cert_id, 'code': 'already_sent'}
            started = meta.get('started_at')
            if meta.get('status') == 'sending' and started:
                try:
                    from django.utils.dateparse import parse_datetime
                    if now - parse_datetime(started) < RESERVATION_TIMEOUT:
                        return {'sent': False, 'error': 'A certificate send is already in progress.',
                                'certificate_id': cert_id, 'code': 'send_in_progress'}
                except (TypeError, ValueError):
                    pass

            # Once stored, the design and values are immutable for a resend.
            template_id = meta.get('template_id') or template_id
            values = dict(meta.get('values') or values or {})
            id_var = meta.get('id_var') or id_var
            email_template = meta.get('email_template') or email_template
            email_values = dict(meta.get('email_values') or email_values or {})
            if not template_id:
                return {'sent': False, 'error': 'Choose a certificate design first.'}
            tpl = get_template(email_template)
            if tpl is None:
                return {'sent': False, 'error': 'Unknown email template.'}
            if not id_var:
                design = generator_get_template(template_id) or {}
                id_var = next((v['name'] for v in design.get('variables', [])
                               if v.get('generator_enabled') and v.get('name')), '')
            if cert_id and not id_var:
                return {'sent': False, 'error': 'The selected design has no certificate number field.'}
            if cert_id:
                values[id_var] = cert_id
            blank = preflight_certificate_values(template_id, values, id_var=id_var)
            if blank:
                return {'sent': False, 'error': blank, 'certificate_id': cert_id}

            pdf_key = meta.get('pdf_key', '')
            if not pdf_key:
                pdf, generated_id, err = generate_single_certificate(
                    template_id, values, id_var=id_var or None)
                if pdf is None or not generated_id:
                    return {'sent': False, 'error': err or 'Certificate generation failed.'}
                if cert_id and generated_id != cert_id:
                    return {'sent': False, 'error': 'The design changed the existing certificate number.'}
                cert_id = cert_id or generated_id
                pdf_key = _pdf_key(member.pk, key, cert_id)
                # Keep the exact PDF for later sends; never overwrite an issued PDF.
                R2Storage().put_object(pdf_key, pdf, 'application/pdf')
                ids = dict(member.certificate_ids or {})
                ids[key] = cert_id
                member.certificate_ids = ids
            meta.update({'status': 'sending', 'started_at': now.isoformat(),
                         'certificate_id': cert_id, 'pdf_key': pdf_key,
                         'template_id': template_id, 'values': values, 'id_var': id_var,
                         'email_template': email_template, 'email_values': email_values,
                         'attempts': int(meta.get('attempts') or 0) + 1,
                         'last_error': ''})
            all_meta[key] = meta
            member.certificate_delivery = all_meta
            fields = ['certificate_ids', 'certificate_delivery']
            if key in STAMP_FIELDS:
                at_field, by_field = STAMP_FIELDS[key]
                if not getattr(member, at_field):
                    setattr(member, at_field, now)
                    setattr(member, by_field, actor)
                    fields += [at_field, by_field]
            member.save(update_fields=fields)
    except Exception as exc:  # noqa: BLE001
        logger.exception('HR certificate reservation failed for %s / %s', sub.pk, key)
        return {'sent': False, 'error': f'Certificate could not be prepared: {exc}'}

    error = ''
    try:
        from config.certificate_workflow import record_certificate
        record_certificate(cert_id, member.candidate_name, label,
                           source_type='hr', source_ref=str(member.pk),
                           person_email=member.candidate_email,
                           template_id=template_id, position=member.role_offered,
                           extra={'doc_type': label}, email_status='not_sent')
    except Exception:  # noqa: BLE001
        logger.exception('Could not register HR certificate %s for verification', cert_id)
    try:
        pdf = R2Storage().get_object(pdf_key)
        ctx = {
            'name': member.candidate_name or 'there', 'document': label,
            'subject_title': label, 'issued_by': actor,
            'role': member.role_offered or '',
            'department': ', '.join(member.assigned_departments or []),
            'certificate_id': cert_id,
            'portal_url': f'https://tiesverse.com/verify?id={cert_id}',
        }
        # An email field must never replace the immutable ID or recipient name.
        for token, value in email_values.items():
            if token not in ctx and str(value).strip():
                ctx[str(token)] = value
        ok = send_email(
            member.candidate_email, render_tokens(tpl.subject, ctx),
            render_tokens(tpl.body_html, ctx), from_email=resolve_from(tpl),
            attachments=[(filename or f'{label} - {member.candidate_name}.pdf', pdf, 'pdf')],
            enabled=True, career_related=True,
        )
        if not ok:
            error = 'The email provider did not accept the certificate.'
    except Exception as exc:  # noqa: BLE001
        logger.exception('HR certificate email failed for %s / %s', sub.pk, key)
        error = str(exc)[:300]

    with transaction.atomic():
        member = OnboardingSubmission.objects.select_for_update().get(pk=sub.pk)
        all_meta = dict(member.certificate_delivery or {})
        meta = dict(all_meta.get(key) or {})
        meta['status'] = 'failed' if error else 'sent'
        meta['last_error'] = error
        if not error:
            meta['sent_at'] = timezone.now().isoformat()
            meta['sent_to'] = member.candidate_email
        all_meta[key] = meta
        member.certificate_delivery = all_meta
        member.save(update_fields=['certificate_delivery'])
        DocumentAuditLog.objects.create(
            submission=member, doc_type=key,
            action=DocumentAuditLog.ACTION_CHANGED if error else DocumentAuditLog.ACTION_ISSUED,
            performed_by_name=actor, performed_by_user=actor_user,
            note=(f'Email failed for {cert_id}: {error}' if error else
                  f'{"Resent" if resend else "Sent"} {cert_id} to {member.candidate_email}'),
        )
    if not error:
        try:
            from config.certificate_workflow import record_certificate
            record_certificate(cert_id, member.candidate_name, label,
                               source_type='hr', source_ref=str(member.pk),
                               person_email=member.candidate_email,
                               template_id=template_id, position=member.role_offered,
                               extra={'doc_type': label})
            # A number may have been minted earlier with email_status=not_sent.
            from webinar_app import turso_client
            if turso_client.is_configured():
                turso_client.execute(
                    "UPDATE certificate_records SET email_status='sent', "
                    "updated_at=:updated_at WHERE certificate_id=:cert_id "
                    "AND source_type='hr'",
                    {'updated_at': timezone.now().isoformat(), 'cert_id': cert_id},
                )
        except Exception:  # noqa: BLE001
            logger.exception('Could not update verification record for %s', cert_id)
    return {'sent': not bool(error), 'certificate_id': cert_id,
            'resent': bool(resend and not error), 'to': member.candidate_email,
            'error': error}
