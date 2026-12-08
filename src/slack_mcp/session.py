"""Browser-session transport for Slack's undocumented endpoints.

Slack's web client calls these methods with an xoxc token and the xoxd cookie from a logged-in browser
instead of an OAuth token. Both expire without warning and are never refreshed here. Optional: the
session toolset loads only when SLACK_MCP_SESSION_TOKEN and SLACK_MCP_SESSION_COOKIE are both set.
The credentials are never printed, logged or returned by a tool.
"""
import json
import urllib.parse
import urllib.request

from . import guard
from .config import settings
from .webapi import SlackError, _open

AUTH_ERRORS = {"not_authed", "invalid_auth", "token_expired", "invalid_cookie", "account_inactive"}
REFRESH_HINT = ("supply a fresh SLACK_MCP_SESSION_TOKEN and SLACK_MCP_SESSION_COOKIE through your own credential channel "
                "(see the Browser session section of the README)")
# The session endpoints that name the channel they touch, so the guard can check them against a channel list.
CHANNEL_SCOPED = {"drafts.create", "drafts.update", "subscriptions.thread.mark"}


class SessionError(RuntimeError):
    """A session API failure, naming the fix when the browser credentials are missing or expired."""


def configured():
    return bool(settings.session_token and settings.session_cookie)


def _fail_closed(method):
    """Refuse a call that names no channel while a channel allowlist is set: the guard cannot prove it stays inside the list."""
    read = guard.is_read(method)
    restricted = settings.read_channels if read else settings.write_channels
    if restricted is None or method.lower() in CHANNEL_SCOPED:
        return
    variable = "SLACK_MCP_READ_CHANNELS" if read else "SLACK_MCP_WRITE_CHANNELS"
    raise PermissionError(f"{method} refused: it names no channel, so it cannot be checked against {variable}. Unset {variable} to allow it.")


def call(method, payload=None):
    """Guarded form-encoded POST to one undocumented session endpoint, like the web client sends."""
    if not configured():
        raise SessionError(f"browser session not configured: set SLACK_MCP_SESSION_TOKEN (xoxc-...) and SLACK_MCP_SESSION_COOKIE (xoxd-...); {REFRESH_HINT}")
    payload = {k: v for k, v in (payload or {}).items() if v is not None}
    guard.check(method, payload)
    _fail_closed(method)
    values = {k: json.dumps(v) if isinstance(v, (list, dict, bool)) else v for k, v in payload.items()}
    req = urllib.request.Request(f"https://slack.com/api/{method}", data=urllib.parse.urlencode(values).encode(), headers={
        "Authorization": f"Bearer {settings.session_token}",
        "Cookie": f"d={settings.session_cookie}",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with _open(req, timeout=30) as r:
        resp = json.load(r)
    if not resp.get("ok"):
        if resp.get("error") in AUTH_ERRORS:
            raise SessionError(f"slack {method} failed: {resp.get('error')}; the browser session has expired, {REFRESH_HINT}")
        raise SlackError(method, resp)
    return resp
