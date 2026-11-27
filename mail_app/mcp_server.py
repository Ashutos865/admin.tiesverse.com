"""OAuth-protected TIES Mail MCP server; run as a separate loopback service."""

import hashlib
import os

import django
from asgiref.sync import sync_to_async
from pydantic import AnyHttpUrl

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from mcp.server import MCPServer  # noqa: E402
from mcp.server.auth.middleware.auth_context import get_access_token  # noqa: E402
from mcp.server.auth.provider import AccessToken  # noqa: E402
from mcp.server.auth.settings import AuthSettings  # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402
from oauth2_provider.models import AccessToken as OAuthAccessToken  # noqa: E402

from accounts_app.account_status import account_access_allowed  # noqa: E402
from . import mcp_access  # noqa: E402


RESOURCE_URL = os.environ.get('MAIL_MCP_RESOURCE_URL', 'https://mail.tiesverse.com/mcp')
ISSUER_URL = settings.OAUTH2_PROVIDER['OIDC_ISS_ENDPOINT']


def _verify_token(raw_token):
    if not isinstance(raw_token, str) or not 1 <= len(raw_token) <= 2048:
        return None
    checksum = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()
    row = (OAuthAccessToken.objects.select_related('user', 'application')
           .filter(token_checksum=checksum).first())
    if (not row or not row.is_valid() or not row.user or not row.application
            or not account_access_allowed(row.user)
            or row.resource != [RESOURCE_URL]):
        return None
    return AccessToken(
        token=raw_token, client_id=row.application.client_id,
        scopes=row.scope.split(), expires_at=int(row.expires.timestamp()),
        resource=RESOURCE_URL, subject=str(row.user_id),
        claims={'iss': ISSUER_URL},
    )


class MailTokenVerifier:
    async def verify_token(self, token):
        return await sync_to_async(_verify_token, thread_sensitive=True)(token)


def _call_for_user(user_id, operation, *args, **kwargs):
    user = get_user_model().objects.filter(pk=user_id).first()
    if not account_access_allowed(user):
        raise mcp_access.MailMcpAccessError('This account cannot access TIES Mail.')
    return operation(user, *args, **kwargs)


async def _call(scope, operation, *args, **kwargs):
    token = get_access_token()
    if not token or scope not in token.scopes or not token.subject:
        raise mcp_access.MailMcpAccessError('Mail permission is required.')
    return await sync_to_async(_call_for_user, thread_sensitive=True)(
        token.subject, operation, *args, **kwargs)


server = MCPServer(
    name='TIES Mail',
    description='Role-scoped TIES Mail reading, drafting and bounded sending.',
    token_verifier=MailTokenVerifier(),
    auth=AuthSettings(
        issuer_url=AnyHttpUrl(ISSUER_URL),
        resource_server_url=AnyHttpUrl(RESOURCE_URL),
        required_scopes=['mail:read'],
        validate_token_resource=True,
    ),
)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True,
    open_world_hint=False))
async def mail_list_identities() -> list[dict]:
    """List currently permitted mailboxes and active sender aliases."""
    return await _call('mail:read', mcp_access.list_sender_identities)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True,
    open_world_hint=True))
async def mail_search_messages(mailbox_id: int, folder: str = 'inbox',
                               query: str = '', limit: int = 20) -> list[dict]:
    """Search metadata in one permitted mailbox without marking mail as read."""
    return await _call('mail:read', mcp_access.search_messages, mailbox_id,
                       folder=folder, query=query, limit=limit)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True,
    open_world_hint=True))
async def mail_get_message(message_id: int, max_chars: int = 4000,
                           offset: int = 0) -> dict:
    """Read bounded text from an allowed message; use next_offset to continue."""
    return await _call('mail:read', mcp_access.get_message, message_id,
                       max_chars=max_chars, offset=offset)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True,
    open_world_hint=True))
async def mail_list_bulk_jobs(mailbox_id: int, limit: int = 20) -> list[dict]:
    """List bulk-job status for a permitted mailbox."""
    return await _call('mail:read', mcp_access.list_bulk_jobs, mailbox_id, limit=limit)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True,
    open_world_hint=True))
async def mail_preview_bulk_job(job_id: int) -> dict:
    """Preview one bulk job without starting or sending it."""
    return await _call('mail:read', mcp_access.preview_bulk_job, job_id)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False,
    open_world_hint=True))
async def mail_create_draft(mailbox_id: int, to: list[str], subject: str,
                            body_text: str, from_address: str = '') -> dict:
    """Save a message draft in a permitted mailbox; never send it."""
    return await _call('mail:draft', mcp_access.create_draft, mailbox_id,
                       to=to, subject=subject, body_text=body_text,
                       from_address=from_address)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False,
    open_world_hint=True))
async def mail_create_bulk_draft(mailbox_id: int, name: str, recipients: list[dict],
                                 subject: str, body_text: str, from_address: str = '') -> dict:
    """Save a bounded bulk draft for human review; never start the campaign."""
    return await _call('mail:draft', mcp_access.create_bulk_draft, mailbox_id,
                       name=name, recipients=recipients, subject=subject,
                       body_text=body_text, from_address=from_address)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False,
    open_world_hint=True))
async def mail_start_bulk_job(job_id: int) -> dict:
    """Start your own AI-created bulk draft; delivery obeys daily caps and revocation."""
    return await _call('mail:send', mcp_access.start_bulk_job, job_id)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False,
    open_world_hint=True))
async def mail_cancel_bulk_job(job_id: int) -> dict:
    """Stop a campaign you created before it starts more recipients."""
    return await _call('mail:send', mcp_access.cancel_bulk_job, job_id)


@server.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True,
    open_world_hint=True))
async def mail_queue_single_message(mailbox_id: int, to: str, subject: str,
                                    body_text: str, idempotency_key: str,
                                    from_address: str = '') -> dict:
    """Queue one email after explicit AI Sender grant; no bulk or attachments."""
    token = get_access_token()
    if not token or 'mail:send' not in token.scopes or not token.subject:
        raise mcp_access.MailMcpAccessError('Mail send permission is required.')
    return await sync_to_async(_call_for_user, thread_sensitive=True)(
        token.subject, mcp_access.queue_single_message, mailbox_id,
        to=to, subject=subject, body_text=body_text,
        idempotency_key=idempotency_key, client_id=token.client_id,
        from_address=from_address)


def main():
    port = int(os.environ.get('MAIL_MCP_PORT', '8765'))
    server.run(
        transport='streamable-http', host='127.0.0.1', port=port,
        streamable_http_path='/mcp', stateless_http=True, json_response=True,
        max_request_body_size=262144,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=['mail.tiesverse.com', '127.0.0.1:*', 'localhost:*'],
            allowed_origins=['https://mail.tiesverse.com'],
        ),
    )


if __name__ == '__main__':
    main()
