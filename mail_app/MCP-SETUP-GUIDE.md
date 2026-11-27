# Connect TIES Mail to ChatGPT, Claude, or Codex

**Deployed on 1 November 2026:** Mail administration has a one-save AI grant. The operator send switch is enabled; saving AI access grants bounded sending (including campaigns) to selected mailboxes. Set the per-person daily limit deliberately before saving.

**Status:** The ChatGPT public OAuth client has been registered and a read/draft connection has completed. The operator switch is now on and one approved mailbox has a sender grant capped at five AI sends per day. An existing read/draft connection does not acquire sending permission automatically: the AI app must request `mail:send` and the user must reconnect. Live delivery has not been tested; do not claim a message was delivered until its recipient confirms it.

The three permissions are separate: (1) ordinary access to a TIES Mail mailbox, (2) AI access to that mailbox in TIES Mail, and (3) permission to use the ChatGPT/Claude connection. A person needs all three. ChatGPT does not receive a TIES Mail password.

![Live TIES Mail MCP setup page showing the server address and roles](mcp-setup-live.png)

*Screenshot: live public setup page on 1 November 2026. "Server reachable" checks discovery only; it does not mean an AI client is connected.* Open [the setup page](https://mail.tiesverse.com/mcp/setup), not `/mcp`, in a browser. `/mcp` returning `Authentication required` without a token is expected.

## A. TIES Mail administrator: allow a person

1. Sign in at [mail.tiesverse.com](https://mail.tiesverse.com/) using your own portal email/Crew ID and password. The sign-in screen is shown below. Never give the password to an AI app or another administrator.
2. In the left sidebar, click **Mailbox admin**. The page heading is **Mailbox administration**. If the page says **Not available** or the sidebar item is missing, your account is not a Mail administrator; a portal superadmin must appoint you under **Mailbox admin > Administrators**. Do not share a superadmin login.
3. Open the **AI access** tab. In **Account**, type at least two characters of the person's name or email and click **Search**. Select the matching account by checking both its displayed name and email.
4. Under **Mailboxes AI may use**, tick only the mailboxes this person should use with AI. The list contains mailboxes they already own or have ordinary access to. If it is empty, give them ordinary access first: for a shared mailbox use **Mailboxes > Access**; for a personal mailbox its owner must be set correctly in **Mailboxes > Edit**. Then return here.
5. If sending is approved and available, set **AI sends per day** (1-200, no higher than the mailbox limit). Click **Save AI access**. Check for `AI access saved for ...` and confirm the person's mailbox and sender permission in **Current AI access**. Existing AI connections also need the `mail:send` scope and fresh consent; saving a grant alone cannot upgrade an OAuth token.
6. To remove access later, select the person, untick a mailbox and click **Save AI access**, or click its revoke icon in **Current AI access**. Also remove ordinary mailbox access when the person should no longer open that mailbox.

![Live TIES Mail sign-in screen](mail-sign-in-live.png)

*Screenshot: live sign-in page on 1 November 2026. The AI access tab is behind sign-in, so no private mailbox or account data is shown in this guide.*

**Mail administrator is not the OAuth administrator.** Mail's **Administrators** tab gives Mail management rights; registering an OAuth application in the portal's Django admin requires a separately authorized portal administrator. Do not add a person to portal superadmin merely to complete AI setup.

## B. Portal/OAuth administrator: register each AI client

This is a one-time technical setup **per client**. ChatGPT and Claude must not share an OAuth application. The TIES Mail authorization server currently has no open client-registration endpoint; use a manually registered public client with authorization code and S256 PKCE. Do not select password grant, implicit grant, a wildcard callback, or a shared client secret.

1. In the chosen AI app's connection setup, obtain its **exact HTTPS OAuth redirect/callback URI**. Do not guess it or use a callback copied from another workspace. Record the chosen app, workspace, and callback in a private operations record.
2. A portal administrator with permission for OAuth applications opens [Admin > OAuth2 Provider > Applications](https://admin.tiesverse.com/admin/oauth2_provider/application/) and chooses **Add application**. Use a clear name such as `TIES Mail - ChatGPT` or `TIES Mail - Claude`, **Client type: Public**, **Authorization grant type: Authorization code**, and paste only that app's exact callback into **Redirect uris**. Keep authorization approval enabled; do not check **Skip authorization**. Save, then supply the generated **client ID** to that AI app's OAuth configuration. Do not paste it into a public document. The admin form's other fields may depend on the installed OAuth provider version; stop if it cannot produce this public-client configuration.
3. The authorization server is `https://admin.tiesverse.com/o`; the protected resource and MCP endpoint are both `https://mail.tiesverse.com/mcp`. Request `mail:read mail:draft` for read/draft use, or `mail:read mail:draft mail:send` for a connection specifically approved to send. The app must use authorization-code + PKCE S256 and the MCP resource indicator. The portal sign-in uses Cloudflare Turnstile.
4. Test with one approved, active account and one allowed mailbox. Verify sign-in, consent, a read-only tool, a draft tool, an unauthorized-mailbox denial, and revocation. Do not publish to everyone until this works in the real client. If the AI app insists on automatic/dynamic client registration and provides no manual public-client option, **stop**: that flow is not currently implemented in TIES Mail. Do not bypass OAuth or turn off Turnstile.

The ChatGPT client is registered; other clients require their own registration and exact callback. No OAuth client ID, token, or private key belongs in this document or screenshots.

## C. ChatGPT workspace administrator

These are the [current OpenAI instructions](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt), checked on 1 November 2026. Menu names can change. Full custom MCP use is for supported ChatGPT Business and Enterprise/Edu workspaces on the web; a personal plan may not provide the same tools or publishing controls.

1. In the **intended ChatGPT workspace**, open **Plugins**. Select **+ > Add custom MCP server**. A workspace admin/owner creates and publishes the connection; Enterprise/Edu may separately allow selected developers to test it.
2. Name it `TIES Mail`. Under **Connection**, enter `https://mail.tiesverse.com/mcp` as the public HTTPS endpoint.
3. Choose OAuth authentication. Capture the exact callback ChatGPT presents and have the portal/OAuth administrator complete **B**. Supply ChatGPT the resulting public client ID. Under **Base scopes**, enter `mail:read mail:draft` for read/draft use; include `mail:send` only for approved sending. Keep the optional **Default scopes** `mail:read` checkbox off when Base scopes already includes it. Use **Token endpoint auth method: none** for the public client. Leave the client secret empty. If ChatGPT offers only automatic client registration, stop: this server does not offer that endpoint.
4. Read the risk warning, check **I understand and want to continue**, then select **Create as a plugin**. Complete the Tiesverse sign-in and consent prompt when ChatGPT asks, and inspect the discovered tools. For a send-enabled connection, review the send and bulk tools before publishing. ChatGPT may ask for confirmation before an individual write action.
5. To upgrade an existing read/draft connection, change its requested Base scopes to `mail:read mail:draft mail:send`, then disconnect and reconnect so the user reviews the new permission. If the client does not let you change its OAuth scopes, create a replacement plugin with the same registered callback and public client, test it, then retire the old one. A server-side grant cannot modify a previously issued token.
6. Test privately with the one approved mailbox. Then publish to the workspace using the available **Publish** control. In the legacy app flow, OpenAI documents **Admin Console > intended workspace > Plugins > Manage Legacy Apps > Drafts > Publish**. In Enterprise/Edu, configure allowed actions and access groups before making it available to members. A personal development plugin is not automatically visible to other people.

OpenAI may ask users to confirm individual tool actions. That is **not** a substitute for TIES Mail's own permissions. No OpenAI-wide approval of the TIES company is required for a private custom connection, but a ChatGPT workspace admin must enable/publish it.

## D. Claude workspace owner

Follow [Anthropic's current custom-connector instructions](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp). In **Customize > Connectors**, choose **+ Add > Add custom connector**, name it `TIES Mail`, paste `https://mail.tiesverse.com/mcp`, and continue through authentication. Choose a sign-in option and **Use your own OAuth client** for the manually registered Claude application in **B**. Do not select **No sign in**, fixed request headers, or a shared API key. Capture Claude's exact callback before registration. Finish with **Add**, then test with an approved account before offering it to the team. Claude's published-identity or automatic-registration choices are not assumed compatible with the current TIES server.

## E. Codex administrator and user

Codex desktop, CLI, and IDE can use Streamable HTTP MCP servers; their local MCP configuration is shared on the same host. See the [official Codex MCP instructions](https://learn.chatgpt.com/docs/extend/mcp?surface=cli). This is separate from merely installing a plugin in ChatGPT web.

1. A portal OAuth administrator prepares a **separate Codex public client**, not the ChatGPT or Claude client. The exact callback must come from Codex, not this document. Codex CLI can show it when an administrator runs `codex mcp add ties-mail --url https://mail.tiesverse.com/mcp --oauth-client-id YOUR_CLIENT_ID` with the pre-registered public client ID.
2. **Current blocker for a direct local Codex connection:** Codex's local OAuth callback is a loopback HTTP URL. Production TIES OAuth currently permits HTTPS redirects only. Implement and verify a narrowly restricted loopback exception before registering that callback or asking users to sign in. Do not broadly allow arbitrary HTTP redirect URIs. Dynamic client registration is not currently provided either.
3. Once the callback works, a user can open **Settings > MCP servers > Add server** in Codex desktop, or **gear menu > MCP servers > Add server** in the IDE, choose **Streamable HTTP**, enter the MCP URL, save/restart, and select **Authenticate**. CLI users run `codex mcp login ties-mail` after the administrator adds the server. Sign in with the user's own portal account and review the requested scopes. `codex mcp list` or `/mcp` shows configured servers.
4. Test the same allowed-mailbox and denied-mailbox cases as ChatGPT. Codex approval prompts do not replace server-side TIES permissions.

## F. Team member: connect and use it

1. Ask a Mail administrator to approve your **own account** and the correct mailbox under **AI access**. You do not need portal superadmin rights. The ChatGPT/Claude administrator must also have made the connector available to you; direct Codex setup requires the separate callback work in **E**.
2. **ChatGPT (web):** open **Settings > Plugins**, find the approved `TIES Mail` plugin and install/connect it if prompted. In a new chat, type `@` and select `TIES Mail` for a message. **Claude:** open **Customize > Connectors**, find `TIES Mail`, and click **Connect**.
3. When redirected to `admin.tiesverse.com`, check the domain, sign in with **your own** portal account, complete Turnstile, review the mail scopes and consent. `mail:send` means the AI app can request sending within your approved mailbox and daily cap; ask the Mail administrator if it was not expected. Do not type your password into the AI chat, a prompt, or the MCP URL.
4. Begin with a limited request such as "List my available TIES Mail identities" or "Find the last three messages in my approved mailbox." For writing, ask it to **create a draft** and review that draft in TIES Mail. If sending is approved, check the recipient and content before asking the AI app to send. A queued message is not proof of delivery. Mail content read through an AI app may be processed by that AI provider.
5. To disconnect, remove the app connection in ChatGPT/Claude and ask the Mail administrator to revoke your TIES Mail AI grant. Disconnecting the app alone does not necessarily revoke already-issued OAuth tokens; the portal/OAuth administrator should revoke the corresponding authorization when access must end immediately.

## If something fails

| What you see | Check |
| --- | --- |
| `/mcp` shows `invalid_token` in a browser | Expected without an AI client's Bearer token. Open `/mcp/setup` for human instructions. |
| `No matching account` | Search at least two characters; verify the person has an active portal account. |
| `This account has no active mailboxes` | Grant normal mailbox access first; an AI grant cannot create it. |
| Sign-in says this account cannot connect | Confirm active account status, ordinary mailbox access, and AI access for the same account. |
| AI app cannot finish OAuth | Check the exact callback, public-client configuration, PKCE, resource indicator, Turnstile, and whether the app requires unsupported dynamic registration. |
| Read works but send does not | Check that the Mail grant is `sender`, the daily cap is not exhausted, the operator switch is on, and the new OAuth token includes `mail:send`. Reconnect after changing the app's scopes. |
| Sign-in returns CSRF 403 | Open the connection afresh from the AI app in one browser tab, complete Turnstile, and press Continue once. Do not reuse an old sign-in URL or a stale form; report a repeat failure to the operator with the time and status, not credentials or the full authorization URL. |
| New tools do not appear in ChatGPT | A workspace admin may need to refresh and review the approved tool snapshot. |

Do not send screenshots containing inbox contents, credentials, tokens, or another person's account details. Connection setup alone does not authorize a campaign; the operator switch, sender grant, OAuth `mail:send` scope and daily caps all apply.

## Why "Read & draft" is shown

The label describes the actual grant while AI sending is off. TIES Mail's MCP tools allow message search/read, identity and campaign-status lookup, and draft creation. Once the operator enables sending and a Mail administrator saves sender access, the connected user can queue a text-only message or start/cancel their own AI-created bulk campaign under the daily caps. AI cannot currently edit/delete messages or drafts, download/upload attachments, change flags, or administer mailboxes through MCP. Calling this "Full access" would still be misleading. It covers only mailboxes already assigned to the person, not mailbox-administrator powers.
