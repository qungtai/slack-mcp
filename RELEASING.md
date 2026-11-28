# Releasing

A release is one tag. Pushing `vX.Y.Z` runs `.github/workflows/release.yml`, which builds and checks everything first and then publishes in this order:

1. `build`: checks the tag against `pyproject.toml`, `server.json` and `CHANGELOG.md`, runs ruff and the tests, builds the sdist, the wheel and the Claude Desktop bundle, and smoke-tests the wheel. Nothing is public yet.
2. `pypi`: uploads the sdist and wheel to PyPI with trusted publishing (no token). This step cannot be undone, so it runs after every check.
3. `github-release`: creates the GitHub Release with the wheel, sdist, `slack-user-mcp-X.Y.Z.mcpb` and `SHA256SUMS`, using the changelog section as the notes.
4. `registry`: puts the bundle hash into `server.json`, waits until PyPI serves the README with the ownership marker, then publishes to the MCP Registry with GitHub OIDC.

A failure at any step stops the later ones. A failure in `build` or `pypi` leaves nothing public.

## One-time setup

Do this once, before the first tag.

1. **Make the repository public.** The bundle URL in `server.json` and the `uvx --from git+...` fallback must be downloadable by strangers.
2. **PyPI pending publisher.** Sign in to pypi.org (2FA on), open https://pypi.org/manage/account/publishing/ and add a pending GitHub publisher with:

   | Field | Value |
   | --- | --- |
   | PyPI project name | `slack-user-mcp` |
   | Owner | `qungtai` |
   | Repository name | `slack-mcp` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

   The first successful upload creates the project and turns the pending publisher into a normal one. The name `slack-user-mcp` was free when this was written; check it again just before the first tag.
3. **GitHub environment.** In the repository settings create an environment named `pypi`. Add yourself as a required reviewer if you want each release to wait for a click, and limit it to `v*` tags.
4. **MCP Registry.** Nothing to set up. The workflow logs in with `mcp-publisher login github-oidc`, which needs only the `id-token: write` permission the job already declares and no secret. `qungtai` is a user account, so the OIDC login grants the `io.github.qungtai/*` namespace, which covers `io.github.qungtai/slack-mcp`. The registry checks PyPI ownership through the `mcp-name: io.github.qungtai/slack-mcp` line in `README.md`; keep it.

## Release steps

1. Move the `[Unreleased]` entries in `CHANGELOG.md` under a `## [X.Y.Z]` heading. The release fails without that section because it becomes the release notes.
2. Set the version in `pyproject.toml` and in `server.json` (`version`, `packages[0].version` and the version in the `.mcpb` URL). A unit test fails when they disagree.
3. Check locally:

   ```sh
   .venv/bin/ruff check .
   .venv/bin/python -m pytest -q
   .venv/bin/python tests/list_tools.py
   uv build --out-dir dist
   .venv/bin/python scripts/build_mcpb.py --out dist
   ```
4. Merge to `main`. The release job refuses a tag that is not on `main`.
5. Tag and push:

   ```sh
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```
6. Watch the run under Actions. Approve the `pypi` environment if you added a reviewer.

## Verify each channel

| Channel | Check |
| --- | --- |
| PyPI | `uvx slack-user-mcp@X.Y.Z --version` prints the version. The page `https://pypi.org/project/slack-user-mcp/` shows the README. |
| GitHub Release | `gh release view vX.Y.Z` lists the wheel, sdist, `.mcpb` and `SHA256SUMS`. Download them and run `sha256sum -c SHA256SUMS`. |
| MCP Registry | `curl "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.qungtai/slack-mcp"` returns the server with the new version and both packages. |
| Claude Desktop bundle | Download the `.mcpb`, run `npx @anthropic-ai/mcpb info slack-user-mcp-X.Y.Z.mcpb`, then open it in Claude Desktop. |
| Install links | Open the Cursor and VS Code links from the README on a machine without the repository checked out. |

## When something fails

- **`build` fails:** fix on `main`, delete the tag (`git push origin :refs/tags/vX.Y.Z`, `git tag -d vX.Y.Z`) and tag again. Nothing was published.
- **`pypi` fails:** the usual cause is the pending publisher fields not matching the workflow, repository, environment or project name. Correct them on PyPI and use Re-run failed jobs. If the upload itself succeeded, the version is used up: bump to the next patch version.
- **`github-release` fails:** re-run the failed job. PyPI already has the version.
- **`registry` fails:** re-run the failed job once the cause is fixed. A "package validation failed" error means PyPI is not serving the `mcp-name` line yet or the README lost it.
- **A bad release is out:** yank it on PyPI, mark the registry entry deprecated with `mcp-publisher status`, and ship a patch release. Do not reuse a version number.
