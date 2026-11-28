# Contributing

## Setup

```sh
git clone https://github.com/qungtai/slack-mcp
cd slack-mcp
uv venv && uv pip install -e ".[dev]"
```

Python 3.10 or newer. The server process depends on `mcp` only. Plot rendering needs matplotlib and numpy, which a subprocess installs on demand through `uv`.

## Checks

```sh
.venv/bin/ruff check .
.venv/bin/python -m pytest -q
.venv/bin/python tests/list_tools.py
.venv/bin/slack-mcp tools --markdown > docs/tools.md
```

Unit tests run offline with the network mocked. CI runs the same checks on Linux, macOS and Windows with Python 3.10 and 3.13, and fails when `docs/tools.md` is out of date.

## Adding a tool

1. Pick the module under `src/slack_mcp/tools/` that owns the toolset, or add one and list it in `MODULES` in `tools/__init__.py`.
2. A module exports `TOOLSET`, `TOOLS = {name: (fn, description, input_schema)}`, `READ_ONLY` and `DESTRUCTIVE`. Mark a tool read-only only when it never writes, and destructive when it can delete or overwrite.
3. Call Slack through `slack_mcp.webapi.api`. It runs the safety guard; do not open your own connection to `slack.com/api`.
4. Read settings from `slack_mcp.config.settings`. Nothing about a particular person, workspace, app or channel belongs in code, docs or tests.
5. Describe the tool as acting for "the authenticated user".
6. Add unit tests with mocked Web API calls, and a live script `tests/e2e_<module>.py` that prints `PASS`, `FAIL` or `SKIP` lines and accepts `--transient`.

## Live tests

`tests/e2e.py` runs every `tests/e2e_*.py` against a real workspace. It refuses to start unless `SLACK_MCP_E2E_CHANNEL` names a channel you can spam and the same id is in `SLACK_MCP_WRITE_CHANNELS`. Use a private test channel and clean up what you create. Never commit tokens, channel ids or workspace data. Test data is synthetic: the fictional "Northwind Travel" in `tests/fixtures/`.

## Style

- Compact, standard library first, small helpers.
- Comments only where the reason is not obvious.
- No swallowed errors, dead code or speculative abstractions.
- Docs and tool descriptions read like a person wrote them: no em dashes, no hype.

## Releases

See `RELEASING.md`. In short: move the changelog entries under the new version, bump `pyproject.toml` and `server.json`, merge to `main` and push a `vX.Y.Z` tag. The release workflow publishes to PyPI, GitHub Releases and the MCP Registry.
