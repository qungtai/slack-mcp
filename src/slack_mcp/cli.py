"""Command line: `slack-mcp` serves MCP over stdio or streamable HTTP; subcommands handle login, status, manifest, diagnostics and the tool list."""
import argparse
import base64
import getpass
import hashlib
import http.server
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import webbrowser

from . import __version__, auth, manifest, tools
from .config import settings
from .guard import CHANNEL_KEYS
from .webapi import request

AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"
EXCHANGE_URL = "https://slack.com/api/oauth.v2.access"
LOGIN_TIMEOUT_S = 600


# --- auth login ---------------------------------------------------------------

def _wait_for_code(port, state):
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] == state and "code" in q:
                result["code"], msg = q["code"][0], "Signed in. You can close this tab and return to the terminal."
            else:
                result["error"] = q.get("error", ["state mismatch"])[0]
                msg = f"Sign-in failed: {result['error']}"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(msg.encode())

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", port), Handler)
    srv.timeout = 5
    deadline = time.time() + LOGIN_TIMEOUT_S
    while not result and time.time() < deadline:
        srv.handle_request()
    srv.server_close()
    if "code" not in result:
        raise RuntimeError(f"no authorization code: {result.get('error', 'timed out')}")
    return result["code"]


def cmd_login(args):
    client_id, client_secret = auth.client_credentials()
    client_id = client_id or input("Slack app client id: ").strip()
    client_secret = client_secret or getpass.getpass("Slack app client secret (Enter to skip): ").strip()
    if not client_id:
        raise RuntimeError("a client id is required (SLACK_MCP_CLIENT_ID or the prompt)")
    redirect = f"http://localhost:{args.port}/callback"
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = f"{AUTHORIZE_URL}?" + urllib.parse.urlencode({
        "client_id": client_id, "user_scope": ",".join(manifest.user_scopes(getattr(args, "preset", "full"))), "redirect_uri": redirect, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    print(f"Open this URL if the browser does not start:\n{url}", flush=True)
    webbrowser.open(url)
    code = _wait_for_code(args.port, state)
    form = {"code": code, "client_id": client_id, "redirect_uri": redirect, "code_verifier": verifier}
    if client_secret:
        form["client_secret"] = client_secret
    with urllib.request.urlopen(urllib.request.Request(EXCHANGE_URL, data=urllib.parse.urlencode(form).encode()), timeout=30) as r:
        resp = json.load(r)
    if not resp.get("ok"):
        raise RuntimeError(f"token exchange failed: {resp.get('error')}")
    user = resp.get("authed_user", {})
    if not user.get("access_token"):
        raise RuntimeError("token exchange returned no user token")
    auth.store_tokens(user["access_token"], user.get("refresh_token"), user.get("expires_in"),
                      client_id=client_id, client_secret=client_secret or None)
    rotating = "rotating" if user.get("refresh_token") else "non-expiring"
    print(f"Saved a {rotating} user token to the {settings.token_store} store. Scopes granted: {len(user.get('scope', '').split(','))}.")


# --- auth status / doctor -----------------------------------------------------

def _identity():
    resp, headers = request("auth.test", get=True)
    scopes = [s.strip() for s in (headers.get("x-oauth-scopes") or "").split(",") if s.strip()]
    return resp, scopes


def cmd_status(_args):
    resp, scopes = _identity()
    expires_at = int(auth.read("user_token_expires_at") or 0) if not settings.token else 0
    print(f"team: {resp.get('team')} ({resp.get('team_id')})\nuser: {resp.get('user')} ({resp.get('user_id')})")
    print(f"token: {auth.token_source()}, {'expires ' + time.strftime('%Y-%m-%d %H:%M', time.localtime(expires_at)) if expires_at else 'no expiry known'}")
    print(f"scopes ({len(scopes)}): {', '.join(scopes) or 'not reported'}")


def _plot_renderer():
    if shutil.which("uv"):
        return "uv found; the renderer installs matplotlib and numpy on first use"
    probe = subprocess.run([sys.executable, "-c", "import matplotlib, numpy"], capture_output=True)
    if probe.returncode == 0:
        return "matplotlib and numpy importable"
    raise RuntimeError("neither uv on PATH nor matplotlib and numpy installed (pip install 'slack-user-mcp[plots]')")


def _guard_summary():
    write, read = settings.write_channels, settings.read_channels
    return (f"writes: {'read-only' if settings.read_only else (str(len(write)) + ' channel(s) allowed') if write else 'unrestricted'}; "
            f"reads: {(str(len(read)) + ' channel(s) allowed') if read else 'unrestricted'}; dms: {'allowed' if settings.allow_dms else 'refused when a list is set'}; "
            f"create: {'allowed' if settings.allow_create else 'refused when a list is set'}; no-trace: {settings.no_trace}; guarded keys: {', '.join(CHANNEL_KEYS)}")


def cmd_doctor(_args):
    failures = 0

    def check(label, fn):
        nonlocal failures
        try:
            print(f"ok    {label}: {fn()}")
        except Exception as e:
            failures += 1
            print(f"FAIL  {label}: {type(e).__name__}: {e}")

    def token():
        resp, scopes = _identity()
        missing = [s for s in manifest.USER_SCOPES if s not in scopes]
        if auth.get_token().startswith("xoxb-"):
            return f"bot token for {resp.get('team')}; scope check skipped"
        if missing:
            raise RuntimeError(f"{resp.get('user')}@{resp.get('team')} lacks {len(missing)} scope(s): {', '.join(missing)}")
        return f"{resp.get('user')}@{resp.get('team')} via {auth.token_source()}, all {len(manifest.USER_SCOPES)} manifest scopes granted"

    def loaded():
        registry, _, _, errors = tools.load(settings.toolsets)
        if errors:
            raise RuntimeError("; ".join(errors))
        return f"{len(registry)} tools"

    check("token", token)
    check("tools", loaded)
    check("plot renderer", _plot_renderer)
    print(f"info  guard: {_guard_summary()}")
    return 1 if failures else 0


def cmd_capabilities(_args):
    response, observed = _identity()
    requested = set(manifest.USER_SCOPES)
    granted = set(observed)
    registry, _, _, errors = tools.load(settings.toolsets)
    report = {
        "team_id": response.get("team_id"),
        "user_id": response.get("user_id"),
        "user_scopes_observed": sorted(granted),
        "user_scopes_requested_by_default_manifest": sorted(requested),
        "default_manifest_scopes_not_observed": sorted(requested - granted) if observed else None,
        "observed_scope_metadata_available": bool(observed),
        "available_local_toolsets": sorted({entry[3] for entry in registry.values()}),
        "bot_enabled": settings.enable_bot,
        "enterprise_enabled": settings.enable_enterprise,
        "notes": ["Requested scopes do not guarantee Slack feature access or role authorization.",
                  "Optional bot and enterprise token grants are not probed by this report.",
                  "Hosted and raw methods are not represented as dedicated local capabilities."],
        "registry_errors": errors,
    }
    print(json.dumps(report, indent=2))
    return 1 if errors else 0


def _profile_base_path():
    return os.path.expanduser(os.environ.get("SLACK_MCP_CREDENTIALS_FILE") or "~/.config/slack-mcp/credentials.json")


def cmd_profile_create(args):
    from .profiles import create_profile
    create_profile(_profile_base_path(), args.name)
    print(f"Created profile {args.name}. Use --profile {args.name} with auth login.")


def cmd_profile_list(_args):
    from .profiles import list_profiles
    for name in list_profiles(_profile_base_path()):
        print(name)


def cmd_profile_logout(args):
    from .profiles import logout_profile
    logout_profile(_profile_base_path(), args.name, token_store=settings.token_store)
    print(f"Removed stored credentials for profile {args.name}.")


# --- manifest / tools ---------------------------------------------------------

def _flags(name, read_only, destructive):
    return ("R" if name in read_only else "-") + ("D" if name in destructive else "-")


def _param_lines(schema):
    required = set(schema.get("required", []))
    lines = []
    for name, spec in schema.get("properties", {}).items():
        kind = "|".join(spec["enum"]) if "enum" in spec else spec.get("type", "any")
        kind = "|".join(kind) if isinstance(kind, list) else kind
        note = f": {spec['description']}" if spec.get("description") else ""
        lines.append(f"- `{name}` ({kind}{', required' if name in required else ''}){note}")
    return lines


def cmd_tools(args):
    sys.stdout.reconfigure(encoding="utf-8")
    registry, read_only, destructive, errors = tools.load()
    for line in errors:
        print(f"slack-mcp: {line}", file=sys.stderr)
    by_set = {}
    for name, (_, desc, schema, toolset) in sorted(registry.items()):
        by_set.setdefault(toolset, []).append((name, desc, schema))
    if not args.markdown:
        for toolset, items in sorted(by_set.items()):
            for name, _, _ in items:
                print(f"{_flags(name, read_only, destructive)} {toolset:<10} {name}")
        print(f"total {len(registry)}", file=sys.stderr)
        return 1 if errors else 0
    print(f"# Tools\n\n{len(registry)} tools in {len(by_set)} toolsets. Generated by `slack-mcp tools --markdown`; do not edit by hand.\n")
    print("`R` marks read-only tools and `D` marks tools that can destroy data. Pick toolsets with `SLACK_MCP_TOOLSETS`.\n")
    for toolset, items in sorted(by_set.items()):
        print(f"## {toolset}\n")
        for name, desc, schema in items:
            print(f"### `{name}`\n\nFlags: `{_flags(name, read_only, destructive)}`\n\n{desc}\n")
            print("\n".join(_param_lines(schema)) + "\n" if schema.get("properties") else "No parameters.\n")
    return 1 if errors else 0


def cmd_manifest(args):
    print(json.dumps(manifest.build(args.port, getattr(args, "bot_preset", ()), getattr(args, "preset", "full")), indent=2))


def build_parser():
    parser = argparse.ArgumentParser(prog="slack-mcp", description="Slack MCP server. Without a subcommand it serves MCP over stdio.")
    parser.add_argument("--profile", help="use an explicitly named credential profile")
    parser.add_argument("--version", action="version", version=f"slack-mcp {__version__}")
    sub = parser.add_subparsers(dest="command")
    auth_cmd = sub.add_parser("auth", help="manage the stored Slack login").add_subparsers(dest="auth_command", required=True)
    login = auth_cmd.add_parser("login", help="sign in with OAuth (PKCE) and save the token to the store")
    login.add_argument("--port", type=int, default=manifest.DEFAULT_PORT, help="localhost callback port (must match the app's redirect URL)")
    login.add_argument("--preset", choices=("full", "read"), default="full", help="user scopes to request")
    login.set_defaults(fn=cmd_login)
    auth_cmd.add_parser("status", help="show team, user, scopes and expiry (never the token)").set_defaults(fn=cmd_status)
    profile = sub.add_parser("profile", help="manage explicitly named credential profiles").add_subparsers(dest="profile_command", required=True)
    create_profile = profile.add_parser("create", help="create a named profile")
    create_profile.add_argument("name")
    create_profile.set_defaults(fn=cmd_profile_create)
    profile.add_parser("list", help="list named profiles").set_defaults(fn=cmd_profile_list)
    logout_profile = profile.add_parser("logout", help="remove the stored credentials for one named profile")
    logout_profile.add_argument("name")
    logout_profile.set_defaults(fn=cmd_profile_logout)
    man = sub.add_parser("manifest", help="print a Slack app manifest with every scope the tools need")
    man.add_argument("--port", type=int, default=manifest.DEFAULT_PORT)
    man.add_argument("--bot-preset", action="append", choices=sorted(manifest.BOT_PRESETS), default=[], help="add optional bot scopes (repeatable)")
    man.add_argument("--preset", choices=("full", "read"), default="full", help="user scopes to include")
    man.set_defaults(fn=cmd_manifest)
    sub.add_parser("capabilities", help="report observed user grants and selected local toolsets").set_defaults(fn=cmd_capabilities)
    sub.add_parser("doctor", help="check token, scopes, tools, guard settings and the plot renderer").set_defaults(fn=cmd_doctor)
    listing = sub.add_parser("tools", help="list tools with toolset and R/D flags")
    listing.add_argument("--markdown", action="store_true", help="print docs/tools.md")
    listing.set_defaults(fn=cmd_tools)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.profile is not None:
            from .profiles import validate_profile
            os.environ["SLACK_MCP_PROFILE"] = validate_profile(args.profile)
        if not args.command:
            from .server import main as serve
            from .server import main_http
            return main_http() if settings.transport == "http" else serve()
        sys.exit(args.fn(args) or 0)
    except (RuntimeError, ValueError, PermissionError, OSError) as e:
        sys.exit(f"slack-mcp: {e}")
