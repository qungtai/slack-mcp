# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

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
