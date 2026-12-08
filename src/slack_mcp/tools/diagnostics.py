"""Read-only capability diagnostics. Service status never sends Slack credentials."""
import json
import urllib.request

from ..cache import clear as _clear_cache
from ..manifest import USER_SCOPES
from ..webapi import B, I, S, api, request, schema

TOOLSET = "diagnostics"
STATUS_BASE = "https://slack-status.com/api/v2.0.0/"
MAX_STATUS_BYTES = 512 * 1024


def search_capabilities():
    return {k: v for k, v in api("assistant.search.info").items() if k != "ok"}


def capability_report():
    """Report observed grants separately from scopes requested by the manifest."""
    identity, headers = request("auth.test", get=True)
    raw = headers.get("x-oauth-scopes")
    granted = sorted(scope.strip() for scope in raw.split(",") if scope.strip()) if raw is not None else None
    try:
        search = search_capabilities()
    except RuntimeError as e:
        search = {"available": False, "error": str(e)}
    return {"workspace_id": identity.get("team_id"), "user_id": identity.get("user_id"),
            "requested_user_scopes": sorted(USER_SCOPES), "observed_user_scopes": granted,
            "search": search, "categories": {"dedicated": "Use registered personal tools", "raw": "Use slack_api_call within its guard",
                                                "bot": "Optional bot identity and scopes", "admin": "Explicit enterprise profile required",
                                                "unsupported": "No supported public integration is claimed"}}


def workspace_plan():
    return {k: v for k, v in api("team.billing.info", encoding="form").items() if k != "ok"}


def authorized_workspaces(limit=100, cursor=None, include_icon=False):
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be an integer 1-1000")
    resp = api("auth.teams.list", {"limit": limit, "cursor": cursor, "include_icon": include_icon}, encoding="form")
    return {"teams": resp.get("teams", []), "next_cursor": resp.get("response_metadata", {}).get("next_cursor", "")}


def service_status(history=False):
    """Fetch only Slack's fixed public status endpoint; no bearer token or arbitrary URL."""
    url = STATUS_BASE + ("history" if history else "current")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=20) as response:
        raw = response.read(MAX_STATUS_BYTES + 1)
    if len(raw) > MAX_STATUS_BYTES:
        raise ValueError("Slack service status response exceeds the size limit")
    return json.loads(raw)


def cache_clear():
    """Empty the local response cache. Only local state is touched; the next reads go to Slack again."""
    return {"cleared": _clear_cache()}


TOOLS = {
    "slack_capability_report": (capability_report, "Report requested scopes, observed user-token grants when Slack supplies them, and search capability. Grants may be unavailable; no token is returned.", schema({})),
    "slack_search_capabilities": (search_capabilities, "Check whether semantic search is enabled for the authenticated workspace.", schema({})),
    "slack_workspace_plan": (workspace_plan, "Read the workspace billing plan. Requires the optional team.billing:read scope; no billing changes.", schema({})),
    "slack_authorized_workspaces": (authorized_workspaces, "List workspaces approved for this org-wide app installation, with pagination. Not a list of independent saved logins.",
                                    schema({"limit": I, "cursor": S, "include_icon": B})),
    "slack_service_status": (service_status, "Read current public Slack service health, or recent incident history. Sends no Slack credentials.", schema({"history": B})),
    "slack_cache_clear": (cache_clear, "Empty the local response cache (sqlite under the user cache dir). Only local state changes; the next reads go to Slack again.", schema({})),
}
READ_ONLY = set(TOOLS) - {"slack_cache_clear"}
DESTRUCTIVE = set()
