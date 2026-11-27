import { useEffect, useState } from 'react';
import { ArrowLeft, Check, Copy, ExternalLink, ShieldCheck } from 'lucide-react';
import { Brand } from '../components/common.jsx';
import './mcp-setup.css';

const MCP_URL = 'https://mail.tiesverse.com/mcp';
const DISCOVERY_URL = '/.well-known/oauth-protected-resource/mcp';

export default function McpSetup() {
  const [status, setStatus] = useState('checking');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetch(DISCOVERY_URL, { signal: controller.signal, cache: 'no-store' })
      .then(async (response) => {
        if (!response.ok) return false;
        const metadata = await response.json();
        return metadata.resource === MCP_URL;
      })
      .then((ready) => setStatus(ready ? 'available' : 'unavailable'))
      .catch((error) => {
        if (error.name !== 'AbortError') setStatus('unavailable');
      });
    return () => controller.abort();
  }, []);

  const copyUrl = async () => {
    try {
      await navigator.clipboard.writeText(MCP_URL);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="mcp-setup">
      <header className="mcp-setup-header">
        <a href="/" aria-label="TIES Mail home"><Brand width={126} /></a>
        <a className="mcp-setup-back" href="/"><ArrowLeft size={16} /> Back to Mail</a>
      </header>
      <main className="mcp-setup-main">
        <div className="mcp-setup-title">
          <span className="mcp-setup-symbol"><ShieldCheck size={23} /></span>
          <div><p className="eyebrow">TIES Mail</p><h1>Connect TIES Mail to AI</h1></div>
        </div>
        <p className="mcp-setup-intro">
          A Mail administrator approves mailboxes, an AI app administrator connects ChatGPT or
          Claude or Codex, and each person signs in with their own Tiesverse account.
        </p>
        <p className="mcp-setup-alert" role="note">
          <strong>Before connecting:</strong> A reachable server alone is not a working AI connection.
          An administrator must register and test each app and approve each person's mailbox access.
          Sending also requires a sender grant and mail:send permission in the connected app.
        </p>
        <nav className="mcp-setup-jump" aria-label="Setup sections">
          <a href="#team">Team members</a>
          <a href="#mail-admin">Mail administrators</a>
          <a href="#app-admin">AI app administrators</a>
          <a href="#oauth-admin">Portal OAuth administrator</a>
        </nav>

        <section className="mcp-setup-section" aria-labelledby="mcp-server-title">
          <div className="mcp-setup-section-head">
            <h2 id="mcp-server-title">Server address</h2>
            <span className={`mcp-setup-status mcp-setup-status-${status}`} role="status">
              {status === 'checking' ? 'Checking' : status === 'available' ? 'Server reachable' : 'Status unavailable'}
            </span>
          </div>
          <div className="mcp-setup-url">
            <code>{MCP_URL}</code>
            <button type="button" onClick={copyUrl} aria-label={copied ? 'Copied MCP URL' : 'Copy MCP URL'}
              title={copied ? 'Copied' : 'Copy MCP URL'}>
              {copied ? <Check size={18} /> : <Copy size={18} />}
            </button>
          </div>
          <p className="mcp-setup-note">
            Use this address in the approved AI app, not a browser. Opening it directly shows
            "Authentication required" without a token. "Server reachable" does not mean the AI
            connection is ready.
          </p>
        </section>

        <section className="mcp-setup-section" id="team" aria-labelledby="mcp-team-title">
          <p className="mcp-setup-kicker">For team members</p>
          <h2 id="mcp-team-title">Connect your own account</h2>
          <ol className="mcp-setup-steps">
            <li><span>1</span><div><strong>Ask for mailbox AI access</strong>
              <p>Tell your Mail administrator which mailbox you need. They must select your own
                account under <b>Mailbox admin &gt; AI access</b>. You do not need portal admin rights.</p></div></li>
            <li><span>2</span><div><strong>Find TIES Mail in your AI app</strong>
              <p>ChatGPT on the web: <b>Settings &gt; Plugins</b>, then find and connect TIES Mail.
                Claude: <b>Customize &gt; Connectors</b>, then find TIES Mail and click <b>Connect</b>.
                If it is missing, ask your AI workspace administrator.</p></div></li>
            <li><span>3</span><div><strong>Sign in and review access</strong>
              <p>Check that the sign-in page is on <code>admin.tiesverse.com</code>. Use your own
                portal account, complete Turnstile, and review the mail permissions. Never put
                your password in an AI chat.</p></div></li>
            <li><span>4</span><div><strong>Try a small request</strong>
              <p>Ask to list your available mailboxes or find a few messages. For writing, ask
                it to create a draft and review that draft in TIES Mail. A draft is not a sent
                email. In ChatGPT, start a chat, type <code>@</code>, and select TIES Mail.
                To send after an upgrade, ask the AI app administrator to request
                <code> mail:send</code>, then disconnect and reconnect so you can approve it.</p></div></li>
            <li><span>5</span><div><strong>Disconnect when finished</strong>
              <p>Remove the app connection in ChatGPT or Claude and ask your Mail administrator
                to revoke your AI access. Immediate token revocation needs the portal OAuth
                administrator too.</p></div></li>
          </ol>
        </section>

        <section className="mcp-setup-section" id="mail-admin" aria-labelledby="mcp-mail-title">
          <p className="mcp-setup-kicker">For TIES Mail administrators</p>
          <h2 id="mcp-mail-title">Approve a person and mailbox</h2>
          <ol className="mcp-setup-steps">
            <li><span>1</span><div><strong>Open Mailbox admin</strong>
              <p>Sign in to TIES Mail and click <b>Mailbox admin</b> in the sidebar. If it is
                missing, a portal superadmin must appoint you under <b>Administrators</b>.</p></div></li>
            <li><span>2</span><div><strong>Search for the person</strong>
              <p>Click <b>AI access</b>. Under <b>Account</b>, enter at least two characters of
                their name or email, click <b>Search</b>, and select the correct account.</p></div></li>
            <li><span>3</span><div><strong>Choose only their allowed mailboxes</strong>
              <p>Tick boxes under <b>Mailboxes AI may use</b>. If none appear, grant ordinary
                shared-mailbox access in <b>Mailboxes &gt; Access</b> or check personal mailbox
                ownership in <b>Mailboxes &gt; Edit</b>, then return here.</p></div></li>
            <li><span>4</span><div><strong>Save and verify</strong>
              <p>When AI sending is available, choose <b>AI sends per day</b> before clicking
                <b> Save AI access</b>. Check <b>Current AI access</b> for the person, mailbox,
                and sender permission. A grant is limited by both this cap and the mailbox cap.
                To revoke, untick a mailbox and save or use its revoke icon.</p></div></li>
          </ol>
          <a className="mcp-setup-admin" href="/admin">Open Mailbox admin <ExternalLink size={15} /></a>
        </section>

        <section className="mcp-setup-section" id="app-admin" aria-labelledby="mcp-app-title">
          <p className="mcp-setup-kicker">For AI app administrators</p>
          <h2 id="mcp-app-title">Add ChatGPT and Claude separately</h2>
          <h3>ChatGPT workspace admin or owner</h3>
          <ol className="mcp-setup-steps">
            <li><span>1</span><div><strong>Create the connection</strong>
              <p>In a supported ChatGPT Business or Enterprise/Edu workspace on the web, open
                <b> Plugins &gt; + &gt; Add custom MCP server</b>. Name it TIES Mail and paste
                the server address above under <b>Connection</b>.</p></div></li>
            <li><span>2</span><div><strong>Configure OAuth</strong>
              <p>Copy the exact callback ChatGPT shows. Give it to the portal OAuth administrator
                below. Enter the resulting public client ID. Request <code>mail:read</code> and
                <code> mail:draft</code>; add <code>mail:send</code> only when the mail operator has
                approved AI sending. Do not select anonymous access.</p></div></li>
            <li><span>3</span><div><strong>Test, then publish</strong>
              <p>Review the risk warning, check <b>I understand and want to continue</b>, and
                select <b>Create as a plugin</b>. Sign in, inspect tools, and test with one
                approved account before publishing. A personal development plugin is not visible
                to teammates: a workspace admin must publish it. Restrict member access and
                actions where your workspace offers those controls.</p></div></li>
          </ol>
          <p className="mcp-setup-note">Current menus and plan rules:
            {' '}<a href="https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt"
              target="_blank" rel="noreferrer">ChatGPT custom MCP guide</a>.
          </p>
          <h3>Claude workspace owner</h3>
          <ol className="mcp-setup-steps">
            <li><span>1</span><div><strong>Add a custom connector</strong>
              <p>Open <b>Customize &gt; Connectors &gt; + Add &gt; Add custom connector</b>.
                Name it TIES Mail, paste the server address, and click <b>Continue</b>.</p></div></li>
            <li><span>2</span><div><strong>Require sign-in</strong>
              <p>Choose a sign-in option and <b>Use your own OAuth client</b>. Give Claude's
                exact callback to the portal OAuth administrator. Do not choose
                <b> No sign in</b> or shared request headers. Click <b>Add</b> when ready.</p></div></li>
            <li><span>3</span><div><strong>Test before team use</strong>
              <p>Connect one approved account. Verify permitted read and draft operations and
                confirm that an unapproved mailbox is denied.</p></div></li>
          </ol>
          <p className="mcp-setup-note">Current menus:
            {' '}<a href="https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp"
              target="_blank" rel="noreferrer">Claude custom connector guide</a>.
          </p>
          <h3>Codex desktop, CLI, or IDE</h3>
          <p className="mcp-setup-note">
            Codex can connect directly to a Streamable HTTP MCP server. After a separate Codex
            OAuth client is registered, add this server in <b>Settings &gt; MCP servers &gt; Add server</b>
            in the desktop app, or <b>gear menu &gt; MCP servers &gt; Add server</b> in the IDE.
            Select <b>Streamable HTTP</b>, enter the address above, save, restart, then choose
            <b> Authenticate</b>. In the CLI, an administrator can provide the registered client ID
            with <code>codex mcp add ties-mail --url https://mail.tiesverse.com/mcp --oauth-client-id YOUR_CLIENT_ID</code>;
            the user then runs <code>codex mcp login ties-mail</code>. Always register the exact callback
            Codex displays.
          </p>
          <p className="mcp-setup-note">
            <strong>Not ready for direct Codex sign-in yet:</strong> Codex's local callback uses
            a loopback HTTP address, while the current production OAuth server accepts HTTPS
            redirects only. An administrator must implement a narrowly allowed loopback callback
            and verify the flow before team members follow these steps. See the
            {' '}<a href="https://learn.chatgpt.com/docs/extend/mcp?surface=cli"
              target="_blank" rel="noreferrer">official Codex MCP guide</a>.
          </p>
        </section>

        <section className="mcp-setup-section" id="oauth-admin" aria-labelledby="mcp-oauth-title">
          <p className="mcp-setup-kicker">For portal OAuth administrators</p>
          <h2 id="mcp-oauth-title">Register each AI client</h2>
          <ol className="mcp-setup-steps">
            <li><span>1</span><div><strong>Get each exact callback</strong>
              <p>Obtain the exact redirect URI from each app's setup. ChatGPT, Claude, and Codex
                need separate applications. Do not guess or use a wildcard callback. Codex local
                clients use loopback HTTP callbacks, which production does not yet accept.</p></div></li>
            <li><span>2</span><div><strong>Add an OAuth application</strong>
              <p>With portal OAuth admin permission, open
                {' '}<a href="https://admin.tiesverse.com/admin/oauth2_provider/application/"
                  target="_blank" rel="noreferrer">Admin &gt; OAuth2 Provider &gt; Applications</a>
                {' '}&gt; <b>Add application</b>. Choose <b>Client type: Public</b> and
                <b> Authorization grant type: Authorization code</b>. Paste only that app's
                callback into <b>Redirect uris</b>; leave <b>Skip authorization</b> off.
                Save and enter its client ID in the matching AI app.</p></div></li>
            <li><span>3</span><div><strong>Keep access narrow</strong>
              <p>Use S256 PKCE and the <code>{MCP_URL}</code> resource indicator. Request
                <code> mail:read</code> and <code>mail:draft</code>; request
                <code> mail:send</code> only for a connection approved to send. Existing users must
                reconnect and approve the added scope. Do not disable Turnstile or share secrets.</p></div></li>
            <li><span>4</span><div><strong>Verify the real client</strong>
              <p>Check sign-in, consent, allowed and denied mailboxes, drafts, token expiry,
                and revocation before rollout. If the AI app requires automatic client
                registration and offers no manual public-client option, stop: this server
                does not currently support automatic registration.</p></div></li>
          </ol>
        </section>

        <section className="mcp-setup-section" aria-labelledby="mcp-help-title">
          <h2 id="mcp-help-title">If connection fails</h2>
          <dl className="mcp-setup-help">
            <div><dt>No account found</dt><dd>Search two or more characters; check that the portal account is active.</dd></div>
            <div><dt>No mailboxes listed</dt><dd>Give the person ordinary mailbox access before AI access.</dd></div>
            <div><dt>Sign-in denied</dt><dd>Check account status, mailbox access, and the AI grant for the same person.</dd></div>
            <div><dt>OAuth cannot finish</dt><dd>Check the exact callback, public-client support, PKCE, resource indicator, and Turnstile. Do not bypass them.</dd></div>
            <div><dt>Read works but send fails</dt><dd>Check the sender grant, daily cap, operator switch, and mail:send OAuth scope. Reconnect after adding that scope.</dd></div>
          </dl>
        </section>
        <p className="mcp-setup-footnote">
          Mail content read through an AI app may be processed by that provider. A mailbox grant
          never removes personal sign-in. AI bulk sends require a sender grant and remain subject
          to the daily cap; review recipients and content before starting a campaign.
        </p>
      </main>
    </div>
  );
}
