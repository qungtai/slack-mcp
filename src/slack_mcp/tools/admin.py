"""admin tools: the slack_api_call escape hatch. It goes through the same guard as every other call."""
import re

from ..config import settings
from ..webapi import B, api, schema

TOOLSET = "admin"
DENY_PREFIXES = ("admin.", "oversight.", "apps.manifest.", "oauth.", "openid.", "tooling.", "migration.")
DENY_METHODS = {"auth.revoke", "apps.uninstall", "users.deletephoto", "users.setphoto", "team.externalteams.disconnect"}


def slack_api_call(method, params=None, http_get=False):
    name = method.strip()
    if not re.fullmatch(r"[A-Za-z0-9]+(\.[A-Za-z0-9]+)+", name):
        raise ValueError(f"not a Web API method name: {method!r}")
    low = name.lower()
    if low.startswith(DENY_PREFIXES) or low in DENY_METHODS:
        raise PermissionError(f"slack_api_call refuses {name}")
    if settings.read_channels is not None and (low.startswith("search.") or low == "assistant.search.context"):
        raise PermissionError(f"slack_api_call refuses {name}: results cannot be filtered by SLACK_MCP_READ_CHANNELS; use dedicated search tools")
    resp = api(name, params or {}, get=http_get)
    return {k: v for k, v in resp.items() if k != "ok"}


TOOLS = {
    "slack_api_call": (slack_api_call,
                       "Escape hatch: call any Slack Web API method with the authenticated user's token (params as an object; http_get for read "
                       "methods that reject JSON). Refuses admin.*, oversight.*, apps.manifest.*, oauth.*, openid.*, tooling.*, migration.*, auth.revoke, "
                       "apps.uninstall, users.setPhoto/deletePhoto and team.externalTeams.disconnect. The safety guard applies as usual.",
                       schema({"method": {"type": "string", "description": "e.g. team.info"},
                               "params": {"type": "object"}, "http_get": B}, ["method"])),
}
READ_ONLY = set()
DESTRUCTIVE = {"slack_api_call"}
