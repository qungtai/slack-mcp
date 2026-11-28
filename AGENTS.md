# qungtai/slack-mcp: rules for agents

## Layout
```
src/slack_mcp/
  cli.py        slack-mcp command: serve, auth login|status, manifest, doctor, tools
  server.py     MCP stdio server, toolset filter, annotations, optional hosted passthrough
  webapi.py     guarded Web API and enterprise REST transports, pagination and schema helpers
  guard.py      safety guard called by webapi before each request
  auth.py       token sources, credential stores, locked refresh
  config.py     settings (environment variables only)
  manifest.py   Slack app manifest and the scope list
  render_plot.py  matplotlib renderer, run as a subprocess
  bot/          optional bot and application integrations
  enterprise/   optional enterprise integrations
  tools/        one module per toolset, listed in tools/__init__.py:MODULES
tests/          test_*.py are offline unit tests; e2e_*.py are live scripts; list_tools.py is an MCP handshake check
docs/           tools.md is generated, blocks.md is the Block Kit catalog
mcpb/, scripts/ Claude Desktop bundle (manifest, icon, build_mcpb.py) and the install-link generator
server.json     MCP Registry entry: PyPI package and the .mcpb bundle
.github/        ci.yml, release.yml and the pinned mcp-publisher installer (actions/install-mcp-publisher)
RELEASING.md    one-time setup and the release steps
```
The PyPI distribution is `slack-user-mcp`; the import package, repo and registry name stay `slack_mcp`, `qungtai/slack-mcp` and `io.github.qungtai/slack-mcp`. Both `slack-mcp` and `slack-user-mcp` run `slack_mcp.cli:main`.

## Rules
- Python 3.10+, standard library plus `mcp` in the server process. matplotlib and numpy only in `render_plot.py`.
- Relative imports inside the package.
- A tool module exports `TOOLSET`, `TOOLS = {name: (fn, description, input_schema)}`, `READ_ONLY`, `DESTRUCTIVE`. Tool names are `slack_<verb>_<noun>`.
- All Web API traffic goes through `webapi.api()`; enterprise REST uses its restricted shared transport. The unauthenticated Slack Status diagnostic, Socket Mode connection, presigned file upload POST and OAuth token endpoints are separate transports with fixed trusted destinations.
- Bot, app and enterprise identities are explicit opt-ins with separate tokens. Never fall back to another identity or expose optional privileged toolsets by default.
- Settings come from `config.settings`. Never hard-code a person, workspace, app id, channel id, email or keychain name. Tool descriptions say "the authenticated user".
- Never print or log a token, refresh token or client secret.
- Prefer offline mocks for verification. Live tests run only when explicitly authorized and in a channel named by `SLACK_MCP_E2E_CHANNEL` that is also in `SLACK_MCP_WRITE_CHANNELS`. Leave no trace elsewhere. Test data is synthetic.
- Comments only where intent is not obvious. No swallowed errors, no `as any` style escapes, no dead code. Prose has no em dashes and no hype words.

## Verification
```sh
ruff check .
python -m pytest -q
python tests/list_tools.py
slack-mcp tools --markdown > docs/tools.md
```
Release changes: bump the version in `pyproject.toml` and `server.json` together (`tests/test_core_release.py` checks them), pin every GitHub Action to a commit SHA with a version comment, and read `RELEASING.md`. Never publish or tag from a task unless asked.
Run the live suite with `python tests/e2e.py` when you change tool behavior.

## Git
- One branch per task, Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`). No AI attribution lines.
- Do not commit or push unless asked.
