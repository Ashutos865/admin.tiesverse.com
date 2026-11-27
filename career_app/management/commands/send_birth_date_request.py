"""Send one reviewed DOB request. No bulk selection or implicit send."""

from html import escape
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from career_app.birth_date_request import issue_birth_date_token
from career_app.models import OnboardingSubmission
from config.email_utils import send_email


class Command(BaseCommand):
    help = 'Email one verified member a one-time date-of-birth link via SES.'

    def add_arguments(self, parser):
        parser.add_argument('--member-id', required=True, type=int)
        parser.add_argument('--recipient', required=True)
        parser.add_argument('--send', action='store_true')

    def handle(self, *args, **options):
        member = OnboardingSubmission.objects.filter(pk=options['member_id']).first()
        if member is None:
            raise CommandError('Member not found.')
        recipient = options['recipient'].strip()
        if recipient.casefold() != (member.candidate_email or '').strip().casefold():
            raise CommandError('Recipient does not match the member record.')
        try:
            token = issue_birth_date_token(member)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        if not options['send']:
            self.stdout.write('Eligible. No email sent; pass --send after review.')
            return
        if not getattr(settings, 'DOB_REQUEST_EMAIL_ENABLED', False):
            raise CommandError('DOB request email is disabled in this environment.')
        website = getattr(settings, 'DOB_REQUEST_URL_ORIGIN', '')
        parsed = urlsplit(website)
        if (parsed.scheme != 'https' or parsed.hostname != 'www.tiesverse.com'
                or parsed.port is not None or parsed.username or parsed.password
                or parsed.path or parsed.query or parsed.fragment):
            raise CommandError('DOB_REQUEST_URL_ORIGIN must be https://www.tiesverse.com.')
        if not (getattr(settings, 'AWS_SES_ACCESS_KEY_ID', '') and
                getattr(settings, 'AWS_SES_SECRET_ACCESS_KEY', '')):
            raise CommandError('SES credentials are not configured.')
        link = f'{website}/birth-date/#{token}'
        name = escape(member.candidate_name or 'team member')
        html = (f'<p>Hello {name},</p><p>Please add your date of birth to your Tiesverse '
                f'team record. You do not need to sign in.</p><p><a href="{escape(link, quote=True)}">'
                f'Add your date of birth</a></p><p>This link expires in seven days and can '
                f'be used once. If you did not expect this email, ignore it.</p>')
        text = ('Please add your date of birth to your Tiesverse team record. '
                f'No sign-in is needed. This link expires in seven days and can be used once:\n{link}')
        result = send_email(
            to=recipient, subject='Add your date of birth to your Tiesverse team record',
            html_body=html, text_body=text, enabled=True, detailed=True, career_related=True,
        )
        if not result['ok']:
            raise CommandError(f"SES did not accept the message: {result['error']}")
        self.stdout.write(f"SES accepted one message for member {member.pk}; message ID: {result['message_id']}")
