# slack-mcp

<!-- mcp-name: io.github.qungtai/slack-mcp -->

[![license](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![python](https://img.shields.io/badge/python-%3E%3D3.10-blue.svg)](pyproject.toml)

Run this Slack MCP server on your own machine. Read and search Slack, work with messages, files, canvases and lists, and post reports with Block Kit charts and tables. The default setup uses a Slack app with **user OAuth scopes**. No bot token is required.

[PyPI package](https://pypi.org/project/slack-user-mcp/) · [Claude Desktop bundle](https://github.com/qungtai/slack-mcp/releases/latest) · [MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.qungtai%2Fslack-mcp) · [Tool reference](docs/tools.md)

<!-- summary:start -->
- 84 tools in 14 toolsets, all implemented locally against the Slack Web API. Nothing needs Slack's hosted MCP server.
- Messages go out without the "Sent using" app footer, because they are posted with your token through `chat.postMessage`.
- A safety guard limits where an agent may write: a channel allowlist, a DM switch, read-only mode and a no-trace default.
- MCP annotations mark read-only and destructive tools for clients that use them in approval prompts.
<!-- summary:end -->

## Status

Early release (0.x): tool names and parameters can still change before 1.0.

## Install

Start with `uvx slack-user-mcp --version` if you already have [uv](https://docs.astral.sh/uv/). To connect to Slack, create a Slack app, sign in as a user, and add the server to your MCP client. Your workspace may require an admin to approve the app.

### 1. Install uv

uv is a Python package manager. Its `uvx` command downloads a Python tool into a private environment and runs it, so you never touch your own Python. This server is a Python package, so uv is all you install.

macOS and Linux:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Open a new terminal and check it with `uv --version`.

### 2. Create the Slack app

1. Run `uvx slack-user-mcp manifest > manifest.json` and keep the output.
2. Open [api.slack.com/apps](https://api.slack.com/apps), choose Create New App, then From a manifest, pick your workspace and paste the JSON. Add `--port <n>` to `manifest` if port 3118 is taken.
3. Under Basic Information, copy the Client ID and Client Secret.

The manifest asks for user scopes only. The app needs no bot user and no public URL; the login redirect goes to `http://localhost:3118/callback`. For a read-only Slack grant, use `manifest --preset read` here and `auth login --preset read` in the next step.

### 3. Sign in

macOS and Linux:

```sh
SLACK_MCP_CLIENT_ID="<client id>" SLACK_MCP_CLIENT_SECRET="<client secret>" uvx slack-user-mcp auth login
```

Windows (PowerShell):

```powershell
$env:SLACK_MCP_CLIENT_ID="<client id>"; $env:SLACK_MCP_CLIENT_SECRET="<client secret>"; uvx slack-user-mcp auth login
```

The Client ID and Client Secret identify your Slack app during login. After you approve the requested scopes in Slack, Slack returns a user access token (`xoxp-...`). The server uses that token for Slack calls. It saves the token and the credentials needed for refresh in your local [credential store](#authentication). Run `uvx slack-user-mcp auth status` to check your workspace and scopes, or `uvx slack-user-mcp doctor` to check the setup.

If you already have a user token (`xoxp-...`), skip the login and set `SLACK_MCP_TOKEN` in the client config instead.

### 4. Add it to your MCP client

`slack-user-mcp` and `slack-mcp` are the same program; the snippets below use `uvx slack-user-mcp`, which uvx resolves from PyPI.

To find a channel id, open the channel in Slack, click its name at the top, and copy the Channel ID at the bottom of the About tab. It starts with `C` (or `G` for an older private channel). The last part of a channel link (`.../archives/C0123456789`) is the same id.

<!-- install:start -->

Every snippet sets `SLACK_MCP_WRITE_CHANNELS` to a placeholder. Replace `C0123456789` with the id of a channel you can test in; the server then refuses writes everywhere else (see [Safety model](#safety-model)).

#### Claude Code

```sh
claude mcp add slack -e SLACK_MCP_WRITE_CHANNELS=C0123456789 -- uvx slack-user-mcp
```

#### Codex

```sh
codex mcp add slack --env SLACK_MCP_WRITE_CHANNELS=C0123456789 -- uvx slack-user-mcp
```

or in `~/.codex/config.toml`:

```toml
[mcp_servers.slack]
command = "uvx"
args = ["slack-user-mcp"]
env = { SLACK_MCP_WRITE_CHANNELS = "C0123456789" }
```

#### Gemini CLI

```sh
gemini mcp add -s user -e SLACK_MCP_WRITE_CHANNELS=C0123456789 slack uvx slack-user-mcp
```

or under `mcpServers` in `~/.gemini/settings.json`:

```json
{
  "mcpServers": {
    "slack": {
      "command": "uvx",
      "args": [
        "slack-user-mcp"
      ],
      "env": {
        "SLACK_MCP_WRITE_CHANNELS": "C0123456789"
      }
    }
  }
}
```

#### Cursor

[![Install in Cursor](https://cursor.com/deeplink/mcp-install-dark.svg)](https://cursor.com/install-mcp?name=slack&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJzbGFjay11c2VyLW1jcCJdLCJlbnYiOnsiU0xBQ0tfTUNQX1dSSVRFX0NIQU5ORUxTIjoiQzAxMjM0NTY3ODkifX0=)

Cursor shows the config before it installs; replace the channel id there. Or put this in `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "slack": {
      "command": "uvx",
      "args": [
        "slack-user-mcp"
      ],
      "env": {
        "SLACK_MCP_WRITE_CHANNELS": "C0123456789"
      }
    }
  }
}
```

#### VS Code

[![Install in VS Code](https://img.shields.io/badge/VS_Code-Install_Server-0098FF?style=flat-square&logo=visualstudiocode&logoColor=white)](https://vscode.dev/redirect?url=vscode%3Amcp%2Finstall%3F%257B%2522name%2522%253A%2522slack%2522%252C%2522command%2522%253A%2522uvx%2522%252C%2522args%2522%253A%255B%2522slack-user-mcp%2522%255D%252C%2522env%2522%253A%257B%2522SLACK_MCP_WRITE_CHANNELS%2522%253A%2522C0123456789%2522%257D%257D)

From a terminal:

```sh
code --add-mcp '{"name":"slack","command":"uvx","args":["slack-user-mcp"],"env":{"SLACK_MCP_WRITE_CHANNELS":"C0123456789"}}'
```

In PowerShell:

```powershell
code --add-mcp "{\"name\":\"slack\",\"command\":\"uvx\",\"args\":[\"slack-user-mcp\"],\"env\":{\"SLACK_MCP_WRITE_CHANNELS\":\"C0123456789\"}}"
```

Or put this in `.vscode/mcp.json` (workspace) or the file that `MCP: Open User Configuration` opens:

```json
{
  "servers": {
    "slack": {
      "type": "stdio",
      "command": "uvx",
      "args": [
        "slack-user-mcp"
      ],
      "env": {
        "SLACK_MCP_WRITE_CHANNELS": "C0123456789"
      }
    }
  }
}
```

#### Claude Desktop

Download `slack-user-mcp-<version>.mcpb` from the [latest release](https://github.com/qungtai/slack-mcp/releases/latest) and open it, or drag it into Settings, Extensions. Claude Desktop asks for the optional settings (channel allowlist, read-only, token) in a form.

Without the bundle, add the same `mcpServers` block as Cursor to `claude_desktop_config.json` (macOS: `~/Library/Application Support/Claude/`, Windows: `%APPDATA%\Claude\`). If Claude Desktop cannot find `uvx`, set `command` to the full path that `which uvx` (macOS, Linux) or `where uvx` (Windows) prints.

#### Windsurf

Open Cascade's MCP menu, choose Open MCP config file, and add the same `mcpServers` block as Cursor. Windsurf's docs list `~/.config/devin/mcp_config.json` (macOS, Linux) and `%AppData%/devin/mcp_config.json` (Windows) for that file; older installs used `~/.codeium/windsurf/mcp_config.json`.

<!-- install:end -->

To try unreleased changes on `main` instead of the PyPI package, point uvx at the repository:

```sh
uvx --from git+https://github.com/qungtai/slack-mcp slack-user-mcp --version
```

and use `--from git+https://github.com/qungtai/slack-mcp slack-user-mcp` wherever a snippet runs `uvx slack-user-mcp`.

To install the commands permanently, run `uv tool install slack-user-mcp` (or `uv tool install git+https://github.com/qungtai/slack-mcp`). `pip install slack-user-mcp` also works; add the `plots` extra (`pip install "slack-user-mcp[plots]"`) to render plots in-process instead of through `uv`.

## Try it in one channel

In your MCP client's Slack server environment, set `SLACK_MCP_READ_ONLY=true` and `SLACK_MCP_READ_CHANNELS` to the ID of a test channel. Replace the example ID below with yours. Reload the server after changing its environment.

> Use Slack to read the last three messages in channel `C0123456789` and summarize them. Do not post anything.

For a report example without touching Slack, ask the assistant to sketch a `slack_post_report` with fictional weekly sales figures and show the draft without posting it. If you later want to send reports, review the [write-channel allowlist](#safety-model) first.

## What it can do

| Toolset | Covers |
| --- | --- |
| `messages` | Send, update, delete and schedule messages; ephemeral and `/me` posts; drafts; native charts, tables, dashboards and reports; images; Block Kit catalog and validator. |
| `reading` | Read a channel, a thread or a file; list reactions, channel members and a user's channels. |
| `channels` | Channel history, reactions, pins, bookmarks and conversation admin (create, rename, archive, topics, invites). |
| `files` | Upload and download files. |
| `search` | Search messages (public, or public and private), channels, users and emoji. |
| `people` | Users, user profiles, team info and user groups. |
| `personal` | Presence, read markers, your profile and status, reminders and saved items. |
| `canvases` | Create, read, update and share canvases; build report canvases from sections. |
| `lists` | Create and read lists, add and update records and comments, run a task board. |
| `content` | Manage Slack files (list, info, delete) and Slackbot skills. |
| `plots` | Matplotlib charts Slack cannot draw natively, posted as images. |
| `admin` | `slack_api_call`, an escape hatch for any other Web API method, with a denylist. |

The full list with every parameter is in [docs/tools.md](docs/tools.md), generated by `slack-mcp tools --markdown`. `slack-mcp tools` prints the same list in the terminal with `R` (read-only) and `D` (destructive) flags.

Block Kit output (native charts, tables, data tables, cards, carousels, plans, task cards, layouts) is covered in [docs/blocks.md](docs/blocks.md). `slack_block_catalog` returns the same templates to the agent, and `slack_validate_blocks` checks a payload before it is posted.

## Authentication

The token comes from the first source that has one:

1. `SLACK_MCP_TOKEN`, a static user or bot token.
2. The credential store chosen by `SLACK_MCP_TOKEN_STORE`:
   - `file` (default): `~/.config/slack-mcp/credentials.json`, mode 0600. Change the path with `SLACK_MCP_CREDENTIALS_FILE`.
   - `keychain` (macOS): the login keychain, under the service named by `SLACK_MCP_KEYCHAIN_SERVICE` (default `slack-mcp`).

The store holds `user_token`, `user_refresh_token`, `user_token_expires_at`, `client_id` and `client_secret`. When the app has token rotation on, tokens last 12 hours. The server refreshes one that is within 15 minutes of expiry, holding a file lock (`SLACK_MCP_LOCK_PATH`, default `~/.cache/slack-mcp/token.lock`) and writing all three token values back. Point several programs at the same store and lock path and they share one login.

Tokens are never printed, logged or returned by a tool.

## Browser session (optional)

Slack's web client uses endpoints that have no public Web API equivalent: unread counts, the Activity inbox, drafts, saved-for-later items, AI summaries of unreads, the thread inbox and per-module search. The optional `session` toolset exposes a curated subset of them. It loads only when both `SLACK_MCP_SESSION_TOKEN` and `SLACK_MCP_SESSION_COOKIE` are set, and `SLACK_MCP_TOOLSETS` can still exclude it. Every request passes the same safety guard as the rest of the server.

The two values are your own browser-session credentials, the `xoxc-...` token and the `xoxd-...` `d` cookie of a signed-in Slack web session. Supply them through your own approved credential channel; the server never prints, logs or returns them, and no other toolset sees them.

Know what you are opting into:

- These endpoints are undocumented. They can change or stop working without notice, and each tool description says so.
- Both values expire when you log out or Slack rotates the session. The tools then fail with a message saying so.
- They are as sensitive as your password: whoever holds them is you.
- Automating a browser session sits outside Slack's published API terms; use it only where that is acceptable.

Where a session call cannot be checked against a channel allowlist, the server refuses it instead of letting it through. That covers every session endpoint except the ones that name their channel: `drafts.create`, `drafts.update` and `subscriptions.thread.mark`.

## Safety model

Slack limits requests to the token's scopes and workspace permissions. The server's guard applies further restrictions before Slack Web API calls, including calls made through `slack_api_call`. A refused call returns an error that names the relevant setting. Review these settings before giving an agent write access.

| Variable | Effect |
| --- | --- |
| `SLACK_MCP_WRITE_CHANNELS` | Comma-separated channel ids. When set, every write that targets a channel (`chat.*`, `reactions.*`, `pins.*`, `bookmarks.*`, `conversations.*` changes, file shares, canvas and list sharing) is refused unless the channel is listed. |
| `SLACK_MCP_ALLOW_DMS` | With a write list active, DMs, group DMs and user-id targets are refused unless this is `true` (or the DM's id is listed). It also gates writes that are about other people, see below. |
| `SLACK_MCP_ALLOW_CREATE` | With a write list active, `conversations.create` and `usergroups.create` are refused unless this is `true`, because a new channel or group can never be on the list beforehand. |
| `SLACK_MCP_READ_CHANNELS` | Comma-separated channel ids. When set, reads that name a channel are refused unless it is listed. |
| `SLACK_MCP_READ_ONLY` | `true` refuses every write. |
| `SLACK_MCP_NO_TRACE` | Default `true`. `conversations.mark` and `conversations.join` leave read markers and join events, so they are refused unless the channel is in `SLACK_MCP_WRITE_CHANNELS`. Set `false` to allow them. |

Exact rules while `SLACK_MCP_WRITE_CHANNELS` is set:

- Every write that names a channel in `channel`, `channel_id`, `channels`, `channel_ids` or a nested `destinations[*].channel_id` (drafts) must name only listed channels. A `drafts.*` call that names no destination is refused.
- Targets that are DMs (`D...`) or users (`U...`, `W...`), and `conversations.open`, need `SLACK_MCP_ALLOW_DMS=true`, unless the DM's id is listed.
- Writes about other people also need `SLACK_MCP_ALLOW_DMS=true`: any `user_ids` (`canvases.access.set` and `delete`, `slackLists.access.set` and `delete`), `users` on `conversations.invite` and `usergroups.users.update`, and `reminders.add` with a `user` other than the token owner.
- `conversations.create` and `usergroups.create` need `SLACK_MCP_ALLOW_CREATE=true`.
- Writes about the token owner only stay allowed: status, profile, presence, your own reminders, saved items, and creating a standalone canvas or list.

`SLACK_MCP_READ_ONLY` refuses every write, including `files.getUploadURLExternal`, so no bytes are uploaded. `blocks.validate` counts as a read. Unknown methods count as writes. With `SLACK_MCP_READ_CHANNELS` set, unverifiable object-ID content reads and raw search are refused; dedicated search filters results to permitted channels. See [SECURITY.md](SECURITY.md).

`slack_api_call` refuses `admin.*`, `oversight.*`, `apps.manifest.*`, `oauth.*`, `openid.*`, `tooling.*`, `migration.*`, `auth.revoke`, `apps.uninstall`, profile photo changes and `team.externalTeams.disconnect`.

## Configuration

Everything is an environment variable.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SLACK_MCP_TOKEN` | | Static Slack token; wins over the store. |
| `SLACK_MCP_TOKEN_STORE` | `file` | `file` or `keychain`. |
| `SLACK_MCP_CREDENTIALS_FILE` | `~/.config/slack-mcp/credentials.json` | Path of the `file` store. |
| `SLACK_MCP_KEYCHAIN_SERVICE` | `slack-mcp` | Keychain service name. |
| `SLACK_MCP_LOCK_PATH` | `~/.cache/slack-mcp/token.lock` | Lock taken while refreshing. |
| `SLACK_MCP_CLIENT_ID`, `SLACK_MCP_CLIENT_SECRET` | store values | App credentials for login and refresh. |
| `SLACK_MCP_SESSION_TOKEN` | | Browser-session token (`xoxc-...`); with the cookie it enables the `session` toolset. |
| `SLACK_MCP_SESSION_COOKIE` | | Browser-session `d` cookie (`xoxd-...`); with the token it enables the `session` toolset. |
| `SLACK_MCP_WRITE_CHANNELS` | unset | Write allowlist. |
| `SLACK_MCP_READ_CHANNELS` | unset | Read allowlist. |
| `SLACK_MCP_ALLOW_DMS` | `false` | See the safety model. |
| `SLACK_MCP_ALLOW_CREATE` | `false` | Allow creating channels and user groups while a write list is set. |
| `SLACK_MCP_READ_ONLY` | `false` | Refuse every write. |
| `SLACK_MCP_NO_TRACE` | `true` | Refuse mark and join outside the write list. |
| `SLACK_MCP_TOOLSETS` | all | Comma-separated toolsets to expose. |
| `SLACK_MCP_DOWNLOAD_DIR` | `~/Downloads/slack-mcp` | Where `slack_download_file` saves. |
| `SLACK_MCP_HOSTED` | `false` | Forward tools with no local version to `https://mcp.slack.com/mcp`. Local names always win, and a server with a write list or read-only mode only exposes the hosted tools marked read-only. |
| `SLACK_MCP_TRANSPORT` | `stdio` | `stdio` or `http`. The HTTP transport speaks streamable HTTP on loopback. |
| `SLACK_MCP_HOST` | `127.0.0.1` | Bind address for the HTTP transport. Loopback only (`127.0.0.1`, `localhost`, `::1`); anything else is refused. |
| `SLACK_MCP_PORT` | `8765` | Port for the HTTP transport. |
| `SLACK_MCP_CACHE_TTL` | unset | Seconds a cached read response stays fresh. `0` disables the cache; unset keeps 3600s for stable reads (users, team, emoji, bots, auth) and 300s for the rest. |

## Toolsets

`SLACK_MCP_TOOLSETS=messages,reading,search` exposes only those toolsets. Names: `messages`, `reading`, `channels`, `files`, `search`, `people`, `personal`, `canvases`, `lists`, `content`, `plots`, `admin`. An unknown name is reported on stderr at startup. The `session` toolset (see [Browser session (optional)](#browser-session-optional)) joins the default set only when both browser-session values are configured, which takes the default surface from 84 tools in 14 toolsets to 91 in 15.

## Response size

The high-volume read tools (`slack_history`, `slack_read_channel`, `slack_read_thread`, `slack_read_file`, the `slack_search_*` tools, `slack_files`, `slack_list_items`, `slack_read_list`, `slack_list_conversations`, `slack_read_user_profile`) return compact payloads: messages keep their text, author, time, reactions and file names, and the bulk (Block Kit blocks, bot profiles, avatar sizes, per-user reaction lists, link unfurl metadata) is dropped. Message lists shrink by well over half.

Every one of those tools takes `detailed=true` to get the full payload back. `response_format=detailed` does the same where the tool has that parameter.

## Response cache

Reads are cached locally in sqlite under the user cache dir (`$XDG_CACHE_HOME/slack-mcp`, else `~/.cache/slack-mcp`). The key is the token, the method and the parameters, so one workspace's entries are never served to another, and a failed response is never stored. Stable reads (users, team, emoji, bots, auth) stay fresh for an hour, other reads for five minutes. `SLACK_MCP_CACHE_TTL=0` turns the cache off; `slack_cache_clear` empties it.

## Transports

`slack-mcp` serves MCP over stdio, which is what MCP clients expect. `SLACK_MCP_TRANSPORT=http` serves the same tools over streamable HTTP at `http://127.0.0.1:8765/mcp`.

The HTTP endpoint has **no authentication**: anyone who can reach the port can act as you. It binds loopback only and refuses any other address, so keep it on your own machine and do not forward the port. The stdio transport is the safer default.

## Commands

| Command | Purpose |
| --- | --- |
| `slack-mcp` | Serve MCP over stdio (or HTTP with `SLACK_MCP_TRANSPORT=http`). |
| `slack-mcp auth login [--port N]` | OAuth with PKCE on localhost; saves to the store. |
| `slack-mcp auth status` | Team, user, scopes, expiry. Never the token. |
| `slack-mcp manifest [--port N]` | Print the Slack app manifest. |
| `slack-mcp doctor` | Check token, scopes against the manifest, tools, guard settings and the plot renderer. |
| `slack-mcp tools [--markdown]` | List tools with toolset and R/D flags. |

## Limitations

- Slack has no public drafts method. `slack_send_message_draft` calls `drafts.create`, which Slack's own clients use. It is undocumented, may change, and cannot list, edit or delete drafts.
- Search needs a user token. Bot tokens cannot call `search.messages`.
- Plots render in a subprocess and need `uv` on `PATH` or the `plots` extra installed. The first run downloads matplotlib and numpy.
- On Windows the credential file relies on your profile folder's permissions; the 0600 mode is a POSIX feature.
- Native chart blocks accept four chart types (pie, bar, line, area) and at most two per message. Other chart types go through `slack_post_plot`.

## Support and development

Report setup problems or bugs in [GitHub Issues](https://github.com/qungtai/slack-mcp/issues). Include the package version, MCP client and a reproducible example with synthetic data. Do not post tokens, client secrets, or real Slack messages and logs. Report security issues as described in [SECURITY.md](SECURITY.md).

See [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md) for local development.

## License

[MIT](LICENSE)

### Optional bot tools

Bot tools are excluded by default. Select `bot` in `SLACK_MCP_TOOLSETS`, set `SLACK_MCP_ENABLE_BOT=true` and provide a separately installed `SLACK_MCP_BOT_TOKEN`. The bot token is never replaced by the user token. Use `slack-mcp manifest --bot-preset stream`, `connect`, `code`, `unfurl`, or `remote-files` (repeat the option to combine) to add the corresponding bot scopes to the manifest. Slack app setup, agent declarations, domain registration, interaction triggers and workspace roles remain necessary for the relevant features. Generated bot scopes do not configure event subscriptions or a receiver.

Streams belong to the server process that started them and expire ten minutes after start. Process restart loses local stream state. Connect operations without a verifiable channel and app surfaces without a verifiable destination are refused when a write-channel allowlist is configured. Function distribution permissions additionally require `SLACK_MCP_CONFIGURATION_TOKEN` with the appropriate `app_configurations:read` or `app_configurations:write` scope; it never falls back to another token. Bot and application integration is still in progress; see [implementation status](docs/IMPLEMENTATION_STATUS.md).

The optional Socket Mode watcher requires the `socket` extra, `SLACK_MCP_APP_TOKEN`, Socket Mode enabled in the app, and event subscriptions. It acknowledges events and returns only those matching the requested channels, with optional user filtering. The receive window is at most 60 seconds, with connection overhead and Slack request retries potentially adding time. Interaction payloads without a channel are not returned; synchronous modal validation responses are not supported.

Personal remote-file discovery and sharing require the optional `remote_files:read` and `remote_files:share` user scopes. Third-party call registration requires `calls:read` and `calls:write`; it manages an external call provider and does not create or join Slack Huddles. These optional scopes are not requested by the default manifest. Public file-link actions additionally require `SLACK_MCP_ALLOW_PUBLIC_LINKS=true`.

### Scope presets and profiles

`slack-mcp manifest --preset read` prints a manifest without user write scopes. Use `slack-mcp auth login --preset read` to request those scopes at login. The default `full` preset retains the existing broader permissions. A read preset limits granted permissions; `SLACK_MCP_READ_ONLY=true` also enforces the server's local write guard. `slack-mcp capabilities` reports observed user-token grants separately from default manifest requests; Slack roles and enabled features may still limit an operation.

Create a named credential profile with `slack-mcp profile create work`, sign in with `slack-mcp --profile work auth login`, and list names with `slack-mcp profile list`. `slack-mcp profile logout work` removes that profile's stored file credentials without selecting another account. Names are always explicit; the default account remains separate. Keychain profile logout is not supported.

On Windows PowerShell, create and test a development environment with `uv sync --extra dev`, then run `uv run ruff check .` and `uv run pytest -q`. For an optional Socket Mode watcher, install the `socket` extra. These checks are offline unit tests and do not certify Slack integration against a live workspace.
