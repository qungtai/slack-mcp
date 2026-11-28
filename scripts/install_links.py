"""Build the client install block of README.md (Cursor and VS Code install links plus a snippet per client) from one server config.

Usage: python scripts/install_links.py            rewrite the block between the install markers in README.md
       python scripts/install_links.py --check    exit 1 when README.md differs from what this script builds
"""
import base64
import json
import re
import sys
import urllib.parse
from pathlib import Path

README = Path(__file__).resolve().parent.parent / "README.md"
START, END = "<!-- install:start -->", "<!-- install:end -->"

NAME = "slack"
PACKAGE = "slack-user-mcp"
CHANNEL_PLACEHOLDER = "C0123456789"
SERVER = {"command": "uvx", "args": [PACKAGE], "env": {"SLACK_MCP_WRITE_CHANNELS": CHANNEL_PLACEHOLDER}}

CURSOR_BUTTON = "https://cursor.com/deeplink/mcp-install-dark.svg"
VSCODE_BUTTON = "https://img.shields.io/badge/VS_Code-Install_Server-0098FF?style=flat-square&logo=visualstudiocode&logoColor=white"


def compact(obj):
    return json.dumps(obj, separators=(",", ":"))


def cursor_link(server=SERVER):
    """cursor.com wrapper around the cursor:// deeplink: name plus the base64 of the compact server JSON."""
    config = base64.b64encode(compact(server).encode()).decode()
    return f"https://cursor.com/install-mcp?name={NAME}&config={urllib.parse.quote(config, safe='=')}"


def vscode_link(server=SERVER):
    """vscode.dev redirect to vscode:mcp/install?<url-encoded JSON with the server name>."""
    inner = "vscode:mcp/install?" + urllib.parse.quote(compact({"name": NAME, **server}), safe="")
    return "https://vscode.dev/redirect?url=" + urllib.parse.quote(inner, safe="")


def _env_flags(flag):
    return " ".join(f"{flag} {k}={v}" for k, v in SERVER["env"].items())


def _servers_json(key, extra=None):
    return json.dumps({key: {NAME: {**(extra or {}), **SERVER}}}, indent=2)


def _toml():
    env = ", ".join(f'{k} = "{v}"' for k, v in SERVER["env"].items())
    args = ", ".join(f'"{a}"' for a in SERVER["args"])
    return f'[mcp_servers.{NAME}]\ncommand = "{SERVER["command"]}"\nargs = [{args}]\nenv = {{ {env} }}'


def _fence(lang, body):
    return f"```{lang}\n{body}\n```"


def render():
    command = " ".join([SERVER["command"], *SERVER["args"]])
    add_mcp = compact({"name": NAME, **SERVER})
    powershell_json = add_mcp.replace('"', '\\"')
    parts = [
        f"Every snippet sets `SLACK_MCP_WRITE_CHANNELS` to a placeholder. Replace `{CHANNEL_PLACEHOLDER}` with the id of a channel you can test in; "
        "the server then refuses writes everywhere else (see [Safety model](#safety-model)).",
        "#### Claude Code",
        _fence("sh", f"claude mcp add {NAME} {_env_flags('-e')} -- {command}"),
        "#### Codex",
        _fence("sh", f"codex mcp add {NAME} {_env_flags('--env')} -- {command}"),
        "or in `~/.codex/config.toml`:",
        _fence("toml", _toml()),
        "#### Gemini CLI",
        _fence("sh", f"gemini mcp add -s user {_env_flags('-e')} {NAME} {command}"),
        "or under `mcpServers` in `~/.gemini/settings.json`:",
        _fence("json", _servers_json("mcpServers")),
        "#### Cursor",
        f"[![Install in Cursor]({CURSOR_BUTTON})]({cursor_link()})",
        "Cursor shows the config before it installs; replace the channel id there. Or put this in `~/.cursor/mcp.json`:",
        _fence("json", _servers_json("mcpServers")),
        "#### VS Code",
        f"[![Install in VS Code]({VSCODE_BUTTON})]({vscode_link()})",
        "From a terminal:",
        _fence("sh", f"code --add-mcp '{add_mcp}'"),
        "In PowerShell:",
        _fence("powershell", f'code --add-mcp "{powershell_json}"'),
        "Or put this in `.vscode/mcp.json` (workspace) or the file that `MCP: Open User Configuration` opens:",
        _fence("json", _servers_json("servers", {"type": "stdio"})),
        "#### Claude Desktop",
        "Download `slack-user-mcp-<version>.mcpb` from the [latest release](https://github.com/qungtai/slack-mcp/releases/latest) and open it, "
        "or drag it into Settings, Extensions. Claude Desktop asks for the optional settings (channel allowlist, read-only, token) in a form.",
        "Without the bundle, add the same `mcpServers` block as Cursor to `claude_desktop_config.json` "
        "(macOS: `~/Library/Application Support/Claude/`, Windows: `%APPDATA%\\Claude\\`). "
        "If Claude Desktop cannot find `uvx`, set `command` to the full path that `which uvx` (macOS, Linux) or `where uvx` (Windows) prints.",
        "#### Windsurf",
        "Open Cascade's MCP menu, choose Open MCP config file, and add the same `mcpServers` block as Cursor. "
        "Windsurf's docs list `~/.config/devin/mcp_config.json` (macOS, Linux) and `%AppData%/devin/mcp_config.json` (Windows) for that file; "
        "older installs used `~/.codeium/windsurf/mcp_config.json`.",
    ]
    return "\n\n".join(parts)


def rewrite(text):
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
    if not pattern.search(text):
        raise SystemExit(f"{README} has no {START} ... {END} block")
    return pattern.sub(lambda _: f"{START}\n\n{render()}\n\n{END}", text)


def main(argv):
    text = README.read_text(encoding="utf-8")
    new = rewrite(text)
    if "--check" in argv:
        if new != text:
            print("README.md install block is stale; run python scripts/install_links.py", file=sys.stderr)
            return 1
        return 0
    if new != text:
        README.write_text(new, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
