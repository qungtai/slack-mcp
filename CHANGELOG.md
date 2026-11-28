# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-11-29

### Added

- Personal tools: search capabilities, conversation discovery, bot-author enrichment, team DND, featured workflows, diagnostics with an observed-scope capability report, workspace plan, authorized workspaces, public file links, remote file read and share, third-party call provider operations, message and identity resolution, batch uploads.
- Optional bot identity and toolset: Slack Connect, streaming, agent sessions, modals and App Home, unfurls and Work Objects, remote file registration, workflow trigger and function distribution, form export, and a filtered Socket Mode watch with a 256 KB output budget.
- Optional enterprise identity and toolset: admin methods, Oversight, Legal Holds, Audit Logs and SCIM, with separate enablement and opt-in writes.
- Named profiles, read and full scope presets, and a lockfile for the desktop bundle.
- Release workflow: checks the tag, builds the sdist, wheel and Claude Desktop `.mcpb`, publishes to PyPI with trusted publishing, creates the GitHub Release with `SHA256SUMS`, then publishes to the MCP Registry with GitHub OIDC. Actions are pinned to commit SHAs.
- CI jobs that run the built wheel with `uvx` on Linux, macOS and Windows, build and validate the bundle, and validate `server.json` against the registry schema.
- `RELEASING.md` with the one-time setup, the release steps and how to verify each channel.

### Changed

- Strict settings parsing, destination preflight before uploads and creates, structured Slack errors and warnings, form and bounded multipart transport, bounded retries, atomic credential storage, complete pagination, and partial-success reporting.
- With `SLACK_MCP_READ_CHANNELS` set, content reads by object ID and raw search are refused when the channel cannot be verified.
- The PyPI distribution is named `slack-user-mcp` (`slack-mcp` was taken). The import package, the `slack-mcp` command, the repository and the registry name `io.github.qungtai/slack-mcp` are unchanged. A second command, `slack-user-mcp`, runs the same CLI so `uvx slack-user-mcp` works.
- `server.json` lists the PyPI package with `runtimeHint: "uvx"`, every `SLACK_MCP_*` variable and an MCPB bundle entry.
- `tests/list_tools.py` accepts a command, so the handshake can run against an installed wheel.

## [0.1.0]

First open-source release.

### Added

- Local tools for messages, threads, scheduled messages, ephemeral and `/me` posts, reactions, pins, bookmarks, files, canvases, lists, search, people, user groups, reminders, saved items, status, profile and channel management, without the hosted server's app footer.
- Block Kit helpers: native charts, tables, dashboards, reports, cards, carousels, plans and task cards, plus a block catalog and a validator.
- Matplotlib plots posted as images, rendered in a subprocess so the server itself needs only `mcp`.
- `slack_api_call` escape hatch with a denylist for admin, OAuth and manifest methods.
- Safety guard: `SLACK_MCP_WRITE_CHANNELS`, `SLACK_MCP_READ_CHANNELS`, `SLACK_MCP_ALLOW_DMS`, `SLACK_MCP_ALLOW_CREATE`, `SLACK_MCP_READ_ONLY` and `SLACK_MCP_NO_TRACE`, enforced for every Web API call.
- Toolsets (`SLACK_MCP_TOOLSETS`) and read-only and destructive annotations on every tool.
- Credential sources: `SLACK_MCP_TOKEN`, a `file` store and a macOS `keychain` store, with locked refresh of rotating tokens.
- Commands: `slack-mcp auth login` (OAuth with PKCE), `auth status`, `manifest`, `doctor` and `tools`.
- Optional `SLACK_MCP_HOSTED=true` passthrough to Slack's hosted MCP server for tools with no local version.
