"""Send the three BRICS follow-up demos to one fixed inbox only."""

from django.core.management.base import BaseCommand, CommandError

from tiesverse_app.brics_followup_preview import (
    EVENT_DATE, EVENT_TITLE, attendee_certificate, build_previews,
)


TEST_INBOX = 'ashutosp865@gmail.com'
RECIPIENT_NAME = 'Ashutosh Patra'


def was_checked_in(store, email):
    """A confirmed registrant or plus-one qualifies only on their own arrival."""
    email = email.strip().lower()
    for record in store.records.all().only('data'):
        data = record.data or {}
        if data.get('waitlisted'):
            continue
        main_arrived = (str(data.get('email') or '').strip().lower() == email
                        and bool(data.get('arrived_at')))
        guest_arrived = (str(data.get('guest_email') or '').strip().lower() == email
                         and bool(data.get('guest_arrived_at')))
        if main_arrived or guest_arrived:
            return True
    return False


class Command(BaseCommand):
    help = 'Preview three BRICS follow-up emails; --send mails only the fixed test inbox.'

    def add_arguments(self, parser):
        parser.add_argument('--send', action='store_true', help='Send three demos to the fixed test inbox.')

    def handle(self, *args, **options):
        if not options['send']:
            for preview in build_previews(RECIPIENT_NAME):
                self.stdout.write(f'{preview.kind}: {preview.subject}; certificate={preview.has_certificate}')
            self.stdout.write('Dry run only. No email sent.')
            return

        from django.conf import settings

        from accounts_app.models import EmailSendLog, MailContact
        from accounts_app.unsubscribe import (
            get_or_create_contact, unsubscribe_headers, unsubscribe_link,
        )
        from config.email_utils import send_email
        from config.certificate_workflow import record_certificate
        from tiesverse_app.models import DataStore
        from webinar_app import certificates as webinar_certificates, turso_client

        store = DataStore.objects.filter(slug='brics-dialogue-rsvp').first()
        if store is None:
            raise CommandError('BRICS attendance records are unavailable. Nothing sent.')
        if not was_checked_in(store, TEST_INBOX):
            raise CommandError('The test inbox is not marked attended for BRICS. Nothing sent.')

        existing = MailContact.objects.filter(email=TEST_INBOX).first()
        if existing and existing.status != MailContact.ACTIVE:
            raise CommandError('The test inbox is suppressed; no previews were sent.')

        # Fail before the first email if the real certificate cannot be rendered.
        certificate, cert_id, template_id, template_name, reused = attendee_certificate(RECIPIENT_NAME, TEST_INBOX)
        if not reused:
            recorded = record_certificate(
                cert_id, RECIPIENT_NAME, EVENT_TITLE,
                source_type='webinar',
                source_ref=f'{webinar_certificates.fold(EVENT_TITLE)[:120]}|{TEST_INBOX}'[:255],
                person_email=TEST_INBOX, template_id=template_id, template_name=template_name,
                position='Participant', email_status='not_sent',
                extra={
                    'doc_type': webinar_certificates.DOC_TYPE, 'event': EVENT_TITLE,
                    'event_key': 'brics-2026', 'event_date': EVENT_DATE,
                    'event_type': 'Policy Dialogue', 'speakers': '',
                },
            )
            if not recorded:
                raise CommandError('Could not record the certificate for verification. Nothing sent.')

        contact = get_or_create_contact(TEST_INBOX, name=RECIPIENT_NAME)
        previews = build_previews(RECIPIENT_NAME, unsubscribe_link(contact))
        headers = {**unsubscribe_headers(contact), 'X-Tiesverse-Demo': 'BRICS-2026-follow-up'}
        for index, preview in enumerate(previews, start=1):
            if EmailSendLog.objects.filter(
                recipient_email=TEST_INBOX, context='brics_preview',
                subject=preview.subject, status__in=['sent', 'delivered'],
            ).exists():
                self.stdout.write(f'Mail {index}/3 already accepted; skipped.')
                continue
            attachments = [certificate] if preview.has_certificate else None
            if index != 1 and attachments:
                raise CommandError('A non-attendee preview cannot carry a certificate.')
            result = send_email(
                TEST_INBOX,
                preview.subject,
                preview.html,
                text_body=preview.text,
                from_email='"Tiesverse Events" <noreply-events@mail.tiesverse.com>',
                reply_to='hello@tiesverse.com',
                attachments=attachments,
                headers=headers,
                detailed=True,
            )
            if not result['ok']:
                raise CommandError(f'Mail {index} failed: {result["error"]}')
            EmailSendLog.objects.create(
                recipient_email=TEST_INBOX, recipient_name=RECIPIENT_NAME,
                template_key=f'brics_followup_{preview.kind}',
                template_name=f'BRICS follow-up: {preview.kind}',
                subject=preview.subject, context='brics_preview',
                event_key='brics-2026', event_type='dialogue', status='sent',
                certificate_id=cert_id if preview.has_certificate else '',
                message_id=result.get('message_id', ''), sent_by='brics-preview-command',
            )
            if preview.has_certificate:
                turso_client.execute(
                    'UPDATE certificate_records SET email_status=:status WHERE certificate_id=:id',
                    {'status': 'sent', 'id': cert_id},
                )
            self.stdout.write(f'Mail {index}/3 sent to {TEST_INBOX} (SES accepted).')
