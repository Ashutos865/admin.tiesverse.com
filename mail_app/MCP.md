# TIES Mail MCP

**Release status:** The bounded AI bulk tools and simplified AI-access screen were deployed on 1 November 2026. The ChatGPT read/draft OAuth connection was subsequently verified. AI sending is enabled in Admin, MCP, and scheduler for grants with the `sender` role; one approved mailbox has a five-message daily cap. No AI email was sent during this enablement. The existing ChatGPT connection must request `mail:send` and reconnect before it can send.

For click-by-click administrator and team-member setup, see [MCP-SETUP-GUIDE.md](MCP-SETUP-GUIDE.md).

Status: deployed at `https://mail.tiesverse.com/mcp`. The current OAuth client list and client-to-end authorization have not been rechecked. No live send has been verified. The operator send switch was verified off after this release.

## Current tools

| Tool | Permission | Effect |
| --- | --- | --- |
| `mail_list_identities` | `mail:read` | Lists the caller's active personal, granted shared mailboxes, and active aliases. |
| `mail_search_messages` | `mail:read` | Searches bounded message metadata; does not mark messages read. |
| `mail_get_message` | `mail:read` | Reads bounded plain text from an allowed message. |
| `mail_list_bulk_jobs` | `mail:read` | Lists a mailbox's campaign status. |
| `mail_preview_bulk_job` | `mail:read` | Renders one sample without sending. |
| `mail_create_draft` | `mail:draft` | Saves a draft for review in TIES Mail. |
| `mail_create_bulk_draft` | `mail:draft` | Saves up to 200 supplied recipients as a draft; does not start the job. |
| `mail_queue_single_message` | `mail:send` | Queues one text-only email after an explicit AI Sender grant, operator enablement, quota check and idempotency check. |
| `mail_start_bulk_job` | `mail:send` | Starts the caller's own AI-created bulk draft; worker checks account, grant and daily limits before each recipient. |
| `mail_cancel_bulk_job` | `mail:send` | Stops the caller's AI-created campaign before further recipients; an in-flight send may finish. |

The server has no schedule, delete, grant, mailbox-admin, alias-mutation, or attachment-upload tool. AI access requires **both** an ordinary mailbox owner/grantee relationship **and** a per-user/per-mailbox MCP grant. Roles are `reader`, `composer`, and `sender`; higher roles include lower ones. Neither portal superuser nor mail-admin oversight implicitly grants AI access. The AI access tab in Mail administration manages these grants. Revoking mailbox access or changing a personal mailbox owner removes the corresponding AI grant. Account status, mailbox access, AI role and active sender alias are checked on every operation and again before an AI message goes to SES.

The tool catalog marks lookup tools read-only, drafts as state-changing but non-sending, and the single-message queue as an idempotent external send action. These MCP annotations are hints to clients, not substitutes for the OAuth, grant, and quota checks on the server.

AI sending requires OAuth `mail:send` scope, the explicit `sender` role, and `MAIL_MCP_SEND_ENABLED=1`. The single-message tool accepts one recipient, no CC/BCC/attachments, a 200-character subject and 10,000-character text body. A 16-128-character caller-supplied request key is hashed with user and client identifiers; retrying the same request returns its existing message, while changing the content with that key is rejected. The per-user/per-mailbox daily cap defaults to five and can be set to 1-200 by a mail admin, never above the mailbox cap. The regular mailbox quota also applies. The single message waits 30 seconds in the existing queue, where the sender can cancel it; the worker rejects a revoked account/role/grant or a disabled global switch. An AI-created bulk draft can be started by its creator; each recipient is sent through the normal mail path with permission and cap checks. SES delivery itself is not guaranteed by queue acceptance; message and job statuses record outcomes.

The OAuth access token is valid for 15 minutes; refresh tokens have a seven-day lifetime and rotation/reuse protection. The client performs authorization-code + S256 PKCE against Admin, with the exact MCP `resource` indicator, obtains only selected mail scopes, and presents the access token as a Bearer header to the MCP service. Each access token must be issued for exactly `https://mail.tiesverse.com/mcp`; portal JWTs and SES credentials are not accepted. Tokens never belong in tool parameters, logs or mail records. The MCP service verifies the hashed token against the authorization database and rechecks account status. A disconnected or revoked client must have its OAuth application and tokens revoked, not just its UI link removed. Mail content returned to a connected AI client may be processed by that client's provider, so connection and scope consent matter.

Message search returns at most 50 metadata rows; message reads default to 4,000 text characters and allow an explicit maximum of 20,000 per call, never attachment bytes. `next_offset` lets a client request another bounded chunk without rereading earlier text; `null` means the end. These bounds reduce client context/token use and prevent an accidental entire-mailbox dump. The identities tool reports `can_send` only when both the AI Sender role and the operator send switch are active; OAuth `mail:send` scope is still required. Full reads, draft creation, grant changes, AI queueing and bulk start/cancel leave distinct audit events. Aliases use their mailbox's access and quota. No provider-neutral unattended agent identity is implemented; tools act for an authorized signed-in user.

Only the OAuth authorization, token, and revocation endpoints are routed. The provider's client-registration, device-flow, application-management, and introspection URLs are not exposed. AI clients must be registered by an administrator with an exact callback URL.

## Identity types and remaining work

- **Personal mailbox:** one address owned by a portal account; supported by existing TIES Mail and the MCP tools.
- **Shared mailbox:** a separate address with explicit user grants; supported by existing TIES Mail and the MCP tools.
- **True alias:** an additional From/receive address routed into another mailbox, without a separate inbox. The unique alias record, collision checks, inbound routing, selectable From for normal and bulk mail, Admin management, and MCP identity/draft selection are deployed. A disabled alias cannot be used for a queued send. Mailbox quotas still apply regardless of alias. Confirm SES inbound routing for an alias before creating it.
- **Alias and mailbox administration through MCP:** not exposed yet. Human mail admins manage these in TIES Mail; an AI client cannot silently create addresses, reassign inboxes, or change grants.
- **Bulk campaign control:** drafting, status, preview, starting and cancelling the caller's own AI-created campaign are deployed. Pausing at daily caps and resuming later are automatic. Existing human-facing TIES Mail bulk controls remain separate.

## Attachment compression

New text, CSV, HTML, JSON and XML attachments of at least 4 KiB are losslessly gzip-compressed in R2 only when the result is at least 10% smaller. Their original filename, MIME type and byte size stay in the database; downloads and outbound mail restore the original bytes with a 10 MiB decompression limit. PDF, image, ZIP and office formats are left untouched because they are commonly compressed already. Existing attachments are not rewritten, and this storage optimization does not change MIME/base64 size on the wire unless the original file itself is smaller. No lossy quality change is made.

## Local verification

From the Admin directory, install `requirements.txt`, then run:

```powershell
venv\Scripts\python.exe manage.py check
venv\Scripts\python.exe manage.py test mail_app.test_mcp_access --noinput
venv\Scripts\python.exe -m mail_app.mcp_server
```

The MCP HTTP service binds to `127.0.0.1:8765` by default and serves `/mcp`. It is not exposed by Django directly. An unauthenticated request must return `401` with protected-resource metadata. The OAuth issuer is `https://admin.tiesverse.com/o` and the resource is `https://mail.tiesverse.com/mcp`. Local OAuth login requires the existing account and a valid Turnstile response; do not disable Turnstile for a client.

## Live release and client onboarding

OAuth migrations `0001`-`0022` are on the default database; Mail migrations `0010`-`0013` are on `turso_db`. The Admin OAuth routes, dedicated fail-closed Turnstile sign-in, loopback `tiesverse-mail-mcp` service, nginx resource proxy, and Mail administration AI access/alias tabs are live. This release used a verified SQLite backup and a scoped frontend build from live source. Public checks returned `200` for Mail, Admin, the new asset and discovery; anonymous MCP access returned `401`. All three affected services were active. The release backup is at `/opt/admin/.release-backups/mail-mcp-bulk-20261101T153711Z/`.

The MCP process currently runs as root, matching the existing Admin service, because both processes write the same root-owned SQLite databases. This is a hosting limitation, not a least-privilege claim. Do not broaden its network binding beyond loopback. Client registration, authenticated tool calls and third-party client compatibility still require end-to-end acceptance.

1. Obtain the chosen AI client's exact OAuth redirect URI and supported MCP resource-indicator flow. Register that specific client as a public authorization-code + S256 PKCE application with an exact HTTPS callback; do not enable open registration or a shared client secret. Test consent and token audience with that client.
2. A Mail administrator searches for an active account in Mail **AI access**, selects the mailboxes that account already owns or can open, and saves. While sending is off, new grants are read/draft only; when the operator enables sending, the same Save action grants bounded send access and a configurable daily cap. The server refuses a grant without ordinary mailbox access. Confirm the client's read/draft behavior, cross-mailbox denial, revocation and token expiry.
3. AI sending is enabled with a coordinated `MAIL_MCP_SEND_ENABLED=1` setting in Admin, MCP, and `tiesverse-scheduler`. It still requires an explicit per-user/per-mailbox sender grant and OAuth `mail:send` scope. An authorized live delivery check remains outstanding; a queued send is not proof of SES delivery. Bulk campaigns can start only from the creator's AI draft and remain subject to the cap.
4. Before using a new receiving alias, verify SES inbound routing for that address or the entire `@mail.tiesverse.com` domain. The alias UI and database alone do not configure SES receipt.
5. For an emergency stop, keep or restore `MAIL_MCP_SEND_ENABLED=0` in all three processes and revoke grants/tokens. To withdraw the endpoint, stop `tiesverse-mail-mcp` and restore the pinned nginx and Admin files from the private release copy. Leave additive database migrations in place if live records exist; restoring a database snapshot would discard later mail and must not be automatic.

The MCP server is the integration surface. ChatGPT/Claude connectors are clients of that surface, not an alternative backend or a mail plugin installed into WordPress.
