"""Self-service account email changes requiring proof of both inboxes."""

import logging
import secrets
from datetime import timedelta
from html import escape

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from rest_framework import permissions, response, serializers, views
from rest_framework.throttling import ScopedRateThrottle

from config.email_utils import render_email, send_email
from config.wordpress_authors import AuthorError, WordPressClient
from career_app.models import Form, FormPortalAccess, FormShare, MemberAccount, OnboardingSubmission
from career_app import access as career_access
from mail_app.models import KIND_PERSONAL, MailAdmin, Mailbox, address_validator

from .email_change_notices import LOGO_URL
from .models import AccountEmailHistory, MailContact, PendingEmailChange
from .views import _mask_email


logger = logging.getLogger(__name__)
CODE_LIFETIME = timedelta(minutes=10)
RESEND_DELAY = timedelta(seconds=60)
MAX_SENDS = 3
MAX_ATTEMPTS = 5


def _digest(user_id, address, code):
    return salted_hmac('tiesverse.account-email-change', f'{user_id}:{address}:{code}', algorithm='sha256').hexdigest()


def _address_available(user, address):
    return not User.objects.filter(Q(email__iexact=address) | Q(username__iexact=address)).exclude(pk=user.pk).exists()


def _member_email_error(user, old_address, new_address):
    linked_id = MemberAccount.objects.filter(user_id=user.pk).values_list('submission_id', flat=True).first()
    if OnboardingSubmission.objects.filter(candidate_email__iexact=new_address).exclude(pk=linked_id).exists():
        return 'This email is already used by another account.'
    if linked_id is None and OnboardingSubmission.objects.filter(candidate_email__iexact=old_address).exists():
        return 'Contact HR to link your member record before changing your account email.'
    return None


def _form_access_error(old_address, new_address):
    if (FormPortalAccess.objects.filter(email__iexact=old_address).exists()
            and FormPortalAccess.objects.filter(email__iexact=new_address).exists()):
        return 'Both addresses have form portal access. Ask an administrator to merge those grants first.'
    old_forms = set(FormShare.objects.filter(email__iexact=old_address).values_list('form_id', flat=True))
    if old_forms and FormShare.objects.filter(form_id__in=old_forms, email__iexact=new_address).exists():
        return 'Both addresses share the same form. Ask an administrator to merge those grants first.'
    return None


def _contact_error(old_address, new_address):
    if (MailContact.objects.filter(email__iexact=old_address).exists()
            and MailContact.objects.filter(email__iexact=new_address).exists()):
        return 'Both addresses have mail subscriptions. Ask an administrator to merge those contacts first.'
    return None


def _mailbox_error(user_id, old_address, new_address):
    mailbox = Mailbox.objects.filter(address__iexact=old_address).first()
    if not mailbox:
        return None
    if mailbox.kind != KIND_PERSONAL or mailbox.user_id != user_id:
        return 'The current address belongs to a shared or separately owned mailbox. Contact a mail administrator.'
    try:
        address_validator(new_address)
    except ValidationError:
        return 'A TIES Mail mailbox can only move to another valid @mail.tiesverse.com address.'
    if Mailbox.objects.filter(address__iexact=new_address).exclude(pk=mailbox.pk).exists():
        return 'The new TIES Mail mailbox address is already in use.'
    return None


class EmailChangeSyncError(Exception):
    pass


def _sync_wordpress_author(user, pending):
    configured = all((settings.WORDPRESS_URL, settings.WORDPRESS_USER, settings.WORDPRESS_APP_PASSWORD))
    if not configured:
        if career_access.get_article_access(user)[0] != 'none':
            raise EmailChangeSyncError('WordPress is not configured. Your account email has not changed.')
        return

    try:
        client = WordPressClient()
        if pending.wordpress_author_id is None:
            old_matches = [row for row in client.users(pending.old_email)
                           if str(row.get('email') or '').strip().casefold() == pending.old_email.casefold()]
            if len(old_matches) > 1:
                raise EmailChangeSyncError('Multiple WordPress authors use the old address. Contact an administrator.')
            wp_id = old_matches[0].get('id') if old_matches else 0
            if type(wp_id) is not int or (old_matches and wp_id <= 0):
                raise EmailChangeSyncError('WordPress returned an invalid author ID.')
            if any(str(row.get('email') or '').strip().casefold() == pending.new_email.casefold()
                   and row.get('id') != wp_id for row in client.users(pending.new_email)):
                raise EmailChangeSyncError('The new email belongs to a different WordPress author.')
            PendingEmailChange.objects.filter(pk=pending.pk).update(wordpress_author_id=wp_id)
            pending.wordpress_author_id = wp_id
        if not pending.wordpress_author_id:
            return

        wp_id = pending.wordpress_author_id
        author, _ = client.request('GET', f'users/{wp_id}', params={
            'context': 'edit', '_fields': 'id,email,username',
        })
        if not isinstance(author, dict) or author.get('id') != wp_id:
            raise EmailChangeSyncError('WordPress returned an invalid author account.')
        if str(author.get('username') or '').strip().casefold() == pending.old_email.casefold():
            raise EmailChangeSyncError('The WordPress username is the old email. An administrator must migrate it.')
        author_email = str(author.get('email') or '').strip().casefold()
        if author_email == pending.new_email.casefold():
            return
        if author_email != pending.old_email.casefold():
            raise EmailChangeSyncError('The WordPress author email changed separately. Contact an administrator.')
        if any(str(row.get('email') or '').strip().casefold() == pending.new_email.casefold()
               for row in client.users(pending.new_email)):
            raise EmailChangeSyncError('The new email belongs to a different WordPress author.')
        changed, _ = client.request('POST', f'users/{wp_id}', json={'email': pending.new_email})
        if (not isinstance(changed, dict) or changed.get('id') != wp_id
                or str(changed.get('email') or '').strip().casefold() != pending.new_email.casefold()):
            raise EmailChangeSyncError('WordPress did not confirm the new author email.')
        confirmed, _ = client.request('GET', f'users/{wp_id}', params={
            'context': 'edit', '_fields': 'id,email',
        })
        if not isinstance(confirmed, dict) or str(confirmed.get('email') or '').strip().casefold() != pending.new_email.casefold():
            raise EmailChangeSyncError('WordPress still reports the old author email. Try again later.')
    except AuthorError as exc:
        raise EmailChangeSyncError(f'WordPress author sync failed: {exc}') from exc


def _update_active_email_access(user_id, old_address, new_address):
    linked_id = MemberAccount.objects.filter(user_id=user_id).values_list('submission_id', flat=True).first()
    with transaction.atomic(using='turso_db'):
        form_error = _form_access_error(old_address, new_address)
        if form_error:
            raise serializers.ValidationError({'error': form_error})
        if linked_id is not None:
            if OnboardingSubmission.objects.filter(candidate_email__iexact=new_address).exclude(pk=linked_id).exists():
                raise serializers.ValidationError({'error': 'This email is already used by another account.'})
            if not OnboardingSubmission.objects.filter(pk=linked_id).update(candidate_email=new_address):
                raise OnboardingSubmission.DoesNotExist('Linked member record is missing.')
            OnboardingSubmission.objects.filter(pk=linked_id, candidate_id__iexact=old_address).update(candidate_id=new_address)
        FormPortalAccess.objects.filter(email__iexact=old_address).update(email=new_address)
        FormShare.objects.filter(email__iexact=old_address).update(email=new_address)
        Form.objects.filter(owner_email__iexact=old_address).update(owner_email=new_address)
        mailbox_error = _mailbox_error(user_id, old_address, new_address)
        if mailbox_error:
            raise serializers.ValidationError({'error': mailbox_error})
        Mailbox.objects.filter(address__iexact=old_address, kind=KIND_PERSONAL, user_id=user_id).update(address=new_address)
        MailAdmin.objects.filter(user_id=user_id, user_name__iexact=old_address).update(user_name=new_address)
        MailAdmin.objects.filter(user_id=user_id).update(user_email=new_address)
    cache.delete_many([f'fp:acc:{old_address.lower()}', f'fp:acc:{new_address.lower()}'])


def _deliver(address, code, heading, message):
    html, plain = render_email(
        heading,
        [escape(message)],
        info_rows=[('Verification code', code)],
        footer_note='Expires in 10 minutes. If this was not you, do not share the code.',
        logo_url=LOGO_URL,
    )
    return send_email(address, heading, html, text_body=plain, enabled=True)


def complete_verified_email_change(user_id):
    now = timezone.now()
    claimed = PendingEmailChange.objects.filter(user_id=user_id, verified_at__isnull=False).filter(
        Q(sync_claim_until__isnull=True) | Q(sync_claim_until__lte=now)
    ).update(sync_claim_until=now + timedelta(minutes=5), sync_error='')
    if not claimed:
        return False

    try:
        pending = PendingEmailChange.objects.get(user_id=user_id)
        user = User.objects.get(pk=user_id)
        if user.email != pending.old_email or user.password != pending.password_snapshot:
            raise EmailChangeSyncError('Account details changed. Contact an administrator to review this request.')
        if not pending.next_password_hash or not _address_available(user, pending.new_email):
            raise EmailChangeSyncError('The new address is no longer available. Contact an administrator.')
        for error in (_member_email_error(user, pending.old_email, pending.new_email),
                      _form_access_error(pending.old_email, pending.new_email),
                      _contact_error(pending.old_email, pending.new_email),
                      _mailbox_error(user_id, pending.old_email, pending.new_email)):
            if error:
                raise EmailChangeSyncError(error)

        _sync_wordpress_author(user, pending)
        _update_active_email_access(user_id, pending.old_email, pending.new_email)

        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=user_id)
            pending = PendingEmailChange.objects.select_for_update().get(user_id=user_id)
            if user.email != pending.old_email or user.password != pending.password_snapshot:
                raise EmailChangeSyncError('Account details changed. Contact an administrator to review this request.')
            if not _address_available(user, pending.new_email):
                raise EmailChangeSyncError('The new address is no longer available. Contact an administrator.')
            previous_email, new_email = pending.old_email, pending.new_email
            fields = ['email', 'password']
            if user.username.casefold() == previous_email.casefold():
                user.username = new_email
                fields.append('username')
            user.email = new_email
            user.password = pending.next_password_hash
            user.save(update_fields=fields)
            MailContact.objects.filter(email__iexact=previous_email).update(
                email=new_email, unsubscribe_token=MailContact.new_token(),
            )
            AccountEmailHistory.objects.create(user=user, previous_email=previous_email, new_email=new_email)
            pending.delete()
        return True
    except Exception as exc:
        message = str(exc) if isinstance(exc, EmailChangeSyncError) else 'A service could not finish the change. It will be retried.'
        PendingEmailChange.objects.filter(user_id=user_id).update(
            sync_claim_until=None, sync_error=message[:300],
        )
        raise


class EmailChangeRequestView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'email_change_request'

    def get_throttles(self):
        return super().get_throttles() if self.request.method == 'POST' else []

    def get(self, request):
        pending = PendingEmailChange.objects.filter(user=request.user).first()
        if not pending or (not pending.verified_at and
                           (not pending.delivery_ready or pending.expires_at <= timezone.now())):
            return response.Response({'pending': False})
        if pending.old_email != request.user.email or pending.password_snapshot != request.user.password:
            return response.Response({'pending': False})
        return response.Response({
            'pending': True,
            'new_email': pending.new_email,
            'old_email_masked': _mask_email(pending.old_email),
            'new_email_masked': _mask_email(pending.new_email),
            'expires_in': max(0, int((pending.expires_at - timezone.now()).total_seconds())),
            'verified': bool(pending.verified_at),
            'sync_error': pending.sync_error if pending.verified_at else '',
        })

    def delete(self, request):
        if PendingEmailChange.objects.filter(user=request.user, verified_at__isnull=False).exists():
            return response.Response({'error': 'This verified change is being completed and cannot be cancelled.'}, status=409)
        PendingEmailChange.objects.filter(user=request.user).update(delivery_ready=False)
        return response.Response({'cancelled': True})

    def post(self, request):
        new_address = str(request.data.get('new_email') or '').strip().lower()
        password = request.data.get('current_password') or ''
        if not isinstance(password, str) or len(password) > 1024:
            return response.Response({'error': 'Enter your current password.'}, status=400)
        field = serializers.EmailField(max_length=254)
        try:
            new_address = field.run_validation(new_address)
        except serializers.ValidationError:
            return response.Response({'error': 'Enter a valid new email address.'}, status=400)

        now = timezone.now()
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            if not user.email:
                return response.Response({'error': 'This account has no current email. Contact an administrator.'}, status=400)
            if not user.check_password(password):
                return response.Response({'error': 'Current password is incorrect.'}, status=400)
            if new_address.casefold() == user.email.casefold():
                return response.Response({'error': 'Enter a different email address.'}, status=400)
            if not _address_available(user, new_address):
                return response.Response({'error': 'This email is already used by another account.'}, status=400)
            member_error = _member_email_error(user, user.email, new_address)
            if member_error:
                return response.Response({'error': member_error}, status=400)
            form_error = _form_access_error(user.email, new_address)
            if form_error:
                return response.Response({'error': form_error}, status=400)
            contact_error = _contact_error(user.email, new_address)
            if contact_error:
                return response.Response({'error': contact_error}, status=400)
            mailbox_error = _mailbox_error(user.pk, user.email, new_address)
            if mailbox_error:
                return response.Response({'error': mailbox_error}, status=400)
            pending = PendingEmailChange.objects.select_for_update().filter(user=user).first()
            if pending and pending.verified_at:
                return response.Response({'error': 'The verified email change is still being completed.'}, status=409)
            if pending and pending.expires_at > now and pending.old_email == user.email:
                if now - pending.last_sent_at < RESEND_DELAY:
                    return response.Response({'error': 'Wait one minute before requesting new codes.'}, status=429)
                if pending.send_count >= MAX_SENDS:
                    return response.Response({'error': 'Too many code requests. Try again after the current request expires.'}, status=429)
                send_count = pending.send_count + 1
            else:
                send_count = 1
            old_code = f'{secrets.randbelow(1000000):06d}'
            new_code = f'{secrets.randbelow(1000000):06d}'
            while new_code == old_code:
                new_code = f'{secrets.randbelow(1000000):06d}'
            pending, _ = PendingEmailChange.objects.update_or_create(
                user=user,
                defaults={
                    'old_email': user.email,
                    'new_email': new_address,
                    'old_code_digest': _digest(user.pk, user.email, old_code),
                    'new_code_digest': _digest(user.pk, new_address, new_code),
                    'password_snapshot': user.password,
                    'expires_at': now + CODE_LIFETIME,
                    'last_sent_at': now,
                    'send_count': send_count,
                    'attempts': 0,
                    'delivery_ready': False,
                    'verified_at': None,
                    'next_password_hash': '',
                    'wordpress_author_id': None,
                    'sync_claim_until': None,
                    'sync_error': '',
                },
            )
            pending_id = pending.pk
            old_email = user.email

        try:
            sent_old = _deliver(old_email, old_code, 'Confirm your account email change',
                                f'A request was made to change your Tiesverse account email to {new_address}. Enter this code in Settings to approve it.')
            sent_new = _deliver(new_address, new_code, 'Verify your new account email',
                                'Enter this separate code in Tiesverse Settings to verify this inbox.') if sent_old else False
        except Exception:
            logger.exception('Account email change code delivery failed for user %s', request.user.pk)
            sent_old = sent_new = False
        if not (sent_old and sent_new):
            return response.Response({'error': 'Could not deliver both codes. Your email was not changed. Try again in one minute.'}, status=503)

        PendingEmailChange.objects.filter(pk=pending_id,
                                          old_code_digest=_digest(user.pk, old_email, old_code),
                                          new_code_digest=_digest(user.pk, new_address, new_code)).update(delivery_ready=True)
        return response.Response({'sent': True, 'old_email': _mask_email(old_email),
                                  'new_email': _mask_email(new_address), 'expires_in': 600})


class EmailChangeConfirmView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'email_change_confirm'

    def post(self, request):
        old_code = str(request.data.get('old_code') or '').strip()
        new_code = str(request.data.get('new_code') or '').strip()
        password = request.data.get('current_password') or ''
        if not isinstance(password, str) or len(password) > 1024:
            return response.Response({'error': 'Enter your current password.'}, status=400)

        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            pending = PendingEmailChange.objects.select_for_update().filter(user=user).first()
            if not pending:
                return response.Response({'error': 'No active email change. Request new codes.'}, status=400)
            if pending.old_email != user.email or pending.password_snapshot != user.password:
                if not pending.verified_at:
                    pending.delete()
                return response.Response({'error': 'Account details changed. Request new codes.'}, status=400)
            if not pending.verified_at and (not pending.delivery_ready or pending.expires_at <= timezone.now()):
                return response.Response({'error': 'Codes expired. Request new codes.'}, status=400)
            if pending.attempts >= MAX_ATTEMPTS:
                return response.Response({'error': 'Too many attempts. Contact an administrator if this persists.'}, status=429)
            if not user.check_password(password):
                pending.attempts += 1
                pending.save(update_fields=['attempts'])
                return response.Response({'error': 'Current password or codes are incorrect.'}, status=400)
            if not pending.verified_at:
                if not (len(old_code) == len(new_code) == 6 and old_code.isascii() and new_code.isascii()
                        and old_code.isdigit() and new_code.isdigit()):
                    return response.Response({'error': 'Enter both six-digit codes.'}, status=400)
                old_correct = constant_time_compare(pending.old_code_digest, _digest(user.pk, pending.old_email, old_code))
                new_correct = constant_time_compare(pending.new_code_digest, _digest(user.pk, pending.new_email, new_code))
                if not (old_correct & new_correct):
                    pending.attempts += 1
                    pending.save(update_fields=['attempts'])
                    return response.Response({'error': 'Current password or codes are incorrect.'}, status=400)
                if not _address_available(user, pending.new_email):
                    return response.Response({'error': 'The new address is now in use.'}, status=400)
                for error in (_member_email_error(user, pending.old_email, pending.new_email),
                              _form_access_error(pending.old_email, pending.new_email),
                              _contact_error(pending.old_email, pending.new_email),
                              _mailbox_error(user.pk, pending.old_email, pending.new_email)):
                    if error:
                        return response.Response({'error': error}, status=400)
                pending.verified_at = timezone.now()
                pending.next_password_hash = make_password(password)
                pending.save(update_fields=['verified_at', 'next_password_hash'])

        try:
            completed = complete_verified_email_change(user.pk)
        except EmailChangeSyncError as exc:
            return response.Response({'error': str(exc), 'verified': True}, status=503)
        except Exception:
            logger.exception('Account email change sync failed for user %s', user.pk)
            return response.Response({'error': 'Email change is being retried. Your login email is unchanged.',
                                      'verified': True}, status=503)
        if not completed:
            return response.Response({'error': 'Email change is still processing. Try again shortly.',
                                      'verified': True}, status=202)
        return response.Response({'detail': 'Email changed. Sign in again with your new address or username.'})
