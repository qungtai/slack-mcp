# Implementation plan: combined Phase A (response engineering + optional session tools)

Worktree `slack-mcp-wt-combined`, branch `feat/combined`, base `a3e12cd`. Nothing committed, pushed or published.

## Context

Two independent drafts sit on the same base commit:

| Draft | Worktree | Branch | Theme |
| --- | --- | --- | --- |
| Response engineering | `slack-mcp-wt-response` | `feat/response-engineering` | Compact responses, local response cache, HTTP transport, README count guard, bundle sha256 |
| Session tools | `slack-mcp-wt-session` | `feat/session-tools` | Optional browser-session transport for undocumented Slack endpoints, gated behind two environment variables |

Both are uncommitted working trees on the shared base `a3e12cd` (the current `main`). The task is to
land both in one tree, keep the session toolset optional and off by default, and close the safety gaps
that the combined surface opens up.

## Conflicts and how each is resolved

| Overlap | Response draft | Session draft | Resolution |
| --- | --- | --- | --- |
| `src/slack_mcp/config.py` | adds `cache_ttl`, `transport`, `host`, `port` | adds `session_token`, `session_cookie` | Merge both sets of properties. No name clash. |
| `server.json` | adds `SLACK_MCP_CACHE_TTL`, `SLACK_MCP_TRANSPORT`, `SLACK_MCP_HOST`, `SLACK_MCP_PORT` | adds `SLACK_MCP_SESSION_TOKEN`, `SLACK_MCP_SESSION_COOKIE` | Merge all six. The registry test requires every `SLACK_MCP_*` name in `config.py` to appear exactly once, and the secret set to match exactly. |
| `README.md` | tool count line, "Response size", "Response cache", "Transports" sections, four config rows | "Browser session (optional)" section, two config rows, toolset paragraph | Merge both sets of sections and rows into one README, one tool-count line, one configuration table. |
| `tests/test_core_release.py` | adds the README tool count guard | widens the secret set to eight names | Keep both assertions in one file. |
| `docs/tools.md` | regenerated (84 tools) | regenerated with the session tools (90 tools) | Regenerate once from the combined tree for the **default** surface (no session credentials): 84 tools in 14 toolsets. The optional toolset is described in the README, not in the generated file. |
| Tool counts | 84 tools in 14 toolsets (default) | 90 tools in 15 toolsets when session credentials are set | Default stays 84 in 14; with the optional toolset configured it is 91 in 15. The README guard test runs without credentials, so it checks 84. |
| Tool registry | no change | `tools/__init__.py` adds the `session` module and the credential gate | Take the session draft's registry change as is. |

Files only one draft touches are copied over unchanged: `compact.py`, `cache.py`, `webapi.py`,
`server.py`, `cli.py`, the seven tool modules, `guard.py`, `session.py`, `session_tools.py`,
`build_mcpb.py`, `conftest.py` and the test files.

Scratch and report files are **not** carried over (`RESULT.md` from either draft). Only intended
source and tests move.

## Design decisions

### 1. Session toolset stays optional and off by default

`tools.load()` imports the `session` module but skips its tools unless `SLACK_MCP_SESSION_TOKEN` and
`SLACK_MCP_SESSION_COOKIE` are both set. `SLACK_MCP_TOOLSETS` can still exclude or select it. With
no credentials the default surface is exactly the 84 tools of the response draft.

### 2. Fail closed where a channel restriction cannot be enforced

The guard can only check a call that names a channel. Most session endpoints do not:

| Session method | Channel in the payload | Behaviour under `SLACK_MCP_READ_CHANNELS` / `SLACK_MCP_WRITE_CHANNELS` |
| --- | --- | --- |
| `drafts.create`, `drafts.update` | `destinations[*].channel_id` | Guard checks the listed channel, as with the OAuth tools |
| `subscriptions.thread.mark` | `channel` | Guard checks the listed channel |
| `client.counts`, `activity.feed`, `ai.alpha.summarize.unreadsSnapshot`, `drafts.list`, `drafts.delete`, `saved.list`, `saved.add`, `saved.delete`, `subscriptions.thread.getView`, `search.modules.*` | none | **Refused.** The call cannot be proven to touch only listed channels, so the server refuses it instead of letting it through |

The refusal names the variable to change, like every other guard refusal, and happens before any
network call.

### 3. No credential extraction instructions

The session draft's README spelled out how to obtain the two browser-session values, and the transport's
error hint repeated that. The combined version keeps the feature and drops the walkthrough: the README
says the values are the user's own browser-session credentials, that they are as sensitive as a
password, and which variables carry them, without telling anyone how to take them out of a browser
session. The error hint points at the README section instead.

### 4. Guard before cache

`webapi.api()` runs `guard.check()` first, then the cache lookup, then the request. A cached response
is never returned to a call the guard would refuse, and a failed response is never stored. This is the
response draft's ordering, kept unchanged.

### 5. HTTP transport: loopback plus origin protection

`SLACK_MCP_HOST` only accepts `127.0.0.1`, `localhost` or `::1`; anything else is refused before the
server starts. On top of that the SDK's transport security middleware is enabled with
`allowed_hosts` and `allowed_origins` limited to those loopback names, so a browser page on another
origin cannot post to the endpoint (DNS rebinding and cross-site request forgery are both closed).
A request with a foreign `Origin` header is refused with 403.

### 6. Bundle sha256

`scripts/build_mcpb.py` writes the sha256 of the bundle it just built into `server.json`
`fileSha256`, replacing the placeholder. The archive stays reproducible. The committed source keeps
the placeholder, because the hash depends on the exact sources and the release workflow recomputes it
from the published artifact.

## Verification

All offline, no Slack call, no real browser credential anywhere:

1. `uv run --extra dev ruff check .`
2. `uv run --extra dev python -m pytest -q` (full suite)
3. Default MCP handshake: `uv run tests/list_tools.py` (no session credentials, 84 tools)
4. Synthetic opt-in MCP handshake: `SLACK_MCP_SESSION_TOKEN=xoxc-synthetic-test
   SLACK_MCP_SESSION_COOKIE=xoxd-synthetic-test uv run tests/list_tools.py` (91 tools, the session
   toolset present)
5. HTTP smoke: `pytest tests/test_http.py` (initialize plus tools/list over streamable HTTP on an
   ephemeral loopback port), plus a foreign `Origin` header must be refused
6. Bundle sha test: `pytest tests/test_mcpb.py` (the build replaces the placeholder with the real hash)
7. `uv run slack-mcp tools --markdown` regenerates `docs/tools.md` (UTF-8, LF) and the README count
   guard agrees with the registry
