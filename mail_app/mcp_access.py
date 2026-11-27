"""Permission-scoped mail operations for AI clients.

Keep this independent of MCP transport so every client receives the same
authorization and no tool can silently bypass the existing mail service.
"""

import hashlib
import json
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts_app.account_status import account_access_allowed

from . import bulk, services
from .models import MailBulkJob, MailDraft, MailMessage, Mailbox, MailboxAlias, MailMcpGrant


class MailMcpAccessError(ValueError):
    pass


def _active_user(user):
    if not account_access_allowed(user):
        raise MailMcpAccessError('This account cannot access TIES Mail.')


ROLE_LEVEL = {'reader': 1, 'composer': 2, 'sender': 3}


def _mailbox(user, mailbox_id, role='reader'):
    _active_user(user)
    box = Mailbox.objects.filter(pk=mailbox_id, is_active=True, is_archived=False).first()
    if not box or not services.can_use_mailbox(user, box):
        raise MailMcpAccessError('Mailbox not found.')
    grant = MailMcpGrant.objects.filter(mailbox=box, user_id=user.pk).first()
    if not grant or ROLE_LEVEL.get(grant.role, 0) < ROLE_LEVEL[role]:
        raise MailMcpAccessError('AI access is not granted for this mailbox.')
    return box


def list_sender_identities(user):
    """Return only sender identities belonging to accessible mailboxes."""
    _active_user(user)
    granted_ids = MailMcpGrant.objects.filter(user_id=user.pk).values_list('mailbox_id', flat=True)
    boxes = list(services.mailboxes_for_user(user).filter(pk__in=granted_ids).order_by('address'))
    roles = {row.mailbox_id: row.role for row in MailMcpGrant.objects.filter(user_id=user.pk, mailbox__in=boxes)}
    identities = [{
        'mailbox_id': box.pk,
        'address': box.address,
        'display_name': box.display_name,
        'kind': box.kind,
        'identity_type': 'mailbox',
        'ai_role': roles[box.pk],
        'can_send': settings.MAIL_MCP_SEND_ENABLED and roles[box.pk] == 'sender',
    } for box in boxes]
    for alias in MailboxAlias.objects.filter(mailbox__in=boxes, is_active=True).select_related('mailbox').order_by('address'):
        identities.append({
            'mailbox_id': alias.mailbox_id, 'address': alias.address,
            'display_name': alias.display_name or alias.mailbox.display_name,
            'kind': alias.mailbox.kind, 'identity_type': 'alias',
            'ai_role': roles[alias.mailbox_id],
            'can_send': settings.MAIL_MCP_SEND_ENABLED and roles[alias.mailbox_id] == 'sender',
        })
    return identities


def search_messages(user, mailbox_id, *, folder='inbox', query='', limit=20):
    box = _mailbox(user, mailbox_id)
    if folder not in {'inbox', 'sent', 'trash'}:
        raise MailMcpAccessError('Unsupported folder.')
    if not isinstance(query, str) or len(query) > 200:
        raise MailMcpAccessError('Search is too long.')
    if not isinstance(limit, int) or isinstance(limit, bool):
        raise MailMcpAccessError('Invalid result limit.')
    limit = max(1, min(limit, 50))
    rows = MailMessage.objects.filter(mailbox=box)
    if folder == 'inbox':
        rows = rows.filter(direction='IN', is_deleted=False)
    elif folder == 'sent':
        rows = rows.filter(direction='OUT', status='sent', is_deleted=False)
    else:
        rows = rows.filter(is_deleted=True)
    if query.strip():
        rows = rows.filter(Q(subject__icontains=query.strip()) |
                           Q(peer__icontains=query.strip()) |
                           Q(snippet__icontains=query.strip()))
    return [{
        'id': row.pk, 'mailbox_id': box.pk, 'direction': row.direction,
        'peer': row.peer, 'from_address': row.from_address or box.address,
        'subject': row.subject, 'snippet': row.snippet,
        'is_read': row.read_at is not None, 'created_at': row.created_at.isoformat(),
    } for row in rows.order_by('-created_at')[:limit]]


def get_message(user, message_id, *, max_chars=4000, offset=0):
    _active_user(user)
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or not 1 <= max_chars <= 20000:
        raise MailMcpAccessError('Message text limit must be between 1 and 20000.')
    if not isinstance(offset, int) or isinstance(offset, bool) or not 0 <= offset <= 10000000:
        raise MailMcpAccessError('Message offset must be between 0 and 10000000.')
    row = MailMessage.objects.filter(pk=message_id).select_related('mailbox').first()
    if not row:
        raise MailMcpAccessError('Message not found.')
    _mailbox(user, row.mailbox_id)
    services.audit(user, 'mcp_read_message', mailbox=row.mailbox, message=row)
    body = row.body_text or ''
    next_offset = offset + max_chars if offset + max_chars < len(body) else None
    return {
        'id': row.pk, 'mailbox_id': row.mailbox_id, 'direction': row.direction,
        'from_or_to': row.peer, 'from_address': row.from_address or row.mailbox.address,
        'to': row.to, 'cc': row.cc,
        'subject': row.subject, 'body_text': body[offset:offset + max_chars],
        'body_offset': offset, 'next_offset': next_offset,
        'body_truncated': next_offset is not None,
        'has_attachments': row.has_attachments,
        'created_at': row.created_at.isoformat(),
    }


def list_bulk_jobs(user, mailbox_id, *, limit=20):
    box = _mailbox(user, mailbox_id)
    if not isinstance(limit, int) or isinstance(limit, bool):
        raise MailMcpAccessError('Invalid result limit.')
    limit = max(1, min(limit, 50))
    return [{
        'id': job.pk, 'name': job.name, 'from_address': job.from_address or box.address,
        'subject': job.subject,
        'status': job.status, 'total': job.total, 'sent': job.sent_count,
        'failed': job.failed_count, 'updated_at': job.updated_at.isoformat(),
    } for job in MailBulkJob.objects.filter(mailbox=box).order_by('-created_at')[:limit]]


def preview_bulk_job(user, job_id):
    _active_user(user)
    job = MailBulkJob.objects.filter(pk=job_id).select_related('mailbox').first()
    if not job:
        raise MailMcpAccessError('Bulk job not found.')
    _mailbox(user, job.mailbox_id)
    sample = (job.recipients or [{}])[0]
    return {
        'id': job.pk, 'mailbox_id': job.mailbox_id, 'status': job.status,
        'from_address': job.from_address or job.mailbox.address,
        'name': job.name, 'total': job.total, 'sent': job.sent_count,
        'failed': job.failed_count,
        'sample_subject': bulk.render_tokens(job.subject, sample),
        'sample_body': bulk.render_tokens(job.body_text, sample)[:10000],
        'tokens': bulk.tokens_in(job.subject, job.body_text),
    }


def create_draft(user, mailbox_id, *, to=None, subject='', body_text='', from_address=''):
    box = _mailbox(user, mailbox_id, 'composer')
    if not isinstance(from_address, str) or not services.sender_identity(box, from_address)[0]:
        raise MailMcpAccessError('Sender address is not available.')
    if (not isinstance(subject, str) or not isinstance(body_text, str)
            or len(subject) > 500 or len(body_text) > 50000):
        raise MailMcpAccessError('Draft content is too long.')
    if (not isinstance(to, (str, list)) or len(to) > 6400
            or (isinstance(to, list)
                and (len(to) > 20 or any(not isinstance(v, str) or len(v) > 320 for v in to)))):
        raise MailMcpAccessError('Enter up to 20 recipients.')
    recipients = services._clean_recipients(to)
    if len(recipients) > 20:
        raise MailMcpAccessError('Enter up to 20 recipients.')
    draft = MailDraft.objects.create(
        mailbox=box, from_address=from_address or box.address,
        to=recipients, subject=subject, body_text=body_text,
        created_by_user=user,
    )
    services.audit(user, 'mcp_created_draft', mailbox=box,
                   note=f'Draft {draft.pk} created through MCP.')
    return {'draft_id': draft.pk, 'mailbox_id': box.pk, 'status': 'draft',
            'message': 'Saved for review in TIES Mail. Nothing was sent.'}


def create_bulk_draft(user, mailbox_id, *, name='', recipients=None,
                      subject='', body_text='', from_address=''):
    box = _mailbox(user, mailbox_id, 'composer')
    if not isinstance(from_address, str) or not services.sender_identity(box, from_address)[0]:
        raise MailMcpAccessError('Sender address is not available.')
    if (not all(isinstance(value, str) for value in (name, subject, body_text))
            or not subject.strip() or len(subject) > 500 or len(name) > 200
            or len(body_text) > 50000):
        raise MailMcpAccessError('Enter a valid subject and bounded content.')
    if not isinstance(recipients, list) or len(recipients) > 200:
        raise MailMcpAccessError('Bulk drafts are limited to 200 supplied recipients.')
    for row in recipients:
        if isinstance(row, str):
            if len(row) > 320:
                raise MailMcpAccessError('A recipient is too long.')
        elif (not isinstance(row, dict) or len(row) > 12
              or any(not isinstance(key, str) or len(key) > 40
                     or not isinstance(value, str) or len(value) > 320
                     for key, value in row.items())):
            raise MailMcpAccessError('Invalid recipient fields.')
    rows, skipped = bulk.clean_recipients(recipients)
    if not rows:
        raise MailMcpAccessError('No valid recipients were supplied.')
    job = MailBulkJob.objects.create(
        mailbox=box, from_address=from_address or box.address,
        name=name, recipients=rows, subject=subject,
        body_text=body_text, created_by_user=user, status='draft', mcp_origin=True,
    )
    services.audit(user, 'mcp_created_bulk_draft', mailbox=box,
                   note=f'Bulk draft {job.pk} created through MCP for {len(rows)} recipients.')
    return {'job_id': job.pk, 'mailbox_id': box.pk, 'status': 'draft',
            'recipients': len(rows), 'skipped': skipped,
            'message': 'Saved for review in TIES Mail. This job has not started.'}


def start_bulk_job(user, job_id):
    if not settings.MAIL_MCP_SEND_ENABLED:
        raise MailMcpAccessError('AI sending is not enabled by the mail operator.')
    _active_user(user)
    job = MailBulkJob.objects.filter(pk=job_id).select_related('mailbox').first()
    if not job or not job.mcp_origin or job.created_by_user_id != user.pk:
        raise MailMcpAccessError('AI bulk draft not found.')
    box = _mailbox(user, job.mailbox_id, 'sender')
    if not services.sender_identity(box, job.from_address)[0]:
        raise MailMcpAccessError('Sender address is not available.')
    if not job.recipients or len(job.recipients) > 200:
        raise MailMcpAccessError('Campaign requires 1 to 200 recipients.')
    if not MailBulkJob.objects.filter(pk=job.pk, status='draft').update(status='queued'):
        raise MailMcpAccessError('Only an unsent AI draft can be started.')
    services.audit(user, 'mcp_started_bulk', mailbox=box,
                   note=f'AI bulk job {job.pk} queued for {len(job.recipients)} recipients.')
    return {'job_id': job.pk, 'status': 'queued', 'recipients': len(job.recipients),
            'message': 'Campaign queued. Delivery is subject to the AI and mailbox daily limits.'}


def cancel_bulk_job(user, job_id):
    _active_user(user)
    job = MailBulkJob.objects.filter(pk=job_id).select_related('mailbox').first()
    if not job or not job.mcp_origin or job.created_by_user_id != user.pk:
        raise MailMcpAccessError('AI bulk job not found.')
    box = _mailbox(user, job.mailbox_id, 'sender')
    changed = MailBulkJob.objects.filter(
        pk=job.pk, status__in=['draft', 'queued', 'running', 'paused']).update(status='canceled')
    if not changed:
        raise MailMcpAccessError('This campaign cannot be canceled.')
    services.audit(user, 'mcp_canceled_bulk', mailbox=box,
                   note=f'AI bulk job {job.pk} canceled.')
    return {'job_id': job.pk, 'status': 'canceled',
            'message': 'No further recipients will be started. An in-flight send may finish.'}


def queue_single_message(user, mailbox_id, *, to, subject, body_text,
                         idempotency_key, client_id, from_address=''):
    """Bounded, idempotent AI send; the normal mail worker still owns delivery."""
    if not settings.MAIL_MCP_SEND_ENABLED:
        raise MailMcpAccessError('AI sending is not enabled by the mail operator.')
    box = _mailbox(user, mailbox_id, 'sender')
    if (not all(isinstance(v, str) for v in
                (to, subject, body_text, idempotency_key, client_id, from_address))
            or not re.fullmatch(r'[A-Za-z0-9._:-]{16,128}', idempotency_key)
            or len(client_id) > 255 or not client_id
            or len(to) > 320 or len(subject) > 200 or not subject.strip()
            or len(body_text) > 10000 or not body_text.strip()):
        raise MailMcpAccessError('Enter one valid recipient, subject, body and request key.')
    recipients = services._clean_recipients(to)
    if len(recipients) != 1 or recipients[0].lower() != to.strip().lower():
        raise MailMcpAccessError('AI sends require exactly one valid recipient.')
    chosen_address = services.sender_identity(box, from_address)[0]
    if not chosen_address:
        raise MailMcpAccessError('Sender address is not available.')
    payload = json.dumps([box.pk, to.lower(), subject, body_text, chosen_address],
                         separators=(',', ':'), ensure_ascii=False)
    payload_hash = hashlib.sha256(payload.encode()).hexdigest()
    request_scope = json.dumps([user.pk, client_id, idempotency_key], separators=(',', ':'))
    request_key = hashlib.sha256(request_scope.encode()).hexdigest()
    with transaction.atomic(using='turso_db'):
        prior = MailMessage.objects.filter(mcp_send_key=request_key).first()
        if prior:
            if prior.mcp_payload_hash != payload_hash:
                raise MailMcpAccessError('Request key was already used for different content.')
            return {'message_id': prior.pk, 'status': prior.status, 'replayed': True}
        grant = MailMcpGrant.objects.filter(mailbox=box, user_id=user.pk, role='sender').first()
        if not grant or not services.can_use_mailbox(user, box) or not account_access_allowed(user):
            raise MailMcpAccessError('AI sending permission was revoked.')
        since = timezone.now() - timedelta(days=1)
        used = MailMessage.objects.filter(
            mailbox=box, sent_by_user_id=user.pk, mcp_origin=True,
            created_at__gte=since).exclude(status__in=['failed', 'canceled']).count()
        if used >= grant.daily_send_limit:
            raise MailMcpAccessError('AI daily send limit reached.')
        msg, error = services.queue_mail_message(
            box, to=recipients, subject=subject, body_text=body_text,
            from_address=chosen_address, actor=user,
            send_at=timezone.now() + timedelta(seconds=30))
        if error:
            raise MailMcpAccessError(error)
        msg.mcp_origin = True
        msg.mcp_send_key = request_key
        msg.mcp_payload_hash = payload_hash
        msg.save(update_fields=['mcp_origin', 'mcp_send_key', 'mcp_payload_hash'])
        services.audit(user, 'mcp_queued_send', mailbox=box, message=msg,
                       note=f'AI client {client_id[:80]} queued one message.')
    return {'message_id': msg.pk, 'status': 'queued', 'replayed': False,
            'send_after': msg.send_at.isoformat()}
