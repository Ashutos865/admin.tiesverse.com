export function formatMcpInvite(invite) {
  const { account, mailboxes, chatgpt } = invite;
  const name = account.name || account.username || account.email;
  return [
    `Hi ${name},`,
    '',
    'TIES Mail AI access has been approved for your portal account.',
    `Account: ${account.email || account.username}`,
    'Mailboxes:',
    ...mailboxes.map((box) => `- ${box.address}: ${box.role === 'sender' ? `read, draft and send (up to ${box.daily_send_limit}/day)` : box.role === 'composer' ? 'read and draft' : 'read only'}`),
    '',
    'In your own ChatGPT account, open Plugins > Add > Add custom MCP server.',
    'Name: TIES Mail',
    `Server URL: ${chatgpt.server_url}`,
    'Authentication: OAuth > User-Defined OAuth Client',
    `OAuth client ID: ${chatgpt.client_id}`,
    'Client secret: leave blank',
    'Token endpoint auth method: none',
    `Base scopes: ${chatgpt.scopes}`,
    'Default scopes: leave the separate mail:read box unchecked',
    `Auth URL: ${chatgpt.auth_url}`,
    `Token URL: ${chatgpt.token_url}`,
    `Authorization server base: ${chatgpt.issuer_url}`,
    `Resource: ${chatgpt.server_url}`,
    'Registration URL: leave blank',
    `Check that ChatGPT shows this callback: ${chatgpt.callback_url}`,
    '',
    'Create the plugin, then connect. On admin.tiesverse.com, sign in with YOUR OWN portal account, complete verification, and review the requested permissions. Never share your password or tokens.',
    'If your ChatGPT account does not offer Add custom MCP server, ask your ChatGPT workspace administrator. This setup cannot install a plugin in another person\'s ChatGPT account.',
    `Setup guide: ${chatgpt.server_url}/setup`,
  ].join('\n');
}
