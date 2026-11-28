# Roadmap implementation status

This checklist tracks `slack-mcp-audit/REPORT.md`. Tests cited are offline mocks or unit tests. No live Slack, MCP server, message, or workspace compatibility tests were run.

## Implemented with offline verification

- Core changes include strict settings, destination preflight, structured Slack errors and warnings, form and bounded multipart transport, retry controls, atomic credential storage, named profiles, pagination, partial-success handling, update semantics, input/output bounds, and plot boundaries. Existing and expansion unit tests exercise these paths. Guards enforce configured restrictions; some broad results or object-only operations fail closed when they cannot be checked against a channel allowlist.
- Personal additions include search capabilities, conversation discovery, bot enrichment, DND, featured workflows, diagnostics and observed-scope capability reports, billing and authorized workspaces, public file links, remote file reads and shares, third-party call provider operations, resolution helpers, message and upload options. Optional scopes and Slack roles still govern availability.
- Optional bot identity and toolset cover nine Slack Connect methods, three streaming methods, two agent session methods and nine code channel methods, modal and App Home calls, unfurls and Work Object responses, remote-file registration with bounded multipart preview/indexable content, workflow trigger and function distribution permissions, and form-step listing/export. Socket Mode uses a separate app token and a filtered watch with ack, deduplication, reconnect and a 256 KB output budget; fake connector tests exercise selected cases. Streaming ownership is local to one process and expires after ten minutes. Function distribution uses a separate configuration token. Exports are delivered asynchronously by Slack system DM.
- Optional enterprise identity and method catalog cover the 133 indexed admin methods plus 12 Oversight and nine Legal Holds operations, alongside Audit Logs and SCIM. Coverage is method dispatch, not a claim that every parameter combination or Slack role has been verified. Separate enablement, method-specific scopes and roles, and explicit write enablement apply; channel allowlists fail closed where resources cannot be checked. Enterprise method and policy tests are offline.
- CLI includes read/full scope presets, opt-in bot presets, profiles and a capability report. The desktop bundle includes a lockfile and installs plots on demand.

## Remaining code and documented limits

- Offline tests cover selected contracts and failures; they do not cover every method and parameter combination.
- Socket Mode returns only interactions with a matching channel; it acknowledges immediately and does not provide synchronous modal-validation responses. Workflow deployment and hosting remain external Slack CLI/application prerequisites.
- Discovery remains access-controlled without a verified exhaustive public catalog. GovSlack requires a separate supported host/auth configuration.
- Live workspace behavior, Slack role permissions, subscriptions, retry behavior and external-service compatibility remain unverified under the current authorization.

Retired `files.upload`, `users.setActive`, legacy RTM/dialogs, claims of native Huddle or native AI control, and unverified private APIs are excluded.

When `SLACK_MCP_READ_CHANNELS` is configured, object-ID content reads are refused if their channel cannot be verified, including file info, canvas content and sections, and list items, comments and downloads. Raw search and assistant search context are refused; dedicated filtered search remains available. Named-channel history and user metadata remain available.
