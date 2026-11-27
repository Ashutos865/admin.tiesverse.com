"""Deliver approved BRICS follow-ups in one resumable, dry-run-first batch."""

import time
from collections import Counter

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts_app.models import EmailSendLog, MailContact
from accounts_app.unsubscribe import get_or_create_contact, unsubscribe_headers, unsubscribe_link
from config.certificate_workflow import record_certificate
from config.email_utils import send_email
from tiesverse_app.brics_followup_delivery import audience
from tiesverse_app.brics_followup_preview import (
    EVENT_DATE, EVENT_TITLE, attendee_certificate, build_previews,
)
from tiesverse_app.models import DataStore
from webinar_app import certificates as webinar_certificates, turso_client


EVENT_KEY = 'brics-2026'
CONTEXT = 'brics_followup'
SUCCESS = ('sent', 'delivered', 'bounced', 'complained')


def _prior_state(person):
    rows = EmailSendLog.objects.filter(
        recipient_email__iexact=person.email,
        template_key=f'brics_followup_{person.kind}',
        event_key=EVENT_KEY,
    ).order_by('-sent_at').values_list('status', flat=True)
    if any(status in SUCCESS for status in rows):
        return 'already_sent'
    if 'sending' in rows:
        return 'uncertain_send'
    return ''


def _verified_certificate(person):
    attachment, cert_id, template_id, template_name, reused = attendee_certificate(
        person.name, person.email,
    )
    if not reused:
        recorded = record_certificate(
            cert_id, person.name, EVENT_TITLE,
            source_type='webinar',
            source_ref=f'{webinar_certificates.fold(EVENT_TITLE)[:120]}|{person.email}'[:255],
            person_email=person.email, template_id=template_id,
            template_name=template_name, position='Participant', email_status='not_sent',
            extra={
                'doc_type': webinar_certificates.DOC_TYPE, 'event': EVENT_TITLE,
                'event_key': EVENT_KEY, 'event_date': EVENT_DATE,
                'event_type': 'Policy Dialogue', 'speakers': '',
            },
        )
        if not recorded:
            raise RuntimeError('Could not record the certificate for verification.')
    rows = turso_client.execute(
        'SELECT person_name, person_email FROM certificate_records WHERE certificate_id=:id',
        {'id': cert_id},
    )
    if len(rows) != 1 or rows[0].get('person_name') != person.name or (
        str(rows[0].get('person_email') or '').lower() != person.email
    ):
        raise RuntimeError('The certificate verification record does not match this person.')
    return attachment, cert_id


def _deliver(person):
    contact = MailContact.objects.filter(email__iexact=person.email).first()
    if contact and contact.status != MailContact.ACTIVE:
        return 'suppressed'
    contact = get_or_create_contact(person.email, name=person.name)
    preview = {p.kind: p for p in build_previews(person.name, unsubscribe_link(contact))}[person.kind]
    if preview.has_certificate != (person.kind == 'attended'):
        raise RuntimeError('Certificate eligibility does not match the mail template.')

    attachment, cert_id = (None, '')
    if person.kind == 'attended':
        attachment, cert_id = _verified_certificate(person)

    log = EmailSendLog.objects.create(
        recipient_email=person.email, recipient_name=person.name,
        template_key=f'brics_followup_{person.kind}',
        template_name=f'BRICS follow-up: {person.kind}',
        subject=preview.subject, context=CONTEXT, event_key=EVENT_KEY,
        event_type='dialogue', status='sending', certificate_id=cert_id,
        sent_by='brics-followup-batch',
    )
    try:
        result = send_email(
            person.email, preview.subject, preview.html, text_body=preview.text,
            from_email='"Tiesverse Events" <noreply-events@mail.tiesverse.com>',
            reply_to='hello@tiesverse.com',
            attachments=[attachment] if attachment else None,
            headers=unsubscribe_headers(contact), detailed=True,
        )
        log.status = 'sent' if result['ok'] else 'failed'
        log.error = result.get('error') or ''
        log.message_id = result.get('message_id') or ''
        log.save(update_fields=['status', 'error', 'message_id'])
        if not result['ok']:
            return 'failed'
        if cert_id:
            turso_client.execute(
                'UPDATE certificate_records SET email_status=:status WHERE certificate_id=:id',
                {'status': 'sent', 'id': cert_id},
            )
        return 'sent'
    except Exception as exc:
        # An unknown SES outcome must stay "sending": a retry might double-send.
        raise RuntimeError(f'RSVP {person.record_id}: uncertain send; reconcile log {log.id}') from exc


class Command(BaseCommand):
    help = 'Send the approved BRICS follow-ups. Dry run unless --send is supplied.'

    def add_arguments(self, parser):
        parser.add_argument('--send', action='store_true')
        parser.add_argument('--sleep', type=float, default=0.4)

    def handle(self, *args, **options):
        store = DataStore.objects.filter(slug='brics-dialogue-rsvp').first()
        if not store:
            raise CommandError('BRICS RSVP store unavailable. Nothing sent.')
        people, problems = audience(store.records.all().only('id', 'data').order_by('id'))
        if problems:
            raise CommandError('Audience preflight failed; nothing sent: ' + '; '.join(problems[:12]))
        counts = Counter(person.kind for person in people)
        self.stdout.write(f'Audience: {len(people)} unique people, '
                          f'{counts["attended"]} attended, {counts["waitlisted"]} unconfirmed, '
                          f'{counts["no_show"]} no-show; '
                          f'{sum(p.kind == "attended" and p.role == "guest" for p in people)} attended plus-ones.')

        ready, held = [], Counter()
        for person in people:
            state = _prior_state(person)
            if not state:
                contact = MailContact.objects.filter(email__iexact=person.email).first()
                if contact and contact.status != MailContact.ACTIVE:
                    state = 'suppressed'
            if state:
                held[state] += 1
            else:
                ready.append(person)
        self.stdout.write(f'Ready: {len(ready)}; held: {dict(held)}')
        if not options['send']:
            self.stdout.write('Dry run only. No email sent. Add --send to deliver the batch.')
            return

        if len(people) < 100 or not counts['attended'] or not counts['waitlisted'] or not counts['no_show']:
            raise CommandError('Audience count unexpectedly small/incomplete. Nothing sent.')
        if not settings.AWS_SES_ACCESS_KEY_ID or not settings.AWS_SES_SECRET_ACCESS_KEY:
            raise CommandError('SES is not configured. Nothing sent.')
        if not turso_client.is_configured():
            raise CommandError('Certificate verification store is not configured. Nothing sent.')

        outcome = Counter()
        for index, person in enumerate(ready, start=1):
            state = _prior_state(person)
            if state:
                outcome[state] += 1
                continue
            try:
                state = _deliver(person)
            except Exception as exc:
                self.stderr.write(f'RSVP {person.record_id} ({person.kind}): {exc}')
                state = 'failed_or_uncertain'
            outcome[state] += 1
            if index % 10 == 0 or state not in ('sent', 'suppressed'):
                self.stdout.write(f'Progress {index}/{len(ready)}: {dict(outcome)}')
            if options['sleep'] > 0:
                time.sleep(options['sleep'])
        self.stdout.write(f'Finished: {dict(outcome)}')
        if outcome['failed'] or outcome['failed_or_uncertain']:
            raise CommandError('Some recipients failed or need reconciliation. Rerun dry-run first.')
