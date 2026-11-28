# Security policy

## Supported versions

| Version      | Supported |
| ------------ | --------- |
| 0.x (latest) | yes       |

Only the latest `0.x` release and the current `main` branch receive security fixes.

## Reporting a vulnerability

Use GitHub private vulnerability reporting: open the repository's Security tab and choose "Report a vulnerability". Please do not open a public issue, discussion or pull request for a vulnerability.

## What the server does with credentials

- The server acts with the token of the person who signed in. Anything that person can do in Slack, the connected agent can do, unless the safety guard says otherwise (see the README).
- Tokens come from `SLACK_MCP_TOKEN` or from the credential store (`file` with mode 0600, or the macOS keychain). They are never printed, logged or returned by a tool. `slack-mcp auth status` shows team, user, scopes and expiry only.
- Refreshing a rotating token takes a file lock and writes the new token, refresh token and expiry back to the store.
- On macOS the keychain store writes through the `security` command, so a new value is visible in the process list for a moment. Use the `file` store if that matters on a shared machine.
- `slack_download_file` and `slack_upload_file` read and write local paths the agent names. Run the server under an account whose files you are happy for the agent to touch.

## In scope

- Guard bypasses: a write that reaches a channel outside `SLACK_MCP_WRITE_CHANNELS`, a DM or a write about other people without `SLACK_MCP_ALLOW_DMS`, a channel or user group created without `SLACK_MCP_ALLOW_CREATE`, a write in read-only mode, a read outside `SLACK_MCP_READ_CHANNELS`.
- Token or secret exposure in tool output, errors, logs or the credential file permissions.
- `slack_api_call` reaching a method on its denylist, including `admin.*` and `oversight.*`. The optional enterprise profile uses separate credentials and explicit allowlists.

## Known limits of the guard

- It judges the ids a call names: `channel`, `channel_id`, `channels`, `channel_ids`, nested `destinations[*]` (drafts), `user_ids`, and `users` or `user` on the methods listed in the README. A write that names none of them, such as setting a profile or status, adding your own reminder or creating a standalone canvas or list, is not restricted by the channel lists. Sharing something with other people is covered by `SLACK_MCP_ALLOW_DMS`, and creating channels or user groups by `SLACK_MCP_ALLOW_CREATE`.
- `SLACK_MCP_READ_CHANNELS` does not filter the results of search and listing calls, only reads that name a channel.
- With `SLACK_MCP_HOSTED=true`, tools forwarded to Slack's hosted server bypass the local guard. A server with a write allowlist or read-only mode only exposes the hosted tools that are marked read-only.

## Out of scope

- Bugs in third-party dependencies with no demonstrated path to this server.
- Attacks that need local access to the machine or the account running the server.
- Slack outages and rate limits.
