"""Packaging and release files: the pieces the release workflow and the MCP Registry rely on, checked offline."""
import json
import re
from pathlib import Path

import pytest

from slack_mcp import __version__, tools
from slack_mcp.config import settings

ROOT = Path(__file__).resolve().parent.parent


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


PYPROJECT = text("pyproject.toml")
SERVER = json.loads(text("server.json"))
RELEASE = text(".github/workflows/release.yml")
CI = text(".github/workflows/ci.yml")


def toml_value(section, key):
    block = re.search(rf"^\[{re.escape(section)}\]\n(.*?)(?=^\[|\Z)", PYPROJECT, re.M | re.S).group(1)
    return re.search(rf'^{re.escape(key)}\s*=\s*"([^"]*)"', block, re.M).group(1)


def jobs(workflow):
    body = workflow.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([\w-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


VERSION = toml_value("project", "version")
PYPI, MCPB = SERVER["packages"]


def test_distribution_is_named_slack_user_mcp_and_reports_its_version():
    assert toml_value("project", "name") == "slack-user-mcp"
    assert __version__ == VERSION


def test_both_console_scripts_run_the_same_entry_point():
    assert toml_value("project.scripts", "slack-user-mcp") == "slack_mcp.cli:main"
    assert toml_value("project.scripts", "slack-mcp") == "slack_mcp.cli:main"


def test_project_urls_are_set():
    for key in ("Homepage", "Issues", "Changelog", "Documentation"):
        assert toml_value("project.urls", key).startswith("https://github.com/qungtai/slack-mcp")


def test_sdist_includes_the_files_the_release_needs():
    include = re.search(r"^include = \[(.*?)\]", PYPROJECT, re.M | re.S).group(1)
    listed = re.findall(r'"([^"]+)"', include)
    for name in ("server.json", "RELEASING.md", "scripts", "mcpb", "README.md", "LICENSE", "CHANGELOG.md"):
        assert name in listed and (ROOT / name).exists(), name


def test_server_json_header_follows_the_registry_schema():
    assert re.fullmatch(r"https://static\.modelcontextprotocol\.io/schemas/\d{4}-\d{2}-\d{2}/server\.schema\.json", SERVER["$schema"])
    assert re.fullmatch(r"[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+", SERVER["name"]) and SERVER["name"] == "io.github.qungtai/slack-mcp"
    assert 1 <= len(SERVER["description"]) <= 100
    assert SERVER["version"] == VERSION
    assert SERVER["repository"] == {"source": "github", "url": "https://github.com/qungtai/slack-mcp"}


def test_server_json_pypi_package():
    assert PYPI["registryType"] == "pypi" and PYPI["registryBaseUrl"] == "https://pypi.org"
    assert PYPI["identifier"] == toml_value("project", "name")
    assert PYPI["version"] == VERSION
    assert PYPI["runtimeHint"] == "uvx"
    assert PYPI["transport"] == {"type": "stdio"}


def test_server_json_mcpb_package():
    assert MCPB["registryType"] == "mcpb" and MCPB["transport"] == {"type": "stdio"}
    assert MCPB["identifier"] == f"https://github.com/qungtai/slack-mcp/releases/download/v{VERSION}/slack-user-mcp-{VERSION}.mcpb"
    assert "mcp" in MCPB["identifier"]
    assert re.fullmatch(r"[a-f0-9]{64}", MCPB["fileSha256"])


def test_readme_carries_the_registry_ownership_marker():
    assert re.search(rf"^<!-- mcp-name: {re.escape(SERVER['name'])} -->$", text("README.md"), re.M)


def test_readme_tool_count_matches_the_registry(monkeypatch):
    """The README headline must not drift from the tools the registry actually serves."""
    monkeypatch.delenv("SLACK_MCP_TOOLSETS", raising=False)
    registry, _, _, errors = tools.load()
    assert not errors
    toolsets = {entry[3] for entry in registry.values()}
    assert f"{len(registry)} tools in {len(toolsets)} toolsets" in text("README.md")


def test_server_json_lists_every_setting_exactly_once():
    names = [v["name"] for v in PYPI["environmentVariables"]]
    assert len(names) == len(set(names))
    assert set(names) == set(re.findall(r'"(SLACK_MCP_[A-Z_]+)"', text("src/slack_mcp/config.py")))


def test_server_json_marks_secrets_and_requires_nothing():
    env = {v["name"]: v for v in PYPI["environmentVariables"]}
    assert {n for n, v in env.items() if v["isSecret"]} == {"SLACK_MCP_TOKEN", "SLACK_MCP_CLIENT_SECRET", "SLACK_MCP_BOT_TOKEN", "SLACK_MCP_APP_TOKEN", "SLACK_MCP_ENTERPRISE_TOKEN", "SLACK_MCP_CONFIGURATION_TOKEN",
                                                            "SLACK_MCP_SESSION_TOKEN", "SLACK_MCP_SESSION_COOKIE"}
    assert not any(v["isRequired"] for v in env.values())
    assert all(v["description"] for v in env.values())


def test_server_json_defaults_match_the_settings(monkeypatch):
    env = {v["name"]: v for v in PYPI["environmentVariables"]}
    flags = {"SLACK_MCP_READ_ONLY": settings.read_only, "SLACK_MCP_ALLOW_DMS": settings.allow_dms, "SLACK_MCP_ALLOW_CREATE": settings.allow_create,
             "SLACK_MCP_NO_TRACE": settings.no_trace, "SLACK_MCP_HOSTED": settings.hosted}
    for name, value in flags.items():
        assert env[name]["format"] == "boolean" and env[name]["default"] == str(value).lower(), name
    assert env["SLACK_MCP_TOKEN_STORE"]["default"] == settings.token_store
    assert env["SLACK_MCP_KEYCHAIN_SERVICE"]["default"] == settings.keychain_service
    paths = {"SLACK_MCP_DOWNLOAD_DIR": settings.download_dir, "SLACK_MCP_CREDENTIALS_FILE": settings.credentials_file, "SLACK_MCP_LOCK_PATH": settings.lock_path}
    for name, value in paths.items():
        assert env[name]["format"] == "filepath"
        assert Path(value) == Path(env[name]["default"]).expanduser(), name


@pytest.mark.parametrize("path", sorted(str(p.relative_to(ROOT)) for p in (ROOT / ".github" / "workflows").glob("*.yml")))
def test_every_action_is_pinned_to_a_commit(path):
    uses = re.findall(r"^\s+uses:\s*(\S+)", text(path), re.M)
    assert uses
    for ref in uses:
        assert ref.startswith("./") or re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref), ref


def test_release_runs_only_on_version_tags_and_orders_the_jobs():
    assert re.search(r'on:\n  push:\n    tags:\n      - "v\*\.\*\.\*"\n', RELEASE)
    assert "workflow_dispatch" not in RELEASE
    order = jobs(RELEASE)
    assert list(order) == ["build", "pypi", "github-release", "registry"]
    needs = {name: re.search(r"^    needs: (\S+)$", body, re.M) for name, body in order.items()}
    assert needs["build"] is None
    assert [needs[n].group(1) for n in ("pypi", "github-release", "registry")] == ["build", "pypi", "github-release"]


def test_release_grants_write_and_oidc_only_where_needed():
    order = jobs(RELEASE)
    assert "id-token: write" in order["pypi"] and "id-token: write" in order["registry"]
    assert "id-token" not in order["build"] and "id-token" not in order["github-release"]
    assert "contents: write" in order["github-release"]
    assert sum("contents: write" in body for body in order.values()) == 1
    assert "name: pypi" in order["pypi"]
    assert not re.search(r"secrets\.(?!GITHUB_TOKEN)", RELEASE) and "password:" not in RELEASE


def test_release_builds_what_the_registry_entry_points_at():
    build = jobs(RELEASE)["build"]
    assert "uv build" in build and "python scripts/build_mcpb.py --out" in build and "SHA256SUMS" in build
    registry = jobs(RELEASE)["registry"]
    assert "mcp-publisher login github-oidc" in registry and "mcp-publisher publish" in registry


def test_ci_builds_the_wheel_and_the_bundle_on_every_os():
    order = jobs(CI)
    for name in ("wheel", "mcpb"):
        assert "ubuntu-latest, macos-latest, windows-latest" in order[name]
    assert "uvx --from" in order["wheel"] and "slack-user-mcp" in order["wheel"] and "tests/list_tools.py" in order["wheel"]
    assert "scripts/build_mcpb.py --out dist" in order["mcpb"]
    assert "check-jsonschema" in order["server-json"] and "mcp-publisher validate" in order["server-json"]


def test_the_mcpb_cli_version_is_the_same_in_ci_and_the_build_script():
    script = ROOT / "scripts" / "build_mcpb.py"
    if not script.exists():
        pytest.skip("scripts/build_mcpb.py is not in this checkout")
    pinned = re.search(r"@anthropic-ai/mcpb@([\d.]+)", script.read_text(encoding="utf-8")).group(1)
    assert f"@anthropic-ai/mcpb@{pinned} validate" in CI


def test_mcp_publisher_pin_is_consistent():
    action = text(".github/actions/install-mcp-publisher/action.yml")
    version = re.search(r'VERSION="v([\d.]+)"', action).group(1)
    assert f'CHECKSUMS="registry_{version}_checksums.txt"' in action
    assert re.search(r'EXPECTED_SHA256="[0-9a-f]{64}"', action)
    assert "releases/download/${VERSION}" in action


def test_releasing_guide_matches_the_workflow():
    guide = text("RELEASING.md")
    assert "release.yml" in guide and "`pypi`" in guide and "`slack-user-mcp`" in guide and "`qungtai`" in guide
    assert "id-token: write" in guide and "github-oidc" in guide
